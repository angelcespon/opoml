"""P1-P12: one-question tests (/practices) against the local opoml_test
database. OpenAI is simulated."""

import logging
from uuid import uuid4

import httpx
import openai
import pytest
from fake_ai import (
    CHUNK_TEXT,
    SECRET_EXPLANATION,
    SECRET_QUOTE,
    FakeAI,
    draft,
    good_review,
)
from sqlalchemy import text
from v2_support import Builder

from app import generation, jobs, process_document
from app.process_document import Embeddings


@pytest.fixture
def ai(api, monkeypatch):
    monkeypatch.setattr(
        process_document,
        "embed_texts",
        lambda texts: Embeddings([[0.1] * 1536 for _ in texts], "e", 10),
    )
    return FakeAI(monkeypatch)


def make_document(api, user, chunks=1, **overrides):
    """A ready document with its chunks; returns (document_id, chunk_ids)."""
    overrides.setdefault("file_sha256", uuid4().hex * 2)  # unique per call

    with api.engine.begin() as connection:
        builder = Builder(connection)
        document = builder.document(user.id, **overrides)
        chunk_ids = [
            builder.chunk(
                document, number=n, page_numbers=[n],
                content=CHUNK_TEXT if chunks == 1 else f"{CHUNK_TEXT} [c{n}]",
            )
            for n in range(1, chunks + 1)
        ]

    return document, chunk_ids


def create(api, user, document_id, **extra):
    body = {"document_ids": [document_id], "question_count": 1, **extra}
    return api.post("/practices", json=body, headers=user.headers)


def read(api, user, practice_id):
    return api.get(f"/practices/{practice_id}", headers=user.headers)


def one(api, query, **params):
    return api.sql(query, **params)[0]


def count(api, table):
    return one(api, f"SELECT count(*) FROM public.{table}")[0]


def setup(api, ai, **extra):
    """A user, a document and a created practice."""
    alice = api.new_user()
    document, chunks = make_document(api, alice)
    response = create(api, alice, document, **extra)
    assert response.status_code == 202, response.text

    return alice, document, chunks, response.json()["id"]


# --- P1 / P9: the happy path ---------------------------------------------------


def test_p1_one_question_goes_through_the_whole_chain(api, ai):
    alice = api.new_user()
    document, chunks = make_document(api, alice)

    response = create(api, alice, document)

    assert response.status_code == 202
    assert response.json()["status"] == "generating"
    practice_id = response.json()["id"]

    body = read(api, alice, practice_id).json()
    assert body["status"] == "ready"
    assert (body["question_count"], body["generated_count"]) == (1, 1)
    assert body["error_message"] is None
    question = body["questions"][0]
    assert question["statement"] == "Pregunta número 2?"  # the best score
    assert len(question["options"]) == 3                  # profile default
    assert question["selected_option_id"] is None
    assert question["position"] == 1

    stored = one(api, "SELECT user_id, document_id, generation_model, "
                      "prompt_version, embedding IS NOT NULL, is_active "
                      "FROM public.questions")
    assert tuple(stored) == (
        alice.id, document, "generator-model", "v2.1", True, True
    )
    options = api.sql("SELECT id, content, is_correct, distractor_rank "
                      "FROM public.question_options ORDER BY position")
    assert len(options) == 5
    assert [o.content for o in options if o.is_correct] == ["RIGHT 2"]
    ranks = {o.content: o.distractor_rank for o in options if not o.is_correct}
    assert ranks == {"wrong A 2": 1, "wrong B 2": 2,
                     "wrong C 2": 3, "wrong D 2": 4}

    source = one(api, "SELECT chunk_id, page_numbers, quote "
                      "FROM public.question_sources")
    assert tuple(source) == (chunks[0], [1], SECRET_QUOTE)

    practice = one(api, "SELECT source_mode, option_count, correction_mode, "
                        "penalty_mode, time_limit_seconds, started_at "
                        "FROM public.practices")
    assert tuple(practice) == ("generate", 3, "end", "standard", None, None)
    assert count(api, "practice_documents") == 1

    job = one(api, "SELECT status, practice_id, document_id, accepted_count, "
                   "candidates_generated, tokens_in, tokens_out "
                   "FROM public.jobs")
    # tokens: generation 100/50 + review 100/50 + embedding 10 in
    assert tuple(job) == ("succeeded", practice_id, None, 1, 2, 210, 100)
    assert [kind for kind, _, _ in ai.requests] == ["generate", "review"]
    assert ai.requests[0][2]["question_count"] == 2
    assert ai.requests[0][2]["option_count"] == 5


