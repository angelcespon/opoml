# storage.py
#
# The original PDFs live in a private Supabase Storage bucket. The backend
# talks to the Storage REST API with the service-role key, which can read and
# write every object, so it exists only on the server: it is never returned
# to a client, logged, or put in an error message.

import logging
import os
from pathlib import Path
from typing import BinaryIO
from urllib.parse import quote

import httpx

logger = logging.getLogger(__name__)

BUCKET = "documents"


class StorageError(Exception):
    """Storage failed. The message never contains the key or file content."""


def _config() -> tuple[str, str]:
    url = os.environ.get("SUPABASE_URL", "").rstrip("/")
    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")

    if not url or not key:
        raise StorageError("Storage is not configured")

    return url, key


def _client(timeout: float) -> httpx.Client:
    # A separate function so tests can replace the transport.
    return httpx.Client(timeout=timeout)


def _object_path(path: str, action: str = "") -> str:
    prefix = f"/storage/v1/object/{action}/" if action else "/storage/v1/object/"
    return f"{prefix}{BUCKET}/{quote(path)}"


def _request(
    method: str, relative_url: str, timeout: float = 30.0, **kwargs
) -> httpx.Response:
    url, key = _config()
    headers = {
        "Authorization": f"Bearer {key}",
        "apikey": key,
        **kwargs.pop("headers", {}),
    }

    try:
        with _client(timeout) as client:
            return client.request(
                method, f"{url}{relative_url}", headers=headers, **kwargs
            )
    except httpx.HTTPError as error:
        # Only the exception class: its message could contain the URL.
        logger.warning("Storage request failed: %s", type(error).__name__)
        raise StorageError("Storage is unreachable") from None


def upload(path: str, file: BinaryIO) -> None:
    """Store a PDF. Fails if the path already exists (no silent overwrite)."""
    file.seek(0)
    response = _request(
        "POST",
        _object_path(path),
        timeout=120.0,
        # Bytes, not a stream: httpx then sends a Content-Length (50 MB at most).
        content=file.read(),
        headers={"Content-Type": "application/pdf", "x-upsert": "false"},
    )

    if response.status_code not in (200, 201):
        logger.warning("Storage upload answered %s", response.status_code)
        raise StorageError("Storage upload failed")


def download(path: str, destination: Path) -> None:
    response = _request("GET", _object_path(path), timeout=120.0)

    if response.status_code != 200:
        logger.warning("Storage download answered %s", response.status_code)
        raise StorageError("Storage download failed")

    destination.write_bytes(response.content)


def _is_not_found(response: httpx.Response) -> bool:
    """Supabase answers a DELETE of a missing object with HTTP 400 (seen
    against the real service) and, per its documentation, a JSON body that
    says 404. Any other 400 is a real error and must not be mistaken for
    "already deleted"."""
    try:
        body = response.json()
    except ValueError:
        return False

    return isinstance(body, dict) and (
        str(body.get("statusCode")) == "404" or body.get("error") == "not_found"
    )


def delete(path: str) -> None:
    """Delete an object. A missing object counts as deleted."""
    response = _request("DELETE", _object_path(path))

    if response.status_code in (200, 204, 404):
        return

    if response.status_code == 400 and _is_not_found(response):
        return

    logger.warning("Storage delete answered %s", response.status_code)
    raise StorageError("Storage delete failed")


def signed_url(path: str, expires_in: int = 300) -> str:
    """A temporary URL the browser can open without credentials."""
    response = _request(
        "POST",
        _object_path(path, action="sign"),
        json={"expiresIn": expires_in},
    )

    if response.status_code != 200:
        logger.warning("Storage signing answered %s", response.status_code)
        raise StorageError("Storage signing failed")

    relative = response.json().get("signedURL", "")

    if not relative:
        raise StorageError("Storage signing failed")

    url, _ = _config()

    return f"{url}/storage/v1{relative}"
