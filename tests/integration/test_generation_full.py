"""Step 4: daily limit, selection, parallel generation, duplicates and cost,
against the local opoml_test database. OpenAI is simulated."""

import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

import httpx
import openai
import pytest
from fake_ai import drafts_for, good_review
from test_practices import (  # noqa: F401  (`ai` is a fixture)
    ai,
    assert_no_solution,
    count,
    make_document,
    one,
    read,
)
from v2_support import Builder, vector_literal

from app import generation, jobs, practices, process_document, usage
from app.process_document import Embeddings


@pytest.fixture(autouse=True)
def no_prices(monkeypatch):
    """.env is loaded into the environment on import: start without prices."""
    for pair in generation.PRICE_VARIABLES.values():
        for name in pair:
            if name:
                monkeypatch.delenv(name, raising=False)


def post(api, user, count_, documents=(), topics=(), **extra):
    body = {"document_ids": list(documents), "topic_ids": list(topics),
            "question_count": count_, **extra}
    return api.post("/practices", json=body, headers=user.headers)


def start(api, user, count_, documents, **extra):
    response = post(api, user, count_, documents, **extra)
    assert response.status_code == 202, response.text
    return response.json()["id"]


def world(api, chunks=3):
    user = api.new_user()
    document, chunk_ids = make_document(api, user, chunks=chunks)
    return user, document, chunk_ids


def usage_row(api, user):
    rows = api.sql("SELECT reserved, consumed FROM public.daily_usage "
                   "WHERE user_id = :u", u=user.id)
    return tuple(rows[0]) if rows else None


def set_consumed(api, user, consumed):
    api.sql("INSERT INTO public.daily_usage (user_id, day, consumed) "
            "VALUES (:u, :d, :c)", u=user.id,
            d=practices.madrid_today(datetime.now(timezone.utc)), c=consumed)


def job_row(api):
    return one(api, "SELECT * FROM public.jobs")


def chunk_tag(payload):
    return int(re.search(r"\[c(\d+)\]", payload["sources"][0]["text"]).group(1))


def reject(question):
    return good_review(question, accepted=False, issues=["x"], distractor_order=[])


def reject_chunks(*numbers):
    def review(question):
        tag = re.search(r"\(chunk (\d+)\)", question["statement"])
        if tag and int(tag.group(1)) in numbers:
            return reject(question)
        return good_review(question, score=2 + question["question_number"])

    return review


def api_error():
    return openai.APIConnectionError(
        message="down", request=httpx.Request("POST", "https://api.openai.com")
    )


def api_error_on_chunk(number, calls=None):
    def drafts(payload):
        if calls is not None:
            calls.append(chunk_tag(payload))
        if chunk_tag(payload) == number:
            time.sleep(0.3)  # let the other chunks finish first
            raise api_error()
        return drafts_for(payload)

    return drafts


# --- daily limit -------------------------------------------------------------


def test_l1_a_reservation_is_held_and_then_settled(api, ai, monkeypatch):
    alice, document, _ = world(api)
    real_run_job = jobs.run_job
    monkeypatch.setattr(jobs, "run_job", lambda job_id: None)

    start(api, alice, 3, [document])

    assert usage_row(api, alice) == (3, 0)
    me = api.get("/me", headers=alice.headers).json()["usage"]
    assert (me["reserved"], me["consumed"], me["remaining"]) == (3, 0, 97)
    job = job_row(api)
    assert (job.reserved_count, job.reservation_status) == (3, "held")

    real_run_job(job.id)

    assert usage_row(api, alice) == (0, 3)
    job = job_row(api)
    assert (job.status, job.reservation_status, job.accepted_count) == (
        "succeeded", "finalized", 3
    )


@pytest.mark.parametrize("consumed, wanted, status", [
    (99, 2, 429), (100, 1, 429), (98, 2, 202), (99, 1, 202),
])
def test_l2_the_limit_is_exact(api, ai, consumed, wanted, status):
    alice, document, _ = world(api)
    set_consumed(api, alice, consumed)

    response = post(api, alice, wanted, [document])

    assert response.status_code == status
    if status == 429:
        assert response.json()["detail"]["remaining"] == 100 - consumed
        assert usage_row(api, alice) == (0, consumed)
        assert count(api, "practices") == 0 and count(api, "jobs") == 0
        assert count(api, "practice_documents") == 0
    else:
        assert usage_row(api, alice) == (0, consumed + wanted)


