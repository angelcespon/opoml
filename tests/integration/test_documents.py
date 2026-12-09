"""D1-D19: documents (upload, processing, library, deletion, folder links)
against the local opoml_test database. Storage and OpenAI are simulated."""

import logging
import re
from io import BytesIO
from uuid import uuid4

import pytest
from pypdf import PdfWriter
from sqlalchemy import text
from v2_support import Builder

from app import documents, jobs, process_document, storage
from app.process_document import Embeddings

SERVICE_KEY = "service-role-key-SECRET"


# --- helpers ----------------------------------------------------------------


def make_pdf(pages):
    """A small real PDF whose pages contain the given texts (Latin-1 letters
    such as ñ are supported). Built by hand so no extra library is needed."""
    count = len(pages)
    kids = " ".join(f"{4 + 2 * index} 0 R" for index in range(count))
    objects = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        2: f"<< /Type /Pages /Kids [{kids}] /Count {count} >>".encode(),
        3: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
           b"/Encoding /WinAnsiEncoding >>",
    }

    for index, page_text in enumerate(pages):
        words = page_text.split()
        lines = [" ".join(words[i:i + 10]) for i in range(0, len(words), 10)]
        shown = " ".join(
            "(" + line.replace("\\", "\\\\").replace("(", "\\(")
            .replace(")", "\\)") + ") Tj T*"
            for line in lines
        )
        stream = f"BT /F1 10 Tf 12 TL 40 780 Td {shown} ET".encode("cp1252")
        page_id, content_id = 4 + 2 * index, 5 + 2 * index
        objects[page_id] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Contents {content_id} 0 R "
            f"/Resources << /Font << /F1 3 0 R >> >> >>"
        ).encode()
        objects[content_id] = (
            f"<< /Length {len(stream)} >>\nstream\n".encode()
            + stream + b"\nendstream"
        )

    body, offsets = b"%PDF-1.4\n", {}

    for number in sorted(objects):
        offsets[number] = len(body)
        body += f"{number} 0 obj\n".encode() + objects[number] + b"\nendobj\n"

    xref = len(body)
    size = max(objects) + 1
    body += f"xref\n0 {size}\n0000000000 65535 f \n".encode()
    body += b"".join(f"{offsets[n]:010d} 00000 n \n".encode()
                     for n in range(1, size))
    body += (f"trailer\n<< /Size {size} /Root 1 0 R >>\n"
             f"startxref\n{xref}\n%%EOF\n").encode()

    return body


def unique_pdf(*pages):
    return make_pdf(list(pages) or [f"texto de prueba {uuid4()}"])


def blank_pdf():
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    buffer = BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def encrypted_pdf():
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    writer.encrypt("secret-password")
    buffer = BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def upload(api, user, pdf, filename="document.pdf"):
    return api.post(
        "/documents",
        files={"file": (filename, pdf, "application/pdf")},
        headers=user.headers,
    )


def upload_ok(api, user, *pages):
    response = upload(api, user, unique_pdf(*pages))
    assert response.status_code == 202, response.text
    return response.json()["id"]


def get_document(api, user, document_id):
    return api.get(f"/documents/{document_id}", headers=user.headers)


def make_topic(api, user, name, parent_id=None):
    response = api.post("/topics", json={"name": name, "parent_id": parent_id},
                        headers=user.headers)
    assert response.status_code == 201
    return response.json()["id"]


def count(api, table, where="TRUE", **params):
    return api.sql(f"SELECT count(*) FROM public.{table} WHERE {where}",
                   **params)[0][0]


class FakeStorage:
    def __init__(self):
        self.objects = {}
        self.fail_upload = self.fail_delete = False
        self.fail_download = self.fail_sign = False

    def upload(self, path, file):
        if self.fail_upload:
            raise storage.StorageError("upload failed")
        file.seek(0)
        self.objects[path] = file.read()

    def download(self, path, destination):
        if self.fail_download or path not in self.objects:
            raise storage.StorageError("download failed")
        destination.write_bytes(self.objects[path])

    def delete(self, path):
        if self.fail_delete:
            raise storage.StorageError("delete failed")
        self.objects.pop(path, None)

    def signed_url(self, path, expires_in=300):
        if self.fail_sign:
            raise storage.StorageError("signing failed")
        return f"https://signed.example/{path}?expires={expires_in}"


