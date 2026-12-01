# extract_document.py

import re
from pathlib import Path

from pypdf import PdfReader

def normalize_page_text(text: str) -> str:
    lines = [
        re.sub(r"[ \t]+", " ", line).strip()
        for line in text.splitlines()
    ]

    return "\n".join(lines).strip()


def extract_document(pdf_path: Path) -> dict:
    reader = PdfReader(pdf_path)
    pages = []

    for page_number, page in enumerate(reader.pages, start=1):
        raw_text = page.extract_text() or ""

        pages.append(
            {
                "page_number": page_number,
                "raw_text": raw_text,
                "text": normalize_page_text(raw_text),
            }
        )

    return {
        "filename": pdf_path.name,
        "page_count": len(pages),
        "pages": pages,
    }
