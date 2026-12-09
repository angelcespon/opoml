# history.py
#
# The user's tests and the review of a submitted one. The review is the only
# place where the solution leaves the server, and only once the test is over
# (app/practices.py never reads it).

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pydantic import BaseModel
from sqlalchemy import text

from app import attempts
from app.auth import get_current_user_id
from app.database import engine

router = APIRouter()

UserId = Annotated[UUID, Depends(get_current_user_id)]
Status = Literal["generating", "ready", "in_progress", "submitted", "failed"]


class HistoryItem(BaseModel):
    id: int
    status: str
    created_at: datetime
    started_at: datetime | None
    submitted_at: datetime | None
    submit_reason: str | None
    question_count: int  # the questions the test really has
    requested_question_count: int
    document_names: list[str]  # also those deleted afterwards
    # Empty until the test is graded.
    correct: int | None
    incorrect: int | None
    unanswered: int | None
    accuracy_percentage: float | None
    score: float | None


class History(BaseModel):
    total: int
    items: list[HistoryItem]


class ReviewOption(BaseModel):
    id: int
    content: str


class Source(BaseModel):
    document_name: str
    page_numbers: list[int]
    quote: str


class ReviewQuestion(BaseModel):
    question_id: int
    position: int
    statement: str
    options: list[ReviewOption]  # those shown, in the same order
    selected_option_id: int | None
    correct_option_id: int
    is_correct: bool | None  # null: left blank
    is_flagged: bool
    explanation: str
    sources: list[Source]


class Review(BaseModel):
    id: int
    status: str
    submit_reason: str
    submitted_at: datetime
    penalty_mode: str
    option_count: int
    correct: int
    incorrect: int
    unanswered: int
    accuracy_percentage: float
    score: float
    questions: list[ReviewQuestion]


# A test past its deadline counts as submitted by timeout even before anyone
# has graded it. Listing writes nothing.
_TESTS = """
    SELECT p.id,
           CASE WHEN p.status = 'in_progress' AND p.deadline_at <= now()
                THEN 'submitted' ELSE p.status END AS status,
           p.created_at, p.started_at,
           CASE WHEN p.status = 'in_progress' AND p.deadline_at <= now()
                THEN p.deadline_at ELSE p.submitted_at END AS submitted_at,
           CASE WHEN p.status = 'in_progress' AND p.deadline_at <= now()
                THEN 'timeout' ELSE p.submit_reason END AS submit_reason,
           (SELECT count(*) FROM public.practice_questions pq
             WHERE pq.practice_id = p.id AND pq.user_id = p.user_id)
               AS question_count,
           ARRAY(SELECT d.filename
                 FROM public.practice_documents pd
                 JOIN public.documents d
                   ON d.id = pd.document_id AND d.user_id = pd.user_id
                 WHERE pd.practice_id = p.id AND pd.user_id = p.user_id
                 ORDER BY d.filename, d.id) AS document_names,
           p.requested_question_count, p.correct, p.incorrect, p.unanswered,
           p.accuracy_percentage, p.score
    FROM public.practices p
    WHERE p.user_id = :user_id
"""
_FILTERED = f"""
    SELECT * FROM ({_TESTS}) t
    WHERE CAST(:status AS text) IS NULL OR t.status = :status
"""


@router.get("/practices", response_model=History)
def list_practices(
    user_id: UserId,
    status: Status | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    params = {"user_id": user_id, "status": status}

    with engine.connect() as connection:
        total = connection.execute(
            text(f"SELECT count(*) FROM ({_FILTERED}) f"), params
        ).scalar_one()
        rows = connection.execute(
            text(
                f"{_FILTERED} ORDER BY t.created_at DESC, t.id DESC "
                "LIMIT :limit OFFSET :offset"
            ),
            {**params, "limit": limit, "offset": offset},
        ).mappings().all()

    return History(total=total, items=[HistoryItem(**row) for row in rows])


def _read_question(connection, user_id, row) -> ReviewQuestion:
    options = connection.execute(
        text(
            """
            SELECT id, content, is_correct FROM public.question_options
            WHERE question_id = :question_id AND id = ANY(:shown)
            ORDER BY array_position(CAST(:shown AS integer[]), id)
            """
        ),
        {"question_id": row.question_id, "shown": row.shown_option_ids},
    ).all()
    # The document name stays even after the document is deleted.
    sources = connection.execute(
        text(
            """
            SELECT d.filename AS document_name, s.page_numbers, s.quote
            FROM public.question_sources s
            JOIN public.questions q ON q.id = s.question_id
            JOIN public.documents d
              ON d.id = q.document_id AND d.user_id = q.user_id
            WHERE s.question_id = :question_id AND q.user_id = :user_id
            ORDER BY s.id
            """
        ),
        {"question_id": row.question_id, "user_id": user_id},
    ).mappings().all()

    return ReviewQuestion(
        question_id=row.question_id,
        position=row.position,
        statement=row.statement,
        options=[ReviewOption(id=o.id, content=o.content) for o in options],
        selected_option_id=row.selected_option_id,
        correct_option_id=next(o.id for o in options if o.is_correct),
        is_correct=row.is_correct,
        is_flagged=row.is_flagged,
        explanation=row.explanation,
        sources=[Source(**source) for source in sources],
    )


@router.get("/practices/{practice_id}/review", response_model=Review)
def review_practice(
    practice_id: Annotated[int, Path(gt=0)], user_id: UserId
):
    params = {"id": practice_id, "user_id": user_id}

    with engine.begin() as connection:
        # If its time ran out and nobody graded it yet, it is graded now,
        # under the same lock as a submission.
        status = attempts.close_practice(
            connection, user_id, practice_id, only_expired=True
        )

        if status is None:
            raise HTTPException(status_code=404, detail="Test not found")

        if status != "submitted":
            raise HTTPException(
                status_code=409, detail="The test has not been submitted"
            )

        practice = connection.execute(
            text(
                """
                SELECT id, status, submit_reason, submitted_at, penalty_mode,
                       option_count, correct, incorrect, unanswered,
                       accuracy_percentage, score
                FROM public.practices
                WHERE id = :id AND user_id = :user_id
                """
            ),
            params,
        ).mappings().one()
        rows = connection.execute(
            text(
                """
                SELECT pq.question_id, pq.position, pq.shown_option_ids,
                       pq.selected_option_id, pq.is_correct, pq.is_flagged,
                       q.statement, q.explanation
                FROM public.practice_questions pq
                JOIN public.questions q
                  ON q.id = pq.question_id AND q.user_id = pq.user_id
                WHERE pq.practice_id = :id AND pq.user_id = :user_id
                ORDER BY pq.position
                """
            ),
            params,
        ).all()
        questions = [_read_question(connection, user_id, row) for row in rows]

    return Review(**practice, questions=questions)
