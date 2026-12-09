"""D8: token chunking (700 tokens, 70 shared) with page tracking."""

import pytest

from app.chunk_document import (
    TOKEN_CHUNK_OVERLAP,
    TOKEN_CHUNK_SIZE,
    _encoding,
    create_token_chunks,
)


def pages_from(*texts):
    return [
        {"page_number": number, "text": text}
        for number, text in enumerate(texts, start=1)
    ]


def token_count(text):
    return len(_encoding().encode(text + "\n", disallowed_special=()))


def test_defaults_follow_the_design():
    assert (TOKEN_CHUNK_SIZE, TOKEN_CHUNK_OVERLAP) == (700, 70)


def test_a_short_document_is_one_chunk_with_its_text_intact():
    text = "Año académico: el niño come corazón de piña."

    chunks = create_token_chunks(pages_from(text))

    assert len(chunks) == 1
    assert chunks[0]["chunk_number"] == 1
    assert chunks[0]["page_numbers"] == [1]
    assert chunks[0]["text"] == text
    assert chunks[0]["token_count"] == token_count(text)


def test_windows_are_700_tokens_and_advance_630():
    text = "casa " * 1500
    total = token_count(text.strip())

    chunks = create_token_chunks(pages_from(text.strip()))

    sizes = [chunk["token_count"] for chunk in chunks]
    starts = list(range(0, total, 630))
    expected = []
    for start in starts:
        end = min(start + 700, total)
        expected.append(end - start)
        if end == total:
            break
    assert sizes == expected
    assert sizes[0] == 700
    assert sizes[-1] < 700
    assert [c["chunk_number"] for c in chunks] == list(range(1, len(chunks) + 1))


def test_consecutive_chunks_share_70_tokens():
    # Unique words make the shared part easy to find in the first chunk.
    text = " ".join(f"n{number}" for number in range(2500))
    chunks = create_token_chunks(pages_from(text))

    first, second = chunks[0]["text"], chunks[1]["text"]
    start_of_overlap = first.rfind(second[:30])

    assert start_of_overlap != -1
    shared = len(_encoding().encode(first[start_of_overlap:]))
    assert 68 <= shared <= 72  # 70, give or take a token cut at the boundary


def test_exactly_one_window_leaves_no_empty_tail():
    text = "casa " * 100
    total = token_count(text.strip())

    chunks = create_token_chunks(
        pages_from(text.strip()), chunk_size=total, overlap=0
    )

    assert len(chunks) == 1


def test_a_chunk_records_the_pages_its_tokens_come_from():
    pages = pages_from(
        " ".join(["uno"] * 400), " ".join(["dos"] * 400), " ".join(["tres"] * 400)
    )

    chunks = create_token_chunks(pages)

    assert len(chunks) == 2
    assert chunks[0]["page_numbers"] == [1, 2]  # tokens 0-700
    assert chunks[1]["page_numbers"] == [2, 3]  # tokens 630-end


def test_empty_pages_do_not_appear_in_page_numbers():
    pages = pages_from("", "contenido real del documento", "")

    chunks = create_token_chunks(pages)

    assert [c["page_numbers"] for c in chunks] == [[2]]


@pytest.mark.parametrize("texts", [[], [""], ["", ""], ["   \n  "]])
def test_no_text_means_no_chunks(texts):
    assert create_token_chunks(pages_from(*texts)) == []


def test_multibyte_text_never_produces_replacement_characters():
    text = ("日本語のテキスト 😀🎉 " * 700).strip()

    chunks = create_token_chunks(pages_from(text))

    assert len(chunks) > 1
    assert all("�" not in chunk["text"] for chunk in chunks)


def test_special_token_text_in_a_document_is_just_text():
    chunks = create_token_chunks(pages_from("antes <|endoftext|> después"))

    assert chunks[0]["text"] == "antes <|endoftext|> después"


def test_the_last_word_of_a_page_stays_apart_from_the_next_page():
    chunks = create_token_chunks(pages_from("final", "inicio"))

    assert "final inicio" not in chunks[0]["text"]
    assert "final" in chunks[0]["text"] and "inicio" in chunks[0]["text"]


@pytest.mark.parametrize("size, overlap", [(0, 0), (-1, 0), (10, 10), (10, -1)])
def test_invalid_parameters_are_rejected(size, overlap):
    with pytest.raises(ValueError):
        create_token_chunks(pages_from("texto"), chunk_size=size, overlap=overlap)
