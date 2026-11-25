"""G1 (per-candidate validation), G3 (selection) and G4 (shown options)."""

import pytest
from fake_ai import CHUNK_TEXT, FakeAI, draft

from app.generate_question import candidate_issues, generate_questions_from_context
from app.generation import ranked_candidates, shown_positions
from app.schemas import GeneratedQuestion

CONTEXT = {
    "document": {"id": 1, "filename": "tema.pdf"},
    "sources": [{
        "source_id": "S1", "chunk_id": 7, "chunk_number": 1,
        "page_numbers": [1], "text": CHUNK_TEXT,
    }],
}


def generate(monkeypatch, drafts):
    ai = FakeAI(monkeypatch)
    ai.drafts = drafts
    return generate_questions_from_context(CONTEXT, question_count=2, option_count=5)


def options(*contents, correct=0):
    return [{"content": c, "is_correct": i == correct} for i, c in enumerate(contents)]


FIVE = ("uno", "dos", "tres", "cuatro", "cinco")


@pytest.mark.parametrize(
    "changes",
    [
        {"options": options(*FIVE[:4])},
        {"options": options("uno", "UNO ", "tres", "cuatro", "cinco")},
        {"options": options("uno", "   ", "tres", "cuatro", "cinco")},
        {"options": options(*FIVE, correct=99)},
        {"options": [{"content": c, "is_correct": i < 2} for i, c in enumerate(FIVE)]},
        {"options": options(*FIVE[:4], "Todas las anteriores")},
        {"source_ids": ["S9"]},
        {"source_ids": []},
        {"statement": "Pregunta número 1?"},
    ],
    ids=["four-options", "repeated", "empty", "no-correct", "two-correct",
         "crossed", "unknown-source", "no-source", "repeated-statement"],
)
def test_g1_a_bad_candidate_is_discarded_and_the_good_one_survives(
    monkeypatch, changes
):
    result = generate(monkeypatch, [draft(1), draft(2, **changes)])

    assert [q["statement"] for q in result["questions"]] == ["Pregunta número 1?"]
    assert result["generated_count"] == 1
    assert len(result["rejected"]) == 1
    assert result["rejected"][0]["issues"]


def test_g1_all_candidates_bad_gives_an_empty_batch(monkeypatch):
    bad = options(*FIVE[:3])

    result = generate(monkeypatch, [draft(1, options=bad), draft(2, options=bad)])

    assert result["questions"] == [] and len(result["rejected"]) == 2
    assert result["sources"] == []


@pytest.mark.parametrize(
    "crossed",
    ["Todas las anteriores", "Ninguna de las anteriores", "A y B",
     "La A y la B son correctas", "a) y c) son correctas",
     "Ambas son correctas", "Todas son correctas", "Ninguna es correcta",
     "Las dos respuestas anteriores", "Ambas opciones"],
)
def test_g1_crossed_answers_are_detected(crossed):
    question = GeneratedQuestion.model_validate(
        draft(1, options=options(*FIVE[:4], crossed))
    )

    issues = candidate_issues(question, 5, {"S1"}, set())

    assert issues == ["Contiene respuestas cruzadas entre opciones."]


@pytest.mark.parametrize(
    "legitimate",
    ["Ambas Cámaras de las Cortes Generales",
     "Todas las Administraciones públicas",
     "Ninguna autoridad administrativa",
     "Los artículos 14 y 15",
     "El plazo es de diez días hábiles"],
)
def test_g1_ordinary_text_is_not_mistaken_for_a_crossed_answer(legitimate):
    question = GeneratedQuestion.model_validate(
        draft(1, options=options(*FIVE[:4], legitimate))
    )

    assert candidate_issues(question, 5, {"S1"}, set()) == []


# --- G3: selection ----------------------------------------------------------


def reviews(*pairs):
    return [{"accepted": accepted, "score": score} for accepted, score in pairs]


@pytest.mark.parametrize(
    "marks, expected",
    [
        (((True, 3), (True, 5)), ["q2", "q1"]),
        (((True, 4), (True, 4)), ["q1", "q2"]),    # tie: original order
        (((False, 5), (True, 1)), ["q2"]),         # rejected never appears
        (((False, 5), (False, 4)), []),
        ((), []),
    ],
)
def test_g3_accepted_candidates_are_ranked_best_first(marks, expected):
    questions = ["q1", "q2"][:len(marks)]

    ranked = ranked_candidates(questions, reviews(*marks))

    assert [item["question"] for item in ranked] == expected


# --- G4: which options are shown ---------------------------------------------

ORDER = [4, 2, 5, 1]  # distractors, most plausible first; 3 is correct


@pytest.mark.parametrize(
    "count, expected", [(3, {3, 4, 2}), (4, {3, 4, 2, 5}), (5, {1, 2, 3, 4, 5})]
)
def test_g4_the_correct_one_plus_the_most_plausible_distractors(count, expected):
    for _ in range(50):
        shown = shown_positions(3, ORDER, count)

        assert set(shown) == expected and len(shown) == count


def test_g4_the_order_is_shuffled():
    first_positions = {shown_positions(3, ORDER, 3)[0] for _ in range(200)}

    assert first_positions == {2, 3, 4}  # the correct one is not always first
