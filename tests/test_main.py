import pytest
from fastapi.testclient import TestClient
from app.main import app


def test_root():
    with TestClient(app) as client:
        response = client.get("/")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "OpoML",
    }


# R1: routes removed in V2 step 1 no longer exist (404, not 401).
@pytest.mark.parametrize(
    "method, path",
    [
        ("get", "/topics"),
        ("get", "/topics/1"),
        ("post", "/topics"),
        ("post", "/topics/validate"),
        ("get", "/questions/1"),
        ("post", "/questions"),
        ("get", "/attempts/1"),
        ("get", "/attempts/1/review"),
        ("post", "/attempts"),
        ("get", "/topics/1/performance"),
        ("post", "/documents/1/ask"),
        ("post", "/documents/1/generate-questions"),
    ],
)
def test_removed_routes_return_404(method, path):
    with TestClient(app) as client:
        response = getattr(client, method)(path)

    assert response.status_code == 404
