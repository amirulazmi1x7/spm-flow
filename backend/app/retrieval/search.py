"""Keyword search over the textbook chunks (stub for the real hybrid search).

This is the keyword half of design-notes §6 only: BM25 over the chunks that pass the form and
chapter filters. The real search (row 3a) adds vectors and rank fusion behind the same signatures,
so callers written against these keep working; only the scores and order will change.

- `rank()` is pure: it scores chunks already in memory, so offline scripts (e.g. the
  scheme point → chunks mapping at ingestion) can use it without a database.
- `search()` loads the chunks from `textbook_chunks` and calls `rank()`.

Scores depend on the candidate set, so they are only comparable within one call. Don't threshold
on them.

Every call tokenises the candidates. That is fine for the demo seed and a few thousand chunks;
the real search should precompute.
"""

import math
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import TextbookChunk

K1 = 1.5
B = 0.75

_WORD = re.compile(r"[a-z0-9]+")
_STOPWORDS = frozenset(
    "a an and are as at be by can do does for from has have how in into is it its of on or so "
    "that the their them then there these they this to was were what when where which who why "
    "will with".split()
)


class ChunkLike(Protocol):
    """What `rank()` needs from a chunk: a `TextbookChunk` row or any in-memory object alike."""

    @property
    def id(self) -> int: ...
    @property
    def form(self) -> int: ...
    @property
    def chapter(self) -> int: ...
    @property
    def section_code(self) -> str: ...
    @property
    def type(self) -> str: ...
    @property
    def page_start(self) -> int: ...
    @property
    def page_end(self) -> int: ...
    @property
    def content(self) -> str: ...



@dataclass(frozen=True)
class SearchHit:
    chunk_id: int
    form: int
    chapter: int
    section_code: str
    type: str  # text | figure | table
    page_start: int  # printed page numbers
    page_end: int
    text: str  # the chunk content, starting with its context header
    score: float


def tokenize(text: str) -> list[str]:
    """Lowercase words without stopwords; a trailing plural "s" is dropped ("muscles" → "muscle")."""
    words = []
    for word in _WORD.findall(text.lower()):
        if word in _STOPWORDS:
            continue
        if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
            word = word[:-1]
        words.append(word)
    return words


def rank[C: ChunkLike](
    query: str,
    chunks: Sequence[C],
    *,
    k: int = 5,
    form: int | None = None,
    chapter: int | None = None,
    vectors: Any = None,
) -> list[tuple[C, float]]:
    """The `k` chunks that best match `query` as (chunk, score), best first; ties by chunk id.

    Only chunks that pass the form/chapter filters and share a word with the query are returned.
    `vectors` is accepted and ignored for now: the vector half of the hybrid search (row 3a) goes
    there and is combined with BM25 by rank fusion.
    """
    del vectors  # reserved for the vector half (row 3a)
    if k < 1:
        raise ValueError("k must be at least 1")
    terms = set(tokenize(query))
    if not terms:
        return []
    candidates = [
        chunk for chunk in chunks
        if (form is None or chunk.form == form) and (chapter is None or chunk.chapter == chapter)
    ]
    if not candidates:
        return []

    docs = [Counter(tokenize(chunk.content)) for chunk in candidates]
    lengths = [sum(doc.values()) for doc in docs]
    avg_length = sum(lengths) / len(docs) or 1.0
    n = len(docs)
    idf = {}
    for term in terms:
        df = sum(1 for doc in docs if term in doc)
        idf[term] = math.log(1 + (n - df + 0.5) / (df + 0.5))

    scored = []
    for chunk, doc, length in zip(candidates, docs, lengths, strict=True):
        score = 0.0
        for term in terms:
            tf = doc.get(term, 0)
            if tf:
                score += idf[term] * tf * (K1 + 1) / (tf + K1 * (1 - B + B * length / avg_length))
        if score > 0:
            scored.append((chunk, score))

    scored.sort(key=lambda pair: (-pair[1], pair[0].id))
    return scored[:k]


def search(
    db: Session, query: str, *, form: int | None = None, chapter: int | None = None, k: int = 5
) -> list[SearchHit]:
    """The `k` chunks in `textbook_chunks` that best match `query`, best first (see `rank()`)."""
    if k < 1:
        raise ValueError("k must be at least 1")
    if not tokenize(query):
        return []
    stmt = select(TextbookChunk).order_by(TextbookChunk.id)
    if form is not None:
        stmt = stmt.where(TextbookChunk.form == form)
    if chapter is not None:
        stmt = stmt.where(TextbookChunk.chapter == chapter)
    chunks = db.scalars(stmt).all()
    return [
        SearchHit(
            chunk_id=chunk.id, form=chunk.form, chapter=chunk.chapter, section_code=chunk.section_code,
            type=chunk.type, page_start=chunk.page_start, page_end=chunk.page_end, text=chunk.content,
            score=score,
        )
        for chunk, score in rank(query, chunks, k=k)
    ]
