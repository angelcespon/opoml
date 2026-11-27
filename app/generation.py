# generation.py
#
# The `generate_questions` background job.
#
#   chunks -> for each one: 2 candidates with 5 options -> checks in code ->
#   blind review by a second model -> best accepted one that is not a duplicate
#
# Concurrency: up to 4 chunks are processed at once. The worker threads only
# call OpenAI and never touch the database; they return what happened, tokens
# and cost included. The main thread saves one question per transaction, so a
# retry only generates what is still missing.

import logging
import math
import os
import random
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

import openai
from sqlalchemy import text

from app import jobs, process_document, usage
from app.database import engine
from app.generate_question import generate_questions_from_context
from app.review_questions import review_questions

logger = logging.getLogger(__name__)

CANDIDATES_PER_CHUNK = 2  # initial hypothesis of the design
GENERATED_OPTION_COUNT = 5  # always 5; fewer are *shown* if the test asks so
MAX_QUESTIONS_PER_CHUNK = 1  # per test, to spread it over the whole content
MAX_QUESTIONS_PER_TEST = 100
MAX_PARALLEL_CHUNKS = 4
REPLACEMENT_FACTOR = 3  # chunks tried at most per missing question
PROMPT_VERSION = "v2.1"  # bump when a prompt of generator or reviewer changes

# Cosine similarity from which a candidate counts as a duplicate of an active
# question of the same document. None = off: it is calibrated with real pairs
# first (scripts/list_similar_questions.py).
DUPLICATE_SIMILARITY_THRESHOLD: float | None = None

# USD per million tokens, read from the environment.
PRICE_VARIABLES = {
    "generation": (
        "OPENAI_PRICE_GENERATION_INPUT", "OPENAI_PRICE_GENERATION_OUTPUT"
    ),
    "review": ("OPENAI_PRICE_REVIEW_INPUT", "OPENAI_PRICE_REVIEW_OUTPUT"),
    "embedding": ("OPENAI_PRICE_EMBEDDING_INPUT", None),
}
_warned_prices: set[str] = set()  # one warning per variable and process


@dataclass
class Spend:
    tokens_in: int = 0
    tokens_out: int = 0
    cost: Decimal = Decimal(0)

    def add(self, kind: str, tokens_in: int, tokens_out: int = 0) -> None:
        price_in, price_out = PRICE_VARIABLES[kind]
        self.tokens_in += tokens_in
        self.tokens_out += tokens_out
        self.cost += _cost(price_in, tokens_in) + _cost(price_out, tokens_out)


def _cost(variable: str | None, tokens: int) -> Decimal:
    if variable is None or tokens == 0:
        return Decimal(0)

    try:
        price = Decimal(os.environ[variable])
    except (KeyError, InvalidOperation):
        if variable not in _warned_prices:
            _warned_prices.add(variable)
            logger.warning("%s is missing or invalid: counted as 0", variable)

        return Decimal(0)

    return price * tokens / 1_000_000


@dataclass
class Report:
    """What happened with one chunk. Not stored: scripts/check_generation.py
    prints it; it must never be logged (it contains document text)."""

    chunk: dict
    accepted: list = field(default_factory=list)  # best first
    rejected: list = field(default_factory=list)  # {statement, issues}
    candidate_count: int = 0
    model: str = ""
    spend: Spend = field(default_factory=Spend)
    error: Exception | None = None  # stops the whole run
    invalid: bool = False  # the model answered something unusable

    @property
    def only_rejected_candidates(self) -> bool:
        """It had candidates and code or reviewer rejected every one: asking
        again may work. Not so with a chunk that gave none."""
        return self.candidate_count > 0 and not (self.accepted or self.invalid)


def ranked_candidates(questions: list, reviews: list) -> list[dict]:
    """The accepted candidates, highest score first (ties: original order)."""
    accepted = [
        {"question": question, "review": review}
        for question, review in zip(questions, reviews)
        if review["accepted"]
    ]

    return sorted(accepted, key=lambda item: -item["review"]["score"])


