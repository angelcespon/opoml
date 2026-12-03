# practices.py
#
# Tests ("practices"): estimate, create, read, and delete one not started.
# The solution never leaves the server here: no query of this module reads
# is_correct, distractor_rank, the explanation or the source quote.

import hashlib
import json
from datetime import datetime, timezone
from typing import Annotated, Literal, NamedTuple
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Path, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app import generation, jobs, usage
from app.auth import get_current_user_id
from app.database import engine
from app.db_errors import violated_constraint
from app.me import PLAN_DAILY_LIMITS, UnknownUserError, ensure_profile, madrid_today
from app.topics import require_topic

router = APIRouter()

UserId = Annotated[UUID, Depends(get_current_user_id)]
Ids = Annotated[list[Annotated[int, Field(gt=0)]], Field(max_length=100)]


class Selection(BaseModel):
    """Documents and/or folders (with their subfolders) to take content from."""

    model_config = ConfigDict(extra="forbid")

    document_ids: Ids = []
    topic_ids: Ids = []

    @model_validator(mode="after")
    def require_something(self):
        if not self.document_ids and not self.topic_ids:
            raise ValueError("Send document_ids, topic_ids, or both.")

        return self


class PracticeCreate(Selection):
    origin_topic_id: int | None = Field(default=None, gt=0)
    question_count: int = Field(ge=1, le=generation.MAX_QUESTIONS_PER_TEST)
    option_count: int | None = Field(default=None, ge=3, le=5)
    # Left out: the profile's preference. null for the time: no limit.
    time_limit_seconds: int | None = Field(default=None, ge=1, le=10800)
    penalty_mode: Literal["none", "standard"] | None = None
    # Chosen by the client. Repeating a request with the same id (after a
    # network error or a timeout) returns the test already created instead of
    # creating a second one. Left out: no protection (scripts).
    client_request_id: UUID | None = None


def request_fingerprint(body: PracticeCreate) -> str:
    """The same request always gives the same text, however it was written.

    The ids are sorted (their order means nothing) and the time limit tells
    "left out" (the profile's value) from a number or null. The client_request_id
    itself is not part of it.
    """
    canonical = {
        "documents": sorted(set(body.document_ids)),
        "topics": sorted(set(body.topic_ids)),
        "origin_topic_id": body.origin_topic_id,
        "question_count": body.question_count,
        "option_count": body.option_count,
        "time_limit": (
            body.time_limit_seconds
            if "time_limit_seconds" in body.model_fields_set
            else "profile"
        ),
        "penalty_mode": body.penalty_mode,
    }

    return hashlib.sha256(
        json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def find_replay(
    connection, user_id: UUID, body: PracticeCreate, fingerprint: str
) -> "PracticeCreated | None":
    """The test this request already created, if any.

    Two requests with the same id wait for each other (an advisory lock, held
    until the transaction ends), so the second one always sees the first one's
    test instead of racing it. The same id with another body is a client bug:
    409, never a silent reuse.
    """
    connection.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"practice-request:{user_id}:{body.client_request_id}"},
    )
    row = connection.execute(
        text(
            """
            SELECT id, status, request_hash
            FROM public.practices
            WHERE user_id = :user_id AND client_request_id = :request_id
            """
        ),
        {"user_id": user_id, "request_id": body.client_request_id},
    ).one_or_none()

    if row is None:
        return None

    if row.request_hash != fingerprint:
        raise HTTPException(
            status_code=409,
            detail="That request id was already used with different data",
        )

    return PracticeCreated(id=row.id, status=row.status)


class Estimate(BaseModel):
    max_questions: int  # what could be created right now
    available_chunks: int
    remaining_today: int
    ignored_documents: int  # in the chosen folders, but not ready
    # Fewer than FEW_CHUNKS in the whole selection: little room to replace the
    # chunks that give nothing, so the test may come out incomplete.
    few_chunks: bool


# A 5-question test with its full replacement margin (3 times).
FEW_CHUNKS = 15


class PracticeCreated(BaseModel):
    id: int
    status: str


class OptionRead(BaseModel):
    id: int
    content: str


class PracticeQuestionRead(BaseModel):
    question_id: int
    position: int
    statement: str
    options: list[OptionRead]
    selected_option_id: int | None
    is_flagged: bool


