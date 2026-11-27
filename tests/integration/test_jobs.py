"""J1-J12: background jobs (app/jobs.py) against the local opoml_test database."""

import asyncio
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from v2_support import Builder

from app import jobs
from app.db_errors import violated_constraint


@pytest.fixture
def db(v2_schema, monkeypatch):
    monkeypatch.setattr("app.jobs.engine", v2_schema)

    yield v2_schema

    with v2_schema.begin() as connection:
        connection.execute(text("TRUNCATE auth.users CASCADE"))


def make_job(db):
    """A user, a document still `processing`, and its queued job."""
    with db.begin() as connection:
        builder = Builder(connection)
        user = builder.user()
        document = builder.document(user, status="processing", page_count=None)
        job_id = jobs.enqueue(connection, user, "process_document", document)

    return SimpleNamespace(id=job_id, user=user, document=document)


def row(db, job_id):
    with db.connect() as connection:
        return connection.execute(
            text("SELECT * FROM public.jobs WHERE id = :id"), {"id": job_id}
        ).mappings().one()


def document_row(db, document_id):
    with db.connect() as connection:
        return connection.execute(
            text("SELECT status, error_message FROM public.documents "
                 "WHERE id = :id"),
            {"id": document_id},
        ).mappings().one()


def age(db, job_id, column, seconds=600):
    with db.begin() as connection:
        connection.execute(
            text(f"UPDATE public.jobs SET {column} = "
                 "now() - make_interval(secs => :s) WHERE id = :id"),
            {"s": seconds, "id": job_id},
        )


def set_attempts(db, job_id, attempts):
    with db.begin() as connection:
        connection.execute(
            text("UPDATE public.jobs SET attempts = :a WHERE id = :id"),
            {"a": attempts, "id": job_id},
        )


def succeed_handler(job):
    from app import jobs as jobs_module

    with jobs_module.engine.begin() as connection:
        jobs_module.succeed(connection, job)


def test_j1_enqueue_creates_a_queued_job(db):
    job = make_job(db)

    stored = row(db, job.id)

    assert stored["status"] == "queued"
    assert stored["attempts"] == 0
    assert stored["kind"] == "process_document"
    assert stored["document_id"] == job.document


def test_j1_the_target_check_rejects_wrong_targets(db):
    with db.begin() as connection:
        builder = Builder(connection)
        user = builder.user()
        document = builder.document(user, status="processing", page_count=None)

    with pytest.raises(IntegrityError) as without_document:
        with db.begin() as connection:
            jobs.enqueue(connection, user, "process_document", None)

    with pytest.raises(IntegrityError) as with_document:
        with db.begin() as connection:
            jobs.enqueue(connection, user, "generate_questions", document)

    assert violated_constraint(without_document.value) == "jobs_target_check"
    assert violated_constraint(with_document.value) == "jobs_target_check"


def test_j2_claim_works_once_even_with_concurrent_callers(db):
    job = make_job(db)
    barrier = threading.Barrier(8)

    def contender(_):
        barrier.wait()
        return jobs.claim(job.id)

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(contender, range(8)))

    winners = [result for result in results if result is not None]
    assert len(winners) == 1
    assert winners[0].attempt == 1
    stored = row(db, job.id)
    assert stored["status"] == "running"
    assert stored["attempts"] == 1
    assert stored["heartbeat_at"] is not None
    assert stored["started_at"] is not None


def test_j2_a_job_that_is_not_queued_cannot_be_claimed(db):
    job = make_job(db)
    claimed = jobs.claim(job.id)

    assert claimed is not None
    assert jobs.claim(job.id) is None
    assert jobs.claim(999999) is None


def test_j3_succeed_closes_the_job_once(db):
    job = make_job(db)
    claimed = jobs.claim(job.id)

    with db.begin() as connection:
        jobs.succeed(connection, claimed)

    stored = row(db, job.id)
    assert stored["status"] == "succeeded"
    assert stored["finished_at"] is not None

    with pytest.raises(jobs.JobSupersededError):
        with db.begin() as connection:
            jobs.succeed(connection, claimed)

    assert row(db, job.id)["status"] == "succeeded"


