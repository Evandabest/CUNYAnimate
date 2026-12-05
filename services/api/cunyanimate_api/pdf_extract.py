"""PDF text extraction and chunking. Page numbers are 1-based PDF page positions.

Convention: page N is the Nth page in document order (first page = 1). Printed
page labels are ignored. This matches `preview.excerpts[].page` (minimum 1).
"""

from __future__ import annotations

import logging
from pathlib import Path

from pypdf import PdfReader

from .errors import ServiceError

logging.getLogger("pypdf").setLevel(logging.CRITICAL)


def chunk_text(text: str, max_chars: int) -> list[str]:
    """Split one page of text into chunks of at most max_chars, on word boundaries."""
    words = text.split()
    chunks: list[str] = []
    current = ""
    for word in words:
        while len(word) > max_chars:  # a single oversized token
            if current:
                chunks.append(current)
                current = ""
            chunks.append(word[:max_chars])
            word = word[max_chars:]
        if not current:
            current = word
        elif len(current) + 1 + len(word) <= max_chars:
            current += " " + word
        else:
            chunks.append(current)
            current = word
    if current:
        chunks.append(current)
    return chunks


def extract_pages(path: Path, max_pages: int | None, chunk_chars: int) -> tuple[int, list[tuple[int, int, str]]]:
    """Return (page_count, [(page, chunk_index, text)]). Raises ServiceError."""
    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted:
            raise ServiceError(422, "pdf_encrypted", "The PDF is encrypted. Remove the password and try again.")
        page_count = len(reader.pages)
        if max_pages is not None and page_count > max_pages:
            raise ServiceError(413, "pdf_too_many_pages", "The PDF has more pages than the configured limit.")
        rows: list[tuple[int, int, str]] = []
        for number, page in enumerate(reader.pages, start=1):
            text = " ".join((page.extract_text() or "").split())
            for index, piece in enumerate(chunk_text(text, chunk_chars)):
                rows.append((number, index, piece))
    except ServiceError:
        raise
    except Exception:  # pypdf raises many types; never echo their text
        raise ServiceError(422, "pdf_malformed", "The file is not a readable PDF.") from None
    if page_count == 0:
        raise ServiceError(422, "pdf_malformed", "The PDF has no pages.")
    if not rows:
        raise ServiceError(
            422, "pdf_image_only",
            "The PDF has no extractable text (it may be scanned images). Provide a text-based PDF.",
        )
    return page_count, rows