def shown_positions(
    correct_number: int, distractor_order: list[int], option_count: int
) -> list[int]:
    """Option numbers (1-5) a test shows: the correct one plus the most
    plausible distractors, shuffled."""
    shown = [correct_number, *distractor_order[: option_count - 1]]
    random.shuffle(shown)

    return shown


def _tokens(result: dict) -> tuple[int, int]:
    used = result.get("usage") or {}

    return used.get("input_tokens", 0), used.get("output_tokens", 0)


def _run_ai(chunk: dict, report: Report) -> None:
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
    report.spend.add("generation", *_tokens(batch))
    report.model = batch["generation_model"]
    report.rejected = list(batch["rejected"])
    questions = batch["questions"]
    report.candidate_count = len(questions) + len(batch["rejected"])

    if not questions:
        return

    review = review_questions(context, batch)
    report.spend.add("review", *_tokens(review))
    report.rejected += [
        {"statement": question["statement"], "issues": item["issues"],
         "by": "reviewer", "score": item["score"]}
        for question, item in zip(questions, review["reviews"])
        if not item["accepted"]
    ]
    accepted = ranked_candidates(questions, review["reviews"])

    if not accepted:
        return

    embedded = process_document.embed_texts(
        [item["question"]["statement"] for item in accepted]
    )
    report.spend.add("embedding", embedded.tokens)

    for item, vector in zip(accepted, embedded.vectors):
        item["embedding"] = vector

    report.accepted = accepted


def generate_candidates(chunk: dict) -> Report:
    """All the AI work of one chunk. Runs in a worker thread: no database, and
    it never raises, so the tokens already paid are always reported."""
    report = Report(chunk=chunk)

    try:
        _run_ai(chunk, report)
    except openai.APIError as error:
        report.error = error  # network, rate limit...: retry the job
    except (RuntimeError, ValueError) as error:
        # The model refused or answered something invalid: only this chunk is
        # lost. Only the class name: the message could quote document text.
        logger.warning("Chunk discarded: %s", type(error).__name__)
        report.invalid = True
        report.rejected.append(
            {"statement": "(lote)", "issues": [type(error).__name__]}
        )
    except Exception as error:
        report.error = error

    return report


def _read_work(job: jobs.Job):
    """The test, how many questions it has, and the chunks still usable."""
    params = {"practice_id": job.practice_id, "user_id": job.user_id}

    with engine.connect() as connection:
        practice = connection.execute(
            text(
                """
                SELECT id, option_count, requested_question_count AS requested
                FROM public.practices
                WHERE id = :practice_id AND user_id = :user_id
                  AND status = 'generating'
                """
            ),
            params,
        ).one_or_none()

        if practice is None:
            raise jobs.PermanentJobError(jobs.PRACTICE_FAILURE)

        saved = connection.execute(
            text(
                "SELECT count(*) FROM public.practice_questions "
                "WHERE practice_id = :practice_id AND user_id = :user_id"
            ),
            params,
        ).scalar_one()
        chunks = usable_chunks(connection, job.user_id, job.practice_id)

    return practice, saved, chunks


def shuffle_chunks(chunks: list) -> None:
    """The draw of a test: every order equally likely."""
    random.shuffle(chunks)


def usable_chunks(connection, user_id, practice_id: int) -> list[dict]:
    """Chunks of the test's documents that can still give it a question, in
    uniformly random order (earlier tests do not count)."""
    result = connection.execute(
        text(
            """
            SELECT c.id AS chunk_id, c.chunk_number, c.page_numbers,
                   c.content, d.filename, d.id AS document_id,
                   (SELECT count(*)
                      FROM public.practice_questions pq
                      JOIN public.question_sources qs
                        ON qs.question_id = pq.question_id
                     WHERE pq.practice_id = :practice_id
                       AND pq.user_id = :user_id
                       AND qs.chunk_id = c.id) AS used
            FROM public.practice_documents pd
            JOIN public.documents d
              ON d.id = pd.document_id AND d.user_id = pd.user_id
            JOIN public.document_chunks c ON c.document_id = d.id
            WHERE pd.practice_id = :practice_id AND pd.user_id = :user_id
              AND d.deleted_at IS NULL AND d.status = 'ready'
            ORDER BY c.id
            """
        ),
        {"practice_id": practice_id, "user_id": user_id},
    )
    rows = list(result.mappings().all())
    shuffle_chunks(rows)

    # One entry per question a chunk may still give.
    return [
        dict(row)
        for turn in range(MAX_QUESTIONS_PER_CHUNK)
        for row in rows
        if row["used"] <= turn
    ]


