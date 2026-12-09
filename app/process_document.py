# process_document.py
#
# The `process_document` background job: PDF -> text per page -> token chunks
# -> embeddings -> rows in document_chunks. It reuses the V1 extraction code
# and replaces the V1 word chunking with token windows (700 / 70).
#
# Idempotent: all writes happen in ONE final transaction that first deletes
# the document's chunks. Running the job twice, or after a crash, leaves the
# same result and never a half-written document.

import logging
import os
import tempfile
from pathlib import Path
from typing import NamedTuple

from openai import OpenAI
from sqlalchemy import text

from app import jobs, storage
from app.chunk_document import (
    TOKEN_CHUNK_OVERLAP,
    TOKEN_CHUNK_SIZE,
    create_token_chunks,
)
from app.database import engine
from app.extract_document import extract_document

logger = logging.getLogger(__name__)

EMBEDDING_BATCH_SIZE = 50
EMBEDDING_DIMENSIONS = 1536

NO_TEXT_MESSAGE = (
    "No text could be extracted from the PDF. "
    "Scanned documents are not supported."
)
UNREADABLE_MESSAGE = "The PDF could not be read. It may be corrupt or protected."


class Embeddings(NamedTuple):
    vectors: list[list[float]]
    model: str
    tokens: int


def embed_texts(texts: list[str]) -> Embeddings:
    """Embed texts in batches. No database connection is open meanwhile."""
    api_key = os.environ.get("OPENAI_API_KEY")
    model = os.environ.get("OPENAI_EMBEDDING_MODEL")

    if not api_key or not model:
        logger.error("OpenAI is not configured")
        raise jobs.PermanentJobError(jobs.GENERIC_FAILURE)

    vectors, tokens, used_model = [], 0, model

    with OpenAI(api_key=api_key, timeout=60.0) as client:
        for start in range(0, len(texts), EMBEDDING_BATCH_SIZE):
            response = client.embeddings.create(
                model=model, input=texts[start:start + EMBEDDING_BATCH_SIZE]
            )
            ordered = sorted(response.data, key=lambda item: item.index)
            vectors.extend(item.embedding for item in ordered)
            tokens += response.usage.total_tokens
            used_model = response.model

    return Embeddings(vectors, used_model, tokens)


def _read_pdf(storage_path: str) -> dict:
    with tempfile.TemporaryDirectory() as directory:
        pdf_path = Path(directory) / "document.pdf"
        storage.download(storage_path, pdf_path)  # a failure is retried

        try:
            return extract_document(pdf_path)
        except Exception:
            # Parsing is deterministic: running it again cannot help.
            logger.info("PDF extraction failed")
            raise jobs.PermanentJobError(UNREADABLE_MESSAGE) from None


def process_document(job: jobs.Job) -> None:
    with engine.connect() as connection:
        document = connection.execute(
            text(
                """
                SELECT storage_path, deleted_at
                FROM public.documents
                WHERE id = :document_id AND user_id = :user_id
                """
            ),
            {"document_id": job.document_id, "user_id": job.user_id},
        ).one_or_none()

    if document is None or document.deleted_at is not None:
        raise jobs.PermanentJobError("The document no longer exists.")

    if not document.storage_path:
        raise jobs.PermanentJobError(jobs.GENERIC_FAILURE)

    extracted = _read_pdf(document.storage_path)
    chunks = create_token_chunks(extracted["pages"])

    if not chunks:
        raise jobs.PermanentJobError(NO_TEXT_MESSAGE)

    embedded = embed_texts([chunk["text"] for chunk in chunks])

    if (
        len(embedded.vectors) != len(chunks)
        or any(len(vector) != EMBEDDING_DIMENSIONS for vector in embedded.vectors)
    ):
        raise jobs.PermanentJobError(jobs.GENERIC_FAILURE)

    rows = [
        {
            "document_id": job.document_id,
            "chunk_number": chunk["chunk_number"],
            "page_numbers": chunk["page_numbers"],
            "content": chunk["text"],
            "embedding": str(vector),
            "token_count": chunk["token_count"],
        }
        for chunk, vector in zip(chunks, embedded.vectors)
    ]

    with engine.begin() as connection:
        # Lock the row: a concurrent DELETE of the document waits for us (or
        # we find it already deleted and write nothing).
        current = connection.execute(
            text(
                """
                SELECT deleted_at FROM public.documents
                WHERE id = :document_id AND user_id = :user_id
                FOR UPDATE
                """
            ),
            {"document_id": job.document_id, "user_id": job.user_id},
        ).one()

        if current.deleted_at is not None:
            raise jobs.PermanentJobError("The document no longer exists.")

        connection.execute(
            text("DELETE FROM public.document_chunks WHERE document_id = :id"),
            {"id": job.document_id},
        )
        connection.execute(
            text(
                """
                INSERT INTO public.document_chunks
                    (document_id, chunk_number, page_numbers, content,
                     embedding, token_count)
                VALUES
                    (:document_id, :chunk_number, :page_numbers, :content,
                     CAST(:embedding AS extensions.vector), :token_count)
                """
            ),
            rows,
        )
        connection.execute(
            text(
                """
                UPDATE public.documents
                SET status = 'ready', error_message = NULL,
                    page_count = :page_count,
                    chunk_size = :chunk_size, chunk_overlap = :overlap,
                    embedding_model = :model,
                    embedding_dimensions = :dimensions
                WHERE id = :document_id AND user_id = :user_id
                """
            ),
            {
                "page_count": extracted["page_count"],
                "chunk_size": TOKEN_CHUNK_SIZE,
                "overlap": TOKEN_CHUNK_OVERLAP,
                "model": embedded.model,
                "dimensions": EMBEDDING_DIMENSIONS,
                "document_id": job.document_id,
                "user_id": job.user_id,
            },
        )
        connection.execute(
            text(
                "UPDATE public.jobs SET tokens_in = :tokens "
                "WHERE id = :id AND attempts = :attempt"
            ),
            {"tokens": embedded.tokens, "id": job.id, "attempt": job.attempt},
        )

        # Last statement: if another run owns the job now, this raises and
        # the whole transaction (chunks included) rolls back.
        jobs.succeed(connection, job)


jobs.HANDLERS["process_document"] = process_document
