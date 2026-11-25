"""Manual check of app/storage.py against the REAL Supabase Storage.

Run from the project root with the virtual environment active:

    python scripts/check_storage.py

It reads SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY from your .env INSIDE this
process and never prints them (nor any signed URL). It only touches objects
under `healthcheck/` in the private bucket `documents`, and deletes them at
the end. It does not use the database.
"""

import io
import sys
import tempfile
import uuid
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

import httpx
from dotenv import load_dotenv
from pypdf import PdfWriter

load_dotenv(PROJECT_ROOT / ".env")

import os

from app import storage

results = []


def check(name, ok, detail=""):
    results.append(ok)
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" - {detail}" if detail else ""))
    return ok


def raises_storage_error(function, *args):
    try:
        function(*args)
    except storage.StorageError:
        return True
    return False


# 0. Configuration (only whether it is set, never the values).
url = os.environ.get("SUPABASE_URL", "").rstrip("/")
key_present = bool(os.environ.get("SUPABASE_SERVICE_ROLE_KEY"))
check("SUPABASE_URL is set", bool(url))
check("SUPABASE_SERVICE_ROLE_KEY is set", key_present)

if not (url and key_present):
    print("\nSet the missing variable(s) in .env and run again.")
    sys.exit(1)

# A tiny but valid PDF (one blank page).
writer = PdfWriter()
writer.add_blank_page(width=200, height=200)
buffer = io.BytesIO()
writer.write(buffer)
pdf = buffer.getvalue()

path = f"healthcheck/{uuid.uuid4()}.pdf"

try:
    # 1. Upload.
    try:
        storage.upload(path, io.BytesIO(pdf))
        check("upload to the private bucket 'documents'", True)
    except storage.StorageError:
        check("upload to the private bucket 'documents'", False,
              "is the bucket created? is the key the service_role key? "
              "see the log line above for the HTTP status")
        raise SystemExit(1)

    # 2. A second upload to the same path must NOT overwrite.
    check("second upload to the same path is refused (x-upsert false)",
          raises_storage_error(storage.upload, path, io.BytesIO(b"%PDF-other")))

    # 3. Download returns exactly what was stored.
    local = Path(tempfile.gettempdir()) / f"opoml-{uuid.uuid4()}.pdf"
    try:
        storage.download(path, local)
        check("download returns the same bytes", local.read_bytes() == pdf)
    except storage.StorageError:
        check("download returns the same bytes", False)
    finally:
        local.unlink(missing_ok=True)

    # 4. Signed URL: opens without credentials and returns the file.
    try:
        link = storage.signed_url(path, expires_in=60)
        response = httpx.get(link, timeout=30)
        check("signed URL downloads the file without credentials",
              response.status_code == 200 and response.content == pdf,
              f"HTTP {response.status_code}")
        check("signed URL is on the project's own host",
              link.startswith(f"{url}/storage/v1/"))
    except storage.StorageError:
        check("signed URL downloads the file without credentials", False)

    # 5. The bucket is private: no access without a signature.
    anonymous = httpx.get(f"{url}/storage/v1/object/documents/{path}", timeout=30)
    check("no access to the object without credentials",
          anonymous.status_code != 200, f"HTTP {anonymous.status_code}")
    public = httpx.get(f"{url}/storage/v1/object/public/documents/{path}", timeout=30)
    check("the bucket is not public",
          public.status_code != 200, f"HTTP {public.status_code}")
finally:
    # 6. Delete, twice: a missing object must count as deleted.
    try:
        storage.delete(path)
        check("delete works", True)
        raw = storage._request("DELETE", storage._object_path(path))
        print(f"       missing-object delete: HTTP {raw.status_code}, body: {raw.text[:200]}")
        check("deleting a missing object is accepted by the app",
              raises_storage_error(storage.delete, path) is False)
    except storage.StorageError:
        check("delete works", False)

    # After a delete the object should stop being served. If a CDN cache keeps
    # it, it may take a while: look at the status and the cache headers (not
    # secret) for up to about 2 minutes (0, 5, 15, 35, 65, 95 and 125 s).
    import time

    served_after = None
    for wait in (0, 5, 10, 20, 30, 30, 30):
        time.sleep(wait)
        probe = storage._request("GET", storage._object_path(path))
        headers = {name: probe.headers.get(name) for name in
                   ("cache-control", "cf-cache-status", "age", "etag")
                   if probe.headers.get(name)}
        print(f"       GET after delete (+{wait}s): HTTP {probe.status_code} {headers}")
        if probe.status_code != 200:
            served_after = False
            break
        served_after = True
    check("the object is no longer served after delete", served_after is False,
          "still served after ~2 minutes" if served_after else "")

print()
print(f"{sum(results)}/{len(results)} checks passed")
sys.exit(0 if all(results) else 1)
