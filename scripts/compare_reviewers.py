"""Generate candidates once and give the same ones to several reviewer models.

Used by `check_generation.py --compare-reviewers`. It only reads the database
(in a read-only transaction): no test, no question, no daily limit. The calls
to OpenAI cost money. Nothing from .env is printed, and OpenAI errors are shown
without their message, which can quote part of the key.
"""

import os
import random
import time

import openai
from sqlalchemy import text

PRICE_NAMES = {
    "generation": (
        "OPENAI_PRICE_GENERATION_INPUT", "OPENAI_PRICE_GENERATION_OUTPUT"
    ),
    "review": ("OPENAI_PRICE_REVIEW_INPUT", "OPENAI_PRICE_REVIEW_OUTPUT"),
}


def use_model(kind, model, prices):
    """Replace the model (and its prices) for this process only. Without
    prices, those of .env belong to another model: count 0 instead."""
    os.environ[f"OPENAI_{kind.upper()}_MODEL"] = model

    for name, price in zip(PRICE_NAMES[kind], prices or (None, None)):
        if price is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = price


def describe(error):
    """An error without its message."""
    parts = [type(error).__name__]

    for name in ("status_code", "code"):
        if getattr(error, name, None):
            parts.append(f"{name}={getattr(error, name)}")

    return " ".join(parts)


def correct_is_longest(question):
    """Whether the right answer stands out by length alone."""
    lengths = {True: [], False: []}

    for option in question["options"]:
        lengths[option["is_correct"]].append(len(option["content"]))

    return min(lengths[True]) > max(lengths[False])


def markdown_table(headers, rows):
    lines = [headers, ["---"] * len(headers), *rows]

    return "\n".join(
        "| " + " | ".join(str(cell) for cell in line) + " |" for line in lines
    )


def append_summary(path, title, body):
    if path is None:
        return

    path.parent.mkdir(parents=True, exist_ok=True)

    with path.open("a", encoding="utf-8") as summary:
        summary.write(f"## {title}\n\n{body}\n\n")


def read_chunks(user_id, document_id):
    from app.database import engine

    with engine.connect() as connection:
        connection.execute(text("SET TRANSACTION READ ONLY"))
        rows = connection.execute(
            text(
                """
                SELECT c.id AS chunk_id, c.chunk_number, c.page_numbers,
                       c.content, d.id AS document_id, d.filename
                FROM public.documents d
                JOIN public.document_chunks c ON c.document_id = d.id
                WHERE d.id = :document_id AND d.user_id = :user_id
                  AND d.deleted_at IS NULL AND d.status = 'ready'
                ORDER BY c.id
                """
            ),
            {"document_id": document_id, "user_id": user_id},
        ).mappings().all()

    return [dict(row) for row in rows]


def generate_once(chunks):
    """One batch per chunk, as the application would ask for it."""
    from app import generation
    from app.generate_question import generate_questions_from_context

    spend = generation.Spend()
    batches = []

    for chunk in chunks:
        context = {
            "document": {
                "id": chunk["document_id"], "filename": chunk["filename"]
            },
            "sources": [{
                "source_id": "S1",
                "chunk_id": chunk["chunk_id"],
                "chunk_number": chunk["chunk_number"],
                "page_numbers": chunk["page_numbers"],
                "text": chunk["content"],
            }],
        }

        try:
            batch = generate_questions_from_context(
                context,
                question_count=generation.CANDIDATES_PER_CHUNK,
                option_count=generation.GENERATED_OPTION_COUNT,
            )
        except openai.APIError:
            raise  # the generator does not work: nothing to compare
        except (RuntimeError, ValueError) as error:
            print(f"Chunk {chunk['chunk_number']}: no candidates "
                  f"({type(error).__name__})")
            continue

        used = batch.get("usage") or {}
        spend.add("generation", used.get("input_tokens", 0),
                  used.get("output_tokens", 0))
        batches.append((chunk, context, batch))

    return batches, spend


