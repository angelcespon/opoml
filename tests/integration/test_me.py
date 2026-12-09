"""G1-G6: GET /me against the local opoml_test database."""

import importlib
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

main_module = importlib.import_module("app.main")

NOW = datetime(2026, 11, 17, 10, 0, tzinfo=timezone.utc)  # Madrid: 2026-11-17


class FrozenDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW.astimezone(tz) if tz else NOW


@pytest.fixture
def api(v2_schema, tokens, monkeypatch):
    """The API wired to opoml_test. Requests commit, so clean up afterwards."""
    monkeypatch.setattr(main_module, "engine", v2_schema)
    monkeypatch.setattr(main_module, "datetime", FrozenDatetime)

    with TestClient(main_module.app) as client:
        client.engine = v2_schema
        yield client

    with v2_schema.begin() as connection:
        connection.execute(text("TRUNCATE auth.users CASCADE"))


def create_user(api):
    user_id = uuid4()
    with api.engine.begin() as connection:
        connection.execute(
            text("INSERT INTO auth.users (id) VALUES (:id)"), {"id": user_id}
        )
    return user_id


def set_usage(api, user_id, day, reserved, consumed):
    with api.engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO public.daily_usage (user_id, day, reserved, consumed) "
                "VALUES (:u, :d, :r, :c)"
            ),
            {"u": user_id, "d": day, "r": reserved, "c": consumed},
        )


def count_profiles(api, user_id=None):
    with api.engine.connect() as connection:
        if user_id is None:
            return connection.execute(
                text("SELECT count(*) FROM public.user_profiles")
            ).scalar_one()
        return connection.execute(
            text("SELECT count(*) FROM public.user_profiles WHERE user_id = :u"),
            {"u": user_id},
        ).scalar_one()


def get_me(api, tokens, user_id):
    return api.get("/me", headers=tokens.header(sub=str(user_id)))


def test_g1_first_call_creates_profile_with_defaults_and_second_does_not_duplicate(
    api, tokens,
):
    user_id = create_user(api)
    assert count_profiles(api, user_id) == 0

    first = get_me(api, tokens, user_id)

    assert first.status_code == 200
    assert first.json() == {
        "user_id": str(user_id),
        "plan": "free",
        "preferences": {
            "option_count": 3,
            "correction_mode": "end",
            "penalty_mode": "standard",
            "time_limit_seconds": None,
            "view": "one_by_one",
        },
        "usage": {
            "day": "2026-11-17",
            "limit": 100,
            "reserved": 0,
            "consumed": 0,
            "remaining": 100,
        },
    }
    assert count_profiles(api, user_id) == 1

    second = get_me(api, tokens, user_id)

    assert second.status_code == 200
    assert second.json() == first.json()
    assert count_profiles(api, user_id) == 1


def test_g2_remaining_uses_today_only(api, tokens):
    user_id = create_user(api)
    set_usage(api, user_id, "2026-11-17", reserved=10, consumed=20)
    set_usage(api, user_id, "2026-11-16", reserved=50, consumed=40)  # yesterday

    usage = get_me(api, tokens, user_id).json()["usage"]

    assert usage == {
        "day": "2026-11-17", "limit": 100,
        "reserved": 10, "consumed": 20, "remaining": 70,
    }


def test_g2_remaining_never_negative(api, tokens):
    user_id = create_user(api)
    set_usage(api, user_id, "2026-11-17", reserved=80, consumed=50)

    usage = get_me(api, tokens, user_id).json()["usage"]

    assert usage["reserved"] == 80
    assert usage["consumed"] == 50
    assert usage["remaining"] == 0


def test_g2_day_is_the_spanish_day(api, tokens, monkeypatch):
    user_id = create_user(api)
    set_usage(api, user_id, "2026-11-17", reserved=5, consumed=5)
    late = datetime(2026, 11, 16, 23, 30, tzinfo=timezone.utc)  # 00:30 in Madrid

    class LateDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return late.astimezone(tz) if tz else late

    monkeypatch.setattr(main_module, "datetime", LateDatetime)

    usage = get_me(api, tokens, user_id).json()["usage"]

    assert usage["day"] == "2026-11-17"
    assert usage["remaining"] == 90


def test_g4_users_do_not_see_each_others_profile_or_usage(api, tokens):
    user_a, user_b = create_user(api), create_user(api)
    set_usage(api, user_b, "2026-11-17", reserved=30, consumed=40)
    get_me(api, tokens, user_b)  # creates B's profile
    with api.engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE public.user_profiles SET plan = 'pro', "
                "default_option_count = 5 WHERE user_id = :u"
            ),
            {"u": user_b},
        )

    me_a = get_me(api, tokens, user_a).json()
    me_b = get_me(api, tokens, user_b).json()

    assert me_a["user_id"] == str(user_a)
    assert me_a["plan"] == "free"
    assert me_a["preferences"]["option_count"] == 3
    assert me_a["usage"]["reserved"] == 0
    assert me_a["usage"]["consumed"] == 0
    assert me_b["user_id"] == str(user_b)
    assert me_b["plan"] == "pro"
    assert me_b["preferences"]["option_count"] == 5
    assert me_b["usage"]["remaining"] == 30
    assert count_profiles(api) == 2


def test_g5_valid_token_of_a_user_that_does_not_exist_is_401_not_500(api, tokens):
    ghost = uuid4()  # never inserted into auth.users

    response = get_me(api, tokens, ghost)

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert count_profiles(api) == 0


def test_g6_without_token_is_401_and_creates_no_rows(api, tokens):
    create_user(api)

    no_header = api.get("/me")
    bad_token = api.get("/me", headers={"Authorization": "Bearer garbage"})

    assert no_header.status_code == 401
    assert bad_token.status_code == 401
    assert count_profiles(api) == 0
