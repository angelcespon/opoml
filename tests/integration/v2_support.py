"""Helpers for the V2 schema tests: safety guard, migrations, data builders."""

from contextlib import contextmanager
from pathlib import Path

import pytest
from dotenv import dotenv_values
from sqlalchemy import URL, create_engine, text
from sqlalchemy.exc import IntegrityError

PROJECT_ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS_DIR = PROJECT_ROOT / "supabase" / "migrations"

V2_TABLES = (
    "user_profiles",
    "topics",
    "documents",
    "document_topics",
    "document_chunks",
    "practices",
    "practice_documents",
    "jobs",
    "daily_usage",
    "questions",
    "question_options",
    "question_sources",
    "practice_questions",
    "user_question_stats",
    "question_reports",
)


def assert_local_test_database(host, database):
    """Refuse to run anywhere but the local opoml_test database."""
    if host != "127.0.0.1" or database != "opoml_test":
        raise RuntimeError(
            "V2 schema tests must use the local opoml_test database "
            f"on 127.0.0.1 (got host={host!r}, database={database!r})."
        )


def make_test_engine():
    config = dotenv_values(PROJECT_ROOT / ".env.test")
    assert_local_test_database(
        config.get("TEST_DB_HOST"), config.get("TEST_DB_NAME")
    )
    url = URL.create(
        drivername="postgresql+psycopg",
        username=config["TEST_DB_USER"],
        password=config["TEST_DB_PASSWORD"],
        host=config["TEST_DB_HOST"],
        port=int(config["TEST_DB_PORT"]),
        database=config["TEST_DB_NAME"],
    )
    return create_engine(url, connect_args={"connect_timeout": 5})


def migration_files():
    return sorted(MIGRATIONS_DIR.glob("*.sql"), key=lambda p: p.name)


def run_script(conn, sql):
    """Run a multi-statement script through the raw psycopg connection."""
    conn.connection.driver_connection.execute(sql)


def reset_public_schema(conn):
    """Empty `public` and recreate the minimal `auth.users` stub.

    The `extensions` schema and the vector extension are left alone.
    """
    run_script(
        conn,
        """
        DROP SCHEMA IF EXISTS public CASCADE;
        CREATE SCHEMA public;
        DROP SCHEMA IF EXISTS auth CASCADE;
        CREATE SCHEMA auth;
        CREATE TABLE auth.users (id UUID PRIMARY KEY);
        """,
    )


def apply_migrations(conn, files=None):
    for path in files or migration_files():
        run_script(conn, path.read_text(encoding="utf-8"))


def reset_and_migrate(conn):
    reset_public_schema(conn)
    apply_migrations(conn)


def public_tables(conn):
    return set(
        conn.execute(
            text(
                "SELECT tablename FROM pg_tables "
                "WHERE schemaname = 'public'"
            )
        ).scalars()
    )


def vector_literal(dimensions=1536, value="0.1"):
    return "[" + ",".join([value] * dimensions) + "]"


@contextmanager
def rejected(conn, constraint=None, error=IntegrityError):
    """Expect the block to be refused by the database.

    The block runs in a SAVEPOINT so the surrounding test transaction stays
    usable. When `constraint` is given, the violated constraint (or unique
    index) must be that one, so a test cannot pass for the wrong reason.
    """
    savepoint = conn.begin_nested()
    try:
        yield
    except error as exc:
        savepoint.rollback()
        if constraint is not None:
            diag = getattr(exc.orig, "diag", None)
            actual = getattr(diag, "constraint_name", None)
            assert actual == constraint, (
                f"expected violation of {constraint!r}, got {actual!r}: "
                f"{exc.orig}"
            )
    else:
        savepoint.rollback()
        pytest.fail(f"the database accepted a row it should reject "
                    f"({constraint or error.__name__})")


