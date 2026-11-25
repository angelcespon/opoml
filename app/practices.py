# practices.py
#
# Tests ("practices"). Step 3: create a one-question test from one document and
# read it. The solution never leaves the server here: no query of this module
# reads is_correct, distractor_rank, the explanation or the source quote.

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Path
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from app import jobs
from app import generation  # noqa: F401  (registers the job handler)
from app.auth import get_current_user_id
from app.database import engine
from app.me import UnknownUserError, ensure_profile

router = APIRouter()

UserId = Annotated[UUID, Depends(get_current_user_id)]


class PracticeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Step 3 limits: exactly one document and one question.
    document_ids: list[Annotated[int, Field(gt=0)]] = Field(
        min_length=1, max_length=1
    )
    question_count: int = Field(ge=1, le=1)
    option_count: int | None = Field(default=None, ge=3, le=5)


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
    questions: list[PracticeQuestionRead]


@router.post("/practices", response_model=PracticeCreated, status_code=202)
def create_practice(
    body: PracticeCreate, user_id: UserId, background_tasks: BackgroundTasks
):
    document_id = body.document_ids[0]

    try:
        with engine.begin() as connection:
            ensure_profile(connection, user_id)
            profile = connection.execute(
                text(
                    """
                    SELECT default_option_count, default_correction_mode,
                           default_penalty_mode, default_time_limit_seconds
                    FROM public.user_profiles WHERE user_id = :user_id
                    """
                ),
                {"user_id": user_id},
            ).one()

            # FOR SHARE: the document cannot be deleted while we reference it.
            document = connection.execute(
                text(
                    """
                    SELECT status FROM public.documents
                    WHERE id = :id AND user_id = :user_id AND deleted_at IS NULL
                    FOR SHARE
                    """
                ),
                {"id": document_id, "user_id": user_id},
            ).one_or_none()

            if document is None:
                raise HTTPException(status_code=404, detail="Document not found")

            has_chunks = connection.execute(
                text(
                    "SELECT 1 FROM public.document_chunks "
                    "WHERE document_id = :id LIMIT 1"
                ),
                {"id": document_id},
            ).first()

            if document.status != "ready" or has_chunks is None:
                raise HTTPException(
                    status_code=409, detail="The document is not ready yet"
                )

            # A custom penalty needs a value the profile does not store.
            penalty_mode = profile.default_penalty_mode

            if penalty_mode == "custom":
                penalty_mode = "standard"

            practice_id = connection.execute(
                text(
                    """
                    INSERT INTO public.practices
                        (user_id, status, requested_question_count,
                         option_count, source_mode, correction_mode,
                         penalty_mode, time_limit_seconds)
                    VALUES
                        (:user_id, 'generating', :question_count,
                         :option_count, 'generate', :correction_mode,
                         :penalty_mode, :time_limit)
                    RETURNING id
                    """
                ),
                {
                    "user_id": user_id,
                    "question_count": body.question_count,
                    "option_count": (
                        body.option_count or profile.default_option_count
                    ),
                    "correction_mode": profile.default_correction_mode,
                    "penalty_mode": penalty_mode,
                    "time_limit": profile.default_time_limit_seconds,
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
                {
                    "user_id": user_id,
                    "practice_id": practice_id,
                    "document_id": document_id,
                },
            )
            job_id = jobs.enqueue(
                connection,
                user_id,
                "generate_questions",
                practice_id=practice_id,
            )
    except UnknownUserError:
        raise HTTPException(
            status_code=401,
            detail="Invalid or missing authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    background_tasks.add_task(jobs.run_job, job_id)

    return PracticeCreated(id=practice_id, status="generating")


@router.get("/practices/{practice_id}", response_model=PracticeRead)
def get_practice(practice_id: Annotated[int, Path(gt=0)], user_id: UserId):
    with engine.connect() as connection:
        practice = connection.execute(
            text(
                """
                SELECT id, status, requested_question_count, error_message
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

        for row in rows:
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
        generated_count=len(questions),
        error_message=practice.error_message,
        questions=questions,
    )
