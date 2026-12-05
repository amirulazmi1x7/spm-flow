"""Step 05: the QA report. No network after the first run.

    scripts/textbook/.venv/Scripts/python scripts/textbook/05_qa_report.py [--no-embed]

Run after 04 and 06. Reads the book maps, rules.yaml, step 02's results and cost log, step 03's
pages.json, step 04's chunks.jsonl, step 06's links.jsonl and trials/scheme-points.csv; writes
content/textbook-work/report.md. The report names chunks by key and page and points by ref; it
holds no textbook text. The Q1 check embeds the dropped activity and feature blocks in memory
(same model as 04); `--no-embed` skips it. Spec: docs/plans/textbook-ingestion.md, "QA report".
"""

import argparse
import json
import random
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import numpy as np

import clean
import qa
from bookmap import BookMap, kept_pages, load, section_pages
from labels import load_rules
from links import read_points
from paths import HERE, ROOT, WORK, not_ignored_message, write_atomic
from results import find_result

POINTS = ROOT / "trials" / "scheme-points.csv"
SAMPLE_SEED = 5
NOT_CONTENT = {"page_furniture"}  # dropped, but never a candidate for the index


def _jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def _table(header: list[str], rows: list[list[Any]]) -> list[str]:
    out = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    out += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return out + [""]


class Book:
    def __init__(self, form: int) -> None:
        self.form = form
        self.map: BookMap = load(HERE / "book_map" / f"form{form}.yaml")
        self.dir = WORK / f"form{form}"
        self.kept = kept_pages(self.map)
        self.results: dict[int, dict[str, Any]] = {}
        for printed in self.kept:
            found = find_result(self.dir, self.map.pdf_page(printed))
            if found is not None:
                self.results[printed] = found
        failed_pdfs = {json.loads(p.read_text(encoding="utf-8"))["pdf_page"]
                       for p in (self.dir / "failed").glob("*.json")
                       if json.loads(p.read_text(encoding="utf-8"))["variant"] == "blocks"}
        self.failed = [p for p in self.kept if p not in self.results
                       and self.map.pdf_page(p) in failed_pdfs]
        self.missing = [p for p in self.kept if p not in self.results]

    def blocks(self, printed: int) -> list[clean.Block]:
        pdf = self.map.pdf_page(printed)
        blocks_json = json.loads((self.dir / "blocks" / f"{pdf:03d}.json").read_text(encoding="utf-8"))
        return clean.page_blocks(blocks_json, self.results[printed]["result"])


def pages_section(books: list[Book], chunks: list[dict[str, Any]], calls: list[dict[str, Any]]
                  ) -> list[str]:
    out = ["## Pages and cost", ""]
    words: Counter[tuple[int, int]] = Counter()
    for c in chunks:
        if c["type"] != "figure":
            words[(c["form"], c["chapter"])] += len(c["content"].split())
    rows, per_page = [], {}
    for book in books:
        by_chapter: dict[int, list[int]] = defaultdict(list)
        for printed, codes in book.kept.items():
            by_chapter[qa.chapter_of(codes)].append(printed)
        for chapter, pages in sorted(by_chapter.items()):
            extracted = sum(p in book.results for p in pages)
            per_page[(book.form, chapter)] = words[(book.form, chapter)] / max(extracted, 1)
            rows.append([f"F{book.form}", chapter, len(pages), extracted,
                         sum(p in book.failed for p in pages),
                         sum(p in book.missing for p in pages)])
    out += _table(["Form", "Ch", "Kept", "Extracted", "Failed", "Missing"], rows)
    for book in books:
        for printed in book.missing:
            reason = "failed extraction" if printed in book.failed else "no result"
            out.append(f"- F{book.form} printed p.{printed} (PDF {book.map.pdf_page(printed)}): {reason}")
    out.append("")

    cost = qa.cost_summary(calls)
    out += ["Cost from `llm_calls.jsonl` (every attempt, pilot included):", ""]
    rows = []
    for variant, v in sorted(cost.items()):
        ok = max(v["ok"], 1)
        rows.append([variant, int(v["calls"]), int(v["ok"]), f"${v['cost_usd']:.2f}",
                     f"${v['cost_usd'] / ok:.4f}", round(v["input_tokens"] / ok),
                     round(v["output_tokens"] / ok), round(v["thinking_tokens"] / ok)])
    out += _table(["Variant", "Calls", "OK", "Cost", "Cost/ok page", "In/page", "Out/page",
                   "Thinking/page"], rows)
    total = sum(v["cost_usd"] for v in cost.values())
    out += [f"Total: ${total:.2f}.", ""]

    median = statistics.median(per_page.values())
    low = [f"F{f} ch{c} ({w:.0f})" for (f, c), w in sorted(per_page.items()) if w < median / 2]
    out += [f"Words of text and table chunks per extracted page: median {median:.0f}; "
            f"chapters under half of it: {', '.join(low) or 'none'}.", ""]
    return out


