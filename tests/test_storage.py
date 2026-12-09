"""Supabase Storage client: requests are checked with a mocked transport, so
no network is used. The service-role key must never leak."""

import io
import logging

import httpx
import pytest

from app import storage

KEY = "service-role-key-SECRET"
URL = "https://project.supabase.co"


@pytest.fixture
def requests(monkeypatch):
    """Records every request; set `requests.respond` to change the answer."""
    monkeypatch.setenv("SUPABASE_URL", URL)
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", KEY)
    seen = []

    class Recorder:
        sent = seen
        respond = staticmethod(lambda request: httpx.Response(200, json={}))

    def handler(request):
        seen.append(request)
        return Recorder.respond(request)

    monkeypatch.setattr(
        storage,
        "_client",
        lambda timeout: httpx.Client(transport=httpx.MockTransport(handler)),
    )

    return Recorder


def test_upload_posts_the_pdf_with_the_service_key(requests):
    storage.upload("user-1/doc.pdf", io.BytesIO(b"%PDF-1.4 content"))

    request = requests.sent[0]
    assert request.method == "POST"
    assert str(request.url) == f"{URL}/storage/v1/object/documents/user-1/doc.pdf"
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert request.headers["apikey"] == KEY
    assert request.headers["content-type"] == "application/pdf"
    assert request.headers["x-upsert"] == "false"
    assert request.read() == b"%PDF-1.4 content"


def test_upload_sends_the_whole_file_even_if_it_was_already_read(requests):
    file = io.BytesIO(b"%PDF-abcdef")
    file.read()  # the hash step leaves the cursor at the end

    storage.upload("u/d.pdf", file)

    assert requests.sent[0].read() == b"%PDF-abcdef"


@pytest.mark.parametrize("status", [400, 401, 403, 409, 500])
def test_upload_errors_do_not_leak_the_key(requests, status, caplog):
    requests.respond = lambda request: httpx.Response(status, text=f"bad {KEY}")

    with caplog.at_level(logging.DEBUG):
        with pytest.raises(storage.StorageError) as error:
            storage.upload("u/d.pdf", io.BytesIO(b"%PDF-"))

    assert KEY not in str(error.value)
    assert KEY not in caplog.text


def test_network_failures_become_storage_errors_without_the_url(
    requests, caplog
):
    def boom(request):
        raise httpx.ConnectError(f"cannot reach {URL} with {KEY}")

    requests.respond = boom

    with caplog.at_level(logging.DEBUG):
        with pytest.raises(storage.StorageError) as error:
            storage.delete("u/d.pdf")

    assert KEY not in str(error.value) and URL not in str(error.value)
    assert KEY not in caplog.text and URL not in caplog.text


@pytest.mark.parametrize("missing", ["SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY"])
def test_missing_configuration_fails_without_sending_anything(
    requests, monkeypatch, missing
):
    monkeypatch.delenv(missing)

    with pytest.raises(storage.StorageError):
        storage.signed_url("u/d.pdf")

    assert requests.sent == []


def test_download_writes_the_file(requests, tmp_path):
    requests.respond = lambda request: httpx.Response(200, content=b"%PDF-data")
    destination = tmp_path / "out.pdf"

    storage.download("u/d.pdf", destination)

    assert requests.sent[0].method == "GET"
    assert destination.read_bytes() == b"%PDF-data"


def test_download_failure_is_an_error_and_writes_nothing(requests, tmp_path):
    requests.respond = lambda request: httpx.Response(404)
    destination = tmp_path / "out.pdf"

    with pytest.raises(storage.StorageError):
        storage.download("u/d.pdf", destination)

    assert not destination.exists()


@pytest.mark.parametrize("status, ok", [(200, True), (204, True), (404, True),
                                        (500, False), (403, False), (400, False)])
def test_delete_treats_a_missing_file_as_deleted(requests, status, ok):
    requests.respond = lambda request: httpx.Response(status)

    if ok:
        storage.delete("u/d.pdf")
    else:
        with pytest.raises(storage.StorageError):
            storage.delete("u/d.pdf")

    assert requests.sent[0].method == "DELETE"


@pytest.mark.parametrize(
    "response, ok",
    [
        # HTTP 400 is what the real service answers for a missing object; the
        # body shape follows Supabase's documentation (confirm with the check script).
        (httpx.Response(400, json={"statusCode": "404", "error": "not_found",
                                   "message": "Object not found"}), True),
        (httpx.Response(400, json={"error": "not_found"}), True),
        # Any other 400 is a real error, not "already deleted".
        (httpx.Response(400, json={"statusCode": "400", "error": "InvalidKey"}), False),
        (httpx.Response(400, text="not json"), False),
        (httpx.Response(400, json=["404"]), False),
    ],
)
def test_delete_of_a_missing_object_answered_with_400_counts_as_deleted(
    requests, response, ok
):
    requests.respond = lambda request: response

    if ok:
        storage.delete("u/d.pdf")
    else:
        with pytest.raises(storage.StorageError):
            storage.delete("u/d.pdf")


def test_signed_url_is_absolute_and_asks_for_a_short_expiry(requests):
    requests.respond = lambda request: httpx.Response(
        200, json={"signedURL": "/object/sign/documents/u/d.pdf?token=abc"}
    )

    link = storage.signed_url("u/d.pdf", expires_in=120)

    assert link == f"{URL}/storage/v1/object/sign/documents/u/d.pdf?token=abc"
    request = requests.sent[0]
    assert request.method == "POST"
    assert request.url.path == "/storage/v1/object/sign/documents/u/d.pdf"
    assert b'"expiresIn":120' in request.read().replace(b" ", b"")


@pytest.mark.parametrize("body", [{}, {"signedURL": ""}])
def test_signing_without_a_url_is_an_error(requests, body):
    requests.respond = lambda request: httpx.Response(200, json=body)

    with pytest.raises(storage.StorageError):
        storage.signed_url("u/d.pdf")
