"""Reading a page's PDF text layer, and matching headings that may be garbled.

Some headings are printed twice on top of each other, so the text layer interleaves their
letters (e.g. a heading and its shadow). `find_phrase` therefore accepts a "loose" match: the
phrase's letters in order, other characters allowed between them, within a short span.
"""

import re
from typing import Literal

import pymupdf

Match = Literal["exact", "loose"]
SLACK = 40  # extra characters a loose match may span, beyond the phrase's own length


def open_pdf(path: str) -> pymupdf.Document:
    return pymupdf.open(path)


def page_text(doc: pymupdf.Document, pdf_page: int) -> str:
    return doc[pdf_page - 1].get_text()


def top_text(doc: pymupdf.Document, pdf_page: int, fraction: float = 1 / 3) -> str:
    """Text of the blocks that start in the top `fraction` of the page, by position."""
    page = doc[pdf_page - 1]
    limit = page.rect.height * fraction
    blocks = page.get_text("blocks")
    return "\n".join(b[4] for b in blocks if b[6] == 0 and b[1] < limit)


def margin_text(doc: pymupdf.Document, pdf_page: int, fraction: float = 0.12) -> str:
    """Text of the blocks in the top or bottom `fraction` of the page (running heads, footers,
    page numbers), by position: line order in the text layer is not reliable."""
    page = doc[pdf_page - 1]
    height = page.rect.height
    blocks = page.get_text("blocks")
    return "\n".join(
        b[4] for b in blocks
        if b[6] == 0 and (b[1] < height * fraction or b[3] > height * (1 - fraction))
    )


def edge_lines(text: str, n: int = 3) -> list[str]:
    """The first and last `n` non-empty lines, stripped."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[:n] + lines[-n:] if len(lines) > 2 * n else lines


def _normal(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def find_phrase(text: str, phrase: str, slack: int = SLACK) -> Match | None:
    """'exact' if the phrase is in the text (case and whitespace ignored), 'loose' if only its
    letters and digits appear in order within len(phrase) + slack characters, else None."""
    if _normal(phrase) in _normal(text):
        return "exact"
    wanted = [c for c in phrase.lower() if c.isalnum()]
    if not wanted:
        return None
    haystack = text.lower()
    limit = len(phrase) + slack
    for start, char in enumerate(haystack):
        if char != wanted[0]:
            continue
        position, found = start, 1
        while found < len(wanted):
            position = haystack.find(wanted[found], position + 1, start + limit)
            if position < 0:
                break
            found += 1
        if found == len(wanted):
            return "loose"
    return None


def has_word(text: str, word: str) -> bool:
    """`word` as a whole token: "13.2" matches "13.2 Formation" but not "13.2.1" or "113.2"."""
    return re.search(rf"(?<![\w.]){re.escape(word)}(?!\w|\.\d)", text) is not None
