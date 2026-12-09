"""A stand-in for the OpenAI client used by generate_question and
review_questions. Only the client is faked: all validation code runs.

The fake reviewer never learns which option is marked: like the real one, it
only sees what the code sends. It "solves" by looking for the content RIGHT.
"""

import json
import re
from types import SimpleNamespace

SECRET_EXPLANATION = "EXPLICACION-SECRETA"
SECRET_QUOTE = "CITA-SECRETA"
CHUNK_TEXT = f"{SECRET_QUOTE} el plazo es de diez días hábiles según la norma."
WRONG = ("wrong A", "wrong B", "wrong C", "wrong D")  # most to least plausible


def draft(number=1, **changes):
    """A valid candidate with five options."""
    value = {
        "statement": f"Pregunta número {number}?",
        "explanation": f"{SECRET_EXPLANATION} {number}",
        "options": [{"content": f"RIGHT {number}", "is_correct": True}]
        + [{"content": f"{name} {number}", "is_correct": False} for name in WRONG],
        "source_ids": ["S1"],
    }
    value.update(changes)
    return value


def good_review(question, score=3, **changes):
    """The review an honest reviewer would return for a payload question."""
    numbers = {
        option["content"].rsplit(" ", 1)[0]: option["option_number"]
        for option in question["options"]
    }
    value = {
        "question_number": question["question_number"],
        "correct_option_number": numbers["RIGHT"],
        "evidence_source_id": "S1",
        "evidence_quote": SECRET_QUOTE,
        "accepted": True,
        "issues": [],
        "distractor_order": [numbers[name] for name in WRONG],
        "score": score,
    }
    value.update(changes)
    return value


def drafts_for(payload):
    """Two candidates named after their chunk (a "[c3]" tag in its text), so
    different chunks give different questions, as a real model would."""
    tag = re.search(r"\[c(\d+)\]", payload["sources"][0]["text"])
    suffix = f" (chunk {tag.group(1)})" if tag else ""

    return [
        draft(number, statement=f"Pregunta número {number}{suffix}?")
        for number in (1, 2)
    ]


class FakeAI:
    def __init__(self, monkeypatch):
        self.requests = []  # (kind, instructions, payload)
        self.drafts = drafts_for  # a list, or a function of the payload
        # Second candidate scores higher by default.
        self.review = lambda question: good_review(
            question, score=2 + question["question_number"]
        )
        self.on_generate = lambda: None
        self.on_review = lambda: None

        monkeypatch.setenv("OPENAI_API_KEY", "test-key")
        monkeypatch.setenv("OPENAI_GENERATION_MODEL", "generator-model")
        monkeypatch.setenv("OPENAI_REVIEW_MODEL", "reviewer-model")

        for module in ("app.generate_question", "app.review_questions"):
            monkeypatch.setattr(f"{module}.load_dotenv", lambda *a, **k: None)
            monkeypatch.setattr(f"{module}.OpenAI", self._client)

    def _client(self, **kwargs):
        fake = self

        class Client:
            responses = SimpleNamespace(parse=fake._parse)

            def __enter__(self):
                return self

            def __exit__(self, *exc_info):
                return False

        return Client()

    def _parse(self, *, model, instructions, input, text_format, **kwargs):
        payload = json.loads(input)

        if text_format.__name__ == "QuestionBatchResult":
            self.requests.append(("generate", instructions, payload))
            self.on_generate()
            drafts = (
                self.drafts(payload) if callable(self.drafts) else self.drafts
            )
            output = {"questions": drafts, "reason": None}

            if len(drafts) < payload["question_count"]:
                output["reason"] = "No hay más."
        else:
            self.requests.append(("review", instructions, payload))
            self.on_review()
            output = {
                "reviews": [self.review(q) for q in payload["questions"]]
            }

        return SimpleNamespace(
            status="completed",
            output_parsed=text_format.model_validate(output),
            usage=SimpleNamespace(
                model_dump=lambda: {"input_tokens": 100, "output_tokens": 50}
            ),
            model=model,
        )