class PracticeRead(BaseModel):
    id: int
    status: str
    question_count: int
    generated_count: int
    error_message: str | None
    correction_mode: str
    penalty_mode: str
    time_limit_seconds: int | None
    started_at: datetime | None
    deadline_at: datetime | None
    server_now: datetime  # so the countdown ignores the user's clock
    submit_reason: str | None
    questions: list[PracticeQuestionRead]


class Resolved(NamedTuple):
    document_ids: list[int]
    chunk_count: int
    ignored_documents: int

    @property
    def content_maximum(self) -> int:
        return min(
            generation.MAX_QUESTIONS_PER_TEST,
            self.chunk_count * generation.MAX_QUESTIONS_PER_CHUNK,
        )


def resolve_selection(connection, user_id: UUID, body: Selection) -> Resolved:
    """The ready documents of a selection.

    A document asked for by id must be mine (404) and ready (409). Documents
    found in folders that are not ready are skipped and counted. The rows are
    locked FOR SHARE so none is deleted before the transaction ends.
    """
    for topic_id in body.topic_ids:
        require_topic(connection, user_id, topic_id)

    rows = connection.execute(
        text(
            """
            WITH RECURSIVE tree AS (
                SELECT id FROM public.topics
                WHERE id = ANY(CAST(:topic_ids AS integer[]))
                  AND user_id = :user_id
                UNION
                SELECT c.id FROM public.topics c
                JOIN tree ON c.parent_id = tree.id
                WHERE c.user_id = :user_id
            )
            SELECT d.id, d.status
            FROM public.documents d
            WHERE d.user_id = :user_id AND d.deleted_at IS NULL
              AND (d.id = ANY(CAST(:document_ids AS integer[]))
                   OR d.id IN (SELECT dt.document_id
                               FROM public.document_topics dt
                               WHERE dt.user_id = :user_id
                                 AND dt.topic_id IN (SELECT id FROM tree)))
            ORDER BY d.id
            FOR SHARE OF d
            """
        ),
        {
            "user_id": user_id,
            "document_ids": body.document_ids,
            "topic_ids": body.topic_ids,
        },
    ).all()

    status = {row.id: row.status for row in rows}

    for document_id in body.document_ids:
        if document_id not in status:
            raise HTTPException(status_code=404, detail="Document not found")

        if status[document_id] != "ready":
            raise HTTPException(
                status_code=409, detail="The document is not ready yet"
            )

    ready = [row.id for row in rows if row.status == "ready"]
    chunk_count = connection.execute(
        text(
            "SELECT count(*) FROM public.document_chunks "
            "WHERE document_id = ANY(CAST(:ids AS integer[]))"
        ),
        {"ids": ready},
    ).scalar_one()

    return Resolved(ready, chunk_count, len(rows) - len(ready))


def read_profile(connection, user_id: UUID):
    ensure_profile(connection, user_id)

    return connection.execute(
        text(
            """
            SELECT plan, default_option_count, default_correction_mode,
                   default_penalty_mode, default_time_limit_seconds
            FROM public.user_profiles WHERE user_id = :user_id
            """
        ),
        {"user_id": user_id},
    ).one()


def _unknown_user() -> HTTPException:
    return HTTPException(
        status_code=401,
        detail="Invalid or missing authentication token",
        headers={"WWW-Authenticate": "Bearer"},
    )


@router.post("/practices/estimate", response_model=Estimate)
def estimate_practice(body: Selection, user_id: UserId):
    try:
        with engine.begin() as connection:
            profile = read_profile(connection, user_id)
            selection = resolve_selection(connection, user_id, body)
            remaining = usage.remaining(
                connection,
                user_id,
                madrid_today(datetime.now(timezone.utc)),
                PLAN_DAILY_LIMITS[profile.plan],
            )
    except UnknownUserError:
        raise _unknown_user()

    return Estimate(
        max_questions=min(selection.content_maximum, remaining),
        available_chunks=selection.chunk_count,
        remaining_today=remaining,
        ignored_documents=selection.ignored_documents,
        few_chunks=selection.chunk_count < FEW_CHUNKS,
    )


