"""Step 05's checks, as pure functions over data already in memory (no files, no model).

docs/plans/textbook-ingestion.md, "QA report". 05_qa_report.py reads the files, embeds what
needs embedding and writes report.md. Nothing here returns textbook text: results are keys,
page numbers, counts and scheme refs, so the report can be shown in a terminal.
"""

import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

# Best cosine (bge-small, point text vs chunk) below which a point counts as weakly supported.
# Set from the first full run (2026-12-05): 492 points, min 0.503, 10th percentile 0.612,
# median 0.701. 0.60 lists roughly the weakest 8 %.
WEAK_COSINE = 0.60
# A dropped passage "would have supported" a weak point when it beats the best kept chunk by this.
DROPPED_MARGIN = 0.03

_SENTENCE_END = re.compile(r"(?<=[.?!])\s+")
_MARKER = re.compile(r"\(?\d+[.)]")
_COMMAND = re.compile(
    r"^(?:\(?\d+[.)]|\(?[a-z]\))?\s*(?:state|explain|describe|name|list|give|suggest|discuss|"
    r"compare|predict|identify|draw|label|complete|calculate|justify|define|determine|"
    r"what|why|how|which)\b",
    re.IGNORECASE,
)


# --- stray questions ----------------------------------------------------------------------

def sentences(content: str) -> list[str]:
    """Sentences of a chunk's body: the context header (first line), Markdown headings and
    table rows are left out."""
    lines = content.splitlines()[1:]
    body = " ".join(line.strip() for line in lines
                    if line.strip() and not line.lstrip().startswith(("#", "|", "<!--")))
    out: list[str] = []
    for part in (s.strip() for s in _SENTENCE_END.split(body)):
        if out and _MARKER.fullmatch(out[-1]):  # "1." is a list number, not a sentence
            out[-1] = f"{out[-1]} {part}"
        elif part:
            out.append(part)
    return out


def is_question_like(sentence: str) -> bool:
    return sentence.endswith("?") or bool(_COMMAND.match(sentence))


def stray_question(content: str) -> tuple[int, int] | None:
    """(question-like sentences, sentences) when more than a third are question-like and at
    least two are (one stray "Why?" in a short chunk is not a missed label); else None."""
    found = sentences(content)
    hits = sum(is_question_like(s) for s in found)
    if hits >= 2 and hits * 3 > len(found):
        return hits, len(found)
    return None


# --- key terms ----------------------------------------------------------------------------

def term_pattern(term: str) -> re.Pattern[str]:
    left = r"\b" if term[:1].isalnum() else ""
    right = r"\b" if term[-1:].isalnum() else ""
    return re.compile(left + re.escape(term.lower()) + right)


def missing_terms(points: Iterable[Any], text: str) -> dict[str, tuple[int, list[tuple[str, str, str]]]]:
    """Per kind, (terms checked, [(ref, point, term)] not found in `text`); case-insensitive,
    whole words. Kinds: "mandatory" (every mandatory term) and "alternative" (one-word
    alternatives only: longer ones are phrasings of an answer, not terms a book would print)."""
    lowered = text.lower()
    out: dict[str, tuple[int, list[tuple[str, str, str]]]] = {}
    for kind in ("mandatory", "alternative"):
        checked, missing = 0, []
        for p in points:
            terms = (p.mandatory_terms if kind == "mandatory"
                     else [a for a in p.alternatives if len(a.split()) == 1])
            for term in dict.fromkeys(terms):
                checked += 1
                if not term_pattern(term).search(lowered):
                    missing.append((p.ref, p.point, term))
        out[kind] = (checked, missing)
    return out


# --- scheme-point support -----------------------------------------------------------------

def best_links(links: Iterable[dict[str, Any]]) -> dict[tuple[str, str], dict[str, Any]]:
    """Per (ref, point), its link with the highest cosine."""
    best: dict[tuple[str, str], dict[str, Any]] = {}
    for row in links:
        key = (row["ref"], row["point"])
        if key not in best or row["cosine"] > best[key]["cosine"]:
            best[key] = row
    return best


def weak_points(best: dict[tuple[str, str], dict[str, Any]], threshold: float = WEAK_COSINE
                ) -> list[tuple[tuple[str, str], dict[str, Any]]]:
    """Points whose best cosine is below `threshold`, weakest first."""
    weak = [(key, row) for key, row in best.items() if row["cosine"] < threshold]
    return sorted(weak, key=lambda item: (item[1]["cosine"], item[0]))


