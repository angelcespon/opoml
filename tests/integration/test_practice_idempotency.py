"""P13: POST /practices is idempotent with a client_request_id.

The web generates one id per attempt and sends the same one when it retries
after a network error or a timeout. Against the local opoml_test database;
OpenAI is simulated.
"""

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from fake_ai import FakeAI
from fastapi import BackgroundTasks
from test_practices import count, create, make_document, one, read

from app import jobs, practices, process_document
from app.me import madrid_today
from app.process_document import Embeddings


@pytest.fixture
def ai(api, monkeypatch):
    monkeypatch.setattr(
        process_document,
        "embed_texts",
        lambda texts: Embeddings([[0.1] * 1536 for _ in texts], "e", 10),
    )
    return FakeAI(monkeypatch)


@pytest.fixture
def quiet(monkeypatch):
    """Creating a test does not run its job: the reservation stays held."""
    monkeypatch.setattr(jobs, "run_job", lambda job_id: None)


def held(api, user):
    rows = api.sql(
        "SELECT reserved, consumed FROM public.daily_usage WHERE user_id = :u",
        u=user.id,
    )
    return tuple(rows[0]) if rows else None


def use_up(api, user, consumed):
    api.sql(
        "INSERT INTO public.daily_usage (user_id, day, consumed) "
        "VALUES (:u, :d, :c) "
        "ON CONFLICT (user_id, day) DO UPDATE SET consumed = :c",
        u=user.id,
        d=madrid_today(datetime.now(timezone.utc)),
        c=consumed,
    )


def test_p13_the_same_id_returns_the_same_test_and_reserves_once(api, ai, quiet):
    alice = api.new_user()
    document, _ = make_document(api, alice, chunks=3)
    request_id = str(uuid4())

    first = create(api, alice, document, question_count=2, client_request_id=request_id)
    second = create(api, alice, document, question_count=2, client_request_id=request_id)

    assert first.status_code == second.status_code == 202
    assert first.json() == second.json()
    assert count(api, "practices") == 1
    assert count(api, "jobs") == 1
    assert count(api, "practice_documents") == 1
    assert held(api, alice) == (2, 0)  # not 4


def test_p13_a_retry_does_not_generate_again(api, ai):
    alice = api.new_user()
    document, _ = make_document(api, alice)
    request_id = str(uuid4())

    create(api, alice, document, client_request_id=request_id)
    requests_after_first = len(ai.requests)
    again = create(api, alice, document, client_request_id=request_id)

    assert again.status_code == 202
    assert len(ai.requests) == requests_after_first
    assert count(api, "practices") == 1
    assert read(api, alice, again.json()["id"]).json()["status"] == "ready"


def test_p13_a_retry_returns_the_test_even_when_the_limit_has_run_out(api, ai, quiet):
    alice = api.new_user()
    document, _ = make_document(api, alice)
    request_id = str(uuid4())
    first = create(api, alice, document, client_request_id=request_id)

    use_up(api, alice, 99)  # 1 reserved + 99 consumed: nothing left
    again = create(api, alice, document, client_request_id=request_id)

    assert again.status_code == 202 and again.json() == first.json()
    # A new request (new id) does hit the limit.
    other = create(api, alice, document, client_request_id=str(uuid4()))
    assert other.status_code == 429


def test_p13_the_same_id_with_another_body_is_409_and_changes_nothing(api, ai, quiet):
    alice = api.new_user()
    document, _ = make_document(api, alice, chunks=5)
    request_id = str(uuid4())
    create(api, alice, document, question_count=2, client_request_id=request_id)

    for change in (
        {"question_count": 3},
        {"option_count": 4},
        {"penalty_mode": "none"},
        {"time_limit_seconds": 600},
        {"time_limit_seconds": None},  # "no limit" is not "the profile's"
    ):
        body = {"question_count": 2, **change, "client_request_id": request_id}
        response = create(api, alice, document, **body)

        assert response.status_code == 409, change
        assert "different data" in response.json()["detail"]

    other_document, _ = make_document(api, alice)
    changed = create(
        api, alice, other_document, question_count=2, client_request_id=request_id
    )
    assert changed.status_code == 409
    assert count(api, "practices") == 1 and count(api, "jobs") == 1
    assert held(api, alice) == (2, 0)


def test_p13_the_same_request_written_differently_is_the_same_request(api, ai, quiet):
    alice = api.new_user()
    one_doc, _ = make_document(api, alice)
    two_doc, _ = make_document(api, alice)
    body = {"question_count": 1, "client_request_id": str(uuid4())}

    first = api.post(
        "/practices",
        json={**body, "document_ids": [one_doc, two_doc]},
        headers=alice.headers,
    )
    # Another order, a repeated id and an empty list of folders.
    second = api.post(
        "/practices",
        json={**body, "document_ids": [two_doc, one_doc, two_doc], "topic_ids": []},
        headers=alice.headers,
    )

    assert second.status_code == 202 and second.json() == first.json()
    assert count(api, "practices") == 1