class Builder:
    """Small helpers to insert valid rows; tests override what they probe."""

    def __init__(self, conn):
        self.conn = conn
        self._counter = 0

    def unique(self):
        self._counter += 1
        return self._counter

    def insert(self, table, returning=None, **values):
        columns = ", ".join(values)
        placeholders = ", ".join(f":{name}" for name in values)
        sql = f"INSERT INTO public.{table} ({columns}) VALUES ({placeholders})"
        if returning:
            sql += f" RETURNING {returning}"
        result = self.conn.execute(text(sql), values)
        return result.scalar_one() if returning else None

    def user(self):
        return self.conn.execute(
            text("INSERT INTO auth.users (id) VALUES (gen_random_uuid()) "
                 "RETURNING id")
        ).scalar_one()

    def topic(self, user_id, name=None, parent_id=None):
        return self.insert(
            "topics", "id", user_id=user_id, parent_id=parent_id,
            name=name or f"topic-{self.unique()}",
        )

    def document(self, user_id, **overrides):
        n = self.unique()
        values = dict(
            user_id=user_id,
            filename=f"doc-{n}.pdf",
            file_sha256=f"{n:064x}",
            page_count=10,
            chunking_method="token_window",
            chunk_size=700,
            chunk_overlap=70,
            embedding_model="text-embedding-3-small",
            embedding_dimensions=1536,
            status="ready",
        )
        values.update(overrides)
        return self.insert("documents", "id", **values)

    def chunk(self, document_id, number=1, **overrides):
        values = dict(
            document_id=document_id,
            chunk_number=number,
            page_numbers=[1],
            content="content",
            embedding=vector_literal(),
            token_count=10,
        )
        values.update(overrides)
        columns = ", ".join(values)
        placeholders = ", ".join(
            "CAST(:embedding AS extensions.vector)" if name == "embedding"
            else f":{name}"
            for name in values
        )
        return self.conn.execute(
            text(
                f"INSERT INTO public.document_chunks ({columns}) "
                f"VALUES ({placeholders}) RETURNING id"
            ),
            values,
        ).scalar_one()

    def practice(self, user_id, **overrides):
        values = dict(
            user_id=user_id,
            status="ready",
            requested_question_count=10,
            option_count=3,
            source_mode="generate",
            correction_mode="end",
            penalty_mode="standard",
        )
        values.update(overrides)
        return self.insert("practices", "id", **values)

    def submitted_practice(self, user_id, **overrides):
        values = dict(
            status="submitted",
            started_at="2026-11-17T10:00:00Z",
            submitted_at="2026-11-17T10:30:00Z",
            submit_reason="user",
            correct=6,
            incorrect=3,
            unanswered=1,
            accuracy_percentage=60,
            score=4.5,
        )
        values.update(overrides)
        return self.practice(user_id, **values)

    def job(self, user_id, kind="generate_questions", **overrides):
        values = dict(user_id=user_id, kind=kind)
        values.update(overrides)
        return self.insert("jobs", "id", **values)

    def question(self, user_id, document_id, job_id, **overrides):
        values = dict(
            user_id=user_id,
            document_id=document_id,
            statement="Statement?",
            explanation="Explanation.",
            generation_model="test-model",
            prompt_version="v1",
            job_id=job_id,
        )
        values.update(overrides)
        return self.insert("questions", "id", **values)

    def option(self, question_id, position, correct=False, rank=None):
        return self.insert(
            "question_options", "id",
            question_id=question_id, position=position, content=f"opt {position}",
            is_correct=correct,
            distractor_rank=None if correct else (rank or position),
        )

    def question_with_options(self, user_id, document_id, job_id, count=3):
        question_id = self.question(user_id, document_id, job_id)
        correct = self.option(question_id, 1, correct=True)
        wrong = [
            self.option(question_id, position, rank=position - 1)
            for position in range(2, count + 1)
        ]
        return question_id, correct, wrong

    def practice_question(self, user_id, practice_id, question_id,
                          position=1, **overrides):
        values = dict(
            user_id=user_id,
            practice_id=practice_id,
            question_id=question_id,
            position=position,
            shown_option_ids=[1, 2, 3],
        )
        values.update(overrides)
        self.insert("practice_questions", **values)

    def count(self, table, where="TRUE", **params):
        return self.conn.execute(
            text(f"SELECT count(*) FROM public.{table} WHERE {where}"), params
        ).scalar_one()

    def full_graph(self, user_id):
        """One row (at least) in every one of the 15 tables for this user."""
        self.insert("user_profiles", user_id=user_id)
        root = self.topic(user_id, "root")
        child = self.topic(user_id, "child", parent_id=root)
        document = self.document(user_id)
        self.insert("document_topics", user_id=user_id,
                    document_id=document, topic_id=child)
        chunk = self.chunk(document)
        first_practice = self.practice(user_id, origin_topic_id=child)
        practice = self.submitted_practice(
            user_id, repeated_from_practice_id=first_practice,
            origin_topic_id=child,
        )
        self.insert("practice_documents", user_id=user_id,
                    practice_id=practice, document_id=document)
        self.job(user_id, "process_document", document_id=document)
        job = self.job(user_id, practice_id=practice)
        self.insert("daily_usage", user_id=user_id, day="2026-11-17",
                    reserved=1, consumed=2)
        question, correct, wrong = self.question_with_options(
            user_id, document, job
        )
        self.insert("question_sources", question_id=question, chunk_id=chunk,
                    page_numbers=[1], quote="quote")
        self.practice_question(
            user_id, practice, question,
            shown_option_ids=[correct, *wrong],
            selected_option_id=wrong[0], is_correct=False,
        )
        self.insert(
            "user_question_stats", user_id=user_id, question_id=question,
            times_presented=1, times_answered=1, times_incorrect=1,
        )
        report = self.insert(
            "question_reports", "id", user_id=user_id, question_id=question,
            practice_id=practice, reason="wrong_answer",
        )
        self.job(user_id, "review_report", report_id=report)
        return dict(topic=root, child=child, document=document, chunk=chunk,
                    practice=practice, job=job, question=question,
                    correct=correct, wrong=wrong, report=report)