@pytest.fixture
def fake_storage(monkeypatch):
    fake = FakeStorage()
    for name in ("upload", "download", "delete", "signed_url"):
        monkeypatch.setattr(storage, name, getattr(fake, name))
    return fake


@pytest.fixture
def embeddings(monkeypatch):
    calls = []

    def fake_embed(texts):
        calls.append(list(texts))
        return Embeddings(
            [[0.1] * 1536 for _ in texts], "text-embedding-3-small",
            10 * len(texts),
        )

    monkeypatch.setattr(process_document, "embed_texts", fake_embed)
    return calls


@pytest.fixture
def lib(api, fake_storage, embeddings):
    """The API plus simulated Storage and embeddings."""
    api.storage = fake_storage
    api.embed_calls = embeddings
    return api


# --- D1: upload and processing --------------------------------------------------


def test_d1_a_pdf_is_uploaded_processed_and_chunked(lib):
    alice = lib.new_user()

    response = upload(lib, alice, unique_pdf("Primera página.", "Segunda página."))

    assert response.status_code == 202
    assert response.json()["status"] == "processing"
    document_id = response.json()["id"]

    ready = get_document(lib, alice, document_id).json()
    assert ready["status"] == "ready"
    assert ready["page_count"] == 2
    assert ready["chunk_count"] == 1
    assert ready["error_message"] is None

    chunk = lib.sql("SELECT page_numbers, token_count, content, "
                    "extensions.vector_dims(embedding) FROM public.document_chunks "
                    "WHERE document_id = :d", d=document_id)[0]
    assert list(chunk[0]) == [1, 2]
    assert chunk[1] > 0
    assert "Primera página" in chunk[2]
    assert chunk[3] == 1536

    job = lib.sql("SELECT status, attempts, tokens_in FROM public.jobs "
                  "WHERE document_id = :d", d=document_id)[0]
    assert (job[0], job[1]) == ("succeeded", 1) and job[2] > 0

    stored = lib.sql("SELECT storage_path, chunking_method, chunk_size, "
                     "chunk_overlap FROM public.documents WHERE id = :d",
                     d=document_id)[0]
    assert re.fullmatch(rf"{alice.id}/[0-9a-f-]{{36}}\.pdf", stored[0])
    assert stored[0] in lib.storage.objects
    assert stored[1:] == ("token_window", 700, 70)


def test_d1_a_long_document_becomes_several_chunks_with_their_pages(lib):
    alice = lib.new_user()
    pages = [" ".join([word] * 500) for word in ("uno", "dos", "tres")]

    document_id = upload_ok(lib, alice, *pages)

    rows = lib.sql("SELECT chunk_number, page_numbers FROM "
                   "public.document_chunks WHERE document_id = :d "
                   "ORDER BY chunk_number", d=document_id)
    assert len(rows) >= 2
    assert [row[0] for row in rows] == list(range(1, len(rows) + 1))
    assert list(rows[0][1]) == [1, 2]
    assert list(rows[-1][1])[-1] == 3
    assert len(lib.embed_calls[0]) == len(rows)


def test_d1_accents_survive_the_whole_pipeline(lib):
    alice = lib.new_user()

    document_id = upload_ok(lib, alice, "El niño comió piña en España.")

    content = lib.sql("SELECT content FROM public.document_chunks "
                      "WHERE document_id = :d", d=document_id)[0][0]
    assert content == "El niño comió piña en España."


# --- D2: duplicates ---------------------------------------------------------------


def test_d2_the_same_pdf_twice_is_a_409_and_stores_nothing_more(lib):
    alice, bob = lib.new_user(), lib.new_user()
    pdf = unique_pdf("Contenido repetido")
    assert upload(lib, alice, pdf).status_code == 202

    again = upload(lib, alice, pdf)
    other_user = upload(lib, bob, pdf)

    assert again.status_code == 409
    assert other_user.status_code == 202
    assert count(lib, "documents", "user_id = :u", u=alice.id) == 1
    assert count(lib, "jobs", "user_id = :u", u=alice.id) == 1
    assert len(lib.storage.objects) == 2


