"""v2.1 quality rules: what a statement may refer to, what is sent to the
models and the draw of chunks."""

import json
import unicodedata

import pytest
from fake_ai import CHUNK_TEXT, FakeAI, draft

from app.generate_question import generate_questions_from_context, statement_issues
from app.generation import shuffle_chunks
from app.review_questions import review_questions

FILENAME = "Ley 42015, Estatuto.pdf"
CONTEXT = {
    "document": {"id": 1, "filename": FILENAME},
    "sources": [{
        "source_id": "S1", "chunk_id": 7, "chunk_number": 1,
        "page_numbers": [1], "text": CHUNK_TEXT,
    }],
}
SOURCE = (
    "La Ley 4/2015, de 27 de abril, del Estatuto de la\nvíctima del delito. "
    "El Real Decreto-ley 3/2020 y la Directiva 2012/29/UE modifican el "
    "Código Penal y la Ley de Enjuiciamiento Criminal según la Constitución."
)


@pytest.mark.parametrize("statement", [
    "Según el texto, ¿cuál es el plazo?",
    "Según el fragmento del documento, ¿cuál es el plazo?",
    "Según el documento «Tema 1», ¿cuál es el plazo?",
    "¿Cuál es el plazo según este fragmento?",
    "De acuerdo con el texto proporcionado, ¿cuál es el plazo?",
    "Conforme al documento: ¿cuál es el plazo?",
    "Según lo establecido en el texto, ¿cuál es el plazo?",
    "¿Qué plazo fija tema1.PDF?",
    "¿Cuál es un presupuesto de la actuación descrita en el pasaje?",
    "¿Cuál es el órgano mencionado en este fragmento?",
    "Según el pasaje, ¿cuál es el plazo?",
])
def test_q1_formulas_pointing_at_the_source_are_rejected(statement):
    assert statement_issues(statement, SOURCE) == [
        "El enunciado alude al texto fuente."
    ]


@pytest.mark.parametrize("statement", [
    "¿Qué datos figuran en el documento nacional de identidad?",
    "Según el documento nacional de identidad, ¿cuál es la edad?",
    "Según el texto refundido, ¿cuál es el plazo?",
    "¿Qué es un documento público?",
    "¿Qué plazo se aplica al caso descrito en el texto refundido?",
    "¿Quién puede cancelar un pasaje mencionado en el billete?",
    "¿Cómo se archiva un fragmento de una prueba?",
    "¿Qué plazo tiene la víctima según la ley?",
    "¿Qué requisitos exige la constitución de una sociedad?",
])
def test_q2_the_same_words_are_allowed_outside_those_formulas(statement):
    assert statement_issues(statement, SOURCE) == []


@pytest.mark.parametrize("statement", [
    "Según la Ley 42015, ¿cuál es el plazo?",
    "Según la Ley 4/201, ¿cuál es el plazo?",
    "Según la Ley 39/2015, ¿cuál es el plazo?",
    "Según la Ley Orgánica 4/2015, ¿cuál es el plazo?",
    "¿Qué regula el Reglamento (UE) 2016/679?",
    "¿Qué dispone el Código Civil?",
    "¿Qué dispone la Ley de Contratos del Sector Público?",
    "¿Qué dispone el Estatuto de los Trabajadores?",
])
def test_q3_a_norm_absent_from_the_source_is_rejected(statement):
    assert statement_issues(statement, SOURCE) == [
        "El enunciado cita una norma que no está en la fuente."
    ]


@pytest.mark.parametrize("statement", [
    "Según la ley 4/2015, ¿cuál es el plazo?",
    "¿Qué regula el Estatuto de la Víctima del Delito?",
    unicodedata.normalize("NFD", "¿Qué regula el Estatuto de la víctima?"),
    "¿Qué modifica el Real Decreto-ley 3/2020?",
    "¿Qué traspone la Directiva 2012/29/UE?",
    "¿Qué cambia en el Código Penal y la Ley de Enjuiciamiento Criminal?",
    "¿Qué reconoce la Constitución?",
    "¿Hasta cuándo se protege a la víctima?",
])
def test_q4_a_norm_in_the_source_or_no_norm_is_accepted(statement):
    assert statement_issues(statement, SOURCE) == []


def test_q5_a_bad_statement_only_loses_its_candidate(monkeypatch):
    ai = FakeAI(monkeypatch)
    ai.drafts = [draft(1, statement="Según el texto, ¿qué plazo hay?"), draft(2)]

    result = generate_questions_from_context(CONTEXT, 2, 5)

    assert [q["statement"] for q in result["questions"]] == ["Pregunta número 2?"]
    assert result["rejected"][0]["issues"] == [
        "El enunciado alude al texto fuente."
    ]


def test_q6_the_file_name_reaches_neither_model(monkeypatch):
    ai = FakeAI(monkeypatch)
    batch = generate_questions_from_context(CONTEXT, 2, 5)
    review_questions(CONTEXT, batch)

    assert [kind for kind, _, _ in ai.requests] == ["generate", "review"]

    for _, instructions, payload in ai.requests:
        sent = instructions + json.dumps(payload, ensure_ascii=False)
        assert FILENAME not in sent
        assert "42015" not in sent
        assert "document_name" not in payload


def test_q7_both_prompts_carry_the_new_rules(monkeypatch):
    """Only that they are sent; whether a model obeys needs a real run."""
    ai = FakeAI(monkeypatch)
    review_questions(CONTEXT, generate_questions_from_context(CONTEXT, 2, 5))
    generator, reviewer = (" ".join(i.split()) for _, i, _ in ai.requests)

    for rule in (
        "only when the source text itself identifies it",
        "never drop a question only because the law is not identified",
        "answerable with this source alone",
        "preamble",
        "ruled out by its wording",
    ):
        assert rule in generator

    for rule in (
        "does not know which norm is meant",
        "distractors give themselves away",
        "preamble",
        "clearly longer",
    ):
        assert rule in reviewer


def test_q8_every_chunk_can_come_first():
    first = set()

    for _ in range(300):
        chunks = [1, 2, 3]
        shuffle_chunks(chunks)
        first.add(chunks[0])

    assert first == {1, 2, 3}
