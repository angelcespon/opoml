# jobs.py
#
# Background jobs stored in the `jobs` table. FastAPI's BackgroundTasks only
# runs a function after the response; it does not survive a restart. The table
# plus a watchdog gives the missing guarantees:
#
#   * claim():     only one process can take a queued job (atomic UPDATE).
#   * heartbeat:   a running job refreshes heartbeat_at every 30 s.
#   * watchdog:    jobs that stopped beating (or never started) are re-run,
#                  up to max_attempts, and then marked failed.
#   * attempt token: `attempts` is incremented at every claim. Every later
#                  write of a run carries its own attempt number, so a stale
#                  process (one the watchdog already replaced) cannot touch
#                  the job any more.

import asyncio
import logging
import threading
from datetime import date
from typing import Callable, NamedTuple
from uuid import UUID

from sqlalchemy import text

from app import usage
from app.database import engine

logger = logging.getLogger(__name__)

HEARTBEAT_INTERVAL = 30  # seconds between heartbeats of a running job
STALE_AFTER = 300  # seconds without heartbeat (or queued) before recovery
WATCHDOG_INTERVAL = 60  # seconds between watchdog passes
WATCHDOG_ENABLED = True  # tests switch it off so the app never touches a database

GENERIC_FAILURE = "Processing failed. Please try again."
PRACTICE_FAILURE = "The test could not be generated. Please try again."


class Job(NamedTuple):
    id: int
    user_id: UUID
    kind: str
    document_id: int | None
    attempt: int  # the token of this run
    practice_id: int | None = None