def test_d2_after_deleting_the_same_pdf_can_be_uploaded_again(lib):
    alice = lib.new_user()
    pdf = unique_pdf("Contenido que se borra")
    first = upload(lib, alice, pdf).json()["id"]
    assert lib.delete(f"/documents/{first}", headers=alice.headers).status_code == 204

    again = upload(lib, alice, pdf)

    assert again.status_code == 202
    assert again.json()["id"] != first


# --- D3: invalid files ------------------------------------------------------------


@pytest.mark.parametrize("content", [b"", b"just text, not a pdf", b"%PD"])
def test_d3_files_that_are_not_pdfs_are_422(lib, content):
    alice = lib.new_user()

    response = upload(lib, alice, content)

    assert response.status_code == 422
    assert count(lib, "documents") == 0 and count(lib, "jobs") == 0
    assert lib.storage.objects == {}


def test_d3_a_missing_file_field_is_422(lib):
    alice = lib.new_user()

    response = lib.post("/documents", headers=alice.headers)

    assert response.status_code == 422


def test_d3_files_over_the_limit_are_413_and_store_nothing(lib, monkeypatch):
    monkeypatch.setattr(documents, "MAX_UPLOAD_BYTES", 100)
    alice = lib.new_user()
    small_but_over = b"%PDF-" + b"0" * 5000          # over 100, under 100 + 64 KB
    far_over = b"%PDF-" + b"0" * (100 + 70000)       # rejected by Content-Length

    for content in (small_but_over, far_over):
        assert upload(lib, alice, content).status_code == 413

    assert count(lib, "documents") == 0 and count(lib, "jobs") == 0
    assert lib.storage.objects == {}


def test_d3_a_file_exactly_at_the_limit_is_accepted(lib, monkeypatch):
    alice = lib.new_user()
    pdf = unique_pdf("Justo en el límite")
    monkeypatch.setattr(documents, "MAX_UPLOAD_BYTES", len(pdf))

    assert upload(lib, alice, pdf).status_code == 202


# --- D4: documents that cannot be processed ----------------------------------------


@pytest.mark.parametrize(
    "pdf, message",
    [
        (blank_pdf(), process_document.NO_TEXT_MESSAGE),
        (encrypted_pdf(), process_document.UNREADABLE_MESSAGE),
        (b"%PDF-1.4\nthis is garbage, not a pdf", process_document.UNREADABLE_MESSAGE),
    ],
    ids=["scanned-no-text", "encrypted", "corrupt"],
)
def test_d4_unprocessable_pdfs_fail_with_a_safe_message(lib, pdf, message):
    alice = lib.new_user()

    response = upload(lib, alice, pdf)

    assert response.status_code == 202
    document = get_document(lib, alice, response.json()["id"]).json()
    assert document["status"] == "failed"
    assert document["error_message"] == message
    assert document["chunk_count"] == 0
    job = lib.sql("SELECT status, attempts FROM public.jobs")[0]
    assert tuple(job) == ("failed", 1)  # permanent: not retried
    assert lib.embed_calls == []


def test_d4_a_failed_document_can_be_deleted_and_uploaded_again(lib):
    alice = lib.new_user()
    pdf = blank_pdf()
    failed = upload(lib, alice, pdf).json()["id"]

    assert upload(lib, alice, pdf).status_code == 409
    assert lib.delete(f"/documents/{failed}", headers=alice.headers).status_code == 204
    assert upload(lib, alice, pdf).status_code == 202


def test_d4_a_storage_download_error_is_retried_not_permanent(lib):
    alice = lib.new_user()
    lib.storage.fail_download = True

    document_id = upload_ok(lib, alice, "Texto cualquiera")

    job = lib.sql("SELECT status, attempts FROM public.jobs")[0]
    assert tuple(job) == ("queued", 1)
    assert get_document(lib, alice, document_id).json()["status"] == "processing"

    lib.storage.fail_download = False
    job_id = lib.sql("SELECT id FROM public.jobs")[0][0]
    jobs.run_job(job_id)

    assert get_document(lib, alice, document_id).json()["status"] == "ready"


# --- D5: storage failure on upload ---------------------------------------------------


