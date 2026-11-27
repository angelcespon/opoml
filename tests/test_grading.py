"""The score formula of docs/v2-design.md."""

from decimal import Decimal

import pytest

from app.grading import accuracy, score


@pytest.mark.parametrize(
    "correct, incorrect, total, options, mode, expected",
    [
        (21, 6, 30, 3, "standard", "6.00"),   # the example of the design
        (10, 0, 10, 3, "standard", "10.00"),
        (0, 0, 10, 3, "standard", "0.00"),    # all blank
        (0, 10, 10, 3, "standard", "0.00"),   # never negative
        (1, 9, 10, 3, "standard", "0.00"),
        (5, 3, 10, 4, "standard", "4.00"),    # a third per error
        (5, 4, 10, 5, "standard", "4.00"),    # a quarter per error
        (5, 3, 10, 3, "none", "5.00"),
        (2, 1, 3, 3, "standard", "5.00"),
        (1, 1, 3, 4, "standard", "2.22"),     # 20/9
        (2, 0, 3, 3, "standard", "6.67"),     # rounded half up
        (1, 0, 8, 3, "none", "1.25"),
    ],
)
def test_g1_score(correct, incorrect, total, options, mode, expected):
    assert score(correct, incorrect, total, options, mode) == Decimal(expected)


def test_g2_an_unknown_penalty_is_refused():
    with pytest.raises(ValueError):
        score(1, 1, 2, 3, "custom")


@pytest.mark.parametrize(
    "correct, total, expected",
    [(21, 30, "70.00"), (2, 3, "66.67"), (0, 5, "0.00"), (5, 5, "100.00")],
)
def test_g3_accuracy_is_right_answers_over_all_questions(
    correct, total, expected
):
    assert accuracy(correct, total) == Decimal(expected)
