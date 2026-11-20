"""A1-A10 (token verification) and the pure part of G3 (madrid_today)."""

import time
from datetime import datetime, timezone
from uuid import UUID, uuid4

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from jwt.exceptions import PyJWKClientConnectionError

from app.auth import get_current_user_id
from app.me import madrid_today

app = FastAPI()


@app.get("/who")
def who(user_id: UUID = Depends(get_current_user_id)):
    return {"user_id": str(user_id)}


@pytest.fixture
def client():
    return TestClient(app)


def test_a1_missing_or_non_bearer_header_is_401(client, tokens):
    token = tokens.token()

    for headers in (
        {},
        {"Authorization": f"Basic {token}"},
        {"Authorization": f"Token {token}"},
        {"Authorization": token},
    ):
        response = client.get("/who", headers=headers)
        assert response.status_code == 401, headers
        assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize("token", ["garbage", "a.b.c", "", "Bearer"])
def test_a2_malformed_token_is_401(client, tokens, token):
    response = client.get("/who", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401


def test_a3_signature_from_another_key_is_401(client, tokens):
    other_key = ec.generate_private_key(ec.SECP256R1())

    response = client.get("/who", headers=tokens.header(key=other_key))

    assert response.status_code == 401


def test_a4_expired_token_is_401(client, tokens):
    response = client.get(
        "/who", headers=tokens.header(exp=int(time.time()) - 10)
    )

    assert response.status_code == 401


def test_a4_small_clock_skew_is_tolerated(client, tokens):
    # Our clock 3 s behind Supabase: the token's iat is 3 s in the future.
    response = client.get(
        "/who", headers=tokens.header(iat=int(time.time()) + 3)
    )

    assert response.status_code == 200


def test_a4_large_clock_skew_is_401(client, tokens):
    response = client.get(
        "/who", headers=tokens.header(iat=int(time.time()) + 60)
    )

    assert response.status_code == 401


def test_a4_token_without_exp_is_401(client, tokens):
    assert client.get("/who", headers=tokens.header(exp=None)).status_code == 401


def test_a5_wrong_audience_or_issuer_is_401(client, tokens):
    assert client.get("/who", headers=tokens.header(aud="anon")).status_code == 401
    assert client.get("/who", headers=tokens.header(aud=None)).status_code == 401
    assert client.get(
        "/who", headers=tokens.header(iss="https://evil.example/auth/v1")
    ).status_code == 401
    assert client.get("/who", headers=tokens.header(iss=None)).status_code == 401


def test_a6_hs256_token_is_401(client, tokens):
    headers = tokens.header(key="a-shared-secret-of-32-bytes-or-more!", algorithm="HS256")

    assert client.get("/who", headers=headers).status_code == 401


def test_a6_unsigned_none_token_is_401(client, tokens):
    payload = {
        "sub": str(uuid4()),
        "aud": "authenticated",
        "iss": "https://test-project.supabase.co/auth/v1",
        "exp": int(time.time()) + 3600,
    }
    token = jwt.encode(payload, None, algorithm="none")

    response = client.get("/who", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401


@pytest.mark.parametrize("sub", [None, "not-a-uuid", "", 12345])
def test_a7_missing_or_invalid_sub_is_401(client, tokens, sub):
    response = client.get("/who", headers=tokens.header(sub=sub))

    assert response.status_code == 401


def test_a8_valid_es256_token_returns_the_uuid(client, tokens):
    user_id = uuid4()

    response = client.get("/who", headers=tokens.header(sub=str(user_id)))

    assert response.status_code == 200
    assert response.json() == {"user_id": str(user_id)}


def test_a8_valid_rs256_token_is_accepted(client, tokens):
    rsa_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    tokens.jwks.public_key = rsa_key.public_key()
    user_id = uuid4()

    response = client.get(
        "/who",
        headers=tokens.header(key=rsa_key, algorithm="RS256", sub=str(user_id)),
    )

    assert response.status_code == 200
    assert response.json()["user_id"] == str(user_id)


def test_a9_unreachable_jwks_is_503_not_401(client, tokens):
    tokens.jwks.error = PyJWKClientConnectionError("down")

    response = client.get("/who", headers=tokens.header())

    assert response.status_code == 503


def test_a9_missing_supabase_url_is_503(client, tokens, monkeypatch):
    monkeypatch.delenv("SUPABASE_URL")

    assert client.get("/who", headers=tokens.header()).status_code == 503


def test_a10_401_message_does_not_reveal_the_reason(client, tokens):
    other_key = ec.generate_private_key(ec.SECP256R1())
    failures = [
        client.get("/who"),
        client.get("/who", headers={"Authorization": "Bearer garbage"}),
        client.get("/who", headers=tokens.header(key=other_key)),
        client.get("/who", headers=tokens.header(exp=int(time.time()) - 10)),
        client.get("/who", headers=tokens.header(aud="anon")),
        client.get("/who", headers=tokens.header(sub="not-a-uuid")),
    ]

    bodies = {response.text for response in failures}

    assert all(response.status_code == 401 for response in failures)
    assert len(bodies) == 1
    for word in ("expired", "signature", "audience", "issuer", "uuid"):
        assert word not in bodies.copy().pop().lower()


# G3 (pure part): the day is the Spanish calendar day, not the UTC one.

@pytest.mark.parametrize(
    "utc, expected",
    [
        # Winter (UTC+1): 23:30 UTC is already the next day in Spain.
        (datetime(2026, 11, 16, 23, 30, tzinfo=timezone.utc), "2026-11-17"),
        (datetime(2026, 11, 16, 22, 59, tzinfo=timezone.utc), "2026-11-16"),
        # Summer (UTC+2): 22:30 UTC is already the next day.
        (datetime(2026, 7, 15, 22, 30, tzinfo=timezone.utc), "2026-07-16"),
        (datetime(2026, 7, 15, 21, 59, tzinfo=timezone.utc), "2026-07-15"),
        # Spring change (29 March 2026, 01:00 UTC): +1 before, +2 after.
        (datetime(2026, 3, 28, 23, 30, tzinfo=timezone.utc), "2026-03-29"),
        (datetime(2026, 3, 29, 21, 30, tzinfo=timezone.utc), "2026-03-29"),
        (datetime(2026, 3, 29, 22, 30, tzinfo=timezone.utc), "2026-03-30"),
        # Autumn change (25 October 2026, 01:00 UTC): +2 before, +1 after.
        (datetime(2026, 10, 24, 22, 30, tzinfo=timezone.utc), "2026-10-25"),
        (datetime(2026, 10, 25, 22, 30, tzinfo=timezone.utc), "2026-10-25"),
        (datetime(2026, 10, 25, 23, 30, tzinfo=timezone.utc), "2026-10-26"),
    ],
)
def test_g3_madrid_today(utc, expected):
    assert madrid_today(utc).isoformat() == expected


def test_g3_madrid_today_rejects_naive_datetimes():
    with pytest.raises(ValueError):
        madrid_today(datetime(2026, 11, 16, 23, 30))