def test_d5_a_storage_failure_on_upload_is_a_502_and_leaves_no_rows(lib):
    alice = lib.new_user()
    pdf = unique_pdf("No se podrá guardar")
    lib.storage.fail_upload = True

    response = upload(lib, alice, pdf)

    assert response.status_code == 502
    assert count(lib, "documents") == 0 and count(lib, "jobs") == 0

    lib.storage.fail_upload = False
    assert upload(lib, alice, pdf).status_code == 202  # simply try again


# --- D6 / D7: idempotence and the attempt token --------------------------------------


def test_d6_running_the_job_twice_does_not_duplicate_chunks(lib):
    alice = lib.new_user()
    document_id = upload_ok(lib, alice, " ".join(["palabra"] * 1500))
    before = count(lib, "document_chunks", "document_id = :d", d=document_id)
    assert before >= 2

    lib.sql("UPDATE public.jobs SET status = 'queued'")
    job_id = lib.sql("SELECT id FROM public.jobs")[0][0]
    jobs.run_job(job_id)

    assert count(lib, "document_chunks", "document_id = :d", d=document_id) == before
    numbers = [r[0] for r in lib.sql(
        "SELECT chunk_number FROM public.document_chunks WHERE document_id = :d "
        "ORDER BY chunk_number", d=document_id)]
    assert numbers == list(range(1, before + 1))
    assert get_document(lib, alice, document_id).json()["status"] == "ready"


def test_d7_a_run_that_lost_the_job_writes_nothing(lib, monkeypatch):
    alice = lib.new_user()

    def embed_while_the_watchdog_replaces_this_run(texts):
        # Another run claims the job (attempts 1 -> 2) while we embed.
        lib.sql("UPDATE public.jobs SET attempts = attempts + 1")
        return Embeddings([[0.1] * 1536 for _ in texts], "m", 10)

    monkeypatch.setattr(process_document, "embed_texts",
                        embed_while_the_watchdog_replaces_this_run)

    document_id = upload_ok(lib, alice, "Texto del documento")

    assert count(lib, "document_chunks", "document_id = :d", d=document_id) == 0
    assert get_document(lib, alice, document_id).json()["status"] == "processing"
    job = lib.sql("SELECT status, attempts FROM public.jobs")[0]
    assert tuple(job) == ("running", 2)  # the new owner keeps it


def test_d7_a_document_deleted_before_processing_is_never_processed(
    lib, monkeypatch
):
    alice = lib.new_user()
    real_run_job = jobs.run_job
    monkeypatch.setattr(jobs, "run_job", lambda job_id: None)  # not right away
    document_id = upload_ok(lib, alice, "Se borrará antes de procesarse")
    monkeypatch.setattr(jobs, "run_job", real_run_job)
    job_id = lib.sql("SELECT id FROM public.jobs")[0][0]

    assert lib.delete(f"/documents/{document_id}",
                      headers=alice.headers).status_code == 204
    jobs.run_job(job_id)  # the job finally runs

    assert count(lib, "document_chunks") == 0
    assert lib.embed_calls == []
    job = lib.sql("SELECT status, attempts FROM public.jobs")[0]
    assert tuple(job) == ("failed", 1)  # permanent: nothing to process
    assert get_document(lib, alice, document_id).status_code == 404


# --- D8 lives in tests/test_chunk_tokens.py ---------------------------------------------


# --- D9: isolation ------------------------------------------------------------------


def test_d9_users_cannot_see_or_touch_each_others_documents(lib):
    alice, bob = lib.new_user(), lib.new_user()
    bobs_doc = upload_ok(lib, bob, "Documento de Bob")
    bobs_topic = make_topic(lib, bob, "Bob")
    alices_topic = make_topic(lib, alice, "Alice")
    alices_doc = upload_ok(lib, alice, "Documento de Alice")

    assert lib.get("/documents", headers=alice.headers).json()[0]["id"] == alices_doc
    assert len(lib.get("/documents", headers=alice.headers).json()) == 1
    for call in (
        lambda: get_document(lib, alice, bobs_doc),
        lambda: lib.patch(f"/documents/{bobs_doc}", json={"filename": "x.pdf"},
                          headers=alice.headers),
        lambda: lib.get(f"/documents/{bobs_doc}/file", headers=alice.headers),
        lambda: lib.delete(f"/documents/{bobs_doc}", headers=alice.headers),
        lambda: lib.put(f"/topics/{alices_topic}/documents/{bobs_doc}",
                        headers=alice.headers),
        lambda: lib.put(f"/topics/{bobs_topic}/documents/{alices_doc}",
                        headers=alice.headers),
        lambda: lib.get(f"/topics/{bobs_topic}/documents", headers=alice.headers),
        lambda: lib.delete(f"/topics/{bobs_topic}/documents/{bobs_doc}",
                           headers=alice.headers),
    ):
        assert call().status_code == 404

    assert get_document(lib, bob, bobs_doc).json()["filename"] == "document.pdf"
    assert count(lib, "document_topics") == 0