def test_j4_recovery_requeues_only_running_jobs_without_heartbeat(db):
    stuck, alive = make_job(db), make_job(db)
    jobs.claim(stuck.id)
    jobs.claim(alive.id)
    age(db, stuck.id, "heartbeat_at")  # 10 minutes without a heartbeat

    to_run = jobs.recover_stuck_jobs()

    assert to_run == [stuck.id]
    assert row(db, stuck.id)["status"] == "queued"
    assert row(db, stuck.id)["heartbeat_at"] is None
    assert row(db, alive.id)["status"] == "running"


def test_j5_old_queued_jobs_are_relaunched_but_recent_ones_are_not(db):
    old, recent = make_job(db), make_job(db)
    age(db, old.id, "created_at")

    to_run = jobs.recover_stuck_jobs()

    assert to_run == [old.id]
    assert row(db, old.id)["status"] == "queued"
    assert row(db, recent.id)["status"] == "queued"


def test_j6_exhausted_jobs_fail_and_fail_their_document(db):
    running, queued = make_job(db), make_job(db)
    jobs.claim(running.id)
    age(db, running.id, "heartbeat_at")
    set_attempts(db, running.id, 3)
    age(db, queued.id, "created_at")
    set_attempts(db, queued.id, 3)

    to_run = jobs.recover_stuck_jobs()

    assert to_run == []
    for job in (running, queued):
        stored = row(db, job.id)
        assert stored["status"] == "failed"
        assert stored["finished_at"] is not None
        document = document_row(db, job.document)
        assert document["status"] == "failed"
        assert document["error_message"] == jobs.GENERIC_FAILURE


def test_j7_a_replaced_run_cannot_touch_the_job_any_more(db):
    job = make_job(db)
    first_run = jobs.claim(job.id)
    age(db, job.id, "heartbeat_at")
    assert jobs.recover_stuck_jobs() == [job.id]
    second_run = jobs.claim(job.id)

    assert (first_run.attempt, second_run.attempt) == (1, 2)
    assert jobs.heartbeat(first_run) is False
    assert jobs.heartbeat(second_run) is True
    assert jobs.fail(first_run, "x", "x", retry=False) is None
    with pytest.raises(jobs.JobSupersededError):
        with db.begin() as connection:
            jobs.succeed(connection, first_run)

    stored = row(db, job.id)
    assert (stored["status"], stored["attempts"]) == ("running", 2)


def test_j8_the_heartbeat_ticks_while_the_handler_works_and_then_stops(
    db, monkeypatch
):
    monkeypatch.setattr(jobs, "HEARTBEAT_INTERVAL", 0.05)
    job = make_job(db)
    seen = {}

    def slow_handler(claimed):
        seen["before"] = row(db, job.id)["heartbeat_at"]
        time.sleep(0.4)
        seen["during"] = row(db, job.id)["heartbeat_at"]
        succeed_handler(claimed)

    monkeypatch.setitem(jobs.HANDLERS, "process_document", slow_handler)
    threads_before = threading.active_count()

    jobs.run_job(job.id)

    assert seen["during"] > seen["before"]
    assert threading.active_count() == threads_before
    last = row(db, job.id)["heartbeat_at"]
    time.sleep(0.2)
    assert row(db, job.id)["heartbeat_at"] == last


@pytest.mark.parametrize("change, warned", [
    ("status = 'succeeded'", False),            # this attempt closed it
    ("status = 'succeeded', attempts = 2", True),  # another run did
    ("status = 'failed'", True),                # e.g. closed by a watchdog
    ("status = 'queued'", True),
])
def test_j13_a_beat_after_the_close_by_the_same_attempt_is_silent(
    db, monkeypatch, caplog, change, warned
):
    monkeypatch.setattr(jobs, "HEARTBEAT_INTERVAL", 0.05)
    job = jobs.claim(make_job(db).id)

    with caplog.at_level(logging.WARNING, logger="app.jobs"):
        with jobs._Heartbeat(job):
            with db.begin() as connection:
                connection.execute(
                    text(f"UPDATE public.jobs SET {change} WHERE id = :id"),
                    {"id": job.id},
                )
            time.sleep(0.3)  # several beats arrive while still "working"

    assert ("lost to another run" in caplog.text) is warned


def test_j9_an_unexpected_error_requeues_and_stores_only_its_class(
    db, monkeypatch
):
    job = make_job(db)

    def broken(claimed):
        raise RuntimeError("SECRET TEXT FROM THE DOCUMENT")

    monkeypatch.setitem(jobs.HANDLERS, "process_document", broken)

    jobs.run_job(job.id)

    stored = row(db, job.id)
    assert stored["status"] == "queued"
    assert stored["attempts"] == 1
    assert stored["error"] == "RuntimeError"
    assert document_row(db, job.document)["status"] == "processing"


