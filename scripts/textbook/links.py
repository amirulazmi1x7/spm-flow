"""Step 06's pure part: scheme points → their top textbook chunks.

docs/plans/textbook-ingestion.md, "Scheme point → chunks". Ranking is `search()` from
backend/app/retrieval/search.py, the same function the app's index calls. The caller loads
the chunks and vectors and embeds the queries; nothing here reads files or loads a model.
"""

import csv
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

TOP = 3
TERM_SEPARATOR = " | "


@dataclass(frozen=True)
class Point:
    ref: str  # sub-question ref, e.g. "kl26-8b"
    point: str  # point id within the sub-question, e.g. "F1"
    text: str
    mandatory_terms: tuple[str, ...]
    alternatives: tuple[str, ...]


@dataclass(frozen=True)
class IndexedChunk:
    """A chunks.jsonl row in the shape `search()` needs (an int id: its row number)."""

    id: int
    key: str
    form: int
    chapter: int
    type: str
    content: str
    page_start: int
    section_code: str


def _terms(cell: str) -> tuple[str, ...]:
    return tuple(t.strip() for t in cell.split(TERM_SEPARATOR) if t.strip())


def read_points(path: Path) -> list[Point]:
    """The scheme points of trials/scheme-points.csv, in file order. A repeated (ref, point)
    is an error: links are keyed by it."""
    with path.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    points, seen = [], set()
    for row in rows:
        key = (row["sub_question_ref"], row["point_id"])
        if key in seen:
            raise ValueError(f"duplicate scheme point {key[0]} {key[1]}")
        seen.add(key)
        points.append(Point(row["sub_question_ref"], row["point_id"], row["point_text"],
                            _terms(row.get("mandatory_terms") or ""),
                            _terms(row.get("alternatives") or "")))
    return points


def index_chunks(rows: Sequence[dict[str, Any]]) -> list[IndexedChunk]:
    return [IndexedChunk(i, r["key"], r["form"], r["chapter"], r["type"], r["content"],
                         r["page_start"], r["section_code"]) for i, r in enumerate(rows)]


def unit_rows(matrix: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(matrix, axis=-1, keepdims=True)
    return matrix / np.where(norms == 0, 1.0, norms)


def link(points: Sequence[Point], chunks: Sequence[IndexedChunk], vectors: np.ndarray,
         query_vectors: np.ndarray, search: Callable[..., list], *, top: int = TOP
         ) -> list[dict[str, Any]]:
    """links.jsonl rows: the `top` chunks per point, rank 1 first.

    `score` is the fused (RRF) score `search` returns: comparable only within one point.
    `cosine` is the chunk's plain cosine to the point, the number the QA report uses for
    "weak support". Neither goes into the content pack.
    """
    if len(query_vectors) != len(points):
        raise ValueError(f"{len(query_vectors)} query vectors for {len(points)} points")
    unit_chunks = unit_rows(np.asarray(vectors, dtype=np.float32))
    unit_queries = unit_rows(np.asarray(query_vectors, dtype=np.float32))
    rows = []
    for point, qv, uq in zip(points, query_vectors, unit_queries, strict=True):
        hits = search(point.text, chunks, vectors, k=top, query_vector=qv)
        for rank, (chunk, score) in enumerate(hits, start=1):
            rows.append({
                "ref": point.ref, "point": point.point, "chunk_key": chunk.key,
                "printed_page": chunk.page_start, "rank": rank, "score": round(float(score), 6),
                "cosine": round(float(unit_chunks[chunk.id] @ uq), 4),
            })
    return rows
