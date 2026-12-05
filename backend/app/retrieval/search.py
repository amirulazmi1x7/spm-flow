"""Hybrid search over textbook chunks: BM25 + bge cosine, combined by reciprocal rank fusion.

design-notes §6 "Extraction, chunking and retrieval"; spec docs/plans/textbook-ingestion.md,
"Scheme point → chunks" and D7.

This module is pure: it scores chunks and vectors already in memory and imports only the
standard library and numpy (fastembed only when a query has to be embedded). The app's index
(`app.retrieval.index`, which reads `textbook_chunks`) and the offline step
`scripts/textbook/06_link_scheme_points.py` (which reads `chunks.jsonl` + `chunks.npy` and has
no SQLAlchemy) call the same `search()`. Keep database imports out of here.

Chunks are embedded as they are; queries get the bge query prefix. Both must use the same model
as `scripts/textbook/04_chunk_embed.py` (same fastembed pin in both requirement files).

Scores are fused ranks, so they are only comparable within one call. Don't threshold on them.
"""

import math
import re
from collections import Counter
from collections.abc import Sequence
from functools import cache
from typing import Any, Protocol

import numpy as np

MODEL = "BAAI/bge-small-en-v1.5"
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
RRF_K = 60

K1 = 1.5
B = 0.75

_WORD = re.compile(r"[a-z0-9]+")
_STOPWORDS = frozenset(
    "a an and are as at be by can do does for from has have how in into is it its of on or so "
    "that the their them then there these they this to was were what when where which who why "
    "will with".split()
)


class ChunkLike(Protocol):
    """What `search()` needs from a chunk: an index row, a `ChunkRow`-like object, etc."""

    @property
    def id(self) -> int: ...
    @property
    def form(self) -> int: ...
    @property
    def chapter(self) -> int: ...
    @property
    def content(self) -> str: ...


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


@cache
def _model() -> Any:
    from fastembed import TextEmbedding  # slow import, and downloads the model (~67 MB) once

    return TextEmbedding(MODEL)


def embed_passages(texts: Sequence[str]) -> np.ndarray:
    """Chunk embeddings, one float32 row per text (no prefix, as in step 04)."""
    if not texts:
        return np.zeros((0, 0), dtype=np.float32)
    return np.array(list(_model().embed(list(texts), batch_size=64)), dtype=np.float32)


def embed_query(query: str) -> np.ndarray:
    """The query embedding (float32), with the bge query prefix."""
    return np.asarray(next(iter(_model().embed([QUERY_PREFIX + query]))), dtype=np.float32)


def _bm25(terms: set[str], texts: Sequence[str]) -> list[float]:
    docs = [Counter(tokenize(text)) for text in texts]
    lengths = [sum(doc.values()) for doc in docs]
    avg_length = sum(lengths) / len(docs) or 1.0
    n = len(docs)
    idf = {}
    for term in terms:
        df = sum(1 for doc in docs if term in doc)
        idf[term] = math.log(1 + (n - df + 0.5) / (df + 0.5))
    scores = []
    for doc, length in zip(docs, lengths, strict=True):
        score = 0.0
        for term in terms:
            tf = doc.get(term, 0)
            if tf:
                score += idf[term] * tf * (K1 + 1) / (tf + K1 * (1 - B + B * length / avg_length))
        scores.append(score)
    return scores


def _unit_rows(matrix: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(matrix, axis=-1, keepdims=True)
    return matrix / np.where(norms == 0, 1.0, norms)


def search[C: ChunkLike](
    query: str,
    chunks: Sequence[C],
    vectors: Any,
    *,
    k: int = 5,
    form: int | None = None,
    chapter: int | None = None,
    query_vector: Any = None,
) -> list[tuple[C, float]]:
    """The `k` chunks that best match `query` as (chunk, fused score), best first; ties by id.

    `vectors` holds one embedding row per chunk, in the same order. Only chunks passing the
    form/chapter filters are ranked, twice: by BM25 (chunks sharing a word with the query) and
    by cosine similarity (all of them). Each chunk scores sum(1 / (RRF_K + rank)) over the two
    lists, ranks counted from 1. So a query of stopwords only still gets results, by vector.

    `query_vector` skips embedding the query (tests, or a caller that embeds in bulk); by
    default the query is embedded with `embed_query()`.
    """
    if k < 1:
        raise ValueError("k must be at least 1")
    matrix = np.asarray(vectors, dtype=np.float32)
    if matrix.ndim != 2 or len(matrix) != len(chunks):
        raise ValueError(f"vectors must have one row per chunk, got shape {matrix.shape} for "
                         f"{len(chunks)} chunks")
    if not query.strip():
        return []
    positions = [
        i for i, chunk in enumerate(chunks)
        if (form is None or chunk.form == form) and (chapter is None or chunk.chapter == chapter)
    ]
    if not positions:
        return []
    candidates = [chunks[i] for i in positions]

    qv = embed_query(query) if query_vector is None else np.asarray(query_vector, np.float32)
    if qv.shape != (matrix.shape[1],):
        raise ValueError(f"query vector has shape {qv.shape}, chunk vectors {matrix.shape[1]}")
    cosine = _unit_rows(matrix[positions]) @ _unit_rows(qv)

    terms = set(tokenize(query))
    bm25 = _bm25(terms, [c.content for c in candidates]) if terms else [0.0] * len(candidates)

    fused = Counter[int]()
    by_bm25 = sorted((j for j, s in enumerate(bm25) if s > 0),
                     key=lambda j: (-bm25[j], candidates[j].id))
    by_cosine = sorted(range(len(candidates)), key=lambda j: (-cosine[j], candidates[j].id))
    for ranking in (by_bm25, by_cosine):
        for rank, j in enumerate(ranking, start=1):
            fused[j] += 1 / (RRF_K + rank)

    best = sorted(fused, key=lambda j: (-fused[j], candidates[j].id))[:k]
    return [(candidates[j], fused[j]) for j in best]
