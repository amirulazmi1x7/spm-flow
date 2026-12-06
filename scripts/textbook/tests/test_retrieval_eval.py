"""Step 09: retrieval evaluation (made-up text and 3-d vectors; no model)."""

import json
import sys
from pathlib import Path

import numpy as np
import pytest

from retrieval_eval import (
    Case,
    evaluate,
    page_chunks,
    queries,
    read_cases,
    sample_points,
    summary,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "backend"))
from app.retrieval.search import search  # noqa: E402 - needs the path above


def write_cases(tmp_path: Path, *rows: dict) -> Path:
    path = tmp_path / "cases.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows) + "\n", encoding="utf-8")
    return path


def row(key: str, content: str, start: int, end: int | None = None, form: int = 4) -> dict:
    return {"key": key, "form": form, "chapter": 2, "section_code": "2.1", "type": "text",
            "content": content, "page_start": start, "page_end": end or start,
            "learning_standards": []}


def test_read_cases_splits_labelled_unlabelled_and_no_page(tmp_path):
    path = write_cases(
        tmp_path,
        {"id": "r01", "ref": "zz-1a", "point": "P1", "text": "ignored",
         "expected_pages": [{"form": 4, "printed_page": 12}, {"form": 4, "printed_page": 12}]},
        {"id": "r02", "ref": "zz-1a", "point": "P2", "expected_pages": []},
        {"id": "r03", "ref": "zz-1b", "point": "P1", "no_page": True},
        {"id": "a01", "query": "Why do widgets spin?", "form": 5,
         "expected_pages": [{"form": 5, "printed_page": 3}]},
    )
    found = read_cases(path)
    assert found.cases == [Case("r01", ((4, 12),), "zz-1a", "P1"),
                           Case("a01", ((5, 3),), query="Why do widgets spin?", form=5)]
    assert found.unlabelled == ["r02"]
    assert found.no_page == ["r03"]


@pytest.mark.parametrize(("bad", "message"), [
    ({"ref": "zz-1a", "point": "P1", "expected_pages": [{"form": 4, "printed_page": 1}]},
     "missing id"),
    ({"id": "x", "ref": "zz-1a", "point": "P1", "expected_pages": [{"form": 3, "printed_page": 1}]},
     "form 4/5"),
    ({"id": "x", "expected_pages": [{"form": 4, "printed_page": 1}]}, "either query or ref"),
    ({"id": "x", "query": "q", "ref": "zz-1a", "point": "P1",
      "expected_pages": [{"form": 4, "printed_page": 1}]}, "either query or ref"),
    ({"id": "x", "ref": "zz-1a", "point": "P1", "no_page": True,
      "expected_pages": [{"form": 4, "printed_page": 1}]}, "no_page with expected_pages"),
])
def test_read_cases_rejects_bad_rows(tmp_path, bad, message):
    with pytest.raises(ValueError, match=message):
        read_cases(write_cases(tmp_path, bad))


def test_read_cases_rejects_a_repeated_id(tmp_path):
    case = {"id": "r01", "query": "q", "expected_pages": [{"form": 4, "printed_page": 1}]}
    with pytest.raises(ValueError, match="repeated id r01"):
        read_cases(write_cases(tmp_path, case, {**case, "query": "other"}))


def test_queries_use_point_text_or_own_query():
    cases = [Case("r01", ((4, 1),), "zz-1a", "P1"), Case("a01", ((4, 1),), query="own")]
    assert queries(cases, {("zz-1a", "P1"): "widgets spin"}) == ["widgets spin", "own"]
    with pytest.raises(ValueError, match="no scheme point zz-9 P1"):
        queries([Case("r02", ((4, 1),), "zz-9", "P1")], {})


def test_evaluate_counts_span_hits_strict_hits_and_rank():
    chunks = page_chunks([
        row("f4-2.1-01", "Widgets spin fast in the mill.", 10, 12),  # spans the expected page
        row("f4-2.1-02", "Gears mesh slowly.", 11),
        row("f4-2.1-03", "Widgets are blue.", 12, form=5),  # same page number, other form
    ])
    vectors = np.array([[1, 0, 0], [0, 1, 0], [0, 0, 1]], dtype=np.float32)
    cases = [Case("r01", ((4, 11),)), Case("r02", ((4, 12),)), Case("r03", ((4, 40),))]
    texts = ["widgets spin fast", "widgets spin fast", "widgets spin fast"]
    qv = np.array([[1, 0, 0]] * 3, dtype=np.float32)

    first, second, third = evaluate(cases, texts, chunks, vectors, qv, search, k=2)

    # top 2: f4 10-12 (rank 1), then f5 page 12 (BM25 'widgets')
    assert first["top"] == [[4, 10, 12], [5, 12, 12]]
    assert first == {"id": "r01", "hit": True, "rank": 1, "hit_start": False, "pages_shown": 4,
                     "top": first["top"]}
    assert (second["hit"], second["rank"], second["hit_start"]) == (True, 1, False)
    assert (third["hit"], third["rank"], third["hit_start"]) == (False, None, False)


def test_evaluate_strict_hit_and_form_filter():
    chunks = page_chunks([row("f4-p011", "Gears mesh.", 11), row("f5-p011", "Gears mesh.", 11, form=5)])
    vectors = np.array([[1, 0, 0], [1, 0, 0]], dtype=np.float32)
    [only] = evaluate([Case("r01", ((5, 11),), form=5)], ["gears"], chunks, vectors,
                      np.array([[1, 0, 0]], dtype=np.float32), search, k=5)
    assert only["top"] == [[5, 11, 11]]
    assert (only["hit"], only["hit_start"], only["rank"], only["pages_shown"]) == (True, True, 1, 1)


def test_evaluate_rejects_mismatched_lengths():
    with pytest.raises(ValueError, match="2 cases, 1 queries"):
        evaluate([Case("a", ((4, 1),)), Case("b", ((4, 1),))], ["q"], [], np.zeros((0, 3)),
                 np.zeros((2, 3)), search)


def test_summary():
    rows = [{"hit": True, "rank": 1, "hit_start": True, "pages_shown": 5},
            {"hit": True, "rank": 4, "hit_start": False, "pages_shown": 7},
            {"hit": False, "rank": None, "hit_start": False, "pages_shown": 6}]
    assert summary(rows) == {"cases": 3, "hit_rate": 0.6667, "hit_start_rate": 0.3333,
                             "mrr": 0.4167, "mean_pages_shown": 6.0}
    assert summary([]) == {"cases": 0}


def test_sample_points_spreads_over_papers_and_is_repeatable():
    points = [f"aa-{i}" for i in range(10)] + ["bb-1", "bb-2"] + [f"cc-{i}" for i in range(5)]
    paper = lambda p: p.split("-")[0]  # noqa: E731
    picked = sample_points(points, 7, seed=3, paper=paper)
    assert len(picked) == len(set(picked)) == 7
    counts = {k: sum(paper(p) == k for p in picked) for k in ("aa", "bb", "cc")}
    assert counts == {"aa": 3, "bb": 2, "cc": 2}  # round robin; bb runs out
    assert picked == sample_points(points, 7, seed=3, paper=paper)
    assert len(sample_points(points, 100, seed=3, paper=paper)) == len(points)
