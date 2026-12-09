"""P14: DELETE /practices/{id} deletes a test that has not been started.

Against the local opoml_test database. A test that is ready or failed can go;
it gives nothing back (its reservation is already closed), keeps the questions
that were generated and keeps the cost of its job.
"""

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException, Response
from test_practices import count, one
from v2_support import Builder

from app import attempts, practices
from app.me import madrid_today

STARTED = "2026-11-17T10:00:00Z"


def today():
    return madrid_today(datetime.now(timezone.utc))


def make_test(api, user, status="ready", questions=3, asked=3, **practice):
    """A test with its document, its job (already closed) and its questions.

    `ready` and `failed` have a closed reservation: `finalized` with what was
    saved, or `released` (nothing consumed).
    """
    with api.engine.begin() as connection:
        builder = Builder(connection)
        # A new Builder restarts its counter: the hash must be unique per call.
        document = builder.document(user.id, file_sha256=uuid4().hex * 2)
        practice_id = builder.practice(
            user.id, status=status, requested_question_count=asked, **practice
        )

        builder.insert(
            "practice_documents", user_id=user.id,
            practice_id=practice_id, document_id=document,
        )

        failed = status == "failed"
        job = builder.job(
            user.id, practice_id=practice_id,
            status="failed" if failed else "succeeded",
            reserved_count=asked, reservation_day=today(),
            reservation_status="released" if failed else "finalized",
            accepted_count=questions, tokens_in=1234, cost_usd="0.0456",
        )
        saved = []

        for position in range(1, questions + 1):
            question, correct, wrong = builder.question_with_options(
                user.id, document, job
            )

            builder.insert(
                "question_sources", question_id=question,
                page_numbers=[1], quote="quote",
            )
            builder.practice_question(
                user.id, practice_id, question, position=position,
                shown_option_ids=[correct, *wrong],
            )
            saved.append(question)

    return SimpleNamespace(
        id=practice_id, document=document, job=job, questions=saved, user=user
    )


def delete(api, user, practice_id):
    return api.delete(f"/practices/{practice_id}", headers=user.headers)


def usage(api, user):
    rows = api.sql(
        "SELECT reserved, consumed FROM public.daily_usage WHERE user_id = :u",
        u=user.id,
    )
    return tuple(rows[0]) if rows else None


def use_up(api, user, consumed):
    api.sql(
        "INSERT INTO public.daily_usage (user_id, day, consumed) "
        "VALUES (:u, :d, :c) ON CONFLICT (user_id, day) DO UPDATE SET consumed = :c",
        u=user.id, d=today(), c=consumed,
    )


# --- P14.1 / 2 / 3: what can be deleted ---------------------------------------


def test_p14_a_ready_test_is_deleted_with_its_rows_but_not_its_questions(api):
    alice = api.new_user()
    test = make_test(api, alice)

    response = delete(api, alice, test.id)

    assert response.status_code == 204
    assert response.content == b""
    assert count(api, "practices") == 0
    assert count(api, "practice_questions") == 0  # ON DELETE CASCADE
    assert count(api, "practice_documents") == 0
    # The questions, their options and their sources stay, active.
    assert count(api, "questions") == 3
    assert count(api, "question_options") == 9
    assert count(api, "question_sources") == 3
    assert one(api, "SELECT count(*) FROM public.questions WHERE is_active")[0] == 3
    assert api.get(f"/practices/{test.id}", headers=alice.headers).status_code == 404
    assert api.get("/practices", headers=alice.headers).json()["total"] == 0


def test_p14_a_failed_test_is_deleted(api):
    alice = api.new_user()
    test = make_test(api, alice, status="failed", questions=0)

    assert delete(api, alice, test.id).status_code == 204
    assert count(api, "practices") == 0


def test_p14_a_partial_test_is_deleted(api):
    alice = api.new_user()
    test = make_test(api, alice, questions=2, asked=5)

    assert delete(api, alice, test.id).status_code == 204
    assert count(api, "practice_questions") == 0
    assert count(api, "questions") == 2


@pytest.mark.parametrize(
    "status, extra",
    [
        ("generating", {}),
        ("in_progress", {"started_at": STARTED}),
        (
            "submitted",
            {
                "started_at": STARTED, "submitted_at": "2026-11-17T10:30:00Z",
                "submit_reason": "user", "correct": 2, "incorrect": 1,
                "unanswered": 0, "accuracy_percentage": 66.7, "score": 5,
            },
        ),
    ],
)
def test_p14_a_test_that_is_not_deletable_answers_409_and_keeps_everything(
    api, status, extra
):
    alice = api.new_user()
    test = make_test(api, alice, status=status, **extra)

    response = delete(api, alice, test.id)

    assert response.status_code == 409
    assert count(api, "practices") == 1
    assert count(api, "practice_questions") == 3
    assert one(api, "SELECT status FROM public.practices")[0] == status


# --- P14.4 / 5: whose it is, and repeating --------------------------------------


def test_p14_another_users_test_is_a_404_and_stays(api):
    alice, bob = api.new_user(), api.new_user()
    test = make_test(api, alice)

    assert delete(api, bob, test.id).status_code == 404
    assert count(api, "practices") == 1
    assert api.get(f"/practices/{test.id}", headers=alice.headers).status_code == 200


def test_p14_another_users_test_that_cannot_be_deleted_is_still_a_404(api):
    # A 409 would tell Bob that the test exists.
    alice, bob = api.new_user(), api.new_user()
    test = make_test(api, alice, status="generating")

    assert delete(api, bob, test.id).status_code == 404


def test_p14_a_test_that_does_not_exist_is_a_404(api):
    assert delete(api, api.new_user(), 999999).status_code == 404


