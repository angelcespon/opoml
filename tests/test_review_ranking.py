"""G2: the second-model review, including that it is blind."""

import json

import pytest
from fake_ai import CHUNK_TEXT, SECRET_EXPLANATION, FakeAI, draft, good_review
from pydantic import ValidationError

from app.review_questions import review_questions
from app.schemas import QuestionReview

CONTEXT = {
    "document": {"id": 1, "filename": "tema.pdf"},
    "sources": [{"source_id": "S1", "text": CHUNK_TEXT}],
}


def batch(*questions):
    return {"document_id": 1, "questions": list(questions)}


def review_with(monkeypatch, **changes):
    ai = FakeAI(monkeypatch)
    ai.review = lambda question: good_review(question, **changes)
    return review_questions(CONTEXT, batch(draft(1)))["reviews"][0]


def test_g2_a_good_review_is_accepted_with_its_ranking(monkeypatch):
    result = review_with(monkeypatch, score=4)

    assert result["accepted"] is True and result["issues"] == []
    assert result["distractor_order"] == [2, 3, 4, 5]
    assert result["score"] == 4


@pytest.mark.parametrize(
    "changes",
    [
        {"correct_option_number": 2},                  # disagrees with the mark
        {"evidence_quote": "texto que no está"},
        {"distractor_order": [1, 2, 3, 4]},            # includes the correct one
        {"distractor_order": [2, 3, 4]},               # one missing
        {"distractor_order": [2, 2, 3, 4]},            # repeated
        {"distractor_order": [2, 3, 4, 9]},            # unknown option
        {"distractor_order": [2, 3, 4, 5, 5]},
    ],
    ids=["mismatch", "quote", "has-correct", "missing", "repeated",
         "unknown", "too-long"],
)
def test_g2_inconsistent_reviews_reject_the_question(monkeypatch, changes):
    result = review_with(monkeypatch, **changes)

    assert result["accepted"] is False
    assert result["issues"]


def payload_review(**changes):
    value = {
        "question_number": 1, "correct_option_number": 1,
        "evidence_source_id": "S1", "evidence_quote": "x", "accepted": True,
        "issues": [], "distractor_order": [2, 3, 4, 5], "score": 3,
    }
    value.update(changes)
    return value


@pytest.mark.parametrize(
    "changes", [{"score": 0}, {"score": 6}, {"distractor_order": []}]
)
def test_g2_the_schema_rejects_bad_scores_and_unranked_acceptances(changes):
    with pytest.raises(ValidationError):
        QuestionReview.model_validate(payload_review(**changes))


def test_g2_a_rejected_question_needs_no_ranking():
    QuestionReview.model_validate(payload_review(
        accepted=False, issues=["ambigua"], distractor_order=[]
    ))


# --- the reviewer is blind --------------------------------------------------


def sent_to_reviewer(monkeypatch, question):
    ai = FakeAI(monkeypatch)
    ai.review = lambda q: {
        "question_number": q["question_number"], "correct_option_number": None,
        "evidence_source_id": None, "evidence_quote": None, "accepted": False,
        "issues": ["x"], "distractor_order": [], "score": 1,
    }
    review_questions(CONTEXT, batch(question))
    kind, instructions, payload = ai.requests[-1]
    assert kind == "review"

    return instructions, payload


def test_g2_the_reviewer_receives_only_statement_options_and_sources(monkeypatch):
    instructions, payload = sent_to_reviewer(monkeypatch, draft(1))

    assert set(payload) == {"sources", "questions"}  # never the file name
    assert set(payload["questions"][0]) == {
        "question_number", "statement", "options", "source_ids"
    }
    for option in payload["questions"][0]["options"]:
        assert set(option) == {"option_number", "content"}

    everything = instructions + json.dumps(payload, ensure_ascii=False)
    assert "is_correct" not in everything
    assert SECRET_EXPLANATION not in everything


def test_g2_what_the_reviewer_receives_does_not_depend_on_the_marked_answer(
    monkeypatch,
):
    first = draft(1)
    second = draft(1)

    for index, option in enumerate(second["options"]):
        option["is_correct"] = index == 3  # mark a different option

    assert sent_to_reviewer(monkeypatch, first) == sent_to_reviewer(
        monkeypatch, second
    )