def review_with(model, prices, batches):
    """What one reviewer says about every batch."""
    from app import generation
    from app.review_questions import review_questions

    use_model("review", model, prices)
    result = {"model": model, "spend": generation.Spend(), "reviews": {},
              "error": None}
    started = time.monotonic()

    for index, (_, context, batch) in enumerate(batches):
        if not batch["questions"]:
            continue

        try:
            review = review_questions(context, batch)
        except openai.APIError as error:
            result["error"] = describe(error)  # this model does not work
            break
        except (RuntimeError, ValueError) as error:
            print(f"{model}: invalid review ({type(error).__name__})")
            continue

        used = review.get("usage") or {}
        result["spend"].add("review", used.get("input_tokens", 0),
                            used.get("output_tokens", 0))
        result["reviews"][index] = review["reviews"]

    result["seconds"] = time.monotonic() - started

    return result


def print_candidates(batches, results):
    for index, (chunk, _, batch) in enumerate(batches):
        print(f"\n=== Chunk {chunk['chunk_number']} (id {chunk['chunk_id']}), "
              f"pages {chunk['page_numbers']}")
        print(chunk["content"][:300])

        for item in batch["rejected"]:
            print(f"\n--- Rejected by code: {item['statement']}")
            for issue in item["issues"]:
                print(f"    - {issue}")

        for number, question in enumerate(batch["questions"]):
            print(f"\n--- Candidate {index + 1}.{number + 1}")
            print(question["statement"])

            for position, option in enumerate(question["options"], start=1):
                mark = "*" if option["is_correct"] else " "
                print(f"  {position}.{mark} {option['content']}")

            print(f"Explanation: {question['explanation']}")

            for result in results:
                if index not in result["reviews"]:
                    print(f"  > {result['model']}: not reviewed")
                    continue

                review = result["reviews"][index][number]
                verdict = "ACCEPTED" if review["accepted"] else "REJECTED"
                print(f"  > {result['model']}: {verdict}, score "
                      f"{review['score']}, chooses "
                      f"{review['correct_option_number']}")

                for issue in review["issues"]:
                    print(f"      - {issue}")


def table_row(generator, result, batches):
    accepted, rejected, longest = 0, 0, 0
    candidates = sum(len(batch["questions"]) for _, _, batch in batches)

    for index, reviews in result["reviews"].items():
        for question, review in zip(batches[index][2]["questions"], reviews):
            if review["accepted"]:
                accepted += 1
                longest += correct_is_longest(question)
            else:
                rejected += 1

    return [
        generator, result["model"], accepted, rejected,
        candidates - accepted - rejected, f"{longest} of {accepted}",
        f"{result['seconds']:.1f} s", f"${result['spend'].cost:.4f}",
        result["error"] or "-",
    ]


def compare_reviewers(user_id, document_id, chunk_count, seed, reviewers,
                      summary_file):
    """`reviewers` is a list of (model, (input price, output price))."""
    generator = os.environ["OPENAI_GENERATION_MODEL"]
    chunks = read_chunks(user_id, document_id)

    if not chunks:
        print("That document has no chunks ready for this user.")
        return 1

    # The same draw as a test of this document run with the same seed.
    random.Random(seed).shuffle(chunks)

    try:
        batches, spend = generate_once(chunks[:chunk_count])
    except openai.APIError as error:
        print(f"Generator failed: {describe(error)}")
        append_summary(summary_file, "Reviewer comparison",
                       f"{generator} failed: {describe(error)}")
        return 1

    results = [review_with(model, prices, batches)
               for model, prices in reviewers]
    print_candidates(batches, results)

    table = markdown_table(
        ["Generator", "Reviewer", "Accepted", "Rejected", "Not reviewed",
         "Correct longest", "Review time", "Review cost", "Error"],
        [table_row(generator, result, batches) for result in results],
    )
    candidates = sum(len(batch["questions"]) for _, _, batch in batches)
    by_code = sum(len(batch["rejected"]) for _, _, batch in batches)
    note = (
        f"Seed {seed}, {len(chunks[:chunk_count])} chunks, {candidates} "
        f"candidates reviewed, {by_code} rejected by code before review. "
        f"Generation cost, paid once: ${spend.cost:.4f}."
    )
    print(f"\n{table}\n\n{note}")
    append_summary(summary_file, "Reviewer comparison", f"{table}\n\n{note}")

    return 1 if any(result["error"] for result in results) else 0
