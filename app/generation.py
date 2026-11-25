# generation.py
#
# The `generate_questions` background job, step 3 version: one question from
# one chunk.
#
#   chunk -> 2 candidates with 5 options -> checks in code -> blind review by a
#   second model -> best candidate -> saved in ONE transaction.
#
# The AI calls happen with no database connection open. Everything the user can
# see is written at the end, together with closing the job: a run that lost the
# job (stale attempt token) writes nothing.

import random
from typing import NamedTuple

from sqlalchemy import text

from app import jobs, process_document
from app.database import engine
from app.generate_question import generate_questions_from_context
from app.review_questions import review_questions

CANDIDATES_PER_CHUNK = 2  # initial hypothesis of the design
GENERATED_OPTION_COUNT = 5  # always 5; fewer are *shown* if the test asks so
PROMPT_VERSION = "v2.0"  # bump when a prompt of generator or reviewer changes


class Report(NamedTuple):
    """What happened with one chunk. Not stored: scripts/check_generation.py
    prints it; it must never be logged (it contains document text)."""

    chunk: dict
    chosen: dict | None  # question, review
    rejected: list[dict]  # statement, issues
    candidate_count: int
    model: str
    tokens_in: int
    tokens_out: int


def select_chunk(connection, user_id, document_id: int) -> dict | None:
    """The chunk of the document with the fewest active questions (ties at
    random), so tests spread over the whole document."""
    row = connection.execute(
        text(
            """
            SELECT c.id AS chunk_id, c.chunk_number, c.page_numbers,
                   c.content, d.filename, d.id AS document_id
            FROM public.document_chunks c
            JOIN public.documents d ON d.id = c.document_id
            LEFT JOIN public.question_sources s ON s.chunk_id = c.id
            LEFT JOIN public.questions q
                   ON q.id = s.question_id
                  AND q.user_id = d.user_id
                  AND q.is_active
            WHERE d.id = :document_id AND d.user_id = :user_id
              AND d.deleted_at IS NULL AND d.status = 'ready'
            GROUP BY c.id, d.id
            ORDER BY count(q.id), random()
            LIMIT 1
            """
        ),
        {"document_id": document_id, "user_id": user_id},
    ).mappings().one_or_none()

    return dict(row) if row is not None else None


def best_candidate(questions: list[dict], reviews: list[dict]) -> dict | None:
    """The accepted candidate with the highest score; ties: the first one."""
    accepted = [
        {"question": question, "review": review}
        for question, review in zip(questions, reviews)
        if review["accepted"]
    ]

    return max(accepted, key=lambda item: item["review"]["score"], default=None)


def shown_positions(
    correct_number: int, distractor_order: list[int], option_count: int
) -> list[int]:
    """Option numbers (1-5) a test shows: the correct one plus the most
    plausible distractors, shuffled."""
    shown = [correct_number, *distractor_order[: option_count - 1]]
    random.shuffle(shown)

    return shown


def _tokens(result: dict | None, key: str) -> int:
    usage = (result or {}).get("usage") or {}

    return usage.get(key, 0)


def generate_candidates(chunk: dict) -> Report:
    """Generate, check and review the candidates of one chunk (AI calls)."""
    context = {
        "document": {
            "id": chunk["document_id"],
            "filename": chunk["filename"],
        },
        "sources": [
            {
                "source_id": "S1",
                "chunk_id": chunk["chunk_id"],
                "chunk_number": chunk["chunk_number"],
                "page_numbers": chunk["page_numbers"],
                "text": chunk["content"],
            }
        ],
    }

    batch = generate_questions_from_context(
        context,
        question_count=CANDIDATES_PER_CHUNK,
        option_count=GENERATED_OPTION_COUNT,
    )
    questions = batch["questions"]
    rejected = list(batch["rejected"])
    review = None
    chosen = None

    if questions:
        review = review_questions(context, batch)
        chosen = best_candidate(questions, review["reviews"])
        rejected += [
            {"statement": question["statement"], "issues": item["issues"]}
            for question, item in zip(questions, review["reviews"])
            if not item["accepted"]
        ]

    return Report(
        chunk=chunk,
        chosen=chosen,
        rejected=rejected,
        candidate_count=len(questions) + len(batch["rejected"]),
        model=batch["generation_model"],
        tokens_in=_tokens(batch, "input_tokens") + _tokens(review, "input_tokens"),
        tokens_out=(
            _tokens(batch, "output_tokens") + _tokens(review, "output_tokens")
        ),
    )


def _read_practice(job: jobs.Job):
    with engine.connect() as connection:
        practice = connection.execute(
            text(
                """
                SELECT p.id, p.option_count, d.document_id
                FROM public.practices p
                JOIN public.practice_documents d
                  ON d.practice_id = p.id AND d.user_id = p.user_id
                WHERE p.id = :practice_id AND p.user_id = :user_id
                  AND p.status = 'generating'
                """
            ),
            {"practice_id": job.practice_id, "user_id": job.user_id},
        ).one_or_none()

        if practice is None:
            raise jobs.PermanentJobError(jobs.PRACTICE_FAILURE)

        chunk = select_chunk(connection, job.user_id, practice.document_id)

    if chunk is None:
        raise jobs.PermanentJobError(jobs.PRACTICE_FAILURE)

    return practice, chunk


