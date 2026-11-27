# attempts.py
#
# Taking a test: start, answer, flag and submit, and closing the tests whose
# time ran out.
#
# Concurrency. Answering and submitting can arrive at the same time:
#   * submitting locks the test row FOR UPDATE while it grades;
#   * answering is ONE statement that first locks that row FOR SHARE. If a
#     submission holds it, the answer waits, reads the new status and writes
#     nothing. A plain "UPDATE ... WHERE status = 'in_progress'" would not
#     do: it can read the old status and write after the grading.
# Several answers share the FOR SHARE lock, so they do not block each other.
#
# Time. The deadline is set and compared with the database clock. A test past
# its deadline counts as submitted by timeout: reads only compute that, and it
# is graded by whichever comes first of a write on it, its review, or the
# watchdog.

import logging
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from app import grading, jobs
from app.auth import get_current_user_id
from app.database import engine

logger = logging.getLogger(__name__)

router = APIRouter()

UserId = Annotated[UUID, Depends(get_current_user_id)]
PracticeId = Annotated[int, Path(gt=0)]
QuestionId = Annotated[int, Path(gt=0)]


class Started(BaseModel):
    id: int
    status: str
    started_at: datetime
    deadline_at: datetime | None
    server_now: datetime  # so the countdown ignores the user's clock


class AnswerWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    option_id: int | None = Field(gt=0)  # null removes the answer


class FlagWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_flagged: bool


class AnswerRead(BaseModel):
    question_id: int
    selected_option_id: int | None
    is_flagged: bool


class Result(BaseModel):
    id: int
    status: str
    submit_reason: str
    submitted_at: datetime
    correct: int
    incorrect: int
    unanswered: int
    accuracy_percentage: float
    score: float


def _not_found(what: str = "Test") -> HTTPException:
    return HTTPException(status_code=404, detail=f"{what} not found")


def close_practice(connection, user_id, practice_id: int, only_expired=False):
    """Lock the test and grade it if it is in progress (with only_expired,
    only if its time ran out). Safe to repeat: a submitted test is left alone.
    Returns the status it ends with, or None if the user has no such test."""
    practice = connection.execute(
        text(
            """
            SELECT id, status, option_count, penalty_mode,
                   deadline_at IS NOT NULL AND now() >= deadline_at AS expired
            FROM public.practices
            WHERE id = :id AND user_id = :user_id
            FOR UPDATE
            """
        ),
        {"id": practice_id, "user_id": user_id},
    ).one_or_none()

    if practice is None:
        return None

    if practice.status != "in_progress" or (
        only_expired and not practice.expired
    ):
        return practice.status

    grading.grade_practice(connection, user_id, practice, practice.expired)

    return "submitted"


def grade_expired() -> None:
    """Watchdog task: close and grade every test whose time ran out. It is the
    system's own task, so it looks at all users; each test is then handled
    for its owner only."""
    with engine.connect() as connection:
        expired = connection.execute(
            text(
                """
                SELECT id, user_id FROM public.practices
                WHERE status = 'in_progress' AND deadline_at <= now()
                """
            )
        ).all()

    for row in expired:
        try:
            with engine.begin() as connection:
                close_practice(
                    connection, row.user_id, row.id, only_expired=True
                )
        except Exception as error:
            # One broken test must not stop the others.
            logger.warning(
                "Could not grade test %s: %s", row.id, type(error).__name__
            )


jobs.MAINTENANCE_TASKS.append(grade_expired)


@router.post("/practices/{practice_id}/start", response_model=Started)
def start_practice(practice_id: PracticeId, user_id: UserId):
    params = {"id": practice_id, "user_id": user_id}

    with engine.begin() as connection:
        # Only a ready test starts: repeating the request restarts nothing.
        connection.execute(
            text(
                """
                UPDATE public.practices
                SET status = 'in_progress',
                    started_at = now(),
                    deadline_at = CASE
                        WHEN time_limit_seconds IS NULL THEN NULL
                        ELSE now() + make_interval(secs => time_limit_seconds)
                    END
                WHERE id = :id AND user_id = :user_id AND status = 'ready'
                """
            ),
            params,
        )

        if close_practice(
            connection, user_id, practice_id, only_expired=True
        ) is None:
            raise _not_found()

        row = connection.execute(
            text(
                """
                SELECT id, status, started_at, deadline_at, now() AS server_now
                FROM public.practices
                WHERE id = :id AND user_id = :user_id
                """
            ),
            params,
        ).mappings().one()

    if row["status"] not in ("in_progress", "submitted"):
        raise HTTPException(status_code=409, detail="The test is not ready")

    return Started(**row)


