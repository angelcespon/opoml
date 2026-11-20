# me.py
#
# The signed-in user's profile and daily usage (GET /me).

from datetime import date, datetime
from uuid import UUID
from zoneinfo import ZoneInfo

import psycopg.errors
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

MADRID = ZoneInfo("Europe/Madrid")

# Daily limit of accepted questions per plan (limits are configurable per plan).
PLAN_DAILY_LIMITS = {"free": 100, "pro": 100, "max": 100}


class UnknownUserError(Exception):
    """The token is valid but the user does not exist in auth.users."""


class Preferences(BaseModel):
    option_count: int
    correction_mode: str
    penalty_mode: str
    time_limit_seconds: int | None
    view: str


class Usage(BaseModel):
    day: date
    limit: int
    reserved: int
    consumed: int
    remaining: int


class MeRead(BaseModel):
    user_id: UUID
    plan: str
    preferences: Preferences
    usage: Usage


def madrid_today(now: datetime) -> date:
    """The calendar day in Spain for an aware instant (stored in UTC)."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")

    return now.astimezone(MADRID).date()


def ensure_profile(connection, user_id: UUID) -> None:
    """Create the profile on the first authenticated request."""
    try:
        connection.execute(
            text(
                """
                INSERT INTO public.user_profiles (user_id)
                VALUES (:user_id)
                ON CONFLICT (user_id) DO NOTHING
                """
            ),
            {"user_id": user_id},
        )
    except IntegrityError as error:
        # A valid token of a user that was deleted afterwards.
        if isinstance(error.orig, psycopg.errors.ForeignKeyViolation):
            raise UnknownUserError from error
        raise


def read_me(connection, user_id: UUID, now: datetime) -> MeRead:
    ensure_profile(connection, user_id)

    profile = connection.execute(
        text(
            """
            SELECT plan, default_option_count, default_correction_mode,
                   default_penalty_mode, default_time_limit_seconds,
                   default_view
            FROM public.user_profiles
            WHERE user_id = :user_id
            """
        ),
        {"user_id": user_id},
    ).one()

    today = madrid_today(now)

    usage = connection.execute(
        text(
            """
            SELECT reserved, consumed
            FROM public.daily_usage
            WHERE user_id = :user_id AND day = :day
            """
        ),
        {"user_id": user_id, "day": today},
    ).one_or_none()

    reserved, consumed = usage if usage is not None else (0, 0)
    limit = PLAN_DAILY_LIMITS[profile.plan]

    return MeRead(
        user_id=user_id,
        plan=profile.plan,
        preferences=Preferences(
            option_count=profile.default_option_count,
            correction_mode=profile.default_correction_mode,
            penalty_mode=profile.default_penalty_mode,
            time_limit_seconds=profile.default_time_limit_seconds,
            view=profile.default_view,
        ),
        usage=Usage(
            day=today,
            limit=limit,
            reserved=reserved,
            consumed=consumed,
            remaining=max(0, limit - reserved - consumed),
        ),
    )
