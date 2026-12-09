# grading.py
#
# Correcting a test: the score, each answer and the user's statistics. The
# caller holds the test row locked FOR UPDATE and commits everything together,
# so a test is graded completely and only once (see app/attempts.py).

from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction

from sqlalchemy import text


def _two_decimals(value: Fraction) -> Decimal:
    exact = Decimal(value.numerator) / Decimal(value.denominator)

    return exact.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def score(
    correct: int, incorrect: int, total: int, option_count: int,
    penalty_mode: str,
) -> Decimal:
    """Out of 10, never negative. Standard penalty: each error takes away
    1/(options - 1) of a right answer. Blanks neither add nor subtract."""
    if penalty_mode == "standard":
        penalty = Fraction(1, option_count - 1)
    elif penalty_mode == "none":
        penalty = Fraction(0)
    else:
        raise ValueError("Unsupported penalty mode")

    points = (correct - incorrect * penalty) * Fraction(10, total)

    return _two_decimals(max(Fraction(0), points))


def accuracy(correct: int, total: int) -> Decimal:
    return _two_decimals(Fraction(correct * 100, total))


def _update_statistics(connection, user_id, practice_id: int, when) -> None:
    # ORDER BY: two submissions that share questions lock the statistics rows
    # in the same order, so they cannot deadlock.
    connection.execute(
        text(
            """
            INSERT INTO public.user_question_stats AS s
                (user_id, question_id, times_presented, times_answered,
                 times_correct, times_incorrect, times_blank, correct_streak,
                 last_result, last_presented_at)
            SELECT user_id, question_id, 1,
                   CASE WHEN selected_option_id IS NULL THEN 0 ELSE 1 END,
                   CASE WHEN is_correct IS TRUE THEN 1 ELSE 0 END,
                   CASE WHEN is_correct IS FALSE THEN 1 ELSE 0 END,
                   CASE WHEN selected_option_id IS NULL THEN 1 ELSE 0 END,
                   CASE WHEN is_correct IS TRUE THEN 1 ELSE 0 END,
                   CASE WHEN selected_option_id IS NULL THEN 'blank'
                        WHEN is_correct THEN 'correct'
                        ELSE 'incorrect' END,
                   :when
            FROM public.practice_questions
            WHERE practice_id = :practice_id AND user_id = :user_id
            ORDER BY question_id
            ON CONFLICT (user_id, question_id) DO UPDATE SET
                times_presented = s.times_presented + 1,
                times_answered = s.times_answered + EXCLUDED.times_answered,
                times_correct = s.times_correct + EXCLUDED.times_correct,
                times_incorrect =
                    s.times_incorrect + EXCLUDED.times_incorrect,
                times_blank = s.times_blank + EXCLUDED.times_blank,
                -- An error or a blank resets the streak.
                correct_streak = CASE WHEN EXCLUDED.times_correct = 1
                                      THEN s.correct_streak + 1 ELSE 0 END,
                last_result = EXCLUDED.last_result,
                last_presented_at = EXCLUDED.last_presented_at
            """
        ),
        {"user_id": user_id, "practice_id": practice_id, "when": when},
    )


def grade_practice(connection, user_id, practice, timed_out: bool) -> None:
    """Correct a test and mark it submitted. `practice` is its row, locked by
    the caller. On timeout the submission time is the deadline."""
    params = {"practice_id": practice.id, "user_id": user_id}

    connection.execute(
        text(
            """
            UPDATE public.practice_questions pq
            SET is_correct = (SELECT o.is_correct
                              FROM public.question_options o
                              WHERE o.id = pq.selected_option_id
                                AND o.question_id = pq.question_id)
            WHERE pq.practice_id = :practice_id AND pq.user_id = :user_id
            """
        ),
        params,
    )
    counts = connection.execute(
        text(
            """
            SELECT count(*) AS total,
                   count(*) FILTER (WHERE is_correct IS TRUE) AS correct,
                   count(*) FILTER (WHERE is_correct IS FALSE) AS incorrect,
                   count(*) FILTER (WHERE selected_option_id IS NULL) AS blank
            FROM public.practice_questions
            WHERE practice_id = :practice_id AND user_id = :user_id
            """
        ),
        params,
    ).one()

    # The total is the questions the test really has, not those asked for.
    submitted_at = connection.execute(
        text(
            """
            UPDATE public.practices
            SET status = 'submitted',
                submit_reason = :reason,
                submitted_at = CASE WHEN :reason = 'timeout'
                                    THEN deadline_at ELSE now() END,
                correct = :correct,
                incorrect = :incorrect,
                unanswered = :blank,
                accuracy_percentage = :accuracy,
                score = :score
            WHERE id = :practice_id AND user_id = :user_id
            RETURNING submitted_at
            """
        ),
        {
            **params,
            "reason": "timeout" if timed_out else "user",
            "correct": counts.correct,
            "incorrect": counts.incorrect,
            "blank": counts.blank,
            "accuracy": accuracy(counts.correct, counts.total),
            "score": score(
                counts.correct, counts.incorrect, counts.total,
                practice.option_count, practice.penalty_mode,
            ),
        },
    ).scalar_one()

    _update_statistics(connection, user_id, practice.id, submitted_at)
