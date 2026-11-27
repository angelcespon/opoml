from pathlib import Path
from types import SimpleNamespace

import pytest
from dotenv import dotenv_values
from fastapi.testclient import TestClient
from sqlalchemy import URL, create_engine, text


PROJECT_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def database_engine():
    config = dotenv_values(PROJECT_ROOT / ".env.test")

    required_variables = (
        "TEST_DB_HOST",
        "TEST_DB_PORT",
        "TEST_DB_NAME",
        "TEST_DB_USER",
        "TEST_DB_PASSWORD",
    )

    missing_variables = [
        name
        for name in required_variables
        if not config.get(name)
    ]

    if missing_variables:
        pytest.fail(
            "Faltan variables en .env.test: "
            + ", ".join(missing_variables)
        )

    if (
        config["TEST_DB_HOST"] != "127.0.0.1"
        or config["TEST_DB_NAME"] != "opoml_test"
    ):
        pytest.fail(
            "Los tests de integración deben utilizar "
            "la base local opoml_test."
        )

    database_url = URL.create(
        drivername="postgresql+psycopg",
        username=config["TEST_DB_USER"],
        password=config["TEST_DB_PASSWORD"],
        host=config["TEST_DB_HOST"],
        port=int(config["TEST_DB_PORT"]),
        database=config["TEST_DB_NAME"],
    )

    engine = create_engine(
        database_url,
        connect_args={"connect_timeout": 5},
    )

    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture(scope="session")
def v2_schema():
    """Local opoml_test with the V2 migrations applied once per session."""
    from v2_support import make_test_engine, reset_and_migrate

    engine = make_test_engine()
    try:
        with engine.begin() as connection:
            reset_and_migrate(connection)
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def v2_db(v2_schema):
    """A connection inside a transaction that is rolled back after the test.

    Violations are tested inside SAVEPOINTs (see `rejected`), so the outer
    transaction stays usable and no data survives between tests.
    """
    with v2_schema.connect() as connection:
        transaction = connection.begin()
        try:
            yield connection
        finally:
            transaction.rollback()


# Modules that import `engine` from app.database. API tests point every one
# of them at opoml_test.
API_MODULES = (
    "app.main",
    "app.topics",
    "app.jobs",
    "app.documents",
    "app.process_document",
    "app.practices",
    "app.generation",
    "app.attempts",
    "app.history",
)


@pytest.fixture
def api(v2_schema, tokens, monkeypatch):
    """The API wired to opoml_test.

    Requests commit, so the fixture truncates `auth.users` (cascading to every
    user table) afterwards. `api.new_user()` creates a user with a valid token.
    """
    from v2_support import Builder

    for module_name in API_MODULES:
        monkeypatch.setattr(f"{module_name}.engine", v2_schema)

    from app.main import app

    def new_user():
        with v2_schema.begin() as connection:
            user_id = Builder(connection).user()

        return SimpleNamespace(
            id=user_id, headers=tokens.header(sub=str(user_id))
        )

    def sql(query, **params):
        with v2_schema.begin() as connection:
            result = connection.execute(text(query), params)
            return result.all() if result.returns_rows else []

    with TestClient(app) as client:
        client.engine = v2_schema
        client.new_user = new_user
        client.sql = sql
        yield client

    with v2_schema.begin() as connection:
        connection.execute(text("TRUNCATE auth.users CASCADE"))