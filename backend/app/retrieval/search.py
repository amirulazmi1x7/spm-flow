"""Keyword search over the textbook chunks (stub for the real hybrid search).

This is the keyword half of design-notes §6 only: BM25 over the chunks that pass the form and
chapter filters. The real search (row 3a) adds vectors and rank fusion behind the same signature,
so callers written against this one keep working; only the scores and order will change.

Scores depend on the candidate set, so they are only comparable within one call. Don't threshold
on them.

Every call loads and tokenises the candidates. That is fine for the demo seed and a few thousand
chunks; the real search should precompute.
"""

import math
import re
from collections import Counter
from dataclasses import dataclass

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


def search(
    db: Session, query: str, *, form: int | None = None, chapter: int | None = None, k: int = 5
) -> list[SearchHit]:
    """The `k` chunks that best match `query`, best first; only chunks sharing a word with it."""
    if k < 1:
        raise ValueError("k must be at least 1")
    terms = set(tokenize(query))
    if not terms:
        return []

    stmt = select(TextbookChunk).order_by(TextbookChunk.id)
    if form is not None:
        stmt = stmt.where(TextbookChunk.form == form)
    if chapter is not None:
        stmt = stmt.where(TextbookChunk.chapter == chapter)
    chunks = db.scalars(stmt).all()
    if not chunks:
        return []

    docs = [Counter(tokenize(chunk.content)) for chunk in chunks]
    lengths = [sum(doc.values()) for doc in docs]
    avg_length = sum(lengths) / len(docs) or 1.0
    n = len(docs)
    idf = {}
    for term in terms:
        df = sum(1 for doc in docs if term in doc)
        idf[term] = math.log(1 + (n - df + 0.5) / (df + 0.5))

    scored = []
    for chunk, doc, length in zip(chunks, docs, lengths, strict=True):
        score = 0.0
        for term in terms:
            tf = doc.get(term, 0)
            if tf:
                score += idf[term] * tf * (K1 + 1) / (tf + K1 * (1 - B + B * length / avg_length))
        if score > 0:
            scored.append((score, chunk))

    scored.sort(key=lambda pair: (-pair[0], pair[1].id))
    return [
        SearchHit(
            chunk_id=chunk.id, form=chunk.form, chapter=chunk.chapter, section_code=chunk.section_code,
            type=chunk.type, page_start=chunk.page_start, page_end=chunk.page_end, text=chunk.content,
            score=score,
        )
        for score, chunk in scored[:k]
    ]