def test_l3_simultaneous_requests_cannot_exceed_the_limit(api, ai, monkeypatch):
    monkeypatch.setattr(jobs, "run_job", lambda job_id: None)
    alice, document, _ = world(api, chunks=1)
    set_consumed(api, alice, 97)  # room for three
    barrier = threading.Barrier(8)

    def request(_):
        barrier.wait()
        return post(api, alice, 1, [document]).status_code

    with ThreadPoolExecutor(max_workers=8) as pool:
        statuses = sorted(pool.map(request, range(8)))

    assert statuses == [202] * 3 + [429] * 5
    assert usage_row(api, alice) == (3, 97)
    assert count(api, "practices") == 3


def test_l3_the_reserve_waits_for_an_uncommitted_reservation(api, ai):
    """Deterministic proof of the atomic check: while another transaction has
    reserved the last places and not committed, a second reserve must wait
    and then see them."""
    alice = api.new_user()
    day = practices.madrid_today(datetime.now(timezone.utc))
    with api.engine.begin() as connection:
        assert usage.reserve(connection, alice.id, day, 1, 100)

    def second_reserve():
        with api.engine.begin() as connection:
            return usage.reserve(connection, alice.id, day, 60, 100)

    holder = api.engine.connect()
    transaction = holder.begin()
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        assert usage.reserve(holder, alice.id, day, 60, 100)
        waiting = pool.submit(second_reserve)
        time.sleep(0.5)
        assert not waiting.done()
    finally:
        transaction.commit()
        holder.close()

    assert waiting.result(timeout=5) is False
    pool.shutdown()
    assert usage_row(api, alice) == (61, 0)


def test_l4_closing_twice_changes_nothing(api, ai):
    alice, document, _ = world(api)
    start(api, alice, 2, [document])
    assert usage_row(api, alice) == (0, 2)

    with api.engine.begin() as connection:
        usage.close_reservation(connection, job_row(api).id)

    assert usage_row(api, alice) == (0, 2)


def test_l5_nothing_saved_releases_everything(api, ai):
    ai.review = reject
    alice, document, _ = world(api)

    start(api, alice, 2, [document])

    assert usage_row(api, alice) == (0, 0)
    job = job_row(api)
    assert (job.status, job.reservation_status) == ("failed", "released")


def test_l6_a_partial_test_counts_only_what_was_saved(api, ai):
    ai.review = reject_chunks(2)
    alice, document, _ = world(api)

    practice_id = start(api, alice, 3, [document])

    body = read(api, alice, practice_id).json()
    assert (body["status"], body["question_count"], body["generated_count"]) == (
        "ready", 3, 2
    )
    assert body["error_message"] is None
    assert [q["position"] for q in body["questions"]] == [1, 2]
    assert usage_row(api, alice) == (0, 2)
    assert job_row(api).reservation_status == "finalized"


def test_l7_after_the_last_attempt_a_partial_test_is_ready(api, ai):
    calls = []
    ai.drafts = api_error_on_chunk(3, calls)
    alice, document, _ = world(api)

    practice_id = start(api, alice, 3, [document])  # attempt 1

    # Two saved, the job waits for a retry and keeps its reservation.
    body = read(api, alice, practice_id).json()
    assert (body["status"], body["generated_count"]) == ("generating", 2)
    assert body["questions"] == []
    assert_no_solution(read(api, alice, practice_id))
    assert usage_row(api, alice) == (3, 0)
    assert (job_row(api).status, job_row(api).attempts) == ("queued", 1)

    calls.clear()
    jobs.run_job(job_row(api).id)  # attempt 2: only what is missing
    jobs.run_job(job_row(api).id)  # attempt 3: the last one

    assert calls == [3, 3]
    assert (job_row(api).status, job_row(api).attempts) == ("failed", 3)
    body = read(api, alice, practice_id).json()
    assert (body["status"], body["generated_count"]) == ("ready", 2)
    assert body["error_message"] is None
    assert usage_row(api, alice) == (0, 2)
    assert job_row(api).reservation_status == "finalized"
    assert count(api, "questions") == 2