def test_p13_a_refused_request_leaves_nothing_and_the_id_can_be_used_later(
    api, ai, quiet
):
    alice = api.new_user()
    document, _ = make_document(api, alice, chunks=2)
    request_id = str(uuid4())

    too_many = create(
        api, alice, document, question_count=50, client_request_id=request_id
    )
    assert too_many.status_code == 422
    assert too_many.json()["detail"]["max_questions"] == 2

    use_up(api, alice, 99)
    limited = create(
        api, alice, document, question_count=2, client_request_id=request_id
    )
    assert limited.status_code == 429
    assert limited.json()["detail"]["remaining"] == 1

    assert count(api, "practices") == 0 and count(api, "jobs") == 0
    assert held(api, alice) == (0, 99)
    # Nothing was stored under the id, so it still works (the web asks for a
    # new one anyway after a 422 or a 429).
    fits = create(api, alice, document, question_count=1, client_request_id=request_id)
    assert fits.status_code == 202 and count(api, "practices") == 1


def test_p13_an_error_after_the_reservation_rolls_back_the_id_too(
    api, ai, monkeypatch
):
    alice = api.new_user()
    document, _ = make_document(api, alice)
    request_id = str(uuid4())
    real_enqueue = jobs.enqueue

    def boom(*args, **kwargs):
        raise RuntimeError("the database went away")

    monkeypatch.setattr(jobs, "enqueue", boom)
    with pytest.raises(RuntimeError):
        create(api, alice, document, question_count=1, client_request_id=request_id)

    # The reservation, the test and the id were one transaction: all gone.
    assert count(api, "practices") == 0
    assert held(api, alice) in (None, (0, 0))

    monkeypatch.setattr(jobs, "enqueue", real_enqueue)
    monkeypatch.setattr(jobs, "run_job", lambda job_id: None)
    retry = create(api, alice, document, question_count=1, client_request_id=request_id)

    assert retry.status_code == 202
    assert count(api, "practices") == 1 and held(api, alice) == (1, 0)


def test_p13_without_an_id_every_request_is_a_new_test(api, ai, quiet):
    alice = api.new_user()
    document, _ = make_document(api, alice)

    first = create(api, alice, document)
    second = create(api, alice, document)

    assert first.json()["id"] != second.json()["id"]
    assert count(api, "practices") == 2
    assert one(
        api,
        "SELECT count(*) FROM public.practices "
        "WHERE client_request_id IS NOT NULL OR request_hash IS NOT NULL",
    )[0] == 0


def test_p13_another_users_id_is_not_mine(api, ai, quiet):
    alice, bob = api.new_user(), api.new_user()
    alices, _ = make_document(api, alice)
    bobs, _ = make_document(api, bob)
    request_id = str(uuid4())
    mine = create(api, alice, alices, client_request_id=request_id)

    # Bob uses the same id: it is his own test, and he never gets Alice's.
    his = create(api, bob, bobs, client_request_id=request_id)

    assert his.status_code == 202 and his.json()["id"] != mine.json()["id"]
    assert read(api, bob, mine.json()["id"]).status_code == 404
    assert count(api, "practices") == 2


@pytest.mark.parametrize("bad", ["not-a-uuid", "", 5, [], "12345678-1234"])
def test_p13_a_malformed_id_is_422_and_creates_nothing(api, ai, quiet, bad):
    alice = api.new_user()
    document, _ = make_document(api, alice)

    response = create(api, alice, document, client_request_id=bad)

    assert response.status_code == 422
    assert count(api, "practices") == 0 and held(api, alice) is None


def with_profile(api, user):
    """A new user's profile is created inside the first create, and the other
    calls wait for it, which would hide the race. Create it beforehand."""
    api.sql("INSERT INTO public.user_profiles (user_id) VALUES (:u)", u=user.id)

    return user


def call(user, document_id, **extra):
    """create_practice called directly: real concurrency against PostgreSQL."""
    body = practices.PracticeCreate(
        document_ids=[document_id], **{"question_count": 1, **extra}
    )

    return practices.create_practice(body, user.id, BackgroundTasks())


def slow_transaction(monkeypatch):
    """Keep every create open for a moment after its lookup.

    Without this the calls rarely overlap inside the critical window and a
    missing lock would go unnoticed. (The calls go straight to the function:
    the test client runs HTTP requests one after another, so it cannot race.)
    """
    real = practices.resolve_selection

    def slow(*args, **kwargs):
        time.sleep(0.3)
        return real(*args, **kwargs)

    monkeypatch.setattr(practices, "resolve_selection", slow)


def test_p13_eight_simultaneous_requests_with_one_id_create_one_test(
    api, ai, quiet, monkeypatch
):
    slow_transaction(monkeypatch)
    alice = with_profile(api, api.new_user())
    document, _ = make_document(api, alice, chunks=3)
    request_id = str(uuid4())
    barrier = threading.Barrier(8)

    def post(_):
        barrier.wait()
        return call(alice, document, question_count=3, client_request_id=request_id)

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(post, range(8)))

    assert len({r.id for r in results}) == 1
    assert count(api, "practices") == 1 and count(api, "jobs") == 1
    assert held(api, alice) == (3, 0)


def test_p13_two_ids_at_once_are_two_tests_and_two_reservations(
    api, ai, quiet, monkeypatch
):
    slow_transaction(monkeypatch)
    alice = with_profile(api, api.new_user())
    document, _ = make_document(api, alice, chunks=3)
    barrier = threading.Barrier(2)

    def post(_):
        barrier.wait()
        return call(alice, document, question_count=3, client_request_id=uuid4())

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(post, range(2)))

    assert len({r.id for r in results}) == 2
    assert count(api, "practices") == 2
    assert held(api, alice) == (6, 0)