def _record_spend(job: jobs.Job, report: Report) -> None:
    """Costs are kept even when the chunk or the run ends up failing."""
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                UPDATE public.jobs
                SET candidates_generated = candidates_generated + :candidates,
                    tokens_in = tokens_in + :tokens_in,
                    tokens_out = tokens_out + :tokens_out,
                    cost_usd = cost_usd + :cost
                WHERE id = :id AND status = 'running' AND attempts = :attempt
                """
            ),
            {
                "candidates": report.candidate_count,
                "tokens_in": report.spend.tokens_in,
                "tokens_out": report.spend.tokens_out,
                "cost": report.spend.cost,
                "id": job.id,
                "attempt": job.attempt,
            },
        )


def _is_duplicate(connection, user_id, document_id: int, item: dict) -> bool:
    """Same statement as an active question of the document, or (when a
    threshold is set) too similar to one."""
    params = {"user_id": user_id, "document_id": document_id}
    same_statement = connection.execute(
        text(
            r"""
            SELECT 1 FROM public.questions
            WHERE user_id = :user_id AND document_id = :document_id
              AND is_active
              AND lower(regexp_replace(btrim(statement), '\s+', ' ', 'g'))
                  = lower(regexp_replace(btrim(:statement), '\s+', ' ', 'g'))
            LIMIT 1
            """
        ),
        {**params, "statement": item["question"]["statement"]},
    ).first()

    if same_statement is not None:
        return True

    if DUPLICATE_SIMILARITY_THRESHOLD is None:
        return False

    # <=> is pgvector's cosine distance: similarity = 1 - distance.
    similar = connection.execute(
        text(
            """
            SELECT 1 FROM public.questions
            WHERE user_id = :user_id AND document_id = :document_id
              AND is_active AND embedding IS NOT NULL
              AND 1 - (embedding OPERATOR(extensions.<=>)
                       CAST(:embedding AS extensions.vector)) >= :threshold
            LIMIT 1
            """
        ),
        {
            **params,
            "embedding": str(item["embedding"]),
            "threshold": DUPLICATE_SIMILARITY_THRESHOLD,
        },
    ).first()

    return similar is not None


def _insert_question(
    connection, job: jobs.Job, practice, report: Report, item: dict,
    position: int,
) -> None:
    question, review = item["question"], item["review"]
    correct_number = review["correct_option_number"]
    order = review["distractor_order"]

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
            "document_id": report.chunk["document_id"],
            "statement": question["statement"],
            "explanation": question["explanation"],
            "embedding": str(item["embedding"]),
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
                VALUES (:question_id, :position, :content, :is_correct, :rank)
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
                (user_id, practice_id, question_id, position, shown_option_ids)
            VALUES (:user_id, :practice_id, :question_id, :position, :shown)
            """
        ),
        {
            "user_id": job.user_id,
            "practice_id": practice.id,
            "question_id": question_id,
            "position": position,
            "shown": [
                option_ids[number]
                for number in shown_positions(
                    correct_number, order, practice.option_count
                )
            ],
        },
    )