def chunks_section(chunks: list[dict[str, Any]], books: list[Book]) -> list[str]:
    out = ["## Chunks per chapter", ""]
    summary = qa.chunk_summary(chunks)
    rows = [[f"F{f}", c, s["text"], s["table"], s["figure"], s["words"]]
            for (f, c), s in sorted(summary.items())]
    out += _table(["Form", "Ch", "Text", "Table", "Figure", "Words"], rows)
    sections = [(b.form, s.code) for b in books for ch in b.map.chapters for s in ch.sections]
    empty = qa.sections_without_chunks(sections, chunks)
    out += [f"Sections in the book maps: {len(sections)}; without a chunk: "
            f"{', '.join(f'F{f} {c}' for f, c in empty) or 'none'}.", ""]

    out += ["## Stray questions", "",
            "Kept chunks where more than a third of the sentences (and at least two) end in '?' "
            "or start like an instruction. Each points at a block the labels missed.", ""]
    stray = [(c["key"], c["page_start"], hit) for c in chunks
             if (hit := qa.stray_question(c["content"]))]
    out += _table(["Chunk", "Page", "Question-like / sentences"],
                  [[k, p, f"{h}/{n}"] for k, p, (h, n) in stray]) if stray else ["None.", ""]
    return out


def labels_section(books: list[Book]) -> list[str]:
    out = ["## Labels", ""]
    for book in books:
        s = qa.label_summary({p: r["result"] for p, r in book.results.items()})
        pages = len(book.results)
        out += [f"### Form {book.form} ({pages} pages with a result)", ""]
        out += _table(["Label", "Blocks", "Per page"],
                      [[label, n, f"{n / pages:.2f}"] for label, n in s["totals"].most_common()])
        out += [f"- Pages with no `main_text` block ({len(s['no_main_text'])}): "
                f"{', '.join(map(str, s['no_main_text'])) or 'none'}",
                f"- Blocks with corrected text: {s['corrected']}",
                f"- Printed-page mismatches (book map vs model): "
                f"{', '.join(f'{a} vs {b}' for a, b in s['printed_mismatch']) or 'none'}", ""]
    return out


def terms_section(points: list[Any], chunks: list[dict[str, Any]]) -> list[str]:
    found = qa.missing_terms(points, "\n".join(c["content"] for c in chunks))
    out = ["## Key terms", "",
           "Marking-scheme terms searched (whole words, any case) in the kept text. A term the "
           "book never prints is often fine (an everyday word or a scheme's own phrasing); a "
           "biology term missing here may mean dropped or garbled text.", ""]
    for kind, title in (("mandatory", "Mandatory terms"), ("alternative", "One-word alternatives")):
        checked, missing = found[kind]
        out += [f"{title}: {checked - len(missing)} of {checked} found.", ""]
        if missing:
            out += _table(["Ref", "Point", "Not found"], [list(m) for m in missing])
    return out


