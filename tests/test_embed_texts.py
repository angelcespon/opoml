"""embed_texts (app/process_document.py) with a fake OpenAI client."""

from types import SimpleNamespace

import pytest

from app import jobs, process_document


class FakeOpenAI:
    calls = []

    def __init__(self, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    @property
    def embeddings(self):
        return self

    def create(self, model, input):
        FakeOpenAI.calls.append((model, list(input)))
        # Answered in reverse order on purpose: callers must use `index`.
        data = [
            SimpleNamespace(index=index, embedding=[float(len(text))])
            for index, text in enumerate(input)
        ][::-1]

        return SimpleNamespace(
            data=data,
            usage=SimpleNamespace(total_tokens=len(input) * 10),
            model="embedding-model-returned",
        )


@pytest.fixture
def openai(monkeypatch):
    FakeOpenAI.calls = []
    monkeypatch.setenv("OPENAI_API_KEY", "key")
    monkeypatch.setenv("OPENAI_EMBEDDING_MODEL", "embedding-model")
    monkeypatch.setattr(process_document, "OpenAI", FakeOpenAI)
    return FakeOpenAI


def test_texts_are_sent_in_batches_of_50_and_kept_in_order(openai):
    texts = ["x" * n for n in range(1, 121)]  # 120 texts

    result = process_document.embed_texts(texts)

    assert [len(call[1]) for call in openai.calls] == [50, 50, 20]
    assert all(call[0] == "embedding-model" for call in openai.calls)
    assert [vector[0] for vector in result.vectors] == [float(n) for n in range(1, 121)]
    assert result.tokens == 1200
    assert result.model == "embedding-model-returned"


@pytest.mark.parametrize("missing", ["OPENAI_API_KEY", "OPENAI_EMBEDDING_MODEL"])
def test_missing_configuration_is_a_permanent_failure(openai, monkeypatch, missing):
    monkeypatch.delenv(missing)

    with pytest.raises(jobs.PermanentJobError):
        process_document.embed_texts(["text"])

    assert openai.calls == []
