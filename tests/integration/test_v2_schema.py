"""Acceptance tests for the V2 migrations (phase 1 of step 1).

They run against the local opoml_test database only; every test is rolled
back, and violations are provoked inside SAVEPOINTs (see `rejected`).
"""

import re

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DataError

from v2_support import (
    MIGRATIONS_DIR,
    V2_TABLES,
    Builder,
    apply_migrations,
    assert_local_test_database,
    migration_files,
    public_tables,
    rejected,
    reset_and_migrate,
    reset_public_schema,
    vector_literal,
)


@pytest.fixture
def b(v2_db):
    return Builder(v2_db)


# --------------------------------------------------------------------------
# Vector types (cases 1-4)
# --------------------------------------------------------------------------

@pytest.mark.parametrize("table", ["document_chunks", "questions"])
def test_embedding_is_extensions_vector_1536(v2_db, table):
    row = v2_db.execute(
        text(
            """
            SELECT tn.nspname, t.typname, a.atttypmod
            FROM pg_attribute a
            JOIN pg_class c ON c.oid = a.attrelid
            JOIN pg_namespace cn ON cn.oid = c.relnamespace
            JOIN pg_type t ON t.oid = a.atttypid
            JOIN pg_namespace tn ON tn.oid = t.typnamespace
            WHERE cn.nspname = 'public' AND c.relname = :table
              AND a.attname = 'embedding'
            """
        ),
        {"table": table},
    ).one()

    assert tuple(row) == ("extensions", "vector", 1536)


def test_hnsw_indexes_use_extensions_cosine_ops(v2_db):
    rows = v2_db.execute(
        text(
            """
            SELECT tc.relname, am.amname, ocn.nspname, oc.opcname
            FROM pg_index i
            JOIN pg_class ic ON ic.oid = i.indexrelid
            JOIN pg_class tc ON tc.oid = i.indrelid
            JOIN pg_am am ON am.oid = ic.relam
            JOIN pg_opclass oc ON oc.oid = i.indclass[0]
            JOIN pg_namespace ocn ON ocn.oid = oc.opcnamespace
            WHERE am.amname = 'hnsw'
            """
        )
    ).all()

    assert {tuple(r) for r in rows} == {
        ("document_chunks", "hnsw", "extensions", "vector_cosine_ops"),
        ("questions", "hnsw", "extensions", "vector_cosine_ops"),
    }


def test_migration_files_are_named_and_qualified():
    files = migration_files()
    assert files, "no migrations found"

    for path in files:
        assert re.fullmatch(r"\d{14}_[a-z0-9_]+\.sql", path.name), path.name

        # Drop line comments, then the CREATE EXTENSION statement, whose
        # extension name is legitimately unqualified.
        sql = re.sub(r"--[^\n]*", "", path.read_text(encoding="utf-8"))
        sql = re.sub(r"CREATE EXTENSION[^;]*;", "", sql, flags=re.I)

        unqualified_vector = re.findall(
            r"(?<!extensions\.)\bvector(?:_cosine_ops)?\b", sql
        )
        assert not unqualified_vector, f"{path.name}: {unqualified_vector}"

        tables = re.findall(
            r"\b(?:CREATE|ALTER|DROP)\s+TABLE\s+(?:IF\s+(?:NOT\s+)?EXISTS\s+)?"
            r"(\S+)",
            sql,
            flags=re.I,
        )
        assert all(t.startswith("public.") for t in tables), (
            path.name, tables
        )

        # An index name cannot be schema-qualified; its table must be.
        index_targets = re.findall(
            r"CREATE\s+(?:UNIQUE\s+)?INDEX\s+\S+\s+ON\s+(\S+)",
            sql,
            flags=re.I,
        )
        assert all(t.startswith("public.") for t in index_targets), (
            path.name, index_targets
        )


def test_questions_embedding_nullable_chunk_embedding_required(b):
    user = b.user()
    document = b.document(user)
    job = b.job(user)

    b.question(user, document, job)  # no embedding: stored as NULL

    with rejected(b.conn):
        b.chunk(document, embedding=None)

    with rejected(b.conn, error=DataError):
        b.chunk(document, embedding=vector_literal(3))


# --------------------------------------------------------------------------
# Migrations (cases 5-8, 35)
# --------------------------------------------------------------------------