def test_d9_every_stored_path_starts_with_the_uploaders_id(lib):
    alice, bob = lib.new_user(), lib.new_user()
    upload_ok(lib, alice, "A")
    upload_ok(lib, bob, "B")

    for user_id, path in lib.sql("SELECT user_id, storage_path FROM public.documents"):
        assert path.startswith(f"{user_id}/")


# --- D10: folder links --------------------------------------------------------------------


def test_d10_link_unlink_and_list_by_folder(lib):
    alice = lib.new_user()
    document_id = upload_ok(lib, alice, "Para la carpeta")
    law = make_topic(lib, alice, "Law")
    civil = make_topic(lib, alice, "Civil", law)

    put = lib.put(f"/topics/{civil}/documents/{document_id}", headers=alice.headers)
    again = lib.put(f"/topics/{civil}/documents/{document_id}", headers=alice.headers)

    assert (put.status_code, again.status_code) == (204, 204)
    assert count(lib, "document_topics") == 1
    assert get_document(lib, alice, document_id).json()["topic_ids"] == [civil]

    direct = lib.get(f"/topics/{civil}/documents", headers=alice.headers).json()
    in_parent = lib.get(f"/topics/{law}/documents", headers=alice.headers).json()
    recursive = lib.get(f"/topics/{law}/documents?recursive=true",
                        headers=alice.headers).json()
    assert [d["id"] for d in direct] == [document_id]
    assert in_parent == []
    assert [d["id"] for d in recursive] == [document_id]

    removed = lib.delete(f"/topics/{civil}/documents/{document_id}",
                         headers=alice.headers)
    removed_again = lib.delete(f"/topics/{civil}/documents/{document_id}",
                               headers=alice.headers)
    assert (removed.status_code, removed_again.status_code) == (204, 204)
    assert lib.get(f"/topics/{civil}/documents", headers=alice.headers).json() == []


def test_d10_a_document_in_two_subfolders_is_listed_once_when_recursive(lib):
    alice = lib.new_user()
    document_id = upload_ok(lib, alice, "En dos carpetas")
    law = make_topic(lib, alice, "Law")
    civil, penal = make_topic(lib, alice, "Civil", law), make_topic(lib, alice, "Penal", law)
    for topic in (civil, penal):
        lib.put(f"/topics/{topic}/documents/{document_id}", headers=alice.headers)

    listed = lib.get(f"/topics/{law}/documents?recursive=true", headers=alice.headers)

    assert [d["id"] for d in listed.json()] == [document_id]
    assert get_document(lib, alice, document_id).json()["topic_ids"] == sorted([civil, penal])


def test_d10_deleting_a_folder_keeps_the_document_and_deleting_the_document_clears_links(lib):
    alice = lib.new_user()
    document_id = upload_ok(lib, alice, "Documento")
    folder = make_topic(lib, alice, "Folder")
    lib.put(f"/topics/{folder}/documents/{document_id}", headers=alice.headers)

    assert lib.delete(f"/topics/{folder}", headers=alice.headers).status_code == 204
    assert get_document(lib, alice, document_id).json()["topic_ids"] == []

    other = make_topic(lib, alice, "Other")
    lib.put(f"/topics/{other}/documents/{document_id}", headers=alice.headers)
    lib.delete(f"/documents/{document_id}", headers=alice.headers)

    assert count(lib, "document_topics") == 0
    assert lib.put(f"/topics/{other}/documents/{document_id}",
                   headers=alice.headers).status_code == 404
    assert lib.get(f"/topics/{other}/documents?recursive=true",
                   headers=alice.headers).json() == []


