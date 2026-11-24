# documents.py
#
# The user's library: upload a PDF, list and rename documents, open the file,
# delete (logically), and link documents to folders. Every query filters by
# the user_id of the token; another user's document answers 404.

import hashlib
import logging
import os
import re
from datetime import datetime
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Path,
    Request,
    Response,
    UploadFile,
)
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app import jobs, storage
from app import process_document  # noqa: F401  (registers the job handler)
from app.auth import get_current_user_id
from app.chunk_document import TOKEN_CHUNK_OVERLAP, TOKEN_CHUNK_SIZE
from app.database import engine
from app.db_errors import violated_constraint
from app.topics import require_topic

logger = logging.getLogger(__name__)

router = APIRouter()

MAX_UPLOAD_BYTES = 50 * 1024 * 1024  # the Supabase free plan limit per file
MAX_FILENAME_LENGTH = 255
DEFAULT_EMBEDDING_MODEL = "text-embedding-3-small"
SHA256_KEY = "documents_user_sha256_live_key"

UserId = Annotated[UUID, Depends(get_current_user_id)]
DocumentId = Annotated[int, Path(gt=0)]

_CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f]")


def clean_filename(raw: str | None) -> str:
    """A display name from whatever the client sent: no directories, no
    control characters. It is only a label: the storage path never uses it."""
    name = (raw or "").replace("\\", "/").split("/")[-1]
    name = _CONTROL_CHARACTERS.sub("", name).strip()

    return name[:MAX_FILENAME_LENGTH] or "document.pdf"


class DocumentRead(BaseModel):
    id: int
    filename: str
    status: str
    error_message: str | None
    page_count: int | None
    chunk_count: int
    question_count: int
    topic_ids: list[int]
    created_at: datetime


class DocumentRename(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    filename: str = Field(min_length=1, max_length=MAX_FILENAME_LENGTH)

    @field_validator("filename")
    @classmethod
    def no_control_characters(cls, value: str) -> str:
        if _CONTROL_CHARACTERS.search(value) or "/" in value or "\\" in value:
            raise ValueError("The name cannot contain slashes or control characters.")

        return value


class FileLink(BaseModel):
    url: str
    expires_in: int


_SELECT_DOCUMENTS = """
    SELECT d.id, d.filename, d.status, d.error_message, d.page_count,
           d.created_at,
           (SELECT count(*) FROM public.document_chunks c
             WHERE c.document_id = d.id) AS chunk_count,
           (SELECT count(*) FROM public.questions q
             WHERE q.document_id = d.id AND q.user_id = d.user_id
               AND q.is_active) AS question_count,
           COALESCE(
               (SELECT array_agg(dt.topic_id ORDER BY dt.topic_id)
                  FROM public.document_topics dt
                 WHERE dt.document_id = d.id AND dt.user_id = d.user_id),
               '{{}}') AS topic_ids
    FROM public.documents d
    WHERE d.user_id = :user_id AND d.deleted_at IS NULL {extra}
    ORDER BY d.created_at DESC, d.id DESC
"""


def select_documents(connection, user_id: UUID, extra: str = "", **params):
    return connection.execute(
        text(_SELECT_DOCUMENTS.format(extra=extra)),
        {"user_id": user_id, **params},
    ).mappings().all()


def read_document(connection, user_id: UUID, document_id: int):
    rows = select_documents(
        connection, user_id, "AND d.id = :document_id", document_id=document_id
    )

    if not rows:
        raise HTTPException(status_code=404, detail="Document not found")

    return rows[0]


def require_document(connection, user_id: UUID, document_id: int) -> None:
    read_document(connection, user_id, document_id)


def _file_size_or_413(request: Request) -> None:
    # Cheap early rejection. The real size is checked again after parsing;
    # a reverse proxy should also cap the request body in production.
    declared = request.headers.get("content-length")

    if declared and declared.isdigit() and int(declared) > MAX_UPLOAD_BYTES + 65536:
        raise HTTPException(status_code=413, detail="The file is too large")


def _hash_and_check(upload: UploadFile) -> str:
    """SHA-256 of the file; 413 if too big, 422 if it is not a PDF."""
    if upload.size is not None and upload.size > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="The file is too large")

    file = upload.file
    file.seek(0)

    if file.read(5) != b"%PDF-":
        raise HTTPException(status_code=422, detail="The file is not a PDF")

    file.seek(0)
    digest, total = hashlib.sha256(), 0

    while block := file.read(1024 * 1024):
        total += len(block)
        digest.update(block)

    if total > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="The file is too large")

    return digest.hexdigest()