@router.post("/practices",response_model=PracticeCreated, status_code=202)
def create_practice(
    body: PracticeCreate, user_id: UserId, background_tasks: BackgroundTasks
):
    try:
        # One transaction: any error below leaves nothing, reservation included.
        with engine.begin() as connection:
            profile = read_profile(connection, user_id)

            # A repeated request returns what it created the first time, before
            # anything is checked or reserved again (even if the daily limit
            # has run out in the meantime). The lookup, the reservation and
            # the insert share this transaction.
            fingerprint = request_fingerprint(body)

            if body.client_request_id is not None:
                replay = find_replay(connection, user_id, body, fingerprint)

                if replay is not None:
                    return replay

            if body.origin_topic_id is not None:
                require_topic(connection, user_id, body.origin_topic_id)

            selection = resolve_selection(connection, user_id, body)

            if selection.chunk_count == 0:
                raise HTTPException(
                    status_code=409,
                    detail="There is no processed content in the selection",
                )

            if body.question_count > selection.content_maximum:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "message": "The content allows fewer questions",
                        "max_questions": selection.content_maximum,
                    },
                )

            day = madrid_today(datetime.now(timezone.utc))
            limit = PLAN_DAILY_LIMITS[profile.plan]

            if not usage.reserve(
                connection, user_id, day, body.question_count, limit
            ):
                raise HTTPException(
                    status_code=429,
                    detail={
                        "message": "Daily question limit reached",
                        "remaining": usage.remaining(
                            connection, user_id, day, limit
                        ),
                    },
                )

            # A custom penalty needs a value the profile does not store.
            penalty_mode = body.penalty_mode or profile.default_penalty_mode

            if penalty_mode == "custom":
                penalty_mode = "standard"

            time_limit = (
                body.time_limit_seconds
                if "time_limit_seconds" in body.model_fields_set
                else profile.default_time_limit_seconds
            )

            practice_id = connection.execute(
                text(
                    """
                    INSERT INTO public.practices
                        (user_id, status, requested_question_count,
                         option_count, source_mode, correction_mode,
                         penalty_mode, time_limit_seconds, origin_topic_id,
                         client_request_id, request_hash)
                    VALUES
                        (:user_id, 'generating', :question_count,
                         :option_count, 'generate', 'end',
                         :penalty_mode, :time_limit, :origin_topic_id,
                         :request_id, :request_hash)
                    RETURNING id
                    """
                ),
                {
                    "request_id": body.client_request_id,
                    # Both or neither: the table's CHECK demands it.
                    "request_hash": (
                        fingerprint if body.client_request_id else None
                    ),
                    "user_id": user_id,
                    "question_count": body.question_count,
                    "option_count": (
                        body.option_count or profile.default_option_count
                    ),
                    "penalty_mode": penalty_mode,
                    "time_limit": time_limit,
                    "origin_topic_id": body.origin_topic_id,
                },
            ).scalar_one()
            connection.execute(
                text(
                    """
                    INSERT INTO public.practice_documents
                        (user_id, practice_id, document_id)
                    VALUES (:user_id, :practice_id, :document_id)
                    """
                ),
                [
                    {
                        "user_id": user_id,
                        "practice_id": practice_id,
                        "document_id": document_id,
                    }
                    for document_id in selection.document_ids
                ],
            )
            job_id = jobs.enqueue(
                connection,
                user_id,
                "generate_questions",
                practice_id=practice_id,
                reserved_count=body.question_count,
                reservation_day=day,
            )
    except UnknownUserError:
        raise _unknown_user()

    background_tasks.add_task(jobs.run_job, job_id)

    return PracticeCreated(id=practice_id, status="generating")


