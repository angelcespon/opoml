"""List the most similar question pairs of the test user, to calibrate the
duplicate threshold (DUPLICATE_SIMILARITY_THRESHOLD in app/generation.py).

    python scripts/list_similar_questions.py --pairs 30

Read each pair and note whether the two questions test the same thing. The
threshold goes between the least similar real duplicate and the most similar
pair that is NOT a duplicate. Only questions of the same document are compared,
as the generator does. Read-only; no OpenAI calls. Reads .env (SUPABASE_URL,
SUPABASE_ANON_KEY, CHECK_USER_EMAIL, CHECK_USER_PASSWORD, DB_*) without
printing it.
"""

import argparse
import os

# Importing it loads .env and makes the project importable.
from check_generation import sign_in, stop

import jwt
from sqlalchemy import text

REQUIRED = (
    "SUPABASE_URL", "SUPABASE_ANON_KEY", "CHECK_USER_EMAIL",
    "CHECK_USER_PASSWORD",
)


def main():
    parser = argparse.ArgumentParser(description="Most similar question pairs")
    parser.add_argument("--pairs", type=int, default=30)
    args = parser.parse_args()
    missing = [name for name in REQUIRED if not os.environ.get(name)]

    if missing:
        stop("Missing in .env: " + ", ".join(missing))

    # The token comes straight from Supabase: only its user id is read here.
    user_id = jwt.decode(sign_in(), options={"verify_signature": False})["sub"]

    from app.database import engine

    with engine.connect() as connection:
        rows = connection.execute(
            text(
                """
                SELECT d.filename,
                       a.statement AS first, b.statement AS second,
                       1 - (a.embedding OPERATOR(extensions.<=>) b.embedding)
                           AS similarity
                FROM public.questions a
                JOIN public.questions b
                  ON b.document_id = a.document_id
                 AND b.user_id = a.user_id AND b.id > a.id
                JOIN public.documents d
                  ON d.id = a.document_id AND d.user_id = a.user_id
                WHERE a.user_id = :user_id
                  AND a.is_active AND b.is_active
                  AND a.embedding IS NOT NULL AND b.embedding IS NOT NULL
                ORDER BY similarity DESC
                LIMIT :pairs
                """
            ),
            {"user_id": user_id, "pairs": args.pairs},
        ).all()

    if not rows:
        print("No pairs yet: generate questions with check_generation.py --keep")

    for number, row in enumerate(rows, start=1):
        print(f"\n{number}. similarity {row.similarity:.3f} ({row.filename})")
        print(f"   A: {row.first}")
        print(f"   B: {row.second}")


if __name__ == "__main__":
    main()
