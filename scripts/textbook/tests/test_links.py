"""Step 06: scheme points → chunks (made-up text and 3-d vectors; no model)."""

import sys
from pathlib import Path

import numpy as np
import pytest

from links import index_chunks, link, read_points

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "backend"))
from app.retrieval.search import search  # noqa: E402 - needs the path above

HEADER = ("paper,sub_question_ref,question,label,marks,scheme_kind,rule,point_id,point_text,"
          "alternatives,mandatory_terms,pair\n")


def write_csv(tmp_path: Path, *lines: str) -> Path:
    path = tmp_path / "points.csv"
    path.write_text(HEADER + "".join(line + "\n" for line in lines), encoding="utf-8")
    return path


def chunk_row(key: str, content: str, page: int, kind: str = "text") -> dict:
    return {"key": key, "form": 4, "chapter": 2, "section_code": "2.1", "type": kind,
            "content": content, "page_start": page, "page_end": page, "learning_standards": []}


def test_read_points_splits_terms(tmp_path):
    path = write_csv(
        tmp_path,
        'zz,zz-1a,1,a,2,points,any,F1,Widgets spin,Widgets rotate | Widgets turn,spin | widget,',
        "zz,zz-1a,1,a,2,points,any,F2,Gears mesh,,,",
    )
    first, second = read_points(path)
    assert (first.ref, first.point, first.text) == ("zz-1a", "F1", "Widgets spin")
    assert first.alternatives == ("Widgets rotate", "Widgets turn")
    assert first.mandatory_terms == ("spin", "widget")
    assert second.mandatory_terms == () and second.alternatives == ()


def test_read_points_rejects_a_repeated_point(tmp_path):
    path = write_csv(tmp_path, "zz,zz-1a,1,a,2,points,any,F1,A,,,", "zz,zz-1a,1,a,2,points,any,F1,B,,,")
    with pytest.raises(ValueError, match="duplicate scheme point zz-1a F1"):
        read_points(path)


def test_link_keeps_top_three_with_pages_and_cosine(tmp_path):
    path = write_csv(tmp_path, "zz,zz-1a,1,a,2,points,any,F1,widgets spin fast,,,")
    chunks = index_chunks([
        chunk_row("f4-2.1-01", "Widgets spin fast in the mill.", 10),
        chunk_row("f4-2.1-02", "Gears mesh slowly.", 11),
        chunk_row("f4-2.1-03", "Widgets are blue.", 12),
        chunk_row("f4-2.1-fig-2.1", "Figure 2.1 A spinning widget.", 13, "figure"),
    ])
    vectors = np.array([[1, 0, 0], [0, 1, 0], [0.6, 0.8, 0], [0, 0, 1]], dtype=np.float32)
    queries = np.array([[1, 0, 0]], dtype=np.float32)
    rows = link(read_points(path), chunks, vectors, queries, search)

    assert [r["rank"] for r in rows] == [1, 2, 3]
    best = rows[0]
    assert (best["ref"], best["point"], best["chunk_key"], best["printed_page"]) == (
        "zz-1a", "F1", "f4-2.1-01", 10)
    assert best["cosine"] == 1.0
    assert rows[1]["chunk_key"] == "f4-2.1-03" and rows[1]["cosine"] == 0.6
    assert rows[0]["score"] > rows[1]["score"] >= rows[2]["score"]
    assert set(rows[0]) == {"ref", "point", "chunk_key", "printed_page", "rank", "score", "cosine"}


def test_link_needs_one_query_vector_per_point(tmp_path):
    path = write_csv(tmp_path, "zz,zz-1a,1,a,2,points,any,F1,widgets,,,")
    chunks = index_chunks([chunk_row("k", "widgets", 1)])
    with pytest.raises(ValueError, match="0 query vectors for 1 points"):
        link(read_points(path), chunks, np.ones((1, 3)), np.ones((0, 3)), search)