def support_section(points: list[Any], links: list[dict[str, Any]], chunks: list[dict[str, Any]],
                    books: list[Book], rules_drop: set[str], embed: bool) -> list[str]:
    best = qa.best_links(links)
    values = np.array([r["cosine"] for r in best.values()])
    weak = qa.weak_points(best)
    out = ["## Scheme-point support", "",
           f"Best cosine per point ({len(best)} of {len(points)} points linked): min "
           f"{values.min():.3f}, 10th percentile {np.percentile(values, 10):.3f}, median "
           f"{np.median(values):.3f}, max {values.max():.3f}. Weak = below {qa.WEAK_COSINE}: "
           f"{len(weak)} points.", ""]
    out += _table(["Ref", "Point", "Best cosine", "Best chunk", "Page"],
                  [[k[0], k[1], r["cosine"], r["chunk_key"], r["printed_page"]] for k, r in weak])
    types = {c["key"]: c["type"] for c in chunks}
    no_text = qa.no_text_in_top(links, types)
    out += [f"Points whose top 3 holds no text chunk (figures/tables only): {len(no_text)} of "
            f"{len(best)}.", ""]

    out += ["### Q1: would the dropped activity and feature blocks help?", ""]
    if not embed:
        return out + ["Skipped (`--no-embed`).", ""]
    drop = rules_drop - NOT_CONTENT
    passages = [p for b in books for printed in b.results
                for p in qa.dropped_passages(b.form, printed, b.blocks(printed), drop)]
    from fastembed import TextEmbedding  # slow import

    sys.path.insert(0, str(ROOT / "backend"))
    from app.retrieval.search import MODEL, QUERY_PREFIX

    model = TextEmbedding(MODEL)
    texts = {(p.ref, p.point): p.text for p in points}
    keys = [k for k, _ in weak]
    queries = np.array(list(model.embed([QUERY_PREFIX + texts[k] for k in keys])), np.float32)
    vectors = np.array(list(model.embed([p.text for p in passages], batch_size=64)), np.float32)
    helped = qa.dropped_support(weak, dict(zip(keys, queries, strict=True)), passages, vectors)
    by_label = Counter(p.label for p in passages)
    out += [f"Dropped passages embedded: {len(passages)} ("
            + ", ".join(f"{label} {n}" for label, n in by_label.most_common()) + "). "
            f"Weak points a dropped passage beats the best kept chunk for by ≥ {qa.DROPPED_MARGIN}: "
            f"{len(helped)} of {len(weak)}.", ""]
    if helped:
        out += _table(["Ref", "Point", "Kept cosine", "Dropped label", "Page", "Dropped cosine"],
                      [[k[0], k[1], kept, p.label, f"F{p.form} p.{p.page}", c]
                       for k, kept, p, c in helped])
        out += ["Labels among them: " + ", ".join(
            f"{label} {n}" for label, n in Counter(p.label for _, _, p, _ in helped).most_common())
            + ".", ""]
    return out


def sample_section(books: list[Book]) -> list[str]:
    sections = [(b.form, code, r) for b in books for ch in b.map.chapters
                for code, r in section_pages(ch).items()]
    picked = sorted(random.Random(SAMPLE_SEED).sample(sections, 10),  # noqa: S311 - a reading sample
                    key=lambda s: s[:2])
    out = ["## Sample to read against the page images", "",
           f"Ten sections (seed {SAMPLE_SEED}): compare `form<n>/sections/chNN/<code>.md` with "
           "`form<n>/webp/` side by side.", ""]
    return out + [f"- F{f} {code}: printed pp. {r.start}-{r.stop - 1}" for f, code, r in picked] + [""]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--no-embed", action="store_true", help="skip the Q1 check")
    args = parser.parse_args()
    if message := not_ignored_message():
        print(message, file=sys.stderr)
        return 1
    for needed in ("chunks.jsonl", "links.jsonl"):
        if not (WORK / needed).exists():
            print(f"{needed} missing: run 04 and 06 first", file=sys.stderr)
            return 1
    books = [Book(4), Book(5)]
    chunks = _jsonl(WORK / "chunks.jsonl")
    links = _jsonl(WORK / "links.jsonl")
    calls = _jsonl(WORK / "llm_calls.jsonl")
    points = read_points(POINTS)
    rules = load_rules(HERE / "rules.yaml")

    lines = ["# Textbook QA report", "",
             "Generated by `scripts/textbook/05_qa_report.py`. Never committed (lives in "
             "`content/`). Spec: docs/plans/textbook-ingestion.md, \"QA report\".", ""]
    lines += pages_section(books, chunks, calls)
    lines += chunks_section(chunks, books)
    lines += labels_section(books)
    lines += terms_section(points, chunks)
    lines += support_section(points, links, chunks, books, set(rules.drop), not args.no_embed)
    lines += sample_section(books)
    write_atomic(WORK / "report.md", "\n".join(lines).encode("utf-8"))
    print(f"wrote {(WORK / 'report.md').relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