# `{assignment}` is one of the two constants below, never user input.
_CHANGE = """
    WITH open_test AS MATERIALIZED (
        SELECT id, user_id FROM public.practices
        WHERE id = :practice_id AND user_id = :user_id
          AND status = 'in_progress'
          AND (deadline_at IS NULL OR now() < deadline_at)
        FOR SHARE
    )
    UPDATE public.practice_questions pq
    SET {assignment}
    FROM open_test
    WHERE pq.practice_id = open_test.id AND pq.user_id = open_test.user_id
      AND pq.question_id = :question_id {condition}
    RETURNING pq.question_id, pq.selected_option_id, pq.is_flagged
"""

# Only an option that is shown in this test can be chosen.
SAVE_ANSWER = _CHANGE.format(
    assignment="""selected_option_id = CAST(:option_id AS integer),
        answered_at = CASE WHEN CAST(:option_id AS integer) IS NULL
                           THEN NULL ELSE now() END""",
    condition="""AND (CAST(:option_id AS integer) IS NULL
        OR CAST(:option_id AS integer) = ANY(pq.shown_option_ids))""",
)
SAVE_FLAG = _CHANGE.format(assignment="is_flagged = :is_flagged", condition="")


def _change_question(query: str, user_id, practice_id, question_id, values):
    params = {
        "practice_id": practice_id,
        "user_id": user_id,
        "question_id": question_id,
        **values,
    }

    with engine.begin() as connection:
        row = connection.execute(text(query), params).mappings().one_or_none()

    if row is not None:
        return AnswerRead(**row)

    # Nothing was written: find out why. A test out of time is graded now.
    with engine.begin() as connection:
        status = close_practice(
            connection, user_id, practice_id, only_expired=True
        )

        if status is None:
            raise _not_found()

        in_test = connection.execute(
            text(
                """
                SELECT 1 FROM public.practice_questions
                WHERE practice_id = :practice_id AND user_id = :user_id
                  AND question_id = :question_id
                """
            ),
            params,
        ).first()

    if in_test is None:
        raise _not_found("Question")

    if status != "in_progress":
        raise HTTPException(
            status_code=409, detail="The test is not in progress"
        )

    raise HTTPException(
        status_code=422, detail="That option is not part of this question"
    )


@router.put(
    "/practices/{practice_id}/questions/{question_id}/answer",
    response_model=AnswerRead,
)
def save_answer(
    practice_id: PracticeId, question_id: QuestionId, body: AnswerWrite,
    user_id: UserId,
):
    return _change_question(
        SAVE_ANSWER, user_id, practice_id, question_id,
        {"option_id": body.option_id},
    )


@router.patch(
    "/practices/{practice_id}/questions/{question_id}",
    response_model=AnswerRead,
)
def flag_question(
    practice_id: PracticeId, question_id: QuestionId, body: FlagWrite,
    user_id: UserId,
):
    return _change_question(
        SAVE_FLAG, user_id, practice_id, question_id,
        {"is_flagged": body.is_flagged},
    )


@router.post("/practices/{practice_id}/submit", response_model=Result)
def submit_practice(practice_id: PracticeId, user_id: UserId):
    with engine.begin() as connection:
        status = close_practice(connection, user_id, practice_id)

        if status is None:
            raise _not_found()

        if status != "submitted":
            raise HTTPException(
                status_code=409, detail="The test has not been started"
            )

        # Also what a repeated submission returns: the stored result.
        row = connection.execute(
            text(
                """
                SELECT id, status, submit_reason, submitted_at, correct,
                       incorrect, unanswered, accuracy_percentage, score
                FROM public.practices
                WHERE id = :id AND user_id = :user_id
                """
            ),
            {"id": practice_id, "user_id": user_id},
        ).mappings().one()

    return Result(**row)