def test_migrations_apply_on_empty_schema_without_extensions_in_search_path(
    v2_db,
):
    search_path = v2_db.execute(text("SHOW search_path")).scalar_one()
    assert "extensions" not in search_path

    reset_and_migrate(v2_db)

    assert public_tables(v2_db) == set(V2_TABLES)


def test_exactly_the_15_v2_tables_exist(v2_db):
    tables = public_tables(v2_db)

    assert len(V2_TABLES) == 15
    assert tables == set(V2_TABLES)
    assert not tables & {"question_imports", "practice_attempts",
                         "attempt_answers"}


def test_all_tables_have_rls_and_no_policies(v2_db):
    rows = v2_db.execute(
        text(
            "SELECT relname, relrowsecurity FROM pg_class c "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = 'public' AND c.relkind = 'r'"
        )
    ).all()
    assert {r[0] for r in rows} == set(V2_TABLES)
    assert all(r[1] for r in rows)

    policies = v2_db.execute(
        text("SELECT count(*) FROM pg_policies WHERE schemaname = 'public'")
    ).scalar_one()
    assert policies == 0


V1_SCHEMA = """
CREATE TABLE public.topics (
    id SERIAL PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE public.questions (
    id SERIAL PRIMARY KEY,
    topic_id INTEGER NOT NULL REFERENCES public.topics (id),
    statement TEXT NOT NULL);
CREATE TABLE public.documents (
    id SERIAL PRIMARY KEY, file_sha256 TEXT NOT NULL UNIQUE);
CREATE TABLE public.document_chunks (
    id SERIAL PRIMARY KEY,
    document_id INTEGER NOT NULL REFERENCES public.documents (id));
CREATE TABLE public.practice_attempts (
    id SERIAL PRIMARY KEY,
    topic_id INTEGER NOT NULL REFERENCES public.topics (id));
INSERT INTO public.topics (name) VALUES ('old topic');
INSERT INTO public.questions (topic_id, statement) VALUES (1, 'old?');
INSERT INTO public.documents (file_sha256) VALUES ('abc');
INSERT INTO public.document_chunks (document_id) VALUES (1);
INSERT INTO public.practice_attempts (topic_id) VALUES (1);
"""


def test_drop_v1_migration_replaces_v1_tables_and_keeps_vector(v2_db):
    reset_public_schema(v2_db)
    v2_db.connection.driver_connection.execute(V1_SCHEMA)
    assert "practice_attempts" in public_tables(v2_db)

    apply_migrations(v2_db)

    assert public_tables(v2_db) == set(V2_TABLES)
    installed = v2_db.execute(
        text(
            "SELECT n.nspname FROM pg_extension e "
            "JOIN pg_namespace n ON n.oid = e.extnamespace "
            "WHERE e.extname = 'vector'"
        )
    ).scalar_one()
    assert installed == "extensions"


def test_drop_v1_migration_is_harmless_without_v1_tables(v2_db):
    reset_public_schema(v2_db)

    apply_migrations(v2_db, [migration_files()[0]])

    assert public_tables(v2_db) == set()


def _fingerprint(conn):
    columns = conn.execute(
        text(
            "SELECT table_name, column_name, data_type, udt_schema, "
            "udt_name, is_nullable, column_default, ordinal_position "
            "FROM information_schema.columns WHERE table_schema = 'public' "
            "ORDER BY table_name, ordinal_position"
        )
    ).all()
    constraints = conn.execute(
        text(
            "SELECT conrelid::regclass::text, conname, "
            "pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE connamespace = 'public'::regnamespace ORDER BY 1, 2"
        )
    ).all()
    indexes = conn.execute(
        text(
            "SELECT indexname, indexdef FROM pg_indexes "
            "WHERE schemaname = 'public' ORDER BY 1"
        )
    ).all()
    return columns, constraints, indexes


def test_topic_cannot_be_its_own_parent(b):
    user = b.user()
    topic = b.topic(user, "t")

    with rejected(b.conn, "topics_parent_not_self_check"):
        b.conn.execute(
            text("UPDATE public.topics SET parent_id = id WHERE id = :id"),
            {"id": topic},
        )

    other = b.topic(user, "other", parent_id=topic)  # a real parent is fine
    assert other != topic


@pytest.mark.parametrize("count", [0, -1, 101])
def test_practice_question_count_must_be_between_1_and_100(b, count):
    with rejected(b.conn, "practices_requested_question_count_check"):
        b.practice(b.user(), requested_question_count=count)


