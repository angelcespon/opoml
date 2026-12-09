"""Manual end-to-end check of taking a test, against the REAL Supabase. It
costs nothing: it uses a test that is already generated and never calls OpenAI.

    python scripts/check_attempt.py                 # newest ready test
    python scripts/check_attempt.py --practice 6
    python scripts/check_attempt.py --expire        # check the timer too

It changes data of the test account for good: the test ends up submitted and
its question statistics are updated. With --expire it also gives that test a
5-second limit (a direct UPDATE of that one row) and lets it run out.

Everything comes from .env (SUPABASE_URL, SUPABASE_ANON_KEY, CHECK_USER_EMAIL,
CHECK_USER_PASSWORD and DB_*). No secret, and never the token, is printed.
"""

import argparse
import os
import sys
import time
from decimal import ROUND_HALF_UP, Decimal

import jwt
from check_generation import sign_in, stop
from compare_reviewers import describe
from sqlalchemy import text

REQUIRED = (
    "SUPABASE_URL", "SUPABASE_ANON_KEY", "CHECK_USER_EMAIL",
    "CHECK_USER_PASSWORD",
)
SOLUTION_KEYS = ('"explanation"', '"correct_option_id"', '"is_correct"',
                 '"quote"')
TIME_LIMIT = 5

failures = []


def check(name, condition, detail=""):
    print(f"[{'PASS' if condition else 'FAIL'}] {name}"
          + (f" ({detail})" if detail and not condition else ""))

    if not condition:
        failures.append(name)


def leaks_nothing(response):
    return not any(key in response.text for key in SOLUTION_KEYS)


def expected_score(correct, incorrect, total, options, penalty_mode):
    """The formula of the design, computed apart from the application."""
    penalty = (Decimal(incorrect) / (options - 1)
               if penalty_mode == "standard" else Decimal(0))
    points = max(Decimal(0), (correct - penalty) * 10 / total)

    return float(points.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def presented(engine, user_id, question_ids):
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT question_id, times_presented "
                "FROM public.user_question_stats "
                "WHERE user_id = :user_id AND question_id = ANY(:ids)"
            ),
            {"user_id": user_id, "ids": question_ids},
        ).all()

    counts = dict(rows)

    return [counts.get(question_id, 0) for question_id in question_ids]


