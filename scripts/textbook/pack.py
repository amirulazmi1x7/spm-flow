"""Step 07's pure part: the rows of the content pack, checked against load_content's shapes.

docs/plans/textbook-ingestion.md, "Content pack". The row models mirror those in
backend/app/ingestion/load_content.py (extra fields forbidden there too), so a pack that
passes here is one load_content can read. No vectors (D7), no word positions (D4).
"""

from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from bookmap import BookMap, kept_pages, topics


class _Row(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TopicRow(_Row):
    form: int = Field(ge=4, le=5)
    chapter: int
    chapter_title: str
    section_code: str
    title: str


class TextbookPageRow(_Row):
    form: int = Field(ge=4, le=5)
    printed_page: int
    pdf_page: int
    image: str


class ChunkRow(_Row):
    key: str
    form: int = Field(ge=4, le=5)
    chapter: int
    section_code: str
    type: str = Field(pattern="^(text|figure|table)$")
    content: str
    page_start: int
    page_end: int
    learning_standards: list[str] = []


class LinkRow(_Row):
    ref: str
    point: str
    chunk_key: str
    printed_page: int
    rank: int


class ExplanationRow(_Row):
    ref: str
    point: str
    explanation: str = Field(min_length=1, max_length=1000)


def topic_rows(books: Iterable[BookMap]) -> list[dict[str, Any]]:
    return [TopicRow(**row).model_dump() for book in books for row in topics(book)]


def image_name(form: int, printed: int) -> str:
    """Path of a page image inside pack/textbook/ (and its name under work/form<n>/webp/)."""
    return f"form{form}/{printed:03d}.webp"


def page_rows(book: BookMap, have_image: set[int]) -> tuple[list[dict[str, Any]], list[int]]:
    """(pages.json rows for the kept pages that have a viewer image, kept pages without one)."""
    rows, missing = [], []
    for printed in kept_pages(book):
        if printed not in have_image:
            missing.append(printed)
            continue
        rows.append(TextbookPageRow(form=book.form, printed_page=printed,
                                    pdf_page=book.pdf_page(printed),
                                    image=image_name(book.form, printed)).model_dump())
    return rows, missing


def chunk_rows(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    out = [ChunkRow(**row).model_dump() for row in rows]
    keys = [r["key"] for r in out]
    if len(set(keys)) != len(keys):
        raise ValueError("duplicate chunk keys")
    return out


def link_rows(links: Iterable[dict[str, Any]], chunk_keys: set[str]) -> list[dict[str, Any]]:
    """scheme_point_pages rows: the links without their scores; every chunk must be packed."""
    out = []
    for row in links:
        if row["chunk_key"] not in chunk_keys:
            raise ValueError(f"link {row['ref']} {row['point']}: no chunk {row['chunk_key']!r}")
        out.append(LinkRow(**{k: row[k] for k in LinkRow.model_fields}).model_dump())
    return out


def explanation_rows(rows: Iterable[dict[str, Any]], linked: set[tuple[str, str]]
                     ) -> list[dict[str, Any]]:
    """scheme_point_explanations rows (step 08's explanations.jsonl without `grounded`); every
    point must also be in the links, once."""
    out, seen = [], set()
    for row in rows:
        key = (row["ref"], row["point"])
        if key not in linked:
            raise ValueError(f"explanation {key[0]} {key[1]}: point not in the links")
        if key in seen:
            raise ValueError(f"explanation {key[0]} {key[1]}: duplicate")
        seen.add(key)
        out.append(ExplanationRow(**{k: row[k] for k in ExplanationRow.model_fields}).model_dump())
    return out


def pages_outside_chunks(pages: Sequence[dict[str, Any]], chunks: Sequence[dict[str, Any]]
                         ) -> list[tuple[int, int]]:
    """Linked chunk pages must have an image; returns (form, page) of chunk pages without one."""
    have = {(p["form"], p["printed_page"]) for p in pages}
    need = {(c["form"], page) for c in chunks for page in range(c["page_start"], c["page_end"] + 1)}
    return sorted(need - have)


def pack_files(topics_: list, pages: list, chunks: list, links: list,
               explanations: list | None = None) -> dict[Path, list]:
    """Relative path in the pack → its JSON rows. No explanations file before step 08 has run."""
    files = {
        Path("topics.json"): topics_,
        Path("textbook/pages.json"): pages,
        Path("textbook/chunks.json"): chunks,
        Path("textbook/scheme_point_pages.json"): links,
    }
    if explanations is not None:
        files[Path("textbook/scheme_point_explanations.json")] = explanations
    return files