@pytest.mark.parametrize("count", [1, 100])
def test_practice_question_count_accepts_limits(b, count):
    b.practice(b.user(), requested_question_count=count)


REQUEST_ID = "6f1c9d52-8a3e-4c1b-9d57-0a6b2f4e7c11"
REQUEST_HASH = "a" * 64


@pytest.mark.parametrize(
    "values",
    [
        {"client_request_id": REQUEST_ID},  # an id without its hash
        {"request_hash": REQUEST_HASH},  # a hash without its id
        {"client_request_id": REQUEST_ID, "request_hash": "short"},
        {"client_request_id": REQUEST_ID, "request_hash": "A" * 64},  # not lower hex
        {"client_request_id": REQUEST_ID, "request_hash": "g" * 64},
    ],
)
def test_practice_request_id_and_hash_come_together_and_well_formed(b, values):
    with rejected(b.conn, "practices_request_pair_check"):
        b.practice(b.user(), **values)


def test_practice_request_id_accepts_both_or_neither(b):
    user = b.user()

    b.practice(user)
    b.practice(user)  # several without an id are fine: NULLs do not clash
    b.practice(user, client_request_id=REQUEST_ID, request_hash=REQUEST_HASH)


def test_practice_request_id_is_unique_per_user_not_across_users(b):
    alice, bob = b.user(), b.user()
    b.practice(alice, client_request_id=REQUEST_ID, request_hash=REQUEST_HASH)

    with rejected(b.conn, "practices_user_request_key"):
        b.practice(alice, client_request_id=REQUEST_ID, request_hash="b" * 64)

    # Another user may use the same id.
    b.practice(bob, client_request_id=REQUEST_ID, request_hash=REQUEST_HASH)


def test_last_result_empty_or_known_value(b):
    user = b.user()
    question = b.question(user, b.document(user), b.job(user))

    with rejected(b.conn, "user_question_stats_last_result_check"):
        b.insert("user_question_stats", user_id=user, question_id=question,
                 last_result="skipped")

    b.insert("user_question_stats", user_id=user, question_id=question,
             last_result=None)
    b.conn.execute(
        text("UPDATE public.user_question_stats SET last_result = :r"),
        {"r": "blank"},
    )


def test_distractor_rank_is_unique_per_question(b):
    user = b.user()
    document, job = b.document(user), b.job(user)
    question, _, _ = b.question_with_options(user, document, job)  # ranks 1, 2

    with rejected(b.conn, "question_options_question_rank_key"):
        b.insert("question_options", question_id=question, position=4,
                 content="dup", is_correct=False, distractor_rank=1)

    b.insert("question_options", question_id=question, position=4,
             content="ok", is_correct=False, distractor_rank=3)

    other, _, _ = b.question_with_options(user, document, job)  # same ranks
    assert other != question


@pytest.mark.parametrize("shown", [[], [1], [1, 2], [1, 2, 3, 4, 5, 6], None])
def test_shown_option_ids_must_have_3_to_5_elements(b, shown):
    user = b.user()
    question = b.question(user, b.document(user), b.job(user))
    practice = b.practice(user)

    if shown is None:  # NOT NULL, not the cardinality check
        with rejected(b.conn):
            b.practice_question(user, practice, question,
                                shown_option_ids=None)
    else:
        with rejected(b.conn, "practice_questions_shown_option_ids_check"):
            b.practice_question(user, practice, question,
                                shown_option_ids=shown)


@pytest.mark.parametrize("shown", [[1, 2, 3], [1, 2, 3, 4], [1, 2, 3, 4, 5]])
def test_shown_option_ids_accepts_3_to_5_elements(b, shown):
    user = b.user()
    question = b.question(user, b.document(user), b.job(user))

    b.practice_question(user, b.practice(user), question,
                        shown_option_ids=shown)


def test_migrating_twice_gives_the_same_schema(v2_db):
    reset_and_migrate(v2_db)
    first = _fingerprint(v2_db)

    reset_and_migrate(v2_db)
    second = _fingerprint(v2_db)

    assert first == second
    assert first[0] and first[1] and first[2]


# --------------------------------------------------------------------------
# User isolation through composite foreign keys (cases 9-12)
# --------------------------------------------------------------------------