def test_l8_the_watchdog_settles_an_abandoned_partial_test(api, ai):
    ai.drafts = api_error_on_chunk(3)
    alice, document, _ = world(api)
    practice_id = start(api, alice, 3, [document])
    api.sql("UPDATE public.jobs SET attempts = 3, "
            "created_at = now() - interval '10 minutes'")

    jobs.recover_stuck_jobs()
    jobs.recover_stuck_jobs()  # a second pass changes nothing

    assert read(api, alice, practice_id).json()["status"] == "ready"
    assert usage_row(api, alice) == (0, 2)


def test_l9_a_reservation_is_settled_on_its_own_day(api, ai, monkeypatch):
    class Yesterday(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)

    real_run_job = jobs.run_job
    monkeypatch.setattr(jobs, "run_job", lambda job_id: None)
    monkeypatch.setattr(practices, "datetime", Yesterday)
    alice, document, _ = world(api)
    start(api, alice, 1, [document])

    real_run_job(job_row(api).id)  # finishes "today"

    rows = api.sql("SELECT day::text, reserved, consumed FROM public.daily_usage")
    assert [tuple(row) for row in rows] == [("2026-01-15", 0, 1)]


def test_l10_each_user_has_their_own_limit(api, ai):
    alice, document, _ = world(api)
    bob, bobs_document, _ = world(api)
    set_consumed(api, alice, 100)

    assert post(api, alice, 1, [document]).status_code == 429
    assert post(api, bob, 1, [bobs_document]).status_code == 202


# --- selection ---------------------------------------------------------------------


def folder(api, user, parent_id=None):
    with api.engine.begin() as connection:
        return Builder(connection).topic(
            user.id, name=f"folder-{uuid4()}", parent_id=parent_id
        )


def link(api, user, document_id, topic_id):
    api.sql("INSERT INTO public.document_topics (user_id, document_id, topic_id) "
            "VALUES (:u, :d, :t)", u=user.id, d=document_id, t=topic_id)


def test_s1_documents_and_folders_with_subfolders_without_repeats(api, ai):
    alice = api.new_user()
    first, _ = make_document(api, alice, chunks=2)
    second, _ = make_document(api, alice, chunks=2)
    root = folder(api, alice)
    child = folder(api, alice, parent_id=root)
    link(api, alice, first, root)
    link(api, alice, second, child)

    practice_id = start(api, alice, 4, [first], topics=[root, child],
                        origin_topic_id=root)

    rows = api.sql("SELECT document_id FROM public.practice_documents "
                   "ORDER BY document_id")
    assert [row[0] for row in rows] == [first, second]
    assert one(api, "SELECT origin_topic_id FROM public.practices")[0] == root
    assert read(api, alice, practice_id).json()["generated_count"] == 4


def test_s2_foreign_folders_and_documents_are_404(api, ai):
    alice, document, _ = world(api)
    bob, bobs_document, _ = world(api)
    bobs_folder = folder(api, bob)

    responses = [
        post(api, alice, 1, topics=[bobs_folder]),
        post(api, alice, 1, [document, bobs_document]),
        post(api, alice, 1, [document], origin_topic_id=bobs_folder),
        post(api, alice, 1, topics=[999999]),
        api.post("/practices/estimate", json={"topic_ids": [bobs_folder]},
                 headers=alice.headers),
        api.post("/practices/estimate", json={"document_ids": [bobs_document]},
                 headers=alice.headers),
    ]

    assert [r.status_code for r in responses] == [404] * 6
    assert count(api, "practices") == 0 and count(api, "daily_usage") == 0


def test_s3_more_questions_than_the_content_allows_is_422(api, ai):
    alice = api.new_user()
    first, _ = make_document(api, alice, chunks=2)
    second, _ = make_document(api, alice, chunks=1)

    response = post(api, alice, 4, [first, second])

    assert response.status_code == 422
    assert response.json()["detail"]["max_questions"] == 3
    assert count(api, "practices") == 0 and count(api, "daily_usage") == 0