def test_p1_the_options_shown_are_stored_and_ordered(api, ai):
    alice, _, _, practice_id = setup(api, ai)

    shown = one(api, "SELECT shown_option_ids FROM public.practice_questions")[0]
    returned = [o["id"] for o in
                read(api, alice, practice_id).json()["questions"][0]["options"]]
    contents = {o.id: o.content for o in
                api.sql("SELECT id, content FROM public.question_options")}

    assert returned == list(shown)  # the stored display order
    assert sorted(contents[i] for i in shown) == [
        "RIGHT 2", "wrong A 2", "wrong B 2"
    ]


# --- P2: nothing of the solution leaves the server ---------------------------------

FORBIDDEN_KEYS = {
    "is_correct", "explanation", "quote", "evidence_quote", "distractor_rank",
    "distractor_order", "correct_option_id", "correct_option_number", "score",
    "source", "sources", "chunk_id", "embedding",
}


def walk(value):
    """Every key and every string of a JSON value, at any depth."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield ("key", key)
            yield from walk(item)
    elif isinstance(value, list):
        for item in value:
            yield from walk(item)
    elif isinstance(value, str):
        yield ("text", value)


def assert_no_solution(response):
    assert response.status_code == 200

    for kind, value in walk(response.json()):
        if kind == "key":
            assert value not in FORBIDDEN_KEYS, value
        else:
            assert SECRET_EXPLANATION not in value
            assert SECRET_QUOTE not in value

    for word in (*FORBIDDEN_KEYS - {"source", "sources", "score", "quote"},
                 SECRET_EXPLANATION, SECRET_QUOTE):
        assert word not in response.text, word


@pytest.mark.parametrize("option_count", [3, 4, 5])
def test_p2_a_ready_test_carries_no_solution(api, ai, option_count):
    alice, _, _, practice_id = setup(api, ai, option_count=option_count)

    response = read(api, alice, practice_id)

    assert response.json()["status"] == "ready"
    assert_no_solution(response)
    for question in response.json()["questions"]:
        assert set(question) == {
            "question_id", "position", "statement", "options",
            "selected_option_id", "is_flagged",
        }
        for option in question["options"]:
            assert set(option) == {"id", "content"}


def test_p2_a_generating_test_carries_no_solution_nor_questions(
    api, ai, monkeypatch
):
    monkeypatch.setattr(jobs, "run_job", lambda job_id: None)  # not yet
    alice, _, _, practice_id = setup(api, ai)

    response = read(api, alice, practice_id)

    body = response.json()
    assert body.pop("server_now")
    assert body == {
        "id": practice_id, "status": "generating", "question_count": 1,
        "generated_count": 0, "error_message": None, "questions": [],
        "correction_mode": "end", "penalty_mode": "standard",
        "time_limit_seconds": None, "started_at": None, "deadline_at": None,
        "submit_reason": None,
    }
    assert_no_solution(response)


# --- P3: validation ------------------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        {"question_count": 1},
        {"document_ids": [], "question_count": 1},
        {"document_ids": [], "topic_ids": [], "question_count": 1},
        {"document_ids": [0], "question_count": 1},
        {"document_ids": [1]},
        {"document_ids": [1], "question_count": 0},
        {"document_ids": [1], "question_count": 101},
        {"document_ids": [1], "question_count": 1, "option_count": 2},
        {"document_ids": [1], "question_count": 1, "option_count": 6},
        {"document_ids": [1], "question_count": 1, "source_mode": "mix"},
    ],
)
def test_p3_invalid_bodies_are_422_and_create_nothing(api, ai, body):
    alice = api.new_user()

    response = api.post("/practices", json=body, headers=alice.headers)

    assert response.status_code == 422
    assert count(api, "practices") == 0 and count(api, "jobs") == 0


def test_p3_documents_that_are_not_mine_or_not_there_are_404(api, ai):
    alice, bob = api.new_user(), api.new_user()
    bobs, _ = make_document(api, bob)
    deleted, _ = make_document(api, alice, deleted_at="2026-11-01T00:00:00Z")

    for document_id in (bobs, deleted, 999999):
        assert create(api, alice, document_id).status_code == 404

    assert count(api, "practices") == 0 and count(api, "jobs") == 0
    assert ai.requests == []


def test_p3_documents_that_are_not_ready_are_409(api, ai):
    alice = api.new_user()
    processing, _ = make_document(api, alice, status="processing", page_count=None)
    failed, _ = make_document(api, alice, status="failed")
    empty, _ = make_document(api, alice, chunks=0)

    for document_id in (processing, failed, empty):
        assert create(api, alice, document_id).status_code == 409

    assert count(api, "practices") == 0 and count(api, "jobs") == 0


def test_p3_without_a_token_both_routes_are_401(api, ai):
    alice = api.new_user()
    document, _ = make_document(api, alice)

    posted = api.post("/practices",
                      json={"document_ids": [document], "question_count": 1})
    got = api.get("/practices/1")

    assert (posted.status_code, got.status_code) == (401, 401)
    assert count(api, "practices") == 0


def test_p3_a_custom_penalty_profile_falls_back_to_standard(api, ai):
    alice = api.new_user()
    api.sql("INSERT INTO public.user_profiles (user_id, default_penalty_mode) "
            "VALUES (:u, 'custom')", u=alice.id)
    document, _ = make_document(api, alice)

    assert create(api, alice, document).status_code == 202
    assert one(api, "SELECT penalty_mode FROM public.practices")[0] == "standard"


# --- P4: isolation ------------------------------------------------------------------------


def test_p4_another_users_test_is_404(api, ai):
    alice, _, _, practice_id = setup(api, ai)
    bob = api.new_user()

    assert read(api, bob, practice_id).status_code == 404
    assert read(api, alice, 999999).status_code == 404
    assert read(api, alice, 0).status_code == 422


# --- P5: failures ----------------------------------------------------------------------------


def assert_failed_generically(api, user, practice_id):
    body = read(api, user, practice_id).json()
    assert body["status"] == "failed"
    assert body["error_message"] == jobs.PRACTICE_FAILURE
    assert body["questions"] == []
    assert count(api, "questions") == 0
    assert count(api, "practice_questions") == 0


def test_p5_when_the_reviewer_rejects_everything_the_test_fails(api, ai):
    ai.review = lambda q: good_review(
        q, accepted=False, issues=["OPENAI-DETAIL ambigua"], distractor_order=[]
    )

    alice, _, _, practice_id = setup(api, ai)

    assert_failed_generically(api, alice, practice_id)
    job = one(api, "SELECT status, attempts, candidates_generated, "
                   "accepted_count, tokens_in FROM public.jobs")
    # The rejected chunk is tried twice; the cost of both is still recorded.
    assert tuple(job) == ("failed", 1, 4, 0, 400)
    assert "OPENAI-DETAIL" not in read(api, alice, practice_id).text


def test_p5_when_no_candidate_passes_the_checks_nobody_reviews(api, ai):
    ai.drafts = [draft(n, source_ids=["S9"]) for n in (1, 2)]

    alice, _, _, practice_id = setup(api, ai)

    assert_failed_generically(api, alice, practice_id)
    assert [kind for kind, _, _ in ai.requests] == ["generate", "generate"]


def test_p5_an_ai_error_is_retried_and_then_fails_without_details(
    api, ai, caplog
):
    def boom():
        raise openai.APIConnectionError(
            message="OPENAI-DETAIL quota exceeded " + CHUNK_TEXT,
            request=httpx.Request("POST", "https://api.openai.com"),
        )

    ai.on_generate = boom

    with caplog.at_level(logging.DEBUG):
        alice, _, _, practice_id = setup(api, ai)
        first = read(api, alice, practice_id).json()
        job_id = one(api, "SELECT id FROM public.jobs")[0]
        jobs.run_job(job_id)
        jobs.run_job(job_id)

    assert (first["status"], first["error_message"]) == ("generating", None)
    assert_failed_generically(api, alice, practice_id)
    assert tuple(one(api, "SELECT status, attempts FROM public.jobs")) == (
        "failed", 3
    )
    response = read(api, alice, practice_id)
    assert "OPENAI-DETAIL" not in response.text
    assert "OPENAI-DETAIL" not in caplog.text and SECRET_QUOTE not in caplog.text


def test_p5_every_failure_path_stores_the_same_text(api, ai, monkeypatch):
    def not_configured(texts):
        raise jobs.PermanentJobError(jobs.GENERIC_FAILURE)  # another message

    monkeypatch.setattr(process_document, "embed_texts", not_configured)

    alice, _, _, practice_id = setup(api, ai)

    assert_failed_generically(api, alice, practice_id)


def test_p5_the_watchdog_fails_an_exhausted_test_with_the_same_text(
    api, ai, monkeypatch
):
    monkeypatch.setattr(jobs, "run_job", lambda job_id: None)
    alice, _, _, practice_id = setup(api, ai)
    api.sql("UPDATE public.jobs SET attempts = 3, "
            "created_at = now() - interval '10 minutes'")

    jobs.recover_stuck_jobs()

    assert_failed_generically(api, alice, practice_id)


# --- P6 / P10: the attempt token and idempotence ----------------------------------------------------


def test_p6_a_run_that_lost_the_job_writes_nothing(api, ai):
    # The watchdog gives the job to another run while this one is reviewing.
    ai.on_review = lambda: api.sql("UPDATE public.jobs SET attempts = attempts + 1")

    alice, _, _, practice_id = setup(api, ai)

    for table in ("questions", "question_options", "question_sources",
                  "practice_questions"):
        assert count(api, table) == 0, table
    assert read(api, alice, practice_id).json()["status"] == "generating"
    assert tuple(one(api, "SELECT status, attempts, accepted_count "
                          "FROM public.jobs")) == ("running", 2, 0)


def test_p10_running_the_job_again_adds_nothing(api, ai):
    setup(api, ai)
    job_id = one(api, "SELECT id FROM public.jobs")[0]

    jobs.run_job(job_id)                                   # already succeeded
    api.sql("UPDATE public.jobs SET status = 'queued'")
    jobs.run_job(job_id)                                   # forced re-run

    assert count(api, "questions") == 1
    assert count(api, "practice_questions") == 1


# --- P7: which chunk -------------------------------------------------------------------------------------------


def add_question(api, user, document_id, chunk_id, **overrides):
    with api.engine.begin() as connection:
        builder = Builder(connection)
        job = builder.job(user.id)
        question = builder.question(user.id, document_id, job, **overrides)
        builder.insert("question_sources", question_id=question,
                       chunk_id=chunk_id, page_numbers=[1], quote="q")


def new_source_chunk(api, practice_id):
    return one(api, "SELECT s.chunk_id FROM public.question_sources s "
                    "JOIN public.practice_questions pq USING (question_id) "
                    "WHERE pq.practice_id = :p", p=practice_id)[0]


def test_p7_earlier_questions_give_a_chunk_no_priority(api, ai, monkeypatch):
    monkeypatch.setattr(generation, "shuffle_chunks", lambda chunks: None)
    alice = api.new_user()
    document, chunks = make_document(api, alice, chunks=3)
    add_question(api, alice, document, chunks[0])
    add_question(api, alice, document, chunks[0])

    practice_id = create(api, alice, document).json()["id"]

    assert new_source_chunk(api, practice_id) == chunks[0]


@pytest.mark.parametrize(
    "draw, position",
    [(lambda chunks: None, 0), (lambda chunks: chunks.reverse(), 2)],
)
def test_p7_the_draw_decides_the_chunk(api, ai, monkeypatch, draw, position):
    monkeypatch.setattr(generation, "shuffle_chunks", draw)
    alice = api.new_user()
    document, chunks = make_document(api, alice, chunks=3)

    practice_id = create(api, alice, document).json()["id"]

    assert new_source_chunk(api, practice_id) == chunks[position]


# --- P8 / P11: option counts ------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "option_count, expected",
    [
        (4, ["RIGHT 2", "wrong A 2", "wrong B 2", "wrong C 2"]),
        (5, ["RIGHT 2", "wrong A 2", "wrong B 2", "wrong C 2", "wrong D 2"]),
    ],
)
def test_p8_four_and_five_options(api, ai, option_count, expected):
    alice, _, _, practice_id = setup(api, ai, option_count=option_count)

    options = read(api, alice, practice_id).json()["questions"][0]["options"]

    assert sorted(o["content"] for o in options) == expected


def test_p11_the_option_count_defaults_to_the_profile(api, ai):
    alice = api.new_user()
    api.sql("INSERT INTO public.user_profiles (user_id, default_option_count) "
            "VALUES (:u, 4)", u=alice.id)
    document, _ = make_document(api, alice)

    practice_id = create(api, alice, document).json()["id"]

    assert one(api, "SELECT option_count FROM public.practices")[0] == 4
    options = read(api, alice, practice_id).json()["questions"][0]["options"]
    assert len(options) == 4


# --- P12: the document disappears ------------------------------------------------------------------------------------------


def test_p12_a_document_deleted_before_generating_fails_the_test(
    api, ai, monkeypatch
):
    real_run_job = jobs.run_job
    monkeypatch.setattr(jobs, "run_job", lambda job_id: None)
    alice, document, _, practice_id = setup(api, ai)
    monkeypatch.setattr(jobs, "run_job", real_run_job)
    api.sql("UPDATE public.documents SET deleted_at = now()")

    jobs.run_job(one(api, "SELECT id FROM public.jobs")[0])

    assert_failed_generically(api, alice, practice_id)
    assert ai.requests == []


def test_p12_a_document_deleted_during_generation_saves_nothing(api, ai):
    ai.on_review = lambda: api.sql("UPDATE public.documents SET deleted_at = now()")

    alice, _, _, practice_id = setup(api, ai)

    assert_failed_generically(api, alice, practice_id)