def _save_question(job: jobs.Job, practice, report: Report) -> bool:
    """Save the best candidate of a chunk that is not a duplicate, in one
    transaction. False if nothing was saved."""
    if not report.accepted:
        return False

    with engine.begin() as connection:
        # A run that lost the job writes nothing (raises, rolling back).
        jobs.require_ownership(connection, job)

        status = connection.execute(
            text(
                "SELECT status FROM public.practices "
                "WHERE id = :id AND user_id = :user_id FOR UPDATE"
            ),
            {"id": practice.id, "user_id": job.user_id},
        ).scalar_one_or_none()

        if status != "generating":
            raise jobs.PermanentJobError(jobs.PRACTICE_FAILURE)

        # FOR SHARE: a concurrent DELETE of the document waits until commit.
        document = connection.execute(
            text(
                """
                SELECT 1 FROM public.documents
                WHERE id = :id AND user_id = :user_id AND deleted_at IS NULL
                FOR SHARE
                """
            ),
            {"id": report.chunk["document_id"], "user_id": job.user_id},
        ).first()
        saved = connection.execute(
            text(
                "SELECT count(*) FROM public.practice_questions "
                "WHERE practice_id = :id AND user_id = :user_id"
            ),
            {"id": practice.id, "user_id": job.user_id},
        ).scalar_one()

        if document is None or saved >= practice.requested:
            return False

        for item in report.accepted:
            if _is_duplicate(
                connection, job.user_id, report.chunk["document_id"], item
            ):
                continue

            _insert_question(
                connection, job, practice, report, item, saved + 1
            )
            # The count that settles the daily limit, saved with the question.
            connection.execute(
                text(
                    "UPDATE public.jobs SET accepted_count = accepted_count + 1 "
                    "WHERE id = :id"
                ),
                {"id": job.id},
            )
            return True

    return False


def _finish(job: jobs.Job, practice) -> None:
    """Close the test: ready (maybe partial), reservation and job, together."""
    with engine.begin() as connection:
        jobs.require_ownership(connection, job)

        saved = connection.execute(
            text(
                "SELECT count(*) FROM public.practice_questions "
                "WHERE practice_id = :id AND user_id = :user_id"
            ),
            {"id": practice.id, "user_id": job.user_id},
        ).scalar_one()

        if saved == 0:
            raise jobs.PermanentJobError(jobs.PRACTICE_FAILURE)

        connection.execute(
            text(
                "UPDATE public.practices SET status = 'ready' "
                "WHERE id = :id AND user_id = :user_id"
            ),
            {"id": practice.id, "user_id": job.user_id},
        )
        usage.close_reservation(connection, job.id)
        jobs.succeed(connection, job)


def generate_questions(job: jobs.Job) -> None:
    practice, saved, chunks = _read_work(job)
    missing = practice.requested - saved
    # Replacement: chunks that give nothing are made up for with others and,
    # once no untried chunk is left, those whose candidates were all rejected
    # get one more try. At most REPLACEMENT_FACTOR times the chunks needed
    # are asked in a run, second tries included.
    queue = list(chunks)
    budget = math.ceil(REPLACEMENT_FACTOR * missing)
    second_tries, retried = [], set()
    error = None
    running = set()

    with ThreadPoolExecutor(max_workers=MAX_PARALLEL_CHUNKS) as pool:
        while True:
            # Never more chunks in flight than questions still missing, so no
            # call is paid for a question that would not be used.
            while (
                error is None
                and budget > 0
                and (queue or second_tries)
                and len(running)
                < min(MAX_PARALLEL_CHUNKS, practice.requested - saved)
            ):
                if not queue:
                    queue, second_tries = second_tries, []

                running.add(pool.submit(generate_candidates, queue.pop(0)))
                budget -= 1

            if not running:
                break

            done, running = wait(running, return_when=FIRST_COMPLETED)

            for future in done:
                report = future.result()
                _record_spend(job, report)

                if report.error is not None:
                    # Save what the other chunks produce, then stop.
                    error = error or report.error
                elif _save_question(job, practice, report):
                    saved += 1
                else:
                    # A chunk that gave nothing leaves the queue. (Not
                    # remembered by a job retry: there is no column for it.)
                    barren = report.chunk["chunk_id"]
                    queue = [c for c in queue if c["chunk_id"] != barren]

                    if report.only_rejected_candidates and barren not in retried:
                        retried.add(barren)
                        second_tries.append(report.chunk)

    if error is not None:
        raise error

    _finish(job, practice)


jobs.HANDLERS["generate_questions"] = generate_questions