def test_d10_missing_folder_or_document_is_404(lib):
    alice = lib.new_user()
    document_id = upload_ok(lib, alice, "Documento")
    folder = make_topic(lib, alice, "Folder")

    assert lib.put(f"/topics/999999/documents/{document_id}",
                   headers=alice.headers).status_code == 404
    assert lib.put(f"/topics/{folder}/documents/999999",
                   headers=alice.headers).status_code == 404
    assert lib.put(f"/topics/{folder}/documents/0",
                   headers=alice.headers).status_code == 422


# --- D11: file names -------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sent, stored",
    [
        ("../../etc/passwd", "passwd"),
        ("C:\\Users\\me\\Law notes.pdf", "Law notes.pdf"),
        ("folder/sub/tema 1.pdf", "tema 1.pdf"),
        ("x" * 400 + ".pdf", ("x" * 400 + ".pdf")[:255]),
    ],
)
def test_d11_file_names_are_cleaned_and_never_part_of_the_storage_path(
    lib, sent, stored
):
    alice = lib.new_user()

    response = upload(lib, alice, unique_pdf(), filename=sent)

    assert response.status_code == 202
    assert response.json()["filename"] == stored
    path = lib.sql("SELECT storage_path FROM public.documents")[0][0]
    assert re.fullmatch(rf"{alice.id}/[0-9a-f-]{{36}}\.pdf", path)


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("a\x00b\tc\nd.pdf", "abcd.pdf"),   # control characters are dropped
        ("   ", "document.pdf"),             # nothing left: a default name
        (None, "document.pdf"),              # the client sent no name
        ("..", ".."),                        # harmless: it is only a label
        ("/", "document.pdf"),
    ],
)
def test_d11_clean_filename_directly(raw, expected):
    assert documents.clean_filename(raw) == expected


# --- D12: authentication and privacy -------------------------------------------------------------


@pytest.mark.parametrize(
    "method, path",
    [
        ("get", "/documents"),
        ("post", "/documents"),
        ("get", "/documents/1"),
        ("patch", "/documents/1"),
        ("delete", "/documents/1"),
        ("get", "/documents/1/file"),
        ("get", "/topics/1/documents"),
        ("put", "/topics/1/documents/1"),
        ("delete", "/topics/1/documents/1"),
    ],
)
def test_d12_without_a_token_every_route_is_401(lib, method, path):
    response = getattr(lib, method)(path)

    assert response.status_code == 401
    assert count(lib, "documents") == 0 and lib.storage.objects == {}


def test_d12_logs_and_errors_never_contain_document_text_or_the_key(
    lib, monkeypatch, caplog
):
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", SERVICE_KEY)
    alice = lib.new_user()
    secret_pdf = b"%PDF-1.4 CONFIDENTIAL-TEXT-XYZ but corrupt"

    with caplog.at_level(logging.DEBUG):
        failed = upload(lib, alice, secret_pdf).json()["id"]
        ok = upload_ok(lib, alice, "CONFIDENTIAL-TEXT-ABC normal document")
        lib.delete(f"/documents/{ok}", headers=alice.headers)

    assert "CONFIDENTIAL" not in caplog.text and SERVICE_KEY not in caplog.text
    stored = lib.sql("SELECT error FROM public.jobs")
    messages = lib.sql("SELECT error_message FROM public.documents")
    for (value,) in stored + messages:
        assert "CONFIDENTIAL" not in (value or "")
    assert get_document(lib, alice, failed).json()["status"] == "failed"


# --- D14: rename ---------------------------------------------------------------------------------------


def test_d14_rename(lib):
    alice, bob = lib.new_user(), lib.new_user()
    document_id = upload_ok(lib, alice, "Para renombrar")

    ok = lib.patch(f"/documents/{document_id}", json={"filename": "  Tema 1.pdf  "},
                   headers=alice.headers)

    assert ok.status_code == 200
    assert ok.json()["filename"] == "Tema 1.pdf"
    assert get_document(lib, alice, document_id).json()["filename"] == "Tema 1.pdf"
    assert lib.patch(f"/documents/{document_id}", json={"filename": "x.pdf"},
                     headers=bob.headers).status_code == 404