@router.post("/documents", response_model=DocumentRead, status_code=202)
def upload_document(
    file: UploadFile,
    user_id: UserId,
    request: Request,
    background_tasks: BackgroundTasks,
):
    _file_size_or_413(request)
    sha256 = _hash_and_check(file)
    storage_path = f"{user_id}/{uuid4()}.pdf"

    try:
        with engine.begin() as connection:
            document_id = connection.execute(
                text(
                    """
                    INSERT INTO public.documents
                        (user_id, filename, file_sha256, chunking_method,
                         chunk_size, chunk_overlap, embedding_model,
                         embedding_dimensions, storage_path)
                    VALUES
                        (:user_id, :filename, :sha256, 'token_window',
                         :chunk_size, :overlap, :model, 1536, :storage_path)
                    RETURNING id
                    """
                ),
                {
                    "user_id": user_id,
                    "filename": clean_filename(file.filename),
                    "sha256": sha256,
                    "chunk_size": TOKEN_CHUNK_SIZE,
                    "overlap": TOKEN_CHUNK_OVERLAP,
                    "model": os.environ.get(
                        "OPENAI_EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL
                    ),
                    "storage_path": storage_path,
                },
            ).scalar_one()
            job_id = jobs.enqueue(
                connection, user_id, "process_document", document_id
            )
    except IntegrityError as error:
        if violated_constraint(error) == SHA256_KEY:
            raise HTTPException(
                status_code=409, detail="You already uploaded this document"
            )

        raise

    try:
        storage.upload(storage_path, file.file)
    except storage.StorageError:
        # Nothing was processed yet: remove both rows so the user can simply
        # try again (a failed document would block the same PDF).
        with engine.begin() as connection:
            connection.execute(
                text("DELETE FROM public.jobs WHERE id = :id"), {"id": job_id}
            )
            connection.execute(
                text("DELETE FROM public.documents WHERE id = :id"),
                {"id": document_id},
            )

        raise HTTPException(
            status_code=502, detail="The file could not be stored. Try again."
        )

    background_tasks.add_task(jobs.run_job, job_id)

    with engine.connect() as connection:
        return read_document(connection, user_id, document_id)


@router.get("/documents", response_model=list[DocumentRead])
def list_documents(user_id: UserId):
    with engine.connect() as connection:
        return select_documents(connection, user_id)


@router.get("/documents/{document_id}", response_model=DocumentRead)
def get_document(document_id: DocumentId, user_id: UserId):
    with engine.connect() as connection:
        return read_document(connection, user_id, document_id)


@router.patch("/documents/{document_id}", response_model=DocumentRead)
def rename_document(
    document_id: DocumentId, body: DocumentRename, user_id: UserId
):
    with engine.begin() as connection:
        updated = connection.execute(
            text(
                """
                UPDATE public.documents SET filename = :filename
                WHERE id = :document_id AND user_id = :user_id
                  AND deleted_at IS NULL
                """
            ),
            {
                "filename": body.filename,
                "document_id": document_id,
                "user_id": user_id,
            },
        ).rowcount

        if updated != 1:
            raise HTTPException(status_code=404, detail="Document not found")

        return read_document(connection, user_id, document_id)


@router.get("/documents/{document_id}/file", response_model=FileLink)
def get_document_file(document_id: DocumentId, user_id: UserId):
    with engine.connect() as connection:
        row = connection.execute(
            text(
                """
                SELECT storage_path FROM public.documents
                WHERE id = :document_id AND user_id = :user_id
                  AND deleted_at IS NULL
                """
            ),
            {"document_id": document_id, "user_id": user_id},
        ).one_or_none()

    if row is None or not row.storage_path:
        raise HTTPException(status_code=404, detail="Document not found")

    try:
        url = storage.signed_url(row.storage_path, expires_in=300)
    except storage.StorageError:
        raise HTTPException(status_code=502, detail="The file is unavailable")

    return FileLink(url=url, expires_in=300)