def run(api, engine, user_id, headers, practice_id, expire):
    base = f"/practices/{practice_id}"

    def get(path=""):
        return api.get(base + path, headers=headers)

    def answer(question_id, option_id):
        return api.put(f"{base}/questions/{question_id}/answer",
                       json={"option_id": option_id}, headers=headers)

    if expire:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE public.practices SET time_limit_seconds = :limit "
                    "WHERE id = :id AND user_id = :user_id "
                    "AND status = 'ready'"
                ),
                {"limit": TIME_LIMIT, "id": practice_id, "user_id": user_id},
            )

    before = get()
    check("the test is ready", before.json().get("status") == "ready",
          f"HTTP {before.status_code}")
    check("before starting: no solution", leaks_nothing(before))
    check("before submitting: review is 409",
          get("/review").status_code == 409)
    check("another test id is 404",
          api.get("/practices/999999999", headers=headers).status_code == 404)

    if expire:
        check("timed test: questions hidden until it starts",
              before.json()["questions"] == [])

    first = api.post(f"{base}/start", headers=headers)
    again = api.post(f"{base}/start", headers=headers)
    check("start", first.status_code == 200
          and first.json()["status"] == "in_progress",
          f"HTTP {first.status_code}")
    check("starting twice keeps the same clock",
          first.json()["started_at"] == again.json()["started_at"])

    body = get().json()
    questions = body["questions"]
    ids = [question["question_id"] for question in questions]
    shown = {q["question_id"]: [o["id"] for o in q["options"]]
             for q in questions}
    print(f"       {len(ids)} questions, deadline {body['deadline_at']}")

    # First option of each question; the last one is left blank.
    chosen = {question_id: shown[question_id][0] for question_id in ids}

    if len(ids) > 1:
        chosen[ids[-1]] = None

    saved = [answer(q, option) for q, option in chosen.items()
             if option is not None]
    check("answers saved", all(r.status_code == 200 for r in saved))
    check("an answer can be removed and set again",
          answer(ids[0], None).json()["selected_option_id"] is None
          and answer(ids[0], chosen[ids[0]]).status_code == 200)
    flagged = api.patch(f"{base}/questions/{ids[0]}",
                        json={"is_flagged": True}, headers=headers)
    check("flag", flagged.status_code == 200 and flagged.json()["is_flagged"])
    check("an option of nowhere is 422",
          answer(ids[0], 999999999).status_code == 422)

    during = get()
    check("answers are read back", {
        q["question_id"]: q["selected_option_id"]
        for q in during.json()["questions"]
    } == chosen)
    check("in progress: no solution", leaks_nothing(during))

    counts_before = presented(engine, user_id, ids)

    if expire:
        print(f"       waiting {TIME_LIMIT + 1} s for the deadline...")
        time.sleep(TIME_LIMIT + 1)
        late = get()
        check("expired: reads as submitted by timeout",
              (late.json()["status"], late.json()["submit_reason"])
              == ("submitted", "timeout"))
        check("expired: reading wrote nothing",
              presented(engine, user_id, ids) == counts_before)
        review = get("/review")  # grades it now
        result = review.json()
        check("expired: the review grades it at the deadline",
              review.status_code == 200
              and result["submitted_at"] == late.json()["deadline_at"])
    else:
        submitted = api.post(f"{base}/submit", headers=headers)
        check("submit", submitted.status_code == 200,
              f"HTTP {submitted.status_code}")
        check("submitting twice returns the same result",
              api.post(f"{base}/submit", headers=headers).json()
              == submitted.json())
        review = get("/review")
        result = review.json()
        check("review", review.status_code == 200
              and result["score"] == submitted.json()["score"],
              f"HTTP {review.status_code}")

    right = sum(q["is_correct"] is True for q in result["questions"])
    wrong = sum(q["is_correct"] is False for q in result["questions"])
    blank = sum(q["selected_option_id"] is None for q in result["questions"])
    check("counts match the answers", (right, wrong, blank)
          == (result["correct"], result["incorrect"], result["unanswered"]))
    check("each result matches the chosen option", all(
        q["is_correct"] == (
            None if q["selected_option_id"] is None
            else q["selected_option_id"] == q["correct_option_id"])
        for q in result["questions"]))
    score = expected_score(right, wrong, len(ids), result["option_count"],
                           result["penalty_mode"])
    check("score follows the formula", result["score"] == score,
          f"{result['score']} != {score}")
    check("explanations and sources are there",
          all(q["explanation"] and q["sources"] for q in result["questions"]))
    check("statistics counted once",
          presented(engine, user_id, ids)
          == [count + 1 for count in counts_before])
    check("answering afterwards is 409",
          answer(ids[0], chosen[ids[0]]).status_code == 409)
    check("after submitting, the test itself still has no solution",
          leaks_nothing(get()))
    listed = api.get("/practices?status=submitted&limit=100", headers=headers)
    check("it is in the history with its score", any(
        item["id"] == practice_id and item["score"] == result["score"]
        for item in listed.json()["items"]))

    print(f"\nResult: {right} right, {wrong} wrong, {blank} blank, "
          f"score {result['score']}, {result['submit_reason']}")

    for question in result["questions"]:
        print(f"{question['position']}. {question['statement']}")


def main():
    parser = argparse.ArgumentParser(description="Take a test end to end")
    parser.add_argument("--practice", type=int)
    parser.add_argument("--expire", action="store_true")
    args = parser.parse_args()
    missing = [name for name in REQUIRED if not os.environ.get(name)]

    if missing:
        stop("Missing in .env: " + ", ".join(missing))

    # Any call to OpenAI from this process would fail: this check is free.
    os.environ["OPENAI_API_KEY"] = "disabled-in-this-check"

    token = sign_in()
    # The token comes straight from Supabase: only its user id is read here.
    user_id = jwt.decode(token, options={"verify_signature": False})["sub"]
    headers = {"Authorization": f"Bearer {token}"}

    from fastapi.testclient import TestClient

    from app import jobs
    from app.database import engine
    from app.main import app

    jobs.WATCHDOG_ENABLED = False  # touch only the chosen test

    with TestClient(app) as api:
        practice_id = args.practice

        if practice_id is None:
            ready = api.get("/practices?status=ready", headers=headers)

            if ready.status_code != 200:
                stop(f"GET /practices: HTTP {ready.status_code}")

            usable = [item for item in ready.json()["items"]
                      if item["question_count"] > 0]

            if not usable:
                stop("No ready test: create one with check_generation.py")

            practice_id = usable[0]["id"]

        print(f"Test {practice_id}")
        run(api, engine, user_id, headers, practice_id, args.expire)

    print(f"\n{len(failures)} check(s) failed")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        # No traceback: messages can quote the URL or document text.
        stop(f"Failed: {describe(error)}")