def _record_usage(job: jobs.Job, candidates: int, tokens_in: int, tokens_out: int):
    """Costs are kept even when the run ends up failing."""
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                UPDATE public.jobs
                SET candidates_generated = candidates_generated + :candidates,
                    tokens_in = tokens_in + :tokens_in,
                    tokens_out = tokens_out + :tokens_out
                WHERE id = :id AND status = 'running' AND attempts = :attempt
                """
            ),
            {
                "candidates": candidates,
                "tokens_in": tokens_in,
                "tokens_out": tokens_out,
                "id": job.id,
                "attempt": job.attempt,
            },
        )


def _save(job: jobs.Job, practice, report: Report, embedding: list[float]):
    question = report.chosen["question"]
    review = report.chosen["review"]
    correct_number = review["correct_option_number"]
    order = review["distractor_order"]

    with engine.begin() as connection:
        # Lock the practice and the document: neither may change under us (a
        # concurrent DELETE of the document waits until we commit).
        current = connection.execute(
            text(
                """
                SELECT status FROM public.practices
                WHERE id = :id AND user_id = :user_id
                FOR UPDATE
                """
            ),
            {"id": practice.id, "user_id": job.user_id},
        ).one_or_none()
        document = connection.execute(
            text(
                """
                SELECT 1 FROM public.documents
                WHERE id = :id AND user_id = :user_id AND deleted_at IS NULL
                FOR SHARE
                """
            ),
            {"id": practice.document_id, "user_id": job.user_id},
        ).one_or_none()

        if current is None or current.status != "generating" or document is None:
            raise jobs.PermanentJobError(jobs.PRACTICE_FAILURE)

        question_id = connection.execute(
            text(
                """
                INSERT INTO public.questions
                    (user_id, document_id, statement, explanation, embedding,
                     generation_model, prompt_version, job_id)
                VALUES
                    (:user_id, :document_id, :statement, :explanation,
                     CAST(:embedding AS extensions.vector),
                     :model, :prompt_version, :job_id)
                RETURNING id
                """
            ),
            {
                "user_id": job.user_id,
                "document_id": practice.document_id,
                "statement": question["statement"],
                "explanation": question["explanation"],
                "embedding": str(embedding),
                "model": report.model,
                "prompt_version": PROMPT_VERSION,
                "job_id": job.id,
            },
        ).scalar_one()

        option_ids = {}

        for number, option in enumerate(question["options"], start=1):
            option_ids[number] = connection.execute(
                text(
                    """
                    INSERT INTO public.question_options
                        (question_id, position, content, is_correct,
                         distractor_rank)
                    VALUES
                        (:question_id, :position, :content, :is_correct, :rank)
                    RETURNING id
                    """
                ),
                {
                    "question_id": question_id,
                    "position": number,
                    "content": option["content"],
                    "is_correct": number == correct_number,
                    "rank": (
                        None if number == correct_number
                        else order.index(number) + 1
                    ),
                },
            ).scalar_one()

        connection.execute(
            text(
                """
                INSERT INTO public.question_sources
                    (question_id, chunk_id, page_numbers, quote)
                VALUES (:question_id, :chunk_id, :page_numbers, :quote)
                """
            ),
            {
                "question_id": question_id,
                "chunk_id": report.chunk["chunk_id"],
                "page_numbers": report.chunk["page_numbers"],
                "quote": review["evidence_quote"],
            },
        )
        connection.execute(
            text(
                """
                INSERT INTO public.practice_questions
                    (user_id, practice_id, question_id, position,
                     shown_option_ids)
                VALUES
                    (:user_id, :practice_id, :question_id, 1, :shown)
                """
            ),
            {
                "user_id": job.user_id,
                "practice_id": practice.id,
                "question_id": question_id,
                "shown": [
                    option_ids[number]
                    for number in shown_positions(
                        correct_number, order, practice.option_count
                    )
                ],
            },
        )
        connection.execute(
            text(
                "UPDATE public.practices SET status = 'ready' "
                "WHERE id = :id AND user_id = :user_id"
            ),
            {"id": practice.id, "user_id": job.user_id},
        )
        connection.execute(
            text(
                "UPDATE public.jobs SET accepted_count = 1 "
                "WHERE id = :id AND attempts = :attempt"
            ),
            {"id": job.id, "attempt": job.attempt},
        )

        # Last statement: if another run owns the job now, this raises and
        # the whole transaction rolls back.
        jobs.succeed(connection, job)


def generate_questions(job: jobs.Job) -> None:
    practice, chunk = _read_practice(job)

    report = generate_candidates(chunk)
    _record_usage(job, report.candidate_count, report.tokens_in, report.tokens_out)

    if report.chosen is None:
        # No other chunk is tried yet: replacing is step 4 of the design.
        raise jobs.PermanentJobError(jobs.PRACTICE_FAILURE)

    # Stored now so that duplicate detection (step 4) needs no backfill.
    embedded = process_document.embed_texts(
        [report.chosen["question"]["statement"]]
    )
    _record_usage(job, 0, embedded.tokens, 0)

    _save(job, practice, report, embedded.vectors[0])


jobs.HANDLERS["generate_questions"] = generate_questions