@router.delete("/documents/{document_id}", status_code=204)
def delete_document(document_id: DocumentId, user_id: UserId):
    """Logical delete that keeps the user's history.

    Removed: the PDF, the chunks and their embeddings, and every question that
    never appeared in a test. Kept, deactivated and without embedding: the
    questions that did appear, with their tests and statistics.
    """
    with engine.begin() as connection:
        found = connection.execute(
            text(
                """
                SELECT storage_path FROM public.documents
                WHERE id = :document_id AND user_id = :user_id
                  AND deleted_at IS NULL
                FOR UPDATE
                """
            ),
            {"document_id": document_id, "user_id": user_id},
        ).one_or_none()

        if found is None:
            raise HTTPException(status_code=404, detail="Document not found")

        params = {"document_id": document_id, "user_id": user_id}

        # Options and sources go with their question (ON DELETE CASCADE).
        connection.execute(
            text(
                """
                DELETE FROM public.questions q
                WHERE q.document_id = :document_id AND q.user_id = :user_id
                  AND NOT EXISTS (
                      SELECT 1 FROM public.practice_questions pq
                      WHERE pq.question_id = q.id AND pq.user_id = q.user_id)
                """
            ),
            params,
        )
        connection.execute(
            text(
                """
                UPDATE public.questions SET is_active = false, embedding = NULL
                WHERE document_id = :document_id AND user_id = :user_id
                """
            ),
            params,
        )
        connection.execute(
            text("DELETE FROM public.document_chunks "
                 "WHERE document_id = :document_id"),
            params,
        )
        connection.execute(
            text("DELETE FROM public.document_topics "
                 "WHERE document_id = :document_id AND user_id = :user_id"),
            params,
        )
        connection.execute(
            text(
                """
                UPDATE public.documents SET deleted_at = now()
                WHERE id = :document_id AND user_id = :user_id
                """
            ),
            params,
        )

    # The database is already consistent. If Storage fails now, storage_path
    # stays set and purge_deleted_files() retries on the next watchdog pass.
    purge_deleted_files(document_id)

    return Response(status_code=204)


def purge_deleted_files(document_id: int | None = None) -> None:
    """Delete from Storage the PDFs of deleted documents, then forget their
    path. Safe to repeat: a missing file counts as deleted."""
    with engine.connect() as connection:
        pending = connection.execute(
            text(
                """
                SELECT id, storage_path FROM public.documents
                WHERE deleted_at IS NOT NULL AND storage_path IS NOT NULL
                  AND (CAST(:document_id AS integer) IS NULL
                       OR id = CAST(:document_id AS integer))
                """
            ),
            {"document_id": document_id},
        ).all()

    for row in pending:
        try:
            storage.delete(row.storage_path)
        except storage.StorageError:
            logger.warning("Could not delete the file of document %s", row.id)
            continue

        with engine.begin() as connection:
            connection.execute(
                text("UPDATE public.documents SET storage_path = NULL "
                     "WHERE id = :id"),
                {"id": row.id},
            )


jobs.MAINTENANCE_TASKS.append(purge_deleted_files)


@router.get(
    "/topics/{topic_id}/documents", response_model=list[DocumentRead]
)
def list_topic_documents(
    topic_id: Annotated[int, Path(gt=0)],
    user_id: UserId,
    recursive: bool = False,
):
    with engine.connect() as connection:
        require_topic(connection, user_id, topic_id)

        return select_documents(
            connection,
            user_id,
            """AND d.id IN (
                   SELECT dt.document_id FROM public.document_topics dt
                   WHERE dt.user_id = :user_id AND dt.topic_id IN (
                       WITH RECURSIVE tree AS (
                           SELECT id FROM public.topics
                           WHERE id = :topic_id AND user_id = :user_id
                           UNION ALL
                           SELECT c.id FROM public.topics c
                           JOIN tree ON c.parent_id = tree.id
                           WHERE c.user_id = :user_id AND :recursive
                       )
                       SELECT id FROM tree))""",
            topic_id=topic_id,
            recursive=recursive,
        )


@router.put("/topics/{topic_id}/documents/{document_id}", status_code=204)
def link_document(
    topic_id: Annotated[int, Path(gt=0)], document_id: DocumentId, user_id: UserId
):
    try:
        with engine.begin() as connection:
            require_topic(connection, user_id, topic_id)
            require_document(connection, user_id, document_id)
            connection.execute(
                text(
                    """
                    INSERT INTO public.document_topics
                        (user_id, document_id, topic_id)
                    VALUES (:user_id, :document_id, :topic_id)
                    ON CONFLICT (document_id, topic_id) DO NOTHING
                    """
                ),
                {
                    "user_id": user_id,
                    "document_id": document_id,
                    "topic_id": topic_id,
                },
            )
    except IntegrityError:
        # The folder or the document was deleted between the check and the
        # insert; the composite foreign keys caught it.
        raise HTTPException(status_code=404, detail="Folder or document not found")

    return Response(status_code=204)


@router.delete("/topics/{topic_id}/documents/{document_id}", status_code=204)
def unlink_document(
    topic_id: Annotated[int, Path(gt=0)], document_id: DocumentId, user_id: UserId
):
    with engine.begin() as connection:
        require_topic(connection, user_id, topic_id)
        require_document(connection, user_id, document_id)
        connection.execute(
            text(
                """
                DELETE FROM public.document_topics
                WHERE user_id = :user_id AND document_id = :document_id
                  AND topic_id = :topic_id
                """
            ),
            {
                "user_id": user_id,
                "document_id": document_id,
                "topic_id": topic_id,
            },
        )

    return Response(status_code=204)