def test_topic_cannot_have_a_parent_of_another_user(b):
    user_a, user_b = b.user(), b.user()
    topic_b = b.topic(user_b)

    with rejected(b.conn, "topics_parent_fk"):
        b.topic(user_a, parent_id=topic_b)


def test_document_topic_cannot_mix_users(b):
    user_a, user_b = b.user(), b.user()
    document_a = b.document(user_a)
    topic_b = b.topic(user_b)

    with rejected(b.conn, "document_topics_topic_fk"):
        b.insert("document_topics", user_id=user_a,
                 document_id=document_a, topic_id=topic_b)

    with rejected(b.conn, "document_topics_document_fk"):
        b.insert("document_topics", user_id=user_b,
                 document_id=document_a, topic_id=topic_b)


def test_question_cannot_use_document_or_job_of_another_user(b):
    user_a, user_b = b.user(), b.user()
    document_a, document_b = b.document(user_a), b.document(user_b)
    job_a, job_b = b.job(user_a), b.job(user_b)

    b.question(user_a, document_a, job_a)  # the valid combination works

    with rejected(b.conn, "questions_document_fk"):
        b.question(user_a, document_b, job_a)

    with rejected(b.conn, "questions_job_fk"):
        b.question(user_a, document_a, job_b)


def test_practice_question_cannot_mix_practice_and_question_users(b):
    user_a, user_b = b.user(), b.user()
    practice_a = b.practice(user_a)
    question_b = b.question(user_b, b.document(user_b), b.job(user_b))

    with rejected(b.conn, "practice_questions_question_fk"):
        b.practice_question(user_a, practice_a, question_b)


def test_selected_option_must_belong_to_the_question(b):
    user = b.user()
    document, job = b.document(user), b.job(user)
    q1, correct1, _ = b.question_with_options(user, document, job)
    q2, correct2, _ = b.question_with_options(user, document, job)
    practice = b.practice(user)

    with rejected(b.conn, "practice_questions_selected_option_fk"):
        b.practice_question(user, practice, q1, selected_option_id=correct2)

    b.practice_question(user, practice, q1, position=1,
                        selected_option_id=correct1)
    b.practice_question(user, practice, q2, position=2,
                        selected_option_id=None)


def test_report_only_for_a_question_seen_in_that_practice(b):
    user = b.user()
    document, job = b.document(user), b.job(user)
    seen, *_ = b.question_with_options(user, document, job)
    unseen, *_ = b.question_with_options(user, document, job)
    practice = b.practice(user)
    b.practice_question(user, practice, seen)

    with rejected(b.conn, "question_reports_practice_question_fk"):
        b.insert("question_reports", user_id=user, question_id=unseen,
                 practice_id=practice, reason="wrong_answer")

    b.insert("question_reports", user_id=user, question_id=seen,
             practice_id=practice, reason="wrong_answer")


# --------------------------------------------------------------------------
# Design constraints (cases 13-21)
# --------------------------------------------------------------------------

def test_topic_name_unique_per_user_and_parent_including_root(b):
    user_a, user_b = b.user(), b.user()
    root = b.topic(user_a, "Law")
    other_root = b.topic(user_a, "Other")

    with rejected(b.conn, "topics_user_parent_name_key"):
        b.topic(user_a, "Law")  # same root name: NULLS NOT DISTINCT

    b.topic(user_a, "Law", parent_id=other_root)  # other parent: allowed
    b.topic(user_b, "Law")  # other user: allowed

    b.topic(user_a, "Sub", parent_id=root)
    with rejected(b.conn, "topics_user_parent_name_key"):
        b.topic(user_a, "Sub", parent_id=root)


def test_document_hash_unique_per_user_among_live_documents(b):
    user_a, user_b = b.user(), b.user()
    sha = "a" * 64
    first = b.document(user_a, file_sha256=sha)

    with rejected(b.conn, "documents_user_sha256_live_key"):
        b.document(user_a, file_sha256=sha)

    b.document(user_b, file_sha256=sha)  # another user may upload it

    b.conn.execute(
        text("UPDATE public.documents SET deleted_at = now() WHERE id = :id"),
        {"id": first},
    )
    b.document(user_a, file_sha256=sha)  # re-upload after a logical delete