def test_s4_the_content_limit_is_checked_before_the_daily_one(api, ai):
    alice, document, _ = world(api, chunks=2)
    set_consumed(api, alice, 100)

    assert post(api, alice, 3, [document]).status_code == 422
    assert post(api, alice, 2, [document]).status_code == 429


def test_s5_folders_skip_documents_that_are_not_ready(api, ai):
    alice = api.new_user()
    ready, _ = make_document(api, alice, chunks=2)
    processing, _ = make_document(api, alice, status="processing", page_count=None)
    failed, _ = make_document(api, alice, status="failed")
    mixed, empty = folder(api, alice), folder(api, alice)
    for document in (ready, processing, failed):
        link(api, alice, document, mixed)

    def estimate(**body):
        return api.post("/practices/estimate", json=body, headers=alice.headers)

    assert estimate(topic_ids=[mixed]).json() == {
        "max_questions": 2, "available_chunks": 2,
        "remaining_today": 100, "ignored_documents": 2, "few_chunks": True,
    }
    assert estimate(topic_ids=[empty]).json()["max_questions"] == 0
    assert estimate(document_ids=[processing]).status_code == 409
    assert post(api, alice, 1, [processing]).status_code == 409
    assert post(api, alice, 1, topics=[empty]).status_code == 409
    start(api, alice, 2, [], topics=[mixed])
    assert count(api, "practice_documents") == 1


def test_s6_estimate_follows_the_remaining_limit_and_the_cap(api, ai):
    alice = api.new_user()
    document, _ = make_document(api, alice, chunks=101)

    def estimate():
        return api.post("/practices/estimate",
                        json={"document_ids": [document]},
                        headers=alice.headers).json()

    assert estimate()["max_questions"] == 100
    set_consumed(api, alice, 93)
    assert estimate()["max_questions"] == 7
    assert estimate()["remaining_today"] == 7
    assert count(api, "practices") == 0


@pytest.mark.parametrize("body", [{}, {"document_ids": []}, {"x": 1},
                                  {"document_ids": [1], "question_count": 1}])
def test_s7_estimate_validates_its_body_and_needs_a_token(api, ai, body):
    alice = api.new_user()

    assert api.post("/practices/estimate", json=body,
                    headers=alice.headers).status_code == 422
    assert api.post("/practices/estimate",
                    json={"document_ids": [1]}).status_code == 401


# --- generation -------------------------------------------------------------------------


def generator_calls(ai):
    return [payload for kind, _, payload in ai.requests if kind == "generate"]


def used_chunks(api):
    return [row[0] for row in
            api.sql("SELECT chunk_id FROM public.question_sources")]


def test_w1_each_question_comes_from_a_different_chunk(api, ai):
    alice = api.new_user()
    first, first_chunks = make_document(api, alice, chunks=3)
    second, second_chunks = make_document(api, alice, chunks=3)

    practice_id = start(api, alice, 6, [first, second])

    assert sorted(used_chunks(api)) == sorted(first_chunks + second_chunks)
    for document_id, chunk_id in api.sql(
        "SELECT q.document_id, s.chunk_id FROM public.questions q "
        "JOIN public.question_sources s ON s.question_id = q.id"
    ):
        assert chunk_id in (first_chunks if document_id == first
                            else second_chunks)
    response = read(api, alice, practice_id)
    assert response.json()["status"] == "ready"
    assert [q["position"] for q in response.json()["questions"]] == [1, 2, 3, 4, 5, 6]
    assert all(len(q["options"]) == 3 for q in response.json()["questions"])
    assert_no_solution(response)


@pytest.fixture
def in_order(monkeypatch):
    """The draw leaves the chunks in the order they were created."""
    monkeypatch.setattr(generation, "shuffle_chunks", lambda chunks: None)


def test_w2_a_chunk_that_gives_nothing_is_replaced(api, ai, in_order):
    ai.review = reject_chunks(1)
    alice, document, chunks = world(api)

    practice_id = start(api, alice, 2, [document])

    assert read(api, alice, practice_id).json()["generated_count"] == 2
    assert sorted(chunk_tag(p) for p in generator_calls(ai)) == [1, 2, 3]
    assert sorted(used_chunks(api)) == sorted(chunks[1:])


