"""Manual check of question generation with the REAL Supabase and OpenAI (costs
money: its text is sent to OpenAI).

    python scripts/check_generation.py                     # sample text, 1 question
    python scripts/check_generation.py notes.pdf --questions 5
    python scripts/check_generation.py notes.pdf --questions 5 --keep
    python scripts/check_generation.py --document 2 --questions 5

Model experiments (nothing is written to .env; prices are USD per million
tokens as IN,OUT):

    --generation-model NAME --generation-prices IN,OUT
    --review-model NAME --review-prices IN,OUT
    --seed N               same draw of chunks in every run
    --summary-file PATH    append the final table there
    --compare-reviewers NAME:IN,OUT [NAME:IN,OUT ...]
                           with --document: generate once for --questions
                           chunks and ask every reviewer; saves nothing

A run whose job fails is closed without retries, so no reservation is left for
a server to retry later with other models.

--keep leaves the document in the account, so its questions can be compared
with scripts/list_similar_questions.py. --document uses one already there
(uploading the same PDF twice is rejected) and never deletes it.

Everything comes from .env (SUPABASE_URL, SUPABASE_ANON_KEY,
CHECK_USER_EMAIL, CHECK_USER_PASSWORD, SUPABASE_SERVICE_ROLE_KEY, OPENAI_*
and DB_*). No secret from .env, and never the token, is printed (model names
are).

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
import random
import sys
import time
import uuid
from decimal import Decimal, InvalidOperation
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

import httpx
import jwt
from compare_reviewers import (
    append_summary,
    compare_reviewers,
    correct_is_longest,
    describe,
    markdown_table,
    use_model,
)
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
        print(f"--- Error: {describe(report.error)}")

    print(f"--- Discarded: {len(report.rejected)}")

    for item in report.rejected:
        by = (
            f"reviewer, score {item['score']}"
            if item.get("by") == "reviewer" else "code"
        )
        print(f"* [{by}] {item['statement']}")
        for issue in item["issues"]:
            print(f"    - {issue}")

    if not report.accepted:
        print("No candidate was accepted.")
        return

    # The first one is saved, unless it duplicates an existing question.
    for position, item in enumerate(report.accepted, start=1):
        question, review = item["question"], item["review"]
        order = review["distractor_order"]
        print(f"--- Accepted candidate {position} of {len(report.accepted)} "
              f"(score {review['score']}"
              f"{', best' if position == 1 else ''})")
        print(question["statement"])

        for number, option in enumerate(question["options"], start=1):
            mark = (
                "CORRECT" if number == review["correct_option_number"]
                else f"rank {order.index(number) + 1}"
            )
            print(f"  {number}. [{mark}] {option['content']}")

        print(f"Explanation: {question['explanation']}")
        print(f"Source quote: {review['evidence_quote']}")


def print_summary(reports, practice, wanted, seconds, summary_file):
    accepted = [item for report in reports for item in report.accepted]
    rejected = [item for report in reports for item in report.rejected]
    by_reviewer = sum(item.get("by") == "reviewer" for item in rejected)
    longest = sum(correct_is_longest(item["question"]) for item in accepted)
    cost = sum(report.spend.cost for report in reports)
    errors = {describe(r.error) for r in reports if r.error is not None}
    generator = os.environ["OPENAI_GENERATION_MODEL"]
    reviewer = os.environ.get("OPENAI_REVIEW_MODEL") or generator
    table = markdown_table(
        ["Generator", "Reviewer", "Accepted", "Rejected (reviewer/other)",
         "Correct longest", "Questions", "Chunks", "Time", "Cost", "Error"],
        [[generator, reviewer, len(accepted),
          f"{by_reviewer}/{len(rejected) - by_reviewer}",
          f"{longest} of {len(accepted)}",
          f"{practice['generated_count']} of {wanted}", len(reports),
          f"{seconds:.1f} s", f"${cost:.4f}", ", ".join(errors) or "-"]],
    )
    print(f"\n--- Chunks tried: {len(reports)} | questions obtained: "
          f"{practice['generated_count']} of {wanted}\n\n{table}")
    append_summary(summary_file, "Full run", table)


def prices(value):
    """"IN,OUT" -> two prices, kept as text for the environment."""
    parts = value.split(",")

    try:
        if len(parts) != 2:
            raise InvalidOperation
        for part in parts:
            Decimal(part)
    except InvalidOperation:
        raise argparse.ArgumentTypeError("expected IN,OUT, e.g. 0.20,1.20")

    return tuple(parts)


def reviewer_spec(value):
    """"NAME:IN,OUT"."""
    name, separator, amounts = value.rpartition(":")

    if not separator or not name:
        raise argparse.ArgumentTypeError("expected NAME:IN,OUT")

    return name, prices(amounts)


def main():
    parser = argparse.ArgumentParser(description="Real question generation check")
    parser.add_argument("pdf", nargs="?", type=Path)
    parser.add_argument("--questions", type=int, default=1)
    parser.add_argument("--keep", action="store_true")
    parser.add_argument("--document", type=int)
    parser.add_argument("--generation-model")
    parser.add_argument("--generation-prices", type=prices)
    parser.add_argument("--review-model")
    parser.add_argument("--review-prices", type=prices)
    parser.add_argument("--seed", type=int)
    parser.add_argument("--summary-file", type=Path)
    parser.add_argument("--compare-reviewers", nargs="+", type=reviewer_spec)
    args = parser.parse_args()

    if args.compare_reviewers and (args.document is None or args.seed is None):
        stop("--compare-reviewers needs --document and --seed.")

    for kind, model, amounts in (
        ("generation", args.generation_model, args.generation_prices),
        ("review", args.review_model, args.review_prices),
    ):
        if amounts and not model:
            stop(f"--{kind}-prices needs --{kind}-model.")
        if model:
            use_model(kind, model, amounts)  # this process only

    if args.document is not None and args.pdf is not None:
        stop("Give a PDF or --document, not both.")

    if args.pdf is not None and not args.pdf.is_file():
        stop("The PDF does not exist.")

    missing = [name for name in REQUIRED if not os.environ.get(name)]

    if missing:
        stop("Missing in .env: " + ", ".join(missing))

    token = sign_in()

    if args.compare_reviewers:
        # The token comes straight from Supabase: only its user id is read.
        user_id = jwt.decode(token, options={"verify_signature": False})["sub"]
        sys.exit(compare_reviewers(
            user_id, args.document, args.questions, args.seed,
            args.compare_reviewers, args.summary_file,
        ))

    headers = {"Authorization": f"Bearer {token}"}

    from fastapi.testclient import TestClient

    from app import generation, jobs
    from app.main import app

    jobs.WATCHDOG_ENABLED = False  # only run what this script creates
    # A failed job is closed at once (reservation settled): left queued, a
    # server would retry it later with the models of .env.
    fail = jobs.fail
    jobs.fail = lambda job, error, message, retry: fail(
        job, error, message, retry=False
    )

    if args.seed is not None:
        generation.shuffle_chunks = random.Random(args.seed).shuffle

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
            print_summary(
                reports, practice, args.questions, seconds, args.summary_file
            )
            print(f"--- Daily usage: {usage}")
        finally:
            if keep:
                print(f"\nDocument {document_id} kept in the account.")
            else:
                deleted = api.delete(f"/documents/{document_id}", headers=headers)
                print(f"\nDocument deleted: HTTP {deleted.status_code}")

    sys.exit(0 if practice["status"] == "ready" else 1)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        # No traceback: messages can quote the key, the URL or document text.
        stop(f"Failed: {describe(error)}")