def test_document_rejects_word_window_invalid_status_and_ready_without_pages(
    b,
):
    user = b.user()

    with rejected(b.conn, "documents_chunking_method_check"):
        b.document(user, chunking_method="word_window")

    with rejected(b.conn, "documents_status_check"):
        b.document(user, status="deleted")

    with rejected(b.conn, "documents_ready_page_count_check"):
        b.document(user, status="ready", page_count=None)

    b.document(user, status="processing", page_count=None)
    b.document(user, status="failed", page_count=None)
    b.document(user, status="ready", page_count=1)


@pytest.mark.parametrize(
    "pages",
    [[], [0], [-1], [1, None]],
)
def test_chunk_page_numbers_must_be_positive_and_without_nulls(b, pages):
    user = b.user()
    document = b.document(user)

    with rejected(b.conn, "document_chunks_page_numbers_check"):
        b.chunk(document, page_numbers=pages)

    b.chunk(document, page_numbers=[1, 2])


def test_chunk_token_count_must_be_positive(b):
    document = b.document(b.user())

    with rejected(b.conn, "document_chunks_token_count_check"):
        b.chunk(document, token_count=0)


@pytest.mark.parametrize(
    "column, bad, constraint",
    [
        ("plan", "enterprise", "user_profiles_plan_check"),
        ("default_option_count", 2, "user_profiles_default_option_count_check"),
        ("default_option_count", 6, "user_profiles_default_option_count_check"),
        ("default_time_limit_seconds", 0,
         "user_profiles_default_time_limit_seconds_check"),
        ("default_time_limit_seconds", 10801,
         "user_profiles_default_time_limit_seconds_check"),
        ("default_view", "grid", "user_profiles_default_view_check"),
    ],
)
def test_user_profile_rejects_invalid_values(b, column, bad, constraint):
    user = b.user()

    with rejected(b.conn, constraint):
        b.insert("user_profiles", user_id=user, **{column: bad})


def test_user_profile_defaults_and_accepted_values(b):
    user, other = b.user(), b.user()
    b.insert("user_profiles", user_id=user)

    row = b.conn.execute(
        text("SELECT plan, default_option_count, default_correction_mode, "
             "default_penalty_mode, default_time_limit_seconds, default_view "
             "FROM public.user_profiles WHERE user_id = :u"),
        {"u": user},
    ).one()
    assert tuple(row) == ("free", 3, "end", "standard", None, "one_by_one")

    b.insert("user_profiles", user_id=other, plan="max",
             default_option_count=5, default_time_limit_seconds=10800,
             default_view="list")


def test_question_options_rules(b):
    user = b.user()
    document, job = b.document(user), b.job(user)
    question, _, _ = b.question_with_options(user, document, job)

    with rejected(b.conn, "question_options_one_correct_key"):
        b.insert("question_options", question_id=question, position=4,
                 content="x", is_correct=True, distractor_rank=None)

    with rejected(b.conn, "question_options_rank_check"):  # correct with rank
        b.insert("question_options", question_id=question, position=4,
                 content="x", is_correct=True, distractor_rank=1)

    with rejected(b.conn, "question_options_rank_check"):  # wrong, no rank
        b.insert("question_options", question_id=question, position=4,
                 content="x", is_correct=False, distractor_rank=None)

    for bad_rank in (0, 5):
        with rejected(b.conn, "question_options_rank_check"):
            b.insert("question_options", question_id=question, position=4,
                     content="x", is_correct=False, distractor_rank=bad_rank)

    b.insert("question_options", question_id=question, position=4,
             content="x", is_correct=False, distractor_rank=4)

    unique_pairs = b.conn.execute(
        text("SELECT count(*) FROM pg_constraint WHERE conname = "
             "'question_options_id_question_key' AND contype = 'u'")
    ).scalar_one()
    assert unique_pairs == 1


def test_question_requires_model_prompt_version_and_job(b):
    user = b.user()
    document, job = b.document(user), b.job(user)

    for column in ("generation_model", "prompt_version", "job_id"):
        values = dict(
            user_id=user, document_id=document, statement="s",
            explanation="e", generation_model="m", prompt_version="v1",
            job_id=job,
        )
        values[column] = None
        with rejected(b.conn):
            b.insert("questions", **values)


def test_document_with_questions_cannot_be_physically_deleted(b):
    user = b.user()
    document, job = b.document(user), b.job(user)
    b.question(user, document, job)

    with rejected(b.conn, "questions_document_fk"):
        b.conn.execute(
            text("DELETE FROM public.documents WHERE id = :id"),
            {"id": document},
        )


