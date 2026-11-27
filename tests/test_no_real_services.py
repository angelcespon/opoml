"""The suite must not be able to reach the real database, Storage or OpenAI,
whatever .env contains."""

import os

from app import database


def test_the_default_engine_points_nowhere():
    assert database.engine.url.host == "tests-never-use-this.invalid"


def test_the_real_keys_are_not_available():
    assert os.environ["SUPABASE_SERVICE_ROLE_KEY"] == "not-a-real-key"
    assert os.environ["OPENAI_API_KEY"] == "not-a-real-key"
