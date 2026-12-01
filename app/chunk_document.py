# chunk_document.py

from functools import lru_cache

import tiktoken

# V2 chunking (docs/v2-design.md): fixed windows of 700 tokens, 70 shared.
TOKEN_CHUNK_SIZE = 700
TOKEN_CHUNK_OVERLAP = 70


@lru_cache(maxsize=1)
def _encoding():
    # The tokenizer of text-embedding-3-small. tiktoken downloads its
    # vocabulary the first time and caches it on disk.
    return tiktoken.encoding_for_model("text-embedding-3-small")


def create_token_chunks(
    pages: list[dict],
    chunk_size: int = TOKEN_CHUNK_SIZE,
    overlap: int = TOKEN_CHUNK_OVERLAP,
) -> list[dict]:
    """Split page texts into windows of `chunk_size` tokens.

    Consecutive windows share `overlap` tokens. Each chunk records the pages
    its tokens come from. A chunk with no readable text is skipped, so
    chunk_number stays consecutive. Returns [] when there is no text at all.
    """
    if chunk_size <= 0:
        raise ValueError("chunk_size must be greater than zero.")

    if not 0 <= overlap < chunk_size:
        raise ValueError(
            "overlap must be greater than or equal to zero "
            "and smaller than chunk_size."
        )

    encoding = _encoding()
    tokens = []
    token_pages = []

    for page in pages:
        if not page["text"].strip():
            continue  # a blank page must not show up in any chunk's pages

        # The trailing newline keeps the last word of a page apart from the
        # first word of the next one.
        page_tokens = encoding.encode(
            page["text"] + "\n", disallowed_special=()
        )

        tokens.extend(page_tokens)
        token_pages.extend([page["page_number"]] * len(page_tokens))

    chunks = []
    start = 0

    while start < len(tokens):
        end = min(start + chunk_size, len(tokens))

        # A window can cut a multi-byte character in two; the dangling bytes
        # are dropped (the neighbouring window still has the whole character).
        text = encoding.decode(tokens[start:end], errors="ignore").strip()

        if text:
            chunks.append(
                {
                    "chunk_number": len(chunks) + 1,
                    "page_numbers": sorted(set(token_pages[start:end])),
                    "token_count": end - start,
                    "text": text,
                }
            )

        if end == len(tokens):
            break

        start = end - overlap

    return chunks