def test_deleting_a_chunk_keeps_source_pages_and_quote(b):
    user = b.user()
    document, job = b.document(user), b.job(user)
    chunk = b.chunk(document)
    question = b.question(user, document, job)
    b.insert("question_sources", question_id=question, chunk_id=chunk,
             page_numbers=[3, 4], quote="the quote")

    b.conn.execute(text("DELETE FROM public.document_chunks WHERE id = :id"),
                   {"id": chunk})

    row = b.conn.execute(
        text("SELECT chunk_id, page_numbers, quote "
             "FROM public.question_sources WHERE question_id = :q"),
        {"q": question},
    ).one()
    assert tuple(row) == (None, [3, 4], "the quote")


def test_user_question_stats_counters_must_add_up(b):
    user = b.user()
    question = b.question(user, b.document(user), b.job(user))

    with rejected(b.conn, "user_question_stats_presented_check"):
        b.insert("user_question_stats", user_id=user, question_id=question,
                 times_presented=3, times_answered=1, times_correct=1)

    with rejected(b.conn, "user_question_stats_answered_check"):
        b.insert("user_question_stats", user_id=user, question_id=question,
                 times_presented=2, times_answered=2, times_correct=1,
                 times_blank=1)

    b.insert("user_question_stats", user_id=user, question_id=question,
             times_presented=4, times_answered=3, times_correct=2,
             times_incorrect=1, times_blank=1)


def _report(b, **overrides):
    user = b.user()
    document, job = b.document(user), b.job(user)
    question, *_ = b.question_with_options(user, document, job)
    practice = b.practice(user)
    b.practice_question(user, practice, question)
    values = dict(user_id=user, question_id=question, practice_id=practice,
                  reason="other", comment="valid comment")
    values.update(overrides)
    return b.insert("question_reports", "id", **values)


def test_report_with_reason_other_requires_a_real_comment(b):
    for comment in (None, "", "   ", "\t\n", " \t\n\r "):
        with rejected(b.conn, "question_reports_other_comment_check"):
            _report(b, comment=comment)

    _report(b, comment="valid")
    _report(b, comment="  padded \t")
    _report(b, comment="x" * 1000)
    _report(b, reason="wrong_answer", comment=None)


def test_report_comment_length_and_reason_list(b):
    with rejected(b.conn, "question_reports_comment_check"):
        _report(b, reason="wrong_answer", comment="x" * 1001)

    with rejected(b.conn, "question_reports_reason_check"):
        _report(b, reason="spelling")


@pytest.mark.parametrize("column", ["reserved", "consumed"])
def test_daily_usage_rejects_negative_counters(b, column):
    user = b.user()

    with rejected(b.conn, "daily_usage_non_negative_check"):
        b.insert("daily_usage", user_id=user, day="2026-11-17",
                 **{column: -1})

    b.insert("daily_usage", user_id=user, day="2026-11-17")


# --------------------------------------------------------------------------
# practices (cases 22-27)
# --------------------------------------------------------------------------

def test_practice_status_list(b):
    user = b.user()

    with rejected(b.conn, "practices_status_check"):
        b.practice(user, status="expired")

    for status in ("generating", "ready", "failed"):
        b.practice(user, status=status)
    b.practice(user, status="in_progress", started_at="2026-11-17T10:00:00Z")


def test_practice_score_range(b):
    user = b.user()

    for bad in (-0.1, 10.1):
        with rejected(b.conn, "practices_score_check"):
            b.practice(user, score=bad)

    for good in (0, 10, None):
        b.practice(user, score=good)


def test_practice_time_limit_range(b):
    user = b.user()

    for bad in (0, -1, 10801):
        with rejected(b.conn, "practices_time_limit_seconds_check"):
            b.practice(user, time_limit_seconds=bad)

    for good in (None, 1, 10800):
        b.practice(user, time_limit_seconds=good)


@pytest.mark.parametrize(
    "column",
    ["submitted_at", "submit_reason", "correct", "incorrect", "unanswered",
     "accuracy_percentage", "score"],
)
def test_submitted_practice_requires_every_result_field(b, column):
    user = b.user()

    with rejected(b.conn, "practices_submitted_result_check"):
        b.submitted_practice(user, **{column: None})

    b.submitted_practice(user)