@router.get("/practices/{practice_id}", response_model=PracticeRead)
def get_practice(practice_id: Annotated[int, Path(gt=0)], user_id: UserId):
    with engine.connect() as connection:
        practice = connection.execute(
            text(
                """
                -- A test past its deadline reads as submitted by timeout,
                -- graded or not: this request writes nothing.
                SELECT id,
                       CASE WHEN status = 'in_progress'
                                 AND deadline_at <= now()
                            THEN 'submitted' ELSE status END AS status,
                       CASE WHEN status = 'in_progress'
                                 AND deadline_at <= now()
                            THEN 'timeout' ELSE submit_reason
                       END AS submit_reason,
                       requested_question_count, error_message,
                       correction_mode, penalty_mode, time_limit_seconds,
                       started_at, deadline_at, now() AS server_now
                FROM public.practices
                WHERE id = :id AND user_id = :user_id
                """
            ),
            {"id": practice_id, "user_id": user_id},
        ).one_or_none()

        if practice is None:
            raise HTTPException(status_code=404, detail="Test not found")

        rows = connection.execute(
            text(
                """
                SELECT pq.question_id, pq.position, pq.shown_option_ids,
                       pq.selected_option_id, pq.is_flagged, q.statement
                FROM public.practice_questions pq
                JOIN public.questions q
                  ON q.id = pq.question_id AND q.user_id = pq.user_id
                WHERE pq.practice_id = :id AND pq.user_id = :user_id
                ORDER BY pq.position
                """
            ),
            {"id": practice_id, "user_id": user_id},
        ).all()

        questions = []

        # While generating only the progress is shown (generated_count). A
        # timed test does not show its questions before the clock starts.
        hidden = practice.status == "generating" or (
            practice.status == "ready"
            and practice.time_limit_seconds is not None
        )

        for row in [] if hidden else rows:
            # Only id and content, in the stored (shuffled) display order.
            options = connection.execute(
                text(
                    """
                    SELECT id, content FROM public.question_options
                    WHERE question_id = :question_id
                      AND id = ANY(:shown)
                    ORDER BY array_position(CAST(:shown AS integer[]), id)
                    """
                ),
                {
                    "question_id": row.question_id,
                    "shown": row.shown_option_ids,
                },
            ).mappings().all()

            questions.append(
                PracticeQuestionRead(
                    question_id=row.question_id,
                    position=row.position,
                    statement=row.statement,
                    options=[OptionRead(**option) for option in options],
                    selected_option_id=row.selected_option_id,
                    is_flagged=row.is_flagged,
                )
            )

    return PracticeRead(
        id=practice.id,
        status=practice.status,
        question_count=practice.requested_question_count,
        generated_count=len(rows),
        error_message=practice.error_message,
        correction_mode=practice.correction_mode,
        penalty_mode=practice.penalty_mode,
        time_limit_seconds=practice.time_limit_seconds,
        started_at=practice.started_at,
        deadline_at=practice.deadline_at,
        server_now=practice.server_now,
        submit_reason=practice.submit_reason,
        questions=questions,
    )


@router.delete("/practices/{practice_id}", status_code=204)
def delete_practice(practice_id: Annotated[int, Path(gt=0)], user_id: UserId):
    """Delete a test that has not been started (ready or failed).

    It gives nothing back: by then the daily reservation is already closed
    (finalized with what was saved, or released), so there is nothing held to
    return, and the questions that were generated keep counting for the day.
    The questions themselves stay; the test's rows (practice_questions,
    practice_documents) go with it (ON DELETE CASCADE) and its jobs keep their
    cost (ON DELETE SET NULL on jobs.practice_id).
    """
    params = {"id": practice_id, "user_id": user_id}

    with engine.begin() as connection:
        try:
            # One statement checks the owner, the state and deletes. If a
            # start races with it, the row lock makes one of them lose: a
            # test that has started is no longer ready and is not deleted.
            deleted = connection.execute(
                text(
                    """
                    DELETE FROM public.practices
                    WHERE id = :id AND user_id = :user_id
                      AND status IN ('ready', 'failed')
                    RETURNING id
                    """
                ),
                params,
            ).scalar_one_or_none()
        except IntegrityError as error:
            # A report (V3) points at this test and has no cascade: the
            # database refuses, and the answer is a 409, not a 500.
            if not (violated_constraint(error) or "").startswith("question_reports_"):
                raise

            raise HTTPException(
                status_code=409, detail="The test has reports and cannot be deleted"
            ) from error

        if deleted is None:
            # Not deleted: it is not yours (or no longer exists), or it is in
            # a state that cannot be deleted.
            exists = connection.execute(
                text(
                    "SELECT 1 FROM public.practices "
                    "WHERE id = :id AND user_id = :user_id"
                ),
                params,
            ).scalar_one_or_none()

            if exists is None:
                raise HTTPException(status_code=404, detail="Test not found")

            raise HTTPException(
                status_code=409,
                detail="Only a test that has not been started can be deleted",
            )

    return Response(status_code=204)