def test_w3_at_most_three_times_the_chunks_needed_are_tried(api, ai):
    ai.review = reject
    alice, document, _ = world(api, chunks=10)

    practice_id = start(api, alice, 3, [document])

    assert len(generator_calls(ai)) == 9  # 3 * 3
    assert read(api, alice, practice_id).json()["status"] == "failed"


def asked(ai):
    """Chunk numbers in the order the generator was asked."""
    return [chunk_tag(p) for p in generator_calls(ai)]


@pytest.fixture
def one_at_a_time(monkeypatch, in_order):
    monkeypatch.setattr(generation, "MAX_PARALLEL_CHUNKS", 1)


@pytest.mark.parametrize("per_chunk", [1, 2])
def test_w9_a_chunk_without_candidates_is_never_asked_again(
    api, ai, monkeypatch, one_at_a_time, per_chunk
):
    monkeypatch.setattr(generation, "MAX_QUESTIONS_PER_CHUNK", per_chunk)
    ai.drafts = []
    alice, document, _ = world(api, chunks=3)

    start(api, alice, 3, [document])

    assert asked(ai) == [1, 2, 3]


@pytest.mark.parametrize("per_chunk", [1, 2])
def test_w10_rejected_chunks_get_one_second_try_after_the_untried(
    api, ai, monkeypatch, one_at_a_time, per_chunk
):
    monkeypatch.setattr(generation, "MAX_QUESTIONS_PER_CHUNK", per_chunk)
    ai.review = reject
    alice, document, _ = world(api, chunks=3)

    start(api, alice, 3, [document])

    assert asked(ai) == [1, 2, 3, 1, 2, 3]  # budget 9, but only one retry


def test_w11_second_tries_share_the_budget(api, ai, one_at_a_time):
    ai.review = reject
    alice, document, _ = world(api, chunks=2)

    start(api, alice, 1, [document])

    assert asked(ai) == [1, 2, 1]  # 3 * 1


def test_w12_a_second_try_can_give_the_missing_question(
    api, ai, one_at_a_time
):
    seen = []

    def review(question):
        seen.append(question)
        # Rejects both candidates of the first time it sees chunk 2.
        if "(chunk 2)" in question["statement"] and sum(
            "(chunk 2)" in q["statement"] for q in seen
        ) <= 2:
            return reject(question)
        return good_review(question)

    ai.review = review
    alice, document, _ = world(api, chunks=2)

    practice_id = start(api, alice, 2, [document])

    assert asked(ai) == [1, 2, 2]
    assert read(api, alice, practice_id).json()["generated_count"] == 2


def test_w13_only_rejected_chunks_are_tried_again(api, ai, one_at_a_time):
    def drafts(payload):
        if chunk_tag(payload) == 1:
            return []                           # no candidates
        if chunk_tag(payload) == 2:
            raise RuntimeError("refused")       # unusable answer
        return drafts_for(payload)              # rejected below

    ai.drafts = drafts
    ai.review = reject
    alice, document, _ = world(api, chunks=3)

    start(api, alice, 3, [document])

    assert asked(ai) == [1, 2, 3, 3]


@pytest.mark.parametrize("chunks, few", [(14, True), (15, False)])
def test_s8_estimate_warns_about_a_selection_with_few_chunks(
    api, ai, chunks, few
):
    assert practices.FEW_CHUNKS == 15
    alice, document, _ = world(api, chunks=chunks)

    response = api.post("/practices/estimate",
                        json={"document_ids": [document]},
                        headers=alice.headers)

    assert response.json()["few_chunks"] is few


def test_c5_a_missing_price_is_warned_once(api, ai, monkeypatch, caplog):
    monkeypatch.setattr(generation, "_warned_prices", set())
    alice, document, _ = world(api, chunks=3)

    with caplog.at_level(logging.WARNING, logger="app.generation"):
        start(api, alice, 3, [document])

    warned = [r.getMessage() for r in caplog.records
              if "OPENAI_PRICE" in r.getMessage()]
    assert len(warned) == len(set(warned)) == 5


def test_w4_no_call_is_paid_for_a_question_that_would_not_be_used(api, ai):
    alice, document, _ = world(api, chunks=10)

    start(api, alice, 3, [document])

    assert len(generator_calls(ai)) == 3
    assert count(api, "questions") == 3