def no_text_in_top(links: Iterable[dict[str, Any]], types: dict[str, str]) -> list[tuple[str, str]]:
    """Points none of whose linked chunks is a text chunk (figures and tables only)."""
    kinds: dict[tuple[str, str], set[str]] = defaultdict(set)
    for row in links:
        kinds[(row["ref"], row["point"])].add(types[row["chunk_key"]])
    return sorted(key for key, found in kinds.items() if "text" not in found)


@dataclass(frozen=True)
class Passage:
    """A run of consecutive dropped blocks with one label on one page (kept in memory only)."""

    form: int
    page: int
    label: str
    text: str


def dropped_passages(form: int, page: int, blocks: Sequence[Any], drop: set[str]) -> list[Passage]:
    """Consecutive blocks with the same dropped label joined into one passage."""
    passages: list[Passage] = []
    run: list[Any] = []

    def flush() -> None:
        if run:
            passages.append(Passage(form, page, run[0].label, "\n".join(b.text for b in run)))
            run.clear()

    for block in blocks:
        if block.label in drop and (not run or run[-1].label == block.label):
            run.append(block)
            continue
        flush()
        if block.label in drop:
            run.append(block)
    flush()
    return passages


def dropped_support(weak: Sequence[tuple[tuple[str, str], dict[str, Any]]],
                    query_vectors: dict[tuple[str, str], np.ndarray],
                    passages: Sequence[Passage], passage_vectors: np.ndarray,
                    margin: float = DROPPED_MARGIN) -> list[tuple[tuple[str, str], float, Passage, float]]:
    """Weak points a dropped passage matches better than every kept chunk by at least `margin`:
    [(point, best kept cosine, passage, its cosine)]."""
    if not passages:
        return []
    units = passage_vectors / np.where(
        (n := np.linalg.norm(passage_vectors, axis=1, keepdims=True)) == 0, 1.0, n)
    out = []
    for key, row in weak:
        q = query_vectors[key]
        scores = units @ (q / (np.linalg.norm(q) or 1.0))
        j = int(np.argmax(scores))
        if scores[j] >= row["cosine"] + margin:
            out.append((key, row["cosine"], passages[j], round(float(scores[j]), 4)))
    return out


# --- pages, labels, cost ------------------------------------------------------------------

def chapter_of(codes: Sequence[str]) -> int:
    return int(codes[0].split(".")[0])


def label_summary(results: dict[int, dict[str, Any]]) -> dict[str, Any]:
    """From printed page → step 02 result (the `result` object): label totals, pages with no
    main_text block, blocks with corrected text, and printed-page mismatches."""
    totals: Counter[str] = Counter()
    no_main, corrected, mismatch = [], 0, []
    for printed, result in sorted(results.items()):
        labels = Counter(b["label"] for b in result["blocks"])
        totals.update(labels)
        if not labels["main_text"]:
            no_main.append(printed)
        corrected += sum(b["corrected_text"] is not None for b in result["blocks"])
        if result["printed_page"] is not None and result["printed_page"] != printed:
            mismatch.append((printed, result["printed_page"]))
    return {"totals": totals, "no_main_text": no_main, "corrected": corrected,
            "printed_mismatch": mismatch}


def cost_summary(calls: Iterable[dict[str, Any]]) -> dict[str, dict[str, float]]:
    """Per variant: calls, ok calls, cost and token totals from llm_calls.jsonl rows."""
    out: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for row in calls:
        v = out[row["variant"]]
        v["calls"] += 1
        v["ok"] += row["status"] == "ok"
        for field in ("cost_usd", "input_tokens", "output_tokens", "thinking_tokens"):
            v[field] += row.get(field) or 0
    return {k: dict(v) for k, v in out.items()}


def chunk_summary(chunks: Iterable[dict[str, Any]]) -> dict[tuple[int, int], Counter[str]]:
    """(form, chapter) → counts per chunk type and total words."""
    out: dict[tuple[int, int], Counter[str]] = defaultdict(Counter)
    for c in chunks:
        row = out[(c["form"], c["chapter"])]
        row[c["type"]] += 1
        row["words"] += len(c["content"].split())
    return dict(out)


def sections_without_chunks(sections: Iterable[tuple[int, str]], chunks: Iterable[dict[str, Any]]
                            ) -> list[tuple[int, str]]:
    have = {(c["form"], c["section_code"]) for c in chunks}
    return [s for s in sections if s not in have]
