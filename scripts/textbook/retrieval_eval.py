"""Step 09's pure part: top-k page hits for section chunks vs the one-chunk-per-page baseline.

design-notes §6 "Retrieval evaluation": for a query whose textbook page is known, is that page
in the top 5? Ranking is `search()` from backend/app/retrieval/search.py, the app's function.
Nothing here reads chunk files or loads a model; 09_retrieval_eval.py does that.

A case is one JSON line:
  {"id": "r01", "ref": "keda25-1a-iii", "point": "P1",
   "expected_pages": [{"form": 4, "printed_page": 87}], "form": null}
`ref` + `point` name a scheme point of trials/scheme-points.csv (its text is the query, read at
run time, so a cases file holds no trial-paper text). Instead of them a case may give `query`
directly (e.g. a team-written Ask question). `form` (optional) filters the search. Several
expected pages mean any of them counts. A case with no `expected_pages` yet is unlabelled; one
with `"no_page": true` was checked and no textbook page covers it. Both are left out of the
rates and counted separately. Other fields (text, notes) are ignored.

Two hit rules, both reported, because a section chunk can span several pages and so gets more
chances than a one-page chunk:
  - `hit`: an expected page lies in page_start..page_end of a top-k chunk (same form).
  - `hit_start`: an expected page is the page_start of a top-k chunk.
`rank` is the rank of the first chunk counted by `hit` (None if none); MRR averages 1/rank.
`pages_shown` counts the distinct pages the top-k chunks cover, the price of the wider hit.
Results hold ids, pages and numbers only: never chunk or query text.
"""

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

K = 5


@dataclass(frozen=True)
class Case:
    id: str
    expected: tuple[tuple[int, int], ...]  # (form, printed page)
    ref: str | None = None
    point: str | None = None
    query: str | None = None
    form: int | None = None


@dataclass(frozen=True)
class PageChunk:
    """A chunks.jsonl row in the shape `search()` needs, with its page span."""

    id: int
    key: str
    form: int
    chapter: int
    content: str
    page_start: int
    page_end: int


def page_chunks(rows: Sequence[dict[str, Any]]) -> list[PageChunk]:
    return [PageChunk(i, r["key"], r["form"], r["chapter"], r["content"], r["page_start"],
                      r["page_end"]) for i, r in enumerate(rows)]


@dataclass(frozen=True)
class CaseFile:
    cases: list[Case]
    unlabelled: list[str]  # ids
    no_page: list[str]  # ids


def _case(raw: dict[str, Any], where: str) -> Case | None:
    """The case, or None when it is unlabelled or marked no_page (caller tells them apart)."""
    cid = raw.get("id")
    if not isinstance(cid, str) or not cid:
        raise ValueError(f"{where}: missing id")
    expected = []
    for page in raw.get("expected_pages") or []:
        form, printed = page.get("form"), page.get("printed_page")
        if form not in (4, 5) or not isinstance(printed, int) or printed < 1:
            raise ValueError(f"{where} ({cid}): expected page needs form 4/5 and a printed_page"
                             f" ≥ 1, got {page}")
        expected.append((form, printed))
    if raw.get("no_page"):
        if expected:
            raise ValueError(f"{where} ({cid}): no_page with expected_pages")
        return None
    if not expected:
        return None
    query, ref, point = raw.get("query"), raw.get("ref"), raw.get("point")
    if bool(query) == bool(ref and point):
        raise ValueError(f"{where} ({cid}): give either query or ref + point")
    form = raw.get("form")
    if form not in (None, 4, 5):
        raise ValueError(f"{where} ({cid}): form must be 4, 5 or null")
    return Case(cid, tuple(dict.fromkeys(expected)), ref, point, query, form)


def read_cases(path: Path) -> CaseFile:
    """The cases of a JSONL file, in file order; blank lines skipped, a repeated id is an error.
    Unlabelled and no_page ids are returned apart, so the report can say how many were left out."""
    out, seen = CaseFile([], [], []), set()
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        raw = json.loads(line)
        case = _case(raw, f"{path.name}:{n}")
        cid = raw["id"]
        if cid in seen:
            raise ValueError(f"{path.name}:{n}: repeated id {cid}")
        seen.add(cid)
        if case:
            out.cases.append(case)
        elif raw.get("no_page"):
            out.no_page.append(cid)
        else:
            out.unlabelled.append(cid)
    return out


def queries(cases: Sequence[Case], point_texts: dict[tuple[str, str], str]) -> list[str]:
    """Each case's query text: its own, or its scheme point's."""
    out = []
    for case in cases:
        if case.query:
            out.append(case.query)
        elif (case.ref, case.point) in point_texts:
            out.append(point_texts[(case.ref, case.point)])
        else:
            raise ValueError(f"{case.id}: no scheme point {case.ref} {case.point}")
    return out


def evaluate(cases: Sequence[Case], texts: Sequence[str], chunks: Sequence[PageChunk],
             vectors: np.ndarray, query_vectors: np.ndarray, search: Callable[..., list], *,
             k: int = K) -> list[dict[str, Any]]:
    """One result row per case for one chunk set."""
    if not len(cases) == len(texts) == len(query_vectors):
        raise ValueError(f"{len(cases)} cases, {len(texts)} queries, {len(query_vectors)} vectors")
    rows = []
    for case, text, qv in zip(cases, texts, query_vectors, strict=True):
        hits = search(text, chunks, vectors, k=k, form=case.form, query_vector=qv)
        expected = set(case.expected)
        rank = next((r for r, (c, _) in enumerate(hits, start=1)
                     if any(f == c.form and c.page_start <= p <= c.page_end
                            for f, p in expected)), None)
        shown = {(c.form, p) for c, _ in hits for p in range(c.page_start, c.page_end + 1)}
        rows.append({
            "id": case.id, "hit": rank is not None, "rank": rank,
            "hit_start": any((c.form, c.page_start) in expected for c, _ in hits),
            "pages_shown": len(shown),
            "top": [[c.form, c.page_start, c.page_end] for c, _ in hits],
        })
    return rows


def summary(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    n = len(rows)
    if not n:
        return {"cases": 0}
    return {
        "cases": n,
        "hit_rate": round(sum(r["hit"] for r in rows) / n, 4),
        "hit_start_rate": round(sum(r["hit_start"] for r in rows) / n, 4),
        "mrr": round(sum(1 / r["rank"] for r in rows if r["rank"]) / n, 4),
        "mean_pages_shown": round(sum(r["pages_shown"] for r in rows) / n, 2),
    }


def sample_points[P](points: Sequence[P], n: int, *, seed: int, paper: Callable[[P], str]
                     ) -> list[P]:
    """`n` points spread evenly over papers (round robin, each paper shuffled with `seed`), in
    paper order, for a labelling sheet. Fewer than `n` if there are fewer points."""
    rng = np.random.default_rng(seed)
    by_paper: dict[str, list[P]] = {}
    for p in points:
        by_paper.setdefault(paper(p), []).append(p)
    pools = [[group[i] for i in rng.permutation(len(group))] for _, group in sorted(by_paper.items())]
    picked: list[P] = []
    while len(picked) < n and any(pools):
        for pool in pools:
            if pool and len(picked) < n:
                picked.append(pool.pop(0))
    return picked