@pytest.mark.parametrize("wanted, peak", [(8, 4), (2, 2)])
def test_w5_chunks_run_in_parallel_at_most_four_at_a_time(api, ai, wanted, peak):
    lock, running, seen = threading.Lock(), [0], []

    def track():
        with lock:
            running[0] += 1
            seen.append(running[0])
        time.sleep(0.2)
        with lock:
            running[0] -= 1

    ai.on_generate = track
    alice, document, _ = world(api, chunks=8)

    start(api, alice, wanted, [document])

    assert max(seen) == peak
    assert count(api, "questions") == wanted


def test_w6_a_run_that_lost_the_job_writes_nothing_more(api, ai):
    ai.on_review = lambda: api.sql("UPDATE public.jobs SET attempts = 99")
    alice, document, _ = world(api)

    practice_id = start(api, alice, 3, [document])

    assert count(api, "questions") == 0
    assert read(api, alice, practice_id).json()["status"] == "generating"
    assert usage_row(api, alice) == (3, 0)  # the new owner will settle it


def test_w7_a_document_deleted_midway_gives_no_more_questions(
    api, ai, monkeypatch
):
    monkeypatch.setattr(generation, "MAX_PARALLEL_CHUNKS", 1)
    alice = api.new_user()
    kept, _ = make_document(api, alice, chunks=1)
    removed, _ = make_document(api, alice, chunks=1)
    ai.on_review = lambda: api.sql(
        "UPDATE public.documents SET deleted_at = now() WHERE id = :d", d=removed
    )

    practice_id = start(api, alice, 2, [kept, removed])

    assert [r[0] for r in api.sql("SELECT document_id FROM public.questions")] == [kept]
    assert read(api, alice, practice_id).json()["generated_count"] == 1
    assert usage_row(api, alice) == (0, 1)


def test_w8_an_invalid_answer_only_loses_its_chunk(api, ai):
    def drafts(payload):
        if chunk_tag(payload) == 1:
            raise RuntimeError("refused")
        return drafts_for(payload)

    ai.drafts = drafts
    alice, document, _ = world(api)

    practice_id = start(api, alice, 3, [document])

    assert read(api, alice, practice_id).json()["generated_count"] == 2
    assert (job_row(api).status, job_row(api).attempts) == ("succeeded", 1)


# --- duplicates ----------------------------------------------------------------------------------


def unit(index):
    vector = [0.0] * 1536
    vector[index] = 1.0
    return vector


@pytest.fixture
def vectors(monkeypatch):
    """"Pregunta número 2" always embeds the same; every other statement is
    orthogonal to all the others."""
    others = {}
    lock = threading.Lock()

    def embed(texts):
        with lock:
            return Embeddings(
                [unit(0) if "número 2" in item
                 else unit(others.setdefault(item, len(others) + 1))
                 for item in texts],
                "e", 10,
            )

    monkeypatch.setattr(process_document, "embed_texts", embed)


def statements(api):
    return sorted(r[0] for r in api.sql("SELECT statement FROM public.questions"))


def test_d1_semantic_duplicates_are_off_by_default(api, ai, vectors):
    assert generation.DUPLICATE_SIMILARITY_THRESHOLD is None
    alice, document, _ = world(api, chunks=2)

    start(api, alice, 2, [document])

    assert statements(api) == [
        "Pregunta número 2 (chunk 1)?", "Pregunta número 2 (chunk 2)?"
    ]


def test_d2_when_on_the_next_candidate_replaces_a_duplicate(
    api, ai, vectors, monkeypatch
):
    monkeypatch.setattr(generation, "DUPLICATE_SIMILARITY_THRESHOLD", 0.9)
    alice, document, _ = world(api, chunks=2)

    start(api, alice, 2, [document])

    numbers = sorted(s.split()[2] for s in statements(api))
    assert numbers == ["1", "2"]  # one chunk had to use its other candidate


def test_d3_a_chunk_with_only_duplicates_gives_nothing(api, ai, monkeypatch):
    monkeypatch.setattr(generation, "DUPLICATE_SIMILARITY_THRESHOLD", 0.9)
    alice, document, _ = world(api, chunks=2)  # `ai` embeds everything alike

    practice_id = start(api, alice, 2, [document])

    assert read(api, alice, practice_id).json()["generated_count"] == 1
    assert usage_row(api, alice) == (0, 1)


