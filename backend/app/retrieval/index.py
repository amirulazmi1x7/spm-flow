"""The app's search index over `textbook_chunks` (spec docs/plans/textbook-ingestion.md, D7).

- `fill_missing_embeddings()` embeds every chunk whose `embedding` is NULL (`load_content`
  never sets it) with the same model as step 04, and stores it as float32 bytes.
- The index (chunks + vector matrix) is built once per process, on first use: it fills missing
  embeddings first, so the first search after loading a content pack waits for that (about a
  minute for ~1,000 chunks on a CPU). Run this module once after `load_content` to avoid that:

      python -m app.retrieval.index

- `search_textbook()` runs the pure `app.retrieval.search.search()` over the index.

The index is not refreshed when chunks change. After re-ingestion, restart the app (or call
`reset_index()`). Two workers building at once both embed the same rows; the values written
are identical, so that is wasted time, not a conflict.
"""

import logging
import sys
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import TextbookChunk
from app.retrieval import search as pure

log = logging.getLogger("retrieval.index")

Embedder = Callable[[Sequence[str]], np.ndarray]


@dataclass(frozen=True)
class IndexedChunk:
    id: int
    form: int
    chapter: int
    section_code: str
    type: str
    page_start: int
    page_end: int
    content: str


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
    score: float  # fused rank score; only comparable within one search


@dataclass(frozen=True)
class TextbookIndex:
    chunks: list[IndexedChunk]
    vectors: np.ndarray  # float32, one row per chunk


_index: TextbookIndex | None = None
_lock = threading.Lock()


def fill_missing_embeddings(db: Session, embed: Embedder | None = None, batch: int = 64) -> int:
    """Embed and store every chunk with a NULL embedding; returns how many were filled."""
    embed = embed or pure.embed_passages
    rows = db.scalars(
        select(TextbookChunk).where(TextbookChunk.embedding.is_(None)).order_by(TextbookChunk.id)
    ).all()
    for start in range(0, len(rows), batch):
        part = rows[start:start + batch]
        vectors = np.asarray(embed([row.content for row in part]), dtype=np.float32)
        if vectors.shape[0] != len(part):
            raise ValueError(f"embedder returned {vectors.shape[0]} vectors for {len(part)} texts")
        for row, vector in zip(part, vectors, strict=True):
            row.embedding = vector.tobytes()
        db.commit()
    if rows:
        log.info("embedded %d textbook chunks", len(rows))
    return len(rows)


def build_index(db: Session, embed: Embedder | None = None) -> TextbookIndex:
    fill_missing_embeddings(db, embed)
    rows = db.scalars(select(TextbookChunk).order_by(TextbookChunk.id)).all()
    vectors = [np.frombuffer(row.embedding, dtype=np.float32) for row in rows]
    if len({v.shape for v in vectors}) > 1:
        raise ValueError("textbook_chunks.embedding has vectors of different lengths; "
                         "set them to NULL and rebuild")
    chunks = [
        IndexedChunk(id=row.id, form=row.form, chapter=row.chapter, section_code=row.section_code,
                     type=row.type, page_start=row.page_start, page_end=row.page_end,
                     content=row.content)
        for row in rows
    ]
    matrix = np.stack(vectors) if vectors else np.zeros((0, 0), dtype=np.float32)
    return TextbookIndex(chunks, matrix)


def get_index(db: Session) -> TextbookIndex:
    """This process's index, built on first use."""
    global _index
    with _lock:
        if _index is None:
            _index = build_index(db)
        return _index


def reset_index() -> None:
    """Forget the index; the next search rebuilds it (after re-ingestion, and in tests)."""
    global _index
    with _lock:
        _index = None


def search_textbook(
    db: Session, query: str, *, form: int | None = None, chapter: int | None = None, k: int = 5
) -> list[SearchHit]:
    """The `k` chunks that best match `query`, best first (see `app.retrieval.search.search`)."""
    if k < 1:
        raise ValueError("k must be at least 1")
    index = get_index(db)
    if not index.chunks:
        return []
    return [
        SearchHit(chunk_id=chunk.id, form=chunk.form, chapter=chunk.chapter,
                  section_code=chunk.section_code, type=chunk.type, page_start=chunk.page_start,
                  page_end=chunk.page_end, text=chunk.content, score=score)
        for chunk, score in pure.search(query, index.chunks, index.vectors, k=k, form=form,
                                        chapter=chapter)
    ]


def main() -> int:
    from app.core.db import get_sessionmaker

    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    with get_sessionmaker()() as db:
        filled = fill_missing_embeddings(db)
    log.info("%d chunks embedded", filled)
    return 0


if __name__ == "__main__":
    sys.exit(main())