@pytest.mark.parametrize(
    "body",
    [{"filename": ""}, {"filename": "   "}, {"filename": "a/b.pdf"},
     {"filename": "a\\b.pdf"}, {"filename": "a\x00b.pdf"},
     {"filename": "x" * 256}, {}, {"filename": None}, {"other": "x"}],
)
def test_d14_invalid_names_are_422(lib, body):
    alice = lib.new_user()
    document_id = upload_ok(lib, alice, "Para renombrar")

    response = lib.patch(f"/documents/{document_id}", json=body, headers=alice.headers)

    assert response.status_code == 422
    assert get_document(lib, alice, document_id).json()["filename"] == "document.pdf"


def test_d14_a_deleted_document_cannot_be_renamed(lib):
    alice = lib.new_user()
    document_id = upload_ok(lib, alice, "Borrado")
    lib.delete(f"/documents/{document_id}", headers=alice.headers)

    response = lib.patch(f"/documents/{document_id}", json={"filename": "x.pdf"},
                         headers=alice.headers)

    assert response.status_code == 404


# --- D15: file link -------------------------------------------------------------------------------------------


def test_d15_the_file_link_is_temporary_and_only_for_the_owner(lib):
    alice, bob = lib.new_user(), lib.new_user()
    document_id = upload_ok(lib, alice, "Para abrir")
    path = lib.sql("SELECT storage_path FROM public.documents")[0][0]

    mine = lib.get(f"/documents/{document_id}/file", headers=alice.headers)
    theirs = lib.get(f"/documents/{document_id}/file", headers=bob.headers)

    assert mine.status_code == 200
    assert mine.json() == {
        "url": f"https://signed.example/{path}?expires=300",
        "expires_in": 300,
    }
    assert theirs.status_code == 404


def test_d15_storage_failures_are_502_and_deleted_documents_are_404(lib):
    alice = lib.new_user()
    document_id = upload_ok(lib, alice, "Para abrir")

    lib.storage.fail_sign = True
    assert lib.get(f"/documents/{document_id}/file", headers=alice.headers).status_code == 502

    lib.storage.fail_sign = False
    lib.delete(f"/documents/{document_id}", headers=alice.headers)
    assert lib.get(f"/documents/{document_id}/file", headers=alice.headers).status_code == 404


# --- D16: complete deletion -----------------------------------------------------------------------------------------


def seed_questions(api, user, document_id):
    """One question that never appeared in a test and one that did (with its
    test and statistics). Returns (unseen, seen, practice)."""
    with api.engine.begin() as connection:
        builder = Builder(connection)
        job = builder.job(user.id)
        chunk_id = connection.execute(
            text("SELECT id FROM public.document_chunks WHERE document_id = :d"),
            {"d": document_id},
        ).scalar_one()
        unseen, _, _ = builder.question_with_options(user.id, document_id, job)
        seen, correct, wrong = builder.question_with_options(
            user.id, document_id, job
        )
        builder.insert("question_sources", question_id=unseen, chunk_id=chunk_id,
                       page_numbers=[1], quote="quote")
        practice = builder.submitted_practice(user.id)
        builder.practice_question(user.id, practice, seen,
                                  shown_option_ids=[correct, *wrong])
        builder.insert("user_question_stats", user_id=user.id, question_id=seen,
                       times_presented=1, times_blank=1, last_result="blank")
        connection.execute(
            text("UPDATE public.questions SET embedding = "
                 "CAST(:v AS extensions.vector) WHERE id = ANY(:ids)"),
            {"v": str([0.1] * 1536), "ids": [unseen, seen]},
        )

    return unseen, seen, practice


