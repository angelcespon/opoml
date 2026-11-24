# topics.py
#
# Folders ("topics") of the signed-in user: a tree stored as a flat table with
# parent_id. Every query filters by the user_id of the token, and another
# user's folder answers 404.

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.auth import get_current_user_id
from app.database import engine
from app.db_errors import violated_constraint

router = APIRouter()

MAX_DEPTH = 5  # a root folder has depth 1
NAME_KEY = "topics_user_parent_name_key"

UserId = Annotated[UUID, Depends(get_current_user_id)]


class TopicCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=100)
    parent_id: int | None = Field(default=None, gt=0)


class TopicUpdate(BaseModel):
    """Rename, move, or both. `parent_id: null` moves the folder to the root."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=1, max_length=100)
    parent_id: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def require_something_to_change(self):
        if not self.model_fields_set:
            raise ValueError("Send name, parent_id, or both.")

        if "name" in self.model_fields_set and self.name is None:
            raise ValueError("name cannot be null.")

        return self


class TopicRead(BaseModel):
    id: int
    parent_id: int | None
    name: str
    created_at: datetime


def lock_topic_structure(connection, user_id: UUID) -> None:
    """One structure change per user at a time.

    Two moves that are each valid alone (A under B, B under A) could together
    create a cycle. The advisory lock is released when the transaction ends.
    """
    connection.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"topics:{user_id}"},
    )


def depth_of(connection, user_id: UUID, topic_id: int) -> int | None:
    """Levels from the root down to this folder (a root has depth 1)."""
    return connection.execute(
        text(
            """
            WITH RECURSIVE ancestors AS (
                SELECT id, parent_id, 1 AS depth
                FROM public.topics
                WHERE id = :topic_id AND user_id = :user_id
                UNION ALL
                SELECT t.id, t.parent_id, a.depth + 1
                FROM public.topics t
                JOIN ancestors a ON t.id = a.parent_id
                WHERE t.user_id = :user_id AND a.depth < 50
            )
            SELECT max(depth) FROM ancestors
            """
        ),
        {"topic_id": topic_id, "user_id": user_id},
    ).scalar_one()


def subtree_info(connection, user_id: UUID, topic_id: int, target_id):
    """Height of the subtree (the folder itself counts 1) and whether
    `target_id` is inside it, the folder itself included."""
    return connection.execute(
        text(
            """
            WITH RECURSIVE subtree AS (
                SELECT id, 1 AS depth
                FROM public.topics
                WHERE id = :topic_id AND user_id = :user_id
                UNION ALL
                SELECT t.id, s.depth + 1
                FROM public.topics t
                JOIN subtree s ON t.parent_id = s.id
                WHERE t.user_id = :user_id AND s.depth < 50
            )
            SELECT max(depth) AS height,
                   COALESCE(bool_or(id = CAST(:target_id AS integer)), false)
                       AS target_inside
            FROM subtree
            """
        ),
        {"topic_id": topic_id, "user_id": user_id, "target_id": target_id},
    ).one()


def require_topic(connection, user_id: UUID, topic_id: int) -> None:
    exists = connection.execute(
        text(
            "SELECT 1 FROM public.topics "
            "WHERE id = :topic_id AND user_id = :user_id"
        ),
        {"topic_id": topic_id, "user_id": user_id},
    ).first()

    if exists is None:
        raise HTTPException(status_code=404, detail="Folder not found")


def _name_conflict(error: IntegrityError) -> HTTPException:
    if violated_constraint(error) == NAME_KEY:
        return HTTPException(
            status_code=409,
            detail="A folder with that name already exists here",
        )

    raise error


@router.get("/topics", response_model=list[TopicRead])
def list_topics(user_id: UserId):
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                """
                SELECT id, parent_id, name, created_at
                FROM public.topics
                WHERE user_id = :user_id
                ORDER BY id
                """
            ),
            {"user_id": user_id},
        ).mappings().all()

    return rows


@router.post("/topics", response_model=TopicRead, status_code=201)
def create_topic(body: TopicCreate, user_id: UserId):
    try:
        with engine.begin() as connection:
            lock_topic_structure(connection, user_id)

            if body.parent_id is not None:
                require_topic(connection, user_id, body.parent_id)

                if depth_of(connection, user_id, body.parent_id) >= MAX_DEPTH:
                    raise HTTPException(
                        status_code=422,
                        detail=f"Folders can be at most {MAX_DEPTH} levels deep",
                    )

            return connection.execute(
                text(
                    """
                    INSERT INTO public.topics (user_id, parent_id, name)
                    VALUES (:user_id, :parent_id, :name)
                    RETURNING id, parent_id, name, created_at
                    """
                ),
                {
                    "user_id": user_id,
                    "parent_id": body.parent_id,
                    "name": body.name,
                },
            ).mappings().one()
    except IntegrityError as error:
        raise _name_conflict(error)


@router.patch("/topics/{topic_id}", response_model=TopicRead)
def update_topic(
    topic_id: Annotated[int, Path(gt=0)],
    body: TopicUpdate,
    user_id: UserId,
):
    moving = "parent_id" in body.model_fields_set

    try:
        with engine.begin() as connection:
            lock_topic_structure(connection, user_id)
            require_topic(connection, user_id, topic_id)

            if moving:
                if body.parent_id is not None:
                    require_topic(connection, user_id, body.parent_id)

                height, target_inside = subtree_info(
                    connection, user_id, topic_id, body.parent_id
                )

                if target_inside:
                    raise HTTPException(
                        status_code=422,
                        detail="A folder cannot be moved inside itself",
                    )

                parent_depth = (
                    depth_of(connection, user_id, body.parent_id)
                    if body.parent_id is not None
                    else 0
                )

                if parent_depth + height > MAX_DEPTH:
                    raise HTTPException(
                        status_code=422,
                        detail=f"Folders can be at most {MAX_DEPTH} levels deep",
                    )

            return connection.execute(
                text(
                    """
                    UPDATE public.topics
                    SET name = COALESCE(CAST(:name AS text), name),
                        parent_id = CASE WHEN :moving
                                         THEN CAST(:parent_id AS integer)
                                         ELSE parent_id END
                    WHERE id = :topic_id AND user_id = :user_id
                    RETURNING id, parent_id, name, created_at
                    """
                ),
                {
                    "name": body.name,
                    "moving": moving,
                    "parent_id": body.parent_id,
                    "topic_id": topic_id,
                    "user_id": user_id,
                },
            ).mappings().one()
    except IntegrityError as error:
        raise _name_conflict(error)


@router.delete("/topics/{topic_id}", status_code=204)
def delete_topic(topic_id: Annotated[int, Path(gt=0)], user_id: UserId):
    # Subfolders and document links go with it (ON DELETE CASCADE); the
    # documents themselves are untouched.
    with engine.begin() as connection:
        lock_topic_structure(connection, user_id)

        deleted = connection.execute(
            text(
                "DELETE FROM public.topics "
                "WHERE id = :topic_id AND user_id = :user_id RETURNING id"
            ),
            {"topic_id": topic_id, "user_id": user_id},
        ).first()

    if deleted is None:
        raise HTTPException(status_code=404, detail="Folder not found")

    return Response(status_code=204)