def test_generating_and_ready_cannot_have_started_at(b):
    user = b.user()

    for status in ("generating", "ready"):
        with rejected(b.conn, "practices_not_started_check"):
            b.practice(user, status=status, started_at="2026-11-17T10:00:00Z")

    b.practice(user, status="in_progress", started_at="2026-11-17T10:00:00Z")


def test_deadline_requires_started_at(b):
    user = b.user()

    with rejected(b.conn, "practices_deadline_needs_start_check"):
        b.practice(user, status="in_progress",
                   deadline_at="2026-11-17T11:00:00Z")

    b.practice(user, status="in_progress",
               started_at="2026-11-17T10:00:00Z",
               deadline_at="2026-11-17T11:00:00Z")


def test_penalty_value_only_with_custom_penalty(b):
    user = b.user()

    with rejected(b.conn, "practices_penalty_custom_check"):
        b.practice(user, penalty_mode="custom")

    for mode in ("standard", "none"):
        with rejected(b.conn, "practices_penalty_custom_check"):
            b.practice(user, penalty_mode=mode, penalty_value=0.25)

    b.practice(user, penalty_mode="custom", penalty_value=0.25)


def test_new_question_ratio_only_with_mix(b):
    user = b.user()

    with rejected(b.conn, "practices_ratio_mix_check"):
        b.practice(user, source_mode="mix")

    for mode in ("generate", "reuse", "review"):
        with rejected(b.conn, "practices_ratio_mix_check"):
            b.practice(user, source_mode=mode, new_question_ratio=0.5)

    with rejected(b.conn, "practices_source_mode_check"):
        b.practice(user, source_mode="remix")

    b.practice(user, source_mode="mix", new_question_ratio=0.5)


# --------------------------------------------------------------------------
# jobs and question_reports state (cases 28-30)
# --------------------------------------------------------------------------

def test_job_enumerations(b):
    user = b.user()
    document = b.document(user)

    with rejected(b.conn, "jobs_kind_check"):
        b.job(user, "cleanup")

    with rejected(b.conn, "jobs_status_check"):
        b.job(user, status="done", document_id=None)

    with rejected(b.conn, "jobs_reservation_status_check"):
        b.job(user, reservation_status="pending",
              reservation_day="2026-11-17")

    b.job(user, "process_document", document_id=document, status="running")


def test_job_points_only_at_the_target_of_its_kind(b):
    user = b.user()
    document = b.document(user)
    practice = b.practice(user)

    with rejected(b.conn, "jobs_target_check"):
        b.job(user, "process_document")  # no document

    with rejected(b.conn, "jobs_target_check"):
        b.job(user, "process_document", document_id=document,
              practice_id=practice)

    with rejected(b.conn, "jobs_target_check"):
        b.job(user, "generate_questions", document_id=document,
              practice_id=None)

    with rejected(b.conn, "jobs_target_check"):
        b.job(user, "review_report")  # no report

    b.job(user, "process_document", document_id=document)
    b.job(user, "generate_questions", practice_id=practice)


def test_job_reservation_day_rules(b):
    user = b.user()
    day = "2026-11-17"

    with rejected(b.conn, "jobs_reservation_day_check"):
        b.job(user, reservation_status="none", reservation_day=day)

    b.job(user, reservation_status="none", reservation_day=None)

    for status in ("held", "finalized", "released"):
        with rejected(b.conn, "jobs_reservation_day_check"):
            b.job(user, reservation_status=status, reservation_day=None)
        b.job(user, reservation_status=status, reservation_day=day,
              reserved_count=5)


def test_report_status_and_resolved_at_are_coherent(b):
    with rejected(b.conn, "question_reports_resolved_check"):
        _report(b, reason="wrong_answer", status="open",
                resolved_at="2026-11-17T10:00:00Z")

    for status in ("confirmed", "rejected"):
        with rejected(b.conn, "question_reports_resolved_check"):
            _report(b, reason="wrong_answer", status=status)
        _report(b, reason="wrong_answer", status=status,
                resolved_at="2026-11-17T10:00:00Z")

    with rejected(b.conn, "question_reports_status_check"):
        _report(b, reason="wrong_answer", status="closed",
                resolved_at="2026-11-17T10:00:00Z")

    _report(b, reason="wrong_answer")  # defaults to open, unresolved


# --------------------------------------------------------------------------
# Cascades (cases 31-33)
# --------------------------------------------------------------------------