def existing_question(api, user, document_id, statement, **overrides):
    with api.engine.begin() as connection:
        builder = Builder(connection)
        question = builder.question(
            user.id, document_id, builder.job(user.id), statement=statement,
            **overrides,
        )
        connection.exec_driver_sql(
            "UPDATE public.questions SET embedding = "
            f"'{vector_literal()}'::extensions.vector WHERE id = {question}"
        )


def test_d4_only_active_questions_of_the_same_document_are_compared(
    api, ai, monkeypatch
):
    monkeypatch.setattr(generation, "DUPLICATE_SIMILARITY_THRESHOLD", 0.9)
    alice, document, _ = world(api, chunks=1)
    other_document, _ = make_document(api, alice)
    bob, bobs_document, _ = world(api, chunks=1)
    existing_question(api, alice, other_document, "Pregunta número 2?")
    existing_question(api, bob, bobs_document, "Pregunta número 2?")
    existing_question(api, alice, document, "Pregunta número 2?", is_active=False)

    practice_id = start(api, alice, 1, [document])

    assert read(api, alice, practice_id).json()["generated_count"] == 1


def test_d5_an_identical_statement_is_always_discarded(api, ai):
    alice, document, _ = world(api, chunks=1)
    existing_question(api, alice, document, "  pregunta   NÚMERO 2? ")

    start(api, alice, 1, [document])

    assert one(api, "SELECT q.statement FROM public.questions q "
                    "JOIN public.practice_questions pq ON pq.question_id = q.id"
               )[0] == "Pregunta número 1?"


# --- cost ------------------------------------------------------------------------------------------------


PRICES = {
    "OPENAI_PRICE_GENERATION_INPUT": "2",
    "OPENAI_PRICE_GENERATION_OUTPUT": "8",
    "OPENAI_PRICE_REVIEW_INPUT": "1",
    "OPENAI_PRICE_REVIEW_OUTPUT": "4",
    "OPENAI_PRICE_EMBEDDING_INPUT": "0.5",
}


def totals(api):
    job = job_row(api)
    return job.tokens_in, job.tokens_out, job.cost_usd


def test_c1_cost_and_tokens_of_every_call_are_added_up(api, ai, monkeypatch):
    for name, value in PRICES.items():
        monkeypatch.setenv(name, value)
    alice, document, _ = world(api, chunks=2)

    start(api, alice, 2, [document])

    # Per chunk: generation 100*2 + 50*8, review 100*1 + 50*4, embedding
    # 10*0.5 = 905 millionths of a dollar. Fake tokens: 210 in, 100 out.
    assert totals(api) == (420, 200, Decimal("0.001810"))


def test_c2_without_prices_the_tokens_are_kept_and_the_cost_is_zero(
    api, ai, monkeypatch, caplog
):
    # Warnings are given once per process: forget those of earlier tests.
    monkeypatch.setattr(generation, "_warned_prices", set())
    alice, document, _ = world(api, chunks=1)

    with caplog.at_level(logging.WARNING):
        start(api, alice, 1, [document])

    assert totals(api) == (210, 100, Decimal("0"))
    assert "OPENAI_PRICE_GENERATION_INPUT" in caplog.text


def test_c3_a_failed_test_still_records_what_was_paid(api, ai, monkeypatch):
    for name, value in PRICES.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("OPENAI_PRICE_EMBEDDING_INPUT", "not a number")
    ai.review = reject
    alice, document, _ = world(api, chunks=1)

    start(api, alice, 1, [document])

    # The rejected chunk is tried twice, and both tries are paid.
    assert totals(api) == (400, 200, Decimal("0.001800"))


def test_c4_a_review_that_crashes_keeps_the_generation_cost(
    api, ai, monkeypatch
):
    for name, value in PRICES.items():
        monkeypatch.setenv(name, value)

    def boom():
        raise api_error()

    ai.on_review = boom
    alice, document, _ = world(api, chunks=1)

    start(api, alice, 1, [document])

    assert totals(api) == (100, 50, Decimal("0.000600"))
