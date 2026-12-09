"""Shared fixtures to sign and verify Supabase-style tokens without network.

Before anything of the application is imported, the settings that could reach
real services are replaced. load_dotenv() never overrides what is already set,
so the values of .env cannot come back. Tests that need a database use
opoml_test through .env.test.
"""

import os

os.environ.update({
    "DB_HOST": "tests-never-use-this.invalid",
    "DB_PORT": "5432",
    "DB_NAME": "none",
    "DB_USER": "none",
    "DB_PASSWORD": "none",
    "SUPABASE_SERVICE_ROLE_KEY": "not-a-real-key",
    "OPENAI_API_KEY": "not-a-real-key",
})

import time
from types import SimpleNamespace
from uuid import uuid4

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

TEST_SUPABASE_URL = "https://test-project.supabase.co"


@pytest.fixture(autouse=True)
def no_watchdog(monkeypatch):
    """The job watchdog would connect to the real database when TestClient
    starts the app. Tests never touch Supabase, so it stays off; the tests of
    app/jobs.py call recover_stuck_jobs() directly."""
    monkeypatch.setattr("app.jobs.WATCHDOG_ENABLED", False)


class FakeJWKSClient:
    """Stands in for PyJWKClient: returns a fixed public key, or fails."""

    def __init__(self, public_key, error=None):
        self.public_key = public_key
        self.error = error

    def get_signing_key_from_jwt(self, token):
        if self.error is not None:
            raise self.error
        jwt.get_unverified_header(token)  # malformed tokens fail like the real one
        return SimpleNamespace(key=self.public_key)


class TokenFactory:
    def __init__(self, monkeypatch):
        self.private_key = ec.generate_private_key(ec.SECP256R1())
        self.jwks = FakeJWKSClient(self.private_key.public_key())
        monkeypatch.setattr("app.auth.get_jwks_client", lambda: self.jwks)

    def token(self, key=None, algorithm="ES256", **claims):
        """A valid token; pass `claim=None` to remove that claim."""
        payload = {
            "sub": str(uuid4()),
            "aud": "authenticated",
            "iss": f"{TEST_SUPABASE_URL}/auth/v1",
            "exp": int(time.time()) + 3600,
            "iat": int(time.time()),
        }
        payload.update(claims)
        payload = {k: v for k, v in payload.items() if v is not None}

        return jwt.encode(
            payload,
            key if key is not None else self.private_key,
            algorithm=algorithm,
            headers={"kid": "test-key"},
        )

    def header(self, **kwargs):
        return {"Authorization": f"Bearer {self.token(**kwargs)}"}


@pytest.fixture
def tokens(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", TEST_SUPABASE_URL)
    return TokenFactory(monkeypatch)