def test_d16_delete_removes_content_but_keeps_the_history(lib):
    alice = lib.new_user()
    document_id = upload_ok(lib, alice, "Contenido con preguntas")
    folder = make_topic(lib, alice, "Folder")
    lib.put(f"/topics/{folder}/documents/{document_id}", headers=alice.headers)
    unseen, seen, practice = seed_questions(lib, alice, document_id)
    path = lib.sql("SELECT storage_path FROM public.documents")[0][0]
    assert path in lib.storage.objects

    response = lib.delete(f"/documents/{document_id}", headers=alice.headers)

    assert response.status_code == 204
    # Gone: the file, chunks, links, and the question that never appeared.
    assert path not in lib.storage.objects
    assert count(lib, "document_chunks", "document_id = :d", d=document_id) == 0
    assert count(lib, "document_topics") == 0
    assert count(lib, "questions", "id = :q", q=unseen) == 0
    assert count(lib, "question_options", "question_id = :q", q=unseen) == 0
    assert count(lib, "question_sources") == 0
    # Kept: the question that appeared, deactivated and without embedding,
    # with its options, its test and its statistics.
    kept = lib.sql("SELECT is_active, embedding IS NULL FROM public.questions "
                   "WHERE id = :q", q=seen)[0]
    assert tuple(kept) == (False, True)
    assert count(lib, "question_options", "question_id = :q", q=seen) == 3
    assert count(lib, "practices", "id = :p", p=practice) == 1
    assert count(lib, "practice_questions") == 1
    assert count(lib, "user_question_stats") == 1
    # The document row stays (logical delete) but is invisible.
    row = lib.sql("SELECT deleted_at IS NOT NULL, storage_path FROM "
                  "public.documents WHERE id = :d", d=document_id)[0]
    assert tuple(row) == (True, None)
    assert lib.get("/documents", headers=alice.headers).json() == []
    assert get_document(lib, alice, document_id).status_code == 404
    assert lib.delete(f"/documents/{document_id}",
                      headers=alice.headers).status_code == 404


def test_d16_a_storage_failure_on_delete_is_retried_later(lib, monkeypatch):
    alice = lib.new_user()
    document_id = upload_ok(lib, alice, "Para borrar")
    path = lib.sql("SELECT storage_path FROM public.documents")[0][0]
    lib.storage.fail_delete = True

    response = lib.delete(f"/documents/{document_id}", headers=alice.headers)

    assert response.status_code == 204  # the database part is done
    assert get_document(lib, alice, document_id).status_code == 404
    assert count(lib, "document_chunks") == 0
    assert path in lib.storage.objects
    assert lib.sql("SELECT storage_path FROM public.documents")[0][0] == path

    lib.storage.fail_delete = False
    monkeypatch.setattr(jobs, "launch", lambda job_id: None)
    jobs.recover_and_launch()  # the watchdog pass retries the purge

    assert path not in lib.storage.objects
    assert lib.sql("SELECT storage_path FROM public.documents")[0][0] is None


def test_d16_deleting_an_unused_question_set_works_with_no_questions_at_all(lib):
    alice = lib.new_user()
    document_id = upload_ok(lib, alice, "Sin preguntas")

    assert lib.delete(f"/documents/{document_id}", headers=alice.headers).status_code == 204


# --- D17 / D18: listing -------------------------------------------------------------------------------------------------


def test_d17_question_count_counts_only_active_questions(lib):
    alice = lib.new_user()
    document_id = upload_ok(lib, alice, "Con preguntas")
    with lib.engine.begin() as connection:
        builder = Builder(connection)
        job = builder.job(alice.id)
        builder.question(alice.id, document_id, job)
        builder.question(alice.id, document_id, job)
        builder.question(alice.id, document_id, job, is_active=False)

    assert get_document(lib, alice, document_id).json()["question_count"] == 2


def test_d18_the_list_is_newest_first_and_complete(lib):
    alice = lib.new_user()
    first = upload_ok(lib, alice, "Uno")
    second = upload_ok(lib, alice, "Dos")

    listed = lib.get("/documents", headers=alice.headers).json()

    assert [d["id"] for d in listed] == [second, first]
    assert set(listed[0]) == {
        "id", "filename", "status", "error_message", "page_count",
        "chunk_count", "question_count", "topic_ids", "created_at",
    }


def test_d19_bad_ids_are_rejected(lib):
    alice = lib.new_user()

    assert lib.get("/documents/0", headers=alice.headers).status_code == 422
    assert lib.get("/documents/999999", headers=alice.headers).status_code == 404
    assert lib.get("/documents/abc", headers=alice.headers).status_code == 422