def test_j9_after_the_last_attempt_the_job_and_document_fail(db, monkeypatch):
    job = make_job(db)

    def broken(claimed):
        raise RuntimeError("SECRET TEXT FROM THE DOCUMENT")

    monkeypatch.setitem(jobs.HANDLERS, "process_document", broken)

    for _ in range(3):
        jobs.run_job(job.id)
    jobs.run_job(job.id)  # a fourth call has nothing left to claim

    stored = row(db, job.id)
    assert (stored["status"], stored["attempts"]) == ("failed", 3)
    document = document_row(db, job.document)
    assert document["status"] == "failed"
    assert document["error_message"] == jobs.GENERIC_FAILURE
    assert "SECRET" not in (stored["error"] or "")
    assert "SECRET" not in document["error_message"]


def test_j9_a_permanent_error_fails_at_once_with_its_safe_message(
    db, monkeypatch
):
    job = make_job(db)

    def hopeless(claimed):
        raise jobs.PermanentJobError("The PDF has no extractable text.")

    monkeypatch.setitem(jobs.HANDLERS, "process_document", hopeless)

    jobs.run_job(job.id)

    stored = row(db, job.id)
    assert (stored["status"], stored["attempts"]) == ("failed", 1)
    document = document_row(db, job.document)
    assert document["status"] == "failed"
    assert document["error_message"] == "The PDF has no extractable text."


def test_j9_a_job_kind_without_handler_fails(db, monkeypatch):
    job = make_job(db)
    monkeypatch.delitem(jobs.HANDLERS, "process_document", raising=False)

    jobs.run_job(job.id)

    assert row(db, job.id)["status"] == "failed"


def test_j10_a_successful_handler_leaves_the_job_succeeded(db, monkeypatch):
    job = make_job(db)
    monkeypatch.setitem(jobs.HANDLERS, "process_document", succeed_handler)

    jobs.run_job(job.id)

    assert row(db, job.id)["status"] == "succeeded"


def test_j10_a_superseded_run_leaves_the_job_alone(db, monkeypatch):
    job = make_job(db)

    def taken_over(claimed):
        raise jobs.JobSupersededError

    monkeypatch.setitem(jobs.HANDLERS, "process_document", taken_over)

    jobs.run_job(job.id)

    stored = row(db, job.id)
    assert (stored["status"], stored["attempts"]) == ("running", 1)


def test_j11_recovery_skips_jobs_locked_by_another_server(db):
    job = make_job(db)
    age(db, job.id, "created_at")

    holder = db.connect()
    transaction = holder.begin()
    try:
        holder.execute(
            text("SELECT id FROM public.jobs WHERE id = :id FOR UPDATE"),
            {"id": job.id},
        )

        to_run = jobs.recover_stuck_jobs()  # must not block
    finally:
        transaction.rollback()
        holder.close()

    assert to_run == []


def test_j12_recover_and_launch_starts_the_recovered_jobs(db, monkeypatch):
    old = make_job(db)
    age(db, old.id, "created_at")
    launched = []
    monkeypatch.setattr(jobs, "launch", launched.append)

    jobs.recover_and_launch()

    assert launched == [old.id]


def test_j12_the_watchdog_loop_repeats_until_cancelled(monkeypatch):
    calls = []
    monkeypatch.setattr(jobs, "recover_and_launch", lambda: calls.append(1))
    monkeypatch.setattr(jobs, "WATCHDOG_INTERVAL", 0.05)

    async def scenario():
        task = asyncio.create_task(jobs.watchdog_loop())
        await asyncio.sleep(0.3)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())

    assert len(calls) >= 2


def test_j12_a_failing_pass_does_not_stop_the_watchdog(monkeypatch):
    calls = []

    def flaky():
        calls.append(1)
        raise RuntimeError("database down")

    monkeypatch.setattr(jobs, "recover_and_launch", flaky)
    monkeypatch.setattr(jobs, "WATCHDOG_INTERVAL", 0.05)

    async def scenario():
        task = asyncio.create_task(jobs.watchdog_loop())
        await asyncio.sleep(0.3)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())

    assert len(calls) >= 2
