"""Manual check of question generation with the REAL Supabase and OpenAI (costs
money: its text is sent to OpenAI).

    python scripts/check_generation.py                     # sample text, 1 question
    python scripts/check_generation.py notes.pdf --questions 5
    python scripts/check_generation.py notes.pdf --questions 5 --keep
    python scripts/check_generation.py --document 2 --questions 5

--keep leaves the document in the account, so its questions can be compared
with scripts/list_similar_questions.py. --document uses one already there
(uploading the same PDF twice is rejected) and never deletes it.

Everything comes from .env (SUPABASE_URL, SUPABASE_ANON_KEY,
CHECK_USER_EMAIL, CHECK_USER_PASSWORD, SUPABASE_SERVICE_ROLE_KEY, OPENAI_*
and DB_*). No value from .env, and never the token, is printed.

It runs the API inside this process (no uvicorn, watchdog off) as the test
user: uploads the PDF, creates a test and prints, for every chunk used, the
discarded candidates with their reasons and the accepted ones with their
solution (this is a developer check; the API itself never returns it). At the
end it deletes the PDF unless --keep. The test and its questions stay in that
user's account and count for the daily limit.
"""

import argparse
import json
import os
import sys
import time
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
    print(f"\n=== Chunk {chunk['chunk_number']} (id {chunk['chunk_id']}), "
          f"pages {chunk['page_numbers']}")
    print(chunk["content"][:300])

    print(f"--- Candidates: {report.candidate_count} | model: {report.model} | "
          f"tokens in/out: {report.spend.tokens_in}/{report.spend.tokens_out} | "
          f"cost: ${report.spend.cost:.6f}")

    if report.error is not None:
        print(f"--- Error: {type(report.error).__name__}")

    print(f"--- Discarded: {len(report.rejected)}")

    for item in report.rejected:
        print(f"* {item['statement']}")
        for issue in item["issues"]:
            print(f"    - {issue}")

    if not report.accepted:
        print("No candidate was accepted.")
        return

    # The first one is saved, unless it duplicates an existing question.
    best = report.accepted[0]
    question, review = best["question"], best["review"]
    order = review["distractor_order"]
    print(f"--- Best accepted candidate (score {review['score']}, "
          f"{len(report.accepted)} accepted)")
    print(question["statement"])

    for number, option in enumerate(question["options"], start=1):
        mark = (
            "CORRECT" if number == review["correct_option_number"]
            else f"rank {order.index(number) + 1}"
        )
        print(f"  {number}. [{mark}] {option['content']}")

    print(f"Explanation: {question['explanation']}")
    print(f"Source quote: {review['evidence_quote']}")


def correct_is_longest(item):
    """Whether the right answer stands out by length alone."""
    options = item["question"]["options"]
    correct = item["review"]["correct_option_number"] - 1
    length = len(options[correct]["content"])

    return all(
        length > len(option["content"])
        for number, option in enumerate(options)
        if number != correct
    )


def print_summary(reports, practice, wanted, seconds):
    best = [report.accepted[0] for report in reports if report.accepted]
    print(f"\n--- Chunks tried: {len(reports)} | questions obtained: "
          f"{practice['generated_count']} of {wanted}")
    print(f"--- Correct answer is the longest option: "
          f"{sum(map(correct_is_longest, best))} of {len(best)}")
    print(f"--- Time: {seconds:.1f} s | "
          f"cost ${sum(r.spend.cost for r in reports):.6f}")


def main():
    parser = argparse.ArgumentParser(description="Real question generation check")
    parser.add_argument("pdf", nargs="?", type=Path)
    parser.add_argument("--questions", type=int, default=1)
    parser.add_argument("--keep", action="store_true")
    parser.add_argument("--document", type=int)
    args = parser.parse_args()

    if args.document is not None and args.pdf is not None:
        stop("Give a PDF or --document, not both.")

    if args.pdf is not None and not args.pdf.is_file():
        stop("The PDF does not exist.")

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
        report = generate_candidates(chunk)  # runs in a worker thread
        reports.append(report)
        return report

    generation.generate_candidates = capture

    with TestClient(app) as api:
        document_id = args.document

        if document_id is None:
            if args.pdf is None:
                name = "check_generation.pdf"
                pdf = make_pdf(f"{TEXT} Referencia {uuid.uuid4()}.")
            else:
                name, pdf = args.pdf.name, args.pdf.read_bytes()

            upload = api.post(
                "/documents",
                files={"file": (name, pdf, "application/pdf")},
                headers=headers,
            )

            if upload.status_code != 202:
                stop(f"Upload failed: HTTP {upload.status_code} {upload.text}")

            document_id = upload.json()["id"]

        # Only what this run uploaded is ever deleted.
        keep = args.keep or args.document is not None

        try:
            # In-process, the background job has already run at this point.
            response = api.get(f"/documents/{document_id}", headers=headers)

            if response.status_code != 200:
                stop(f"GET /documents: HTTP {response.status_code}")

            document = response.json()
            print(f"Document {document_id}: {document['status']}, "
                  f"{document['chunk_count']} chunk(s)")

            if document["status"] != "ready":
                stop(f"Not ready: {document['error_message']}")

            started = time.monotonic()
            created = api.post(
                "/practices",
                json={
                    "document_ids": [document_id],
                    "question_count": args.questions,
                },
                headers=headers,
            )

            if created.status_code != 202:
                stop(f"POST /practices: HTTP {created.status_code} {created.text}")

            # In-process, the POST returns once the generation job has run.
            seconds = time.monotonic() - started
            practice = api.get(
                f"/practices/{created.json()['id']}", headers=headers
            ).json()

            for report in reports:
                print_report(report)

            print("\n--- GET /practices (what the user receives)")
            print(json.dumps(practice, ensure_ascii=False, indent=2))
            usage = api.get("/me", headers=headers).json()["usage"]
            print_summary(reports, practice, args.questions, seconds)
            print(f"--- Daily usage: {usage}")
        finally:
            if keep:
                print(f"\nDocument {document_id} kept in the account.")
            else:
                deleted = api.delete(f"/documents/{document_id}", headers=headers)
                print(f"\nDocument deleted: HTTP {deleted.status_code}")

    sys.exit(0 if practice["status"] == "ready" else 1)


if __name__ == "__main__":
    main()
