# main.py

import asyncio
import contextlib
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from app import jobs
from app.attempts import router as attempts_router
from app.auth import get_current_user_id
from app.database import engine
from app.documents import router as documents_router
from app.history import router as history_router
from app.me import MeRead, UnknownUserError, read_me
from app.practices import router as practices_router
from app.topics import router as topics_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    # The watchdog re-runs abandoned background jobs: once at startup, then
    # every minute (see app/jobs.py).
    watchdog = (
        asyncio.create_task(jobs.watchdog_loop())
        if jobs.WATCHDOG_ENABLED
        else None
    )

    yield

    if watchdog is not None:
        watchdog.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await watchdog


def add_cors(app: FastAPI, origins: str) -> None:
    """Let the browser frontend call the API from the listed origins
    (comma-separated). Nothing listed, or "*", allows no other origin."""
    allowed = [
        origin.strip().rstrip("/")
        for origin in origins.split(",")
        if origin.strip() not in ("", "*")
    ]

    if allowed:
        # The token travels in a header, not in a cookie: no credentials.
        app.add_middleware(
            CORSMiddleware,
            allow_origins=allowed,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
            allow_headers=["Authorization", "Content-Type"],
        )


# Crear aplicación web
app = FastAPI(title="OpoML", lifespan=lifespan)
# .env is already loaded here (app.database, imported above).
add_cors(app, os.getenv("FRONTEND_ORIGINS", ""))
app.include_router(topics_router)
app.include_router(documents_router)
app.include_router(practices_router)
app.include_router(attempts_router)
app.include_router(history_router)

# GET
@app.get("/")
def root():
    return {"status": "ok", "service": "OpoML"}

@app.get("/me", response_model=MeRead)
def get_me(user_id: Annotated[UUID, Depends(get_current_user_id)]):
    try:
        # begin(): commit the lazily created profile, roll back on any error.
        with engine.begin() as connection:
            return read_me(connection, user_id, datetime.now(timezone.utc))
    except UnknownUserError:
        raise HTTPException(
            status_code=401,
            detail="Invalid or missing authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )
