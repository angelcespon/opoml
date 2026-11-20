# auth.py
#
# Verification of the Supabase access token. FastAPI never sees a secret: the
# token is signed by Supabase with a private key and verified here with the
# matching public key, published as JWKS.

import logging
import os
from functools import lru_cache
from typing import Annotated
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient
from jwt.exceptions import PyJWKClientConnectionError

logger = logging.getLogger(__name__)

# Asymmetric algorithms only. Accepting HS256 here would let anyone who knows
# the public key forge tokens, and "none" would accept unsigned tokens.
ALLOWED_ALGORITHMS = ["ES256", "RS256"]
AUDIENCE = "authenticated"
# Clock skew tolerated between Supabase and this server. Without it, a token
# issued a moment ago is rejected ("not yet valid") when our clock runs behind.
LEEWAY_SECONDS = 5

bearer_scheme = HTTPBearer(auto_error=False)


def supabase_url() -> str:
    url = os.environ.get("SUPABASE_URL", "").rstrip("/")

    if not url:
        logger.error("SUPABASE_URL is not configured")
        raise HTTPException(status_code=503, detail="Authentication unavailable")

    return url


@lru_cache(maxsize=4)
def _jwks_client_for(url: str) -> PyJWKClient:
    # PyJWKClient caches the keys, so Supabase is not called on every request.
    return PyJWKClient(
        f"{url}/auth/v1/.well-known/jwks.json",
        cache_keys=True,
        lifespan=600,
        timeout=5,
    )


def get_jwks_client() -> PyJWKClient:
    # A separate function so tests can replace it without network access.
    return _jwks_client_for(supabase_url())


def _unauthorized() -> HTTPException:
    # The same generic message for every failure: it must not tell an
    # attacker whether the signature, the expiry or the audience was wrong.
    return HTTPException(
        status_code=401,
        detail="Invalid or missing authentication token",
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_user_id(
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(bearer_scheme)
    ],
) -> UUID:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized()

    token = credentials.credentials
    issuer = f"{supabase_url()}/auth/v1"

    try:
        signing_key = get_jwks_client().get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token,
            signing_key.key,
            algorithms=ALLOWED_ALGORITHMS,
            audience=AUDIENCE,
            issuer=issuer,
            leeway=LEEWAY_SECONDS,
            options={"require": ["exp", "sub"]},
        )
    except PyJWKClientConnectionError:
        # Our dependency is down; the token is not necessarily wrong.
        logger.warning("Supabase JWKS endpoint is unreachable")
        raise HTTPException(status_code=503, detail="Authentication unavailable")
    except jwt.PyJWTError as error:
        logger.info("Token rejected: %s", type(error).__name__)
        raise _unauthorized()

    try:
        return UUID(claims["sub"])
    except (ValueError, TypeError, AttributeError):
        logger.info("Token rejected: sub is not a UUID")
        raise _unauthorized()
