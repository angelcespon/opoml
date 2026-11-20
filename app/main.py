# main.py

from datetime import datetime, timezone
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException

from app.auth import get_current_user_id
from app.database import engine
from app.me import MeRead, UnknownUserError, read_me

# Crear aplicación web
app = FastAPI(title="OpoML")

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
