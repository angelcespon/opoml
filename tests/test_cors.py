"""CORS: only the listed browser origins may call the API."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.main import add_cors

FRONTEND = "http://localhost:5173"


def client(origins):
    app = FastAPI()
    add_cors(app, origins)

    @app.get("/x")
    def x():
        return {}

    return TestClient(app)


def preflight(origins, origin, method="PUT"):
    return client(origins).options("/x", headers={
        "Origin": origin,
        "Access-Control-Request-Method": method,
        "Access-Control-Request-Headers": "authorization,content-type",
    })


@pytest.mark.parametrize("method", ["GET", "POST", "PUT", "PATCH", "DELETE"])
def test_a_listed_origin_may_call_with_its_token(method):
    response = preflight(f"https://otra.example, {FRONTEND}/", FRONTEND, method)

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == FRONTEND
    allowed = response.headers["access-control-allow-headers"].lower()
    assert "authorization" in allowed
    assert "access-control-allow-credentials" not in response.headers


@pytest.mark.parametrize("origins", [FRONTEND, "", "*", " , "])
def test_any_other_origin_is_not_allowed(origins):
    headers = {"Origin": "https://malo.example"}

    response = client(origins).get("/x", headers=headers)
    refused = preflight(origins, "https://malo.example")

    assert "access-control-allow-origin" not in response.headers
    assert "access-control-allow-origin" not in refused.headers
