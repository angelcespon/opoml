"""Manual check of step 3 with the REAL Supabase and OpenAI (costs a few cents).

    python scripts/check_generation.py

Everything comes from .env (SUPABASE_URL, SUPABASE_ANON_KEY,
CHECK_USER_EMAIL, CHECK_USER_PASSWORD, SUPABASE_SERVICE_ROLE_KEY, OPENAI_*
and DB_*). No value from .env, and never the token, is printed.

It runs the API inside this process (no uvicorn, watchdog off) as the test
user: uploads a short made-up PDF, creates a one-question test and prints the
chunk used, the discarded candidates with their reasons and the question with
its solution (this is a developer check; the API itself never returns it).
At the end it deletes the PDF. The test and its question stay in that user's
account.
"""

import json
import os
import sys
import uuid
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

import httpx
from dotenv import load_dotenv

load_dotenv(PROJECT_ROOT / ".env")

REQUIRED = (
    "SUPABASE_URL", "SUPABASE_ANON_KEY", "SUPABASE_SERVICE_ROLE_KEY",
    "CHECK_USER_EMAIL", "CHECK_USER_PASSWORD", "OPENAI_API_KEY",
    "OPENAI_GENERATION_MODEL", "OPENAI_EMBEDDING_MODEL",
)

# A made-up regulation: facts a model cannot know from elsewhere.
TEXT = """
Reglamento ficticio de la Biblioteca de Valdeprueba. Artículo 1. Las personas
socias pueden tomar en préstamo un máximo de seis libros a la vez. Artículo 2.
El plazo ordinario de préstamo es de veintiún días naturales. Artículo 3. El
préstamo puede renovarse una sola vez, por diez días, siempre que ninguna otra
persona haya reservado el libro. Artículo 4. Las obras de consulta y los
manuscritos no se prestan y solo pueden leerse en la sala principal. Artículo
5. Por cada día de retraso se suspende el derecho de préstamo durante dos
días, con un máximo de noventa días de suspensión. Artículo 6. Las personas
menores de catorce años necesitan la autorización escrita de un adulto para
hacerse socias.
"""


def make_pdf(text):
    """One page with the text (Latin-1 characters), built by hand."""
    words = text.split()
    lines = [" ".join(words[i:i + 10]) for i in range(0, len(words), 10)]
    shown = " ".join(
        "(" + line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        + ") Tj T*"
        for line in lines
    )
    stream = f"BT /F1 10 Tf 12 TL 40 780 Td {shown} ET".encode("cp1252")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [4 0 R] /Count 1 >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
        b"/Encoding /WinAnsiEncoding >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 5 0 R "
        b"/Resources << /Font << /F1 3 0 R >> >> >>",
        f"<< /Length {len(stream)} >>\nstream\n".encode() + stream
        + b"\nendstream",
    ]
    body, offsets = b"%PDF-1.4\n", []

    for number, content in enumerate(objects, start=1):
        offsets.append(len(body))
        body += f"{number} 0 obj\n".encode() + content + b"\nendobj\n"

    xref = len(body)
    body += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    body += b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets)
    body += (f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
             f"startxref\n{xref}\n%%EOF\n").encode()

    return body


def stop(message):
    print(message)
    sys.exit(1)


def sign_in():
    response = httpx.post(
        f"{os.environ['SUPABASE_URL'].rstrip('/')}/auth/v1/token",
        params={"grant_type": "password"},
        headers={"apikey": os.environ["SUPABASE_ANON_KEY"]},
        json={
            "email": os.environ["CHECK_USER_EMAIL"],
            "password": os.environ["CHECK_USER_PASSWORD"],
        },
        timeout=20,
    )

    if response.status_code != 200:
        stop(f"Could not sign in: HTTP {response.status_code}")

    return response.json()["access_token"]


def print_report(report):
    chunk = report.chunk
    print("\n--- Chosen chunk")
    print(f"chunk {chunk['chunk_number']} (id {chunk['chunk_id']}), "
          f"pages {chunk['page_numbers']}")
    print(chunk["content"][:400])

    print(f"\n--- Candidates: {report.candidate_count} | model: {report.model} | "
          f"tokens in/out: {report.tokens_in}/{report.tokens_out}")
    print(f"--- Discarded: {len(report.rejected)}")

    for item in report.rejected:
        print(f"* {item['statement']}")
        for issue in item["issues"]:
            print(f"    - {issue}")

    if report.chosen is None:
        print("\nNo candidate was accepted.")
        return

    question, review = report.chosen["question"], report.chosen["review"]
    order = review["distractor_order"]
    print(f"\n--- Chosen question (score {review['score']})")
    print(question["statement"])

    for number, option in enumerate(question["options"], start=1):
        mark = (
            "CORRECT" if number == review["correct_option_number"]
            else f"rank {order.index(number) + 1}"
        )
        print(f"  {number}. [{mark}] {option['content']}")

    print(f"Explanation: {question['explanation']}")
    print(f"Source quote: {review['evidence_quote']}")


def main():
    missing = [name for name in REQUIRED if not os.environ.get(name)]

    if missing:
        stop("Missing in .env: " + ", ".join(missing))

    headers = {"Authorization": f"Bearer {sign_in()}"}

    from fastapi.testclient import TestClient

    from app import generation, jobs
    from app.main import app

    jobs.WATCHDOG_ENABLED = False  # only run what this script creates

    reports = []
    generate_candidates = generation.generate_candidates

    def capture(chunk):
        reports.append(generate_candidates(chunk))
        return reports[-1]

    generation.generate_candidates = capture

    with TestClient(app) as api:
        pdf = make_pdf(f"{TEXT} Referencia {uuid.uuid4()}.")
        upload = api.post(
            "/documents",
            files={"file": ("check_generation.pdf", pdf, "application/pdf")},
            headers=headers,
        )

        if upload.status_code != 202:
            stop(f"Upload failed: HTTP {upload.status_code} {upload.text}")

        document_id = upload.json()["id"]

        try:
            # In-process, the background job has already run at this point.
            document = api.get(f"/documents/{document_id}", headers=headers).json()
            print(f"Document {document_id}: {document['status']}, "
                  f"{document['chunk_count']} chunk(s)")

            if document["status"] != "ready":
                stop(f"Not ready: {document['error_message']}")

            created = api.post(
                "/practices",
                json={"document_ids": [document_id], "question_count": 1},
                headers=headers,
            )

            if created.status_code != 202:
                stop(f"POST /practices: HTTP {created.status_code} {created.text}")

            practice = api.get(
                f"/practices/{created.json()['id']}", headers=headers
            ).json()

            for report in reports:
                print_report(report)

            print("\n--- GET /practices (what the user receives)")
            print(json.dumps(practice, ensure_ascii=False, indent=2))
        finally:
            deleted = api.delete(f"/documents/{document_id}", headers=headers)
            print(f"\nTest PDF deleted: HTTP {deleted.status_code}")

    sys.exit(0 if practice["status"] == "ready" else 1)


if __name__ == "__main__":
    main()