@pytest.mark.parametrize("bad", ["0", "-1", "abc", "1.5"])
def test_p14_an_id_that_is_not_valid_is_a_422(api, bad):
    assert api.delete(f"/practices/{bad}", headers=api.new_user().headers).status_code == 422


def test_p14_without_a_token_it_is_a_401(api):
    alice = api.new_user()
    test = make_test(api, alice)

    assert api.delete(f"/practices/{test.id}").status_code == 401
    assert count(api, "practices") == 1


def test_p14_deleting_twice_is_a_204_and_then_a_404(api):
    alice = api.new_user()
    test = make_test(api, alice)

    assert delete(api, alice, test.id).status_code == 204
    assert delete(api, alice, test.id).status_code == 404


# --- P14.6: the daily limit and the cost ----------------------------------------


@pytest.mark.parametrize(
    "status, questions, consumed", [("ready", 3, 3), ("failed", 0, 0)]
)
def test_p14_deleting_gives_nothing_back_to_the_daily_limit(
    api, status, questions, consumed
):
    alice = api.new_user()

    make_test(api, alice, status="failed", questions=0)  # the day's row exists
    use_up(api, alice, consumed)

    test = make_test(api, alice, status=status, questions=questions)
    before = usage(api, alice)
    remaining = api.get("/me", headers=alice.headers).json()["usage"]["remaining"]

    assert delete(api, alice, test.id).status_code == 204

    assert usage(api, alice) == before
    assert api.get("/me", headers=alice.headers).json()["usage"]["remaining"] == remaining


def test_p14_the_cost_of_the_job_survives(api):
    alice = api.new_user()
    test = make_test(api, alice)

    delete(api, alice, test.id)

    job = api.sql(
        "SELECT practice_id, accepted_count, tokens_in, cost_usd, reservation_status "
        "FROM public.jobs WHERE id = :id",
        id=test.job,
    )[0]

    assert job.practice_id is None  # SET NULL (the CHECK still holds)
    assert (job.accepted_count, job.tokens_in) == (3, 1234)
    assert float(job.cost_usd) == pytest.approx(0.0456)
    assert job.reservation_status == "finalized"


def test_p14_a_test_that_was_repeated_from_it_loses_only_the_link(api):
    alice = api.new_user()
    test = make_test(api, alice)

    with api.engine.begin() as connection:
        again = Builder(connection).practice(alice.id, repeated_from_practice_id=test.id)

    delete(api, alice, test.id)

    row = api.sql(
        "SELECT repeated_from_practice_id, user_id FROM public.practices WHERE id = :id",
        id=again,
    )[0]

    assert row.repeated_from_practice_id is None
    assert row.user_id == alice.id  # SET NULL (column) leaves the owner alone


def test_p14_only_the_test_asked_for_is_deleted(api):
    alice, bob = api.new_user(), api.new_user()
    first, second = make_test(api, alice), make_test(api, alice)
    other = make_test(api, bob)

    delete(api, alice, first.id)

    assert api.sql("SELECT id FROM public.practices ORDER BY id") == [
        (second.id,), (other.id,)
    ]
    assert count(api, "practice_questions") == 6


# --- P14.9: the races ----------------------------------------------------------


def outcome(call):
    try:
        result = call()
    except HTTPException as error:
        return error.status_code

    return 204 if isinstance(result, Response) else result.status


def test_p14_delete_and_start_at_the_same_time_never_delete_a_started_test(api):
    alice = api.new_user()
    rounds = 40
    tests = [make_test(api, alice, questions=1, asked=1) for _ in range(rounds)]
    wins = {"deleted": 0, "started": 0}

    def race(test):
        barrier = threading.Barrier(2)

        def delete_it():
            barrier.wait()
            return outcome(lambda: practices.delete_practice(test.id, alice.id))

        def start_it():
            barrier.wait()
            return outcome(lambda: attempts.start_practice(test.id, alice.id))

        with ThreadPoolExecutor(max_workers=2) as pool:
            deleted, started = pool.submit(delete_it), pool.submit(start_it)

            return test, deleted.result(), started.result()

    for test, deleted, started in map(race, tests):
        rows = api.sql("SELECT status FROM public.practices WHERE id = :id", id=test.id)

        if deleted == 204:
            # Deleted first: the start finds nothing.
            assert started == 404 and rows == []
            wins["deleted"] += 1
        else:
            # Started first: the delete is refused and the test is in progress.
            assert deleted == 409 and started != 404
            assert rows[0].status in ("in_progress", "submitted")
            wins["started"] += 1

    assert wins["deleted"] + wins["started"] == rounds


def test_p14_eight_deletes_at_once_one_wins_and_the_rest_find_nothing(api):
    alice = api.new_user()
    test = make_test(api, alice)
    barrier = threading.Barrier(8)

    def go(_):
        barrier.wait()
        return outcome(lambda: practices.delete_practice(test.id, alice.id))

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(go, range(8)))

    assert sorted(results) == [204] + [404] * 7
    assert count(api, "practices") == 0


# --- P14.10: reports (V3) block the deletion -----------------------------------


def test_p14_a_test_with_a_report_is_a_409_not_a_500(api):
    alice = api.new_user()
    test = make_test(api, alice)

    with api.engine.begin() as connection:
        Builder(connection).insert(
            "question_reports", user_id=alice.id, question_id=test.questions[0],
            practice_id=test.id, reason="wrong_answer",
        )

    response = delete(api, alice, test.id)

    assert response.status_code == 409
    assert "reports" in response.json()["detail"]
    assert count(api, "practices") == 1
    assert count(api, "practice_questions") == 3
    assert count(api, "question_reports") == 1