def _counts(b):
    return {t: b.count(t) for t in V2_TABLES}


def test_deleting_a_user_removes_everything_of_that_user_only(b):
    user_a, user_b = b.user(), b.user()
    b.full_graph(user_b)
    expected = _counts(b)
    assert all(n > 0 for n in expected.values()), expected  # graph is complete

    b.full_graph(user_a)
    assert any(_counts(b)[t] > expected[t] for t in V2_TABLES)

    b.conn.execute(text("DELETE FROM auth.users WHERE id = :id"),
                   {"id": user_a})

    assert _counts(b) == expected
    for table in V2_TABLES:
        if table in {"document_chunks", "question_options",
                     "question_sources"}:
            continue  # no user_id column; the count equality covers them
        assert b.count(table, "user_id = :u", u=user_a) == 0, table


def test_deleting_a_topic_deletes_its_subtree_but_not_documents(b):
    user = b.user()
    root = b.topic(user, "root")
    child = b.topic(user, "child", parent_id=root)
    grandchild = b.topic(user, "grandchild", parent_id=child)
    keeper = b.topic(user, "keeper")
    document = b.document(user)
    for topic in (root, grandchild, keeper):
        b.insert("document_topics", user_id=user, document_id=document,
                 topic_id=topic)

    b.conn.execute(text("DELETE FROM public.topics WHERE id = :id"),
                   {"id": root})

    remaining = b.conn.execute(
        text("SELECT id FROM public.topics WHERE user_id = :u"), {"u": user}
    ).scalars().all()
    assert remaining == [keeper]
    assert b.count("document_topics") == 1
    assert b.count("documents", "id = :d", d=document) == 1


def test_deleting_a_practice_cascades_and_nulls_references_keeping_user(b):
    user = b.user()
    topic = b.topic(user)
    document = b.document(user)
    original = b.practice(user, origin_topic_id=topic)
    repeat = b.practice(user, repeated_from_practice_id=original)
    job = b.job(user, practice_id=original, tokens_in=100, cost_usd=0.5)
    question, *_ = b.question_with_options(user, document, job)
    b.insert("practice_documents", user_id=user, practice_id=original,
             document_id=document)
    b.practice_question(user, original, question)

    b.conn.execute(text("DELETE FROM public.practices WHERE id = :id"),
                   {"id": original})

    assert b.count("practice_documents", "practice_id = :p", p=original) == 0
    assert b.count("practice_questions", "practice_id = :p", p=original) == 0

    repeated_row = b.conn.execute(
        text("SELECT repeated_from_practice_id, user_id "
             "FROM public.practices WHERE id = :id"),
        {"id": repeat},
    ).one()
    assert tuple(repeated_row) == (None, user)

    job_row = b.conn.execute(
        text("SELECT practice_id, user_id, tokens_in, cost_usd "
             "FROM public.jobs WHERE id = :id"),
        {"id": job},
    ).one()
    assert job_row[:3] == (None, user, 100)
    assert float(job_row[3]) == 0.5


def test_deleting_the_origin_topic_keeps_the_practice_and_its_user(b):
    user = b.user()
    topic = b.topic(user)
    practice = b.practice(user, origin_topic_id=topic)

    b.conn.execute(text("DELETE FROM public.topics WHERE id = :id"),
                   {"id": topic})

    row = b.conn.execute(
        text("SELECT origin_topic_id, user_id FROM public.practices "
             "WHERE id = :id"),
        {"id": practice},
    ).one()
    assert tuple(row) == (None, user)


# --------------------------------------------------------------------------
# Test infrastructure (case 34)
# --------------------------------------------------------------------------

@pytest.mark.parametrize(
    "host, database",
    [
        ("db.supabase.co", "opoml_test"),
        ("localhost", "opoml_test"),
        ("127.0.0.1", "postgres"),
        ("127.0.0.1", "opoml"),
        (None, None),
    ],
)
def test_guard_refuses_anything_but_local_opoml_test(host, database):
    with pytest.raises(RuntimeError):
        assert_local_test_database(host, database)


def test_guard_accepts_local_opoml_test():
    assert_local_test_database("127.0.0.1", "opoml_test")


def test_migrations_directory_is_where_the_tests_expect_it():
    assert MIGRATIONS_DIR.is_dir()
    assert len(migration_files()) == 6