class PermanentJobError(Exception):
    """The job cannot succeed however many times it runs (e.g. a PDF without
    text). `message` is stored as the document's error_message, so it must be
    safe to show to the user: no document content."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class JobSupersededError(Exception):
    """This run no longer owns the job: the watchdog gave it to another run."""


# kind -> handler(job). A handler does the work and finishes the job by
# calling succeed() inside its own final transaction.
HANDLERS: dict[str, Callable[[Job], None]] = {}


def enqueue(
    connection,
    user_id: UUID,
    kind: str,
    document_id: int | None = None,
    practice_id: int | None = None,
    reserved_count: int = 0,
    reservation_day: date | None = None,
) -> int:
    """Insert a queued job inside the caller's transaction.

    With a reservation_day the job holds `reserved_count` questions of that
    day's limit until it ends (see app/usage.py).
    """
    return connection.execute(
        text(
            """
            INSERT INTO public.jobs
                (user_id, kind, document_id, practice_id,
                 reserved_count, reservation_day, reservation_status)
            VALUES
                (:user_id, :kind, :document_id, :practice_id,
                 :reserved_count, :reservation_day, :reservation_status)
            RETURNING id
            """
        ),
        {
            "user_id": user_id,
            "kind": kind,
            "document_id": document_id,
            "practice_id": practice_id,
            "reserved_count": reserved_count,
            "reservation_day": reservation_day,
            "reservation_status": "none" if reservation_day is None else "held",
        },
    ).scalar_one()


def claim(job_id: int) -> Job | None:
    """Take a queued job. Exactly one of several concurrent callers wins."""
    with engine.begin() as connection:
        row = connection.execute(
            text(
                """
                UPDATE public.jobs
                SET status = 'running',
                    attempts = attempts + 1,
                    started_at = COALESCE(started_at, now()),
                    heartbeat_at = now()
                WHERE id = :job_id AND status = 'queued'
                RETURNING id, user_id, kind, document_id, attempts,
                          practice_id
                """
            ),
            {"job_id": job_id},
        ).one_or_none()

    return Job(*row) if row is not None else None


def heartbeat(job: Job) -> bool:
    """False if this run no longer owns the job."""
    with engine.begin() as connection:
        updated = connection.execute(
            text(
                """
                UPDATE public.jobs SET heartbeat_at = now()
                WHERE id = :id AND status = 'running' AND attempts = :attempt
                """
            ),
            {"id": job.id, "attempt": job.attempt},
        ).rowcount

    return updated == 1


def closed_by_this_run(job: Job) -> bool:
    """True if this very attempt already finished the job. Only the handler of
    a run sets `succeeded`, and only under its own attempt number."""
    with engine.connect() as connection:
        closed = connection.execute(
            text(
                """
                SELECT 1 FROM public.jobs
                WHERE id = :id AND status = 'succeeded' AND attempts = :attempt
                """
            ),
            {"id": job.id, "attempt": job.attempt},
        ).first()

    return closed is not None


def require_ownership(connection, job: Job) -> None:
    """Lock the job row for the caller's transaction, or raise
    JobSupersededError if another run owns the job now."""
    owned = connection.execute(
        text(
            """
            SELECT 1 FROM public.jobs
            WHERE id = :id AND status = 'running' AND attempts = :attempt
            FOR UPDATE
            """
        ),
        {"id": job.id, "attempt": job.attempt},
    ).first()

    if owned is None:
        raise JobSupersededError


def succeed(connection, job: Job) -> None:
    """Close the job as succeeded, in the caller's transaction.

    Raises JobSupersededError (so the caller's transaction rolls back and
    nothing it wrote stays) if another run owns the job now.
    """
    updated = connection.execute(
        text(
            """
            UPDATE public.jobs
            SET status = 'succeeded', finished_at = now(), error = NULL
            WHERE id = :id AND status = 'running' AND attempts = :attempt
            """
        ),
        {"id": job.id, "attempt": job.attempt},
    ).rowcount

    if updated != 1:
        raise JobSupersededError


def _mark_target_failed(connection, job_row, message: str) -> None:
    """Close what the job was building after its last failure.

    A document is `failed`. A test with questions already saved is `ready`
    (partial); without any it is `failed`, always with the same generic text,
    so no detail of the AI provider reaches the user. The reservation of the
    daily limit is settled: only the saved questions count.
    """
    if job_row.kind == "generate_questions":
        connection.execute(
            text(
                """
                UPDATE public.practices p
                SET status = CASE WHEN q.saved > 0 THEN 'ready'
                                  ELSE 'failed' END,
                    error_message = CASE WHEN q.saved > 0 THEN NULL
                                         ELSE :message END
                FROM (SELECT count(*) AS saved
                      FROM public.practice_questions
                      WHERE practice_id = :practice_id
                        AND user_id = :user_id) q
                WHERE p.id = :practice_id AND p.user_id = :user_id
                  AND p.status = 'generating'
                """
            ),
            {
                "message": PRACTICE_FAILURE,
                "practice_id": job_row.practice_id,
                "user_id": job_row.user_id,
            },
        )
        usage.close_reservation(connection, job_row.id)
    elif job_row.kind == "process_document":
        connection.execute(
            text(
                """
                UPDATE public.documents
                SET status = 'failed', error_message = :message
                WHERE id = :document_id AND user_id = :user_id
                  AND status = 'processing'
                """
            ),
            {
                "message": message,
                "document_id": job_row.document_id,
                "user_id": job_row.user_id,
            },
        )


def fail(job: Job, error: str, document_message: str, retry: bool) -> str | None:
    """Record a failed run. Returns the job's new status, or None if this run
    no longer owns the job.

    With `retry` and attempts left the job goes back to `queued` (the watchdog
    picks it up); otherwise it is `failed` and its document is marked failed.
    """
    with engine.begin() as connection:
        row = connection.execute(
            text(
                """
                UPDATE public.jobs
                SET status = CASE WHEN :retry AND attempts < max_attempts
                                  THEN 'queued' ELSE 'failed' END,
                    finished_at = CASE WHEN :retry AND attempts < max_attempts
                                       THEN NULL ELSE now() END,
                    heartbeat_at = NULL,
                    error = :error
                WHERE id = :id AND status = 'running' AND attempts = :attempt
                RETURNING id, status, kind, document_id, practice_id, user_id
                """
            ),
            {
                "retry": retry,
                "error": error,
                "id": job.id,
                "attempt": job.attempt,
            },
        ).one_or_none()

        if row is None:
            return None

        if row.status == "failed":
            _mark_target_failed(connection, row, document_message)

    return row.status


class _Heartbeat:
    """Refreshes heartbeat_at from a side thread while the handler works."""

    def __init__(self, job: Job):
        self.job = job
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc_info):
        self._stop.set()
        self._thread.join(timeout=5)

    def _run(self):
        while not self._stop.wait(HEARTBEAT_INTERVAL):
            try:
                if not heartbeat(self.job):
                    # A beat can arrive while the handler is closing the job:
                    # it is not running any more, but nobody took it.
                    if not closed_by_this_run(self.job):
                        logger.warning(
                            "Job %s lost to another run", self.job.id
                        )
                    return
            except Exception:
                # A database hiccup: keep trying on the next tick.
                logger.warning("Heartbeat of job %s failed", self.job.id)


def run_job(job_id: int) -> None:
    """Claim and execute one job. Safe to call twice for the same job."""
    job = claim(job_id)

    if job is None:
        return  # someone else has it, or it is already finished

    handler = HANDLERS.get(job.kind)

    try:
        if handler is None:
            raise PermanentJobError(GENERIC_FAILURE)

        with _Heartbeat(job):
            handler(job)
    except JobSupersededError:
        logger.warning("Job %s was taken over by another run", job.id)
    except PermanentJobError as error:
        fail(job, error.message, error.message, retry=False)
    except Exception as error:
        # Only the class name is stored and logged: messages and tracebacks
        # could quote document text.
        logger.error("Job %s failed: %s", job.id, type(error).__name__)
        fail(job, type(error).__name__, GENERIC_FAILURE, retry=True)


def launch(job_id: int) -> None:
    """Run a job in its own thread (used by the watchdog)."""
    threading.Thread(target=run_job, args=(job_id,), daemon=True).start()


def recover_stuck_jobs() -> list[int]:
    """Find abandoned jobs; returns the ids that must be run again.

    Abandoned = `running` without a heartbeat for STALE_AFTER seconds, or
    `queued` and created more than STALE_AFTER seconds ago. FOR UPDATE SKIP
    LOCKED lets several servers run the watchdog without handling the same
    job twice.
    """
    to_run = []

    with engine.begin() as connection:
        rows = connection.execute(
            text(
                """
                SELECT id, user_id, kind, document_id, practice_id, status,
                       attempts, max_attempts
                FROM public.jobs
                WHERE (status = 'running'
                       AND heartbeat_at < now() - make_interval(secs => :stale))
                   OR (status = 'queued'
                       AND created_at < now() - make_interval(secs => :stale))
                FOR UPDATE SKIP LOCKED
                """
            ),
            {"stale": STALE_AFTER},
        ).all()

        for row in rows:
            if row.attempts >= row.max_attempts:
                connection.execute(
                    text(
                        """
                        UPDATE public.jobs
                        SET status = 'failed', finished_at = now(),
                            heartbeat_at = NULL,
                            error = 'Abandoned: attempts exhausted'
                        WHERE id = :id
                        """
                    ),
                    {"id": row.id},
                )
                _mark_target_failed(connection, row, GENERIC_FAILURE)
                continue

            if row.status == "running":
                connection.execute(
                    text(
                        "UPDATE public.jobs SET status = 'queued', "
                        "heartbeat_at = NULL WHERE id = :id"
                    ),
                    {"id": row.id},
                )

            to_run.append(row.id)

    return to_run


# Extra work for every watchdog pass (e.g. retrying failed Storage deletions).
MAINTENANCE_TASKS: list[Callable[[], None]] = []


def recover_and_launch() -> None:
    for job_id in recover_stuck_jobs():
        launch(job_id)

    for task in MAINTENANCE_TASKS:
        try:
            task()
        except Exception:
            logger.exception("Maintenance task %s failed", task.__name__)


async def watchdog_loop() -> None:
    """Runs when the server starts and then every WATCHDOG_INTERVAL seconds."""
    while True:
        try:
            await asyncio.to_thread(recover_and_launch)
        except Exception:
            logger.exception("Watchdog pass failed")

        await asyncio.sleep(WATCHDOG_INTERVAL)
