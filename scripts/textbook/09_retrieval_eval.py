"""Step 09: retrieval evaluation, top-5 page hits for section chunks vs one chunk per page.

    scripts/textbook/.venv/Scripts/python scripts/textbook/09_retrieval_eval.py --sheet 30
    scripts/textbook/.venv/Scripts/python scripts/textbook/09_retrieval_eval.py

`--sheet N` writes a labelling sheet, content/textbook-work/retrieval_cases.jsonl: N scheme
points spread over the papers, each with its text and an empty `expected_pages` for a person to
fill from the textbook (printed page numbers, no AI drafts). It never overwrites a sheet.

Without `--sheet` it reads the cases (`--cases`, default that sheet; format in
retrieval_eval.py), embeds each query once (same model and prefix as the app), and runs the
app's `search()` over step 04's chunks.{jsonl,npy} and over chunks_per_page.{jsonl,npy}. It
prints hit rate, strict hit rate, MRR and pages shown for both, and writes `--out` (default
content/textbook-work/retrieval_eval.json): ids, pages and numbers only, no textbook or
trial-paper text, so it may be committed. Its `header` records the exact command, the code's
commit, the embedding model, the content pack the chunks belong to (provenance.py) and a sha256 of
every input. No network after the model's first download. design-notes §6 "Retrieval evaluation".
"""

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

import numpy as np

from links import read_points
from paths import ROOT, WORK, not_ignored_message, write_atomic
from provenance import command_line, git_state, input_hashes, pack_fingerprint
from retrieval_eval import K, evaluate, page_chunks, queries, read_cases, sample_points, summary

sys.path.insert(0, str(ROOT / "backend"))
from app.retrieval.search import MODEL, QUERY_PREFIX, search  # noqa: E402 - needs the path above

POINTS = ROOT / "trials" / "scheme-points.csv"
SHEET = WORK / "retrieval_cases.jsonl"
SETS = {"section": "chunks", "per_page": "chunks_per_page"}
PACK = ROOT / "content" / "pack"
SNAPSHOT = ROOT / "docs" / "content-pack-snapshot.json"
# Code that decides the numbers: this folder (cases, scoring) and the app's search().
WATCHED = ("scripts/textbook", "backend/app/retrieval")


def write_sheet(n: int, seed: int) -> int:
    if SHEET.exists():
        print(f"{SHEET.relative_to(ROOT)} exists; not overwriting it", file=sys.stderr)
        return 1
    picked = sample_points(read_points(POINTS), n, seed=seed, paper=lambda p: p.ref.split("-")[0])
    lines = [json.dumps({"id": f"r{i:02d}", "ref": p.ref, "point": p.point, "text": p.text,
                         "expected_pages": []}, ensure_ascii=False) + "\n"
             for i, p in enumerate(picked, start=1)]
    write_atomic(SHEET, "".join(lines).encode("utf-8"))
    print(f"wrote {len(lines)} cases to {SHEET.relative_to(ROOT)}; fill expected_pages, e.g. "
          '[{"form": 4, "printed_page": 87}], or set "no_page": true')
    return 0


def load_set(stem: str) -> tuple[list, np.ndarray]:
    rows = [json.loads(line) for line in
            (WORK / f"{stem}.jsonl").read_text(encoding="utf-8").splitlines()]
    vectors = np.load(WORK / f"{stem}.npy")
    if len(vectors) != len(rows):
        raise ValueError(f"{stem}.npy has {len(vectors)} rows, {stem}.jsonl {len(rows)}; rerun 04")
    return page_chunks(rows), vectors


def run_header(cases_path: Path, k: int) -> dict:
    """Command, commit, model, pack and input hashes for the results file (no text)."""
    inputs = [cases_path, POINTS] + [WORK / f"{stem}.{ext}" for stem in SETS.values()
                                     for ext in ("jsonl", "npy")]
    ranked = [json.loads(line) for line in
              (WORK / "chunks.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    return {
        "command": command_line(sys.executable, sys.argv, ROOT),
        **git_state(ROOT, WATCHED),
        "embedding_model": MODEL, "query_prefix": QUERY_PREFIX, "k": k,
        "pack": pack_fingerprint(SNAPSHOT, PACK, ranked, ROOT),
        "inputs_sha256": input_hashes(inputs, ROOT),
    }


def run(cases_path: Path, out: Path, k: int) -> int:
    case_file = read_cases(cases_path)
    cases = case_file.cases
    print(f"{len(cases)} labelled cases, {len(case_file.no_page)} no_page, "
          f"{len(case_file.unlabelled)} unlabelled (left out)")
    if not cases:
        return 1
    point_texts = {}
    if any(c.ref for c in cases):
        point_texts = {(p.ref, p.point): p.text for p in read_points(POINTS)}
    texts = queries(cases, point_texts)

    from fastembed import TextEmbedding  # slow import

    model = TextEmbedding(MODEL)
    query_vectors = np.array(list(model.embed([QUERY_PREFIX + t for t in texts], batch_size=64)),
                             dtype=np.float32)
    results, summaries = {}, {}
    for name, stem in SETS.items():
        chunks, vectors = load_set(stem)
        results[name] = evaluate(cases, texts, chunks, vectors, query_vectors, search, k=k)
        summaries[name] = {"chunks": len(chunks), **summary(results[name])}

    report = {
        "run_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "header": run_header(cases_path, k), "cases_file": cases_path.name,
        "no_page": case_file.no_page, "unlabelled": case_file.unlabelled,
        "summary": summaries,
        "cases": [{"id": c.id, "expected": [list(e) for e in c.expected],
                   **{name: {key: v for key, v in results[name][i].items() if key != "id"}
                      for name in SETS}}
                  for i, c in enumerate(cases)],
    }
    write_atomic(out, (json.dumps(report, indent=1) + "\n").encode("utf-8"))

    print(f"\ntop-{k}        chunks  hit    strict  MRR    pages shown")
    for name, s in summaries.items():
        print(f"  {name:<10} {s['chunks']:>6}  {s['hit_rate']:.0%}  {s['hit_start_rate']:>6.0%}  "
              f"{s['mrr']:.3f}  {s['mean_pages_shown']:>5}")
    differ = [row for row in report["cases"] if row["section"]["hit"] != row["per_page"]["hit"]]
    for row in differ:
        winner = "section" if row["section"]["hit"] else "per_page"
        print(f"  {row['id']}: only {winner} hits (expected {row['expected']})")
    header = report["header"]
    print(f"commit {header['commit'][:12]}"
          f"{' (uncommitted changes)' if header['uncommitted_changes'] else ''}; "
          f"pack {str(header['pack']['pack_sha256'])[:12]}; "
          f"chunks = pack: {header['pack']['ranked_chunks_equal_pack']}")
    print(f"wrote {out}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sheet", type=int, metavar="N", help="write a labelling sheet of N points")
    parser.add_argument("--seed", type=int, default=9, help="sampling seed for --sheet")
    parser.add_argument("--cases", type=Path, default=SHEET)
    parser.add_argument("--out", type=Path, default=WORK / "retrieval_eval.json")
    parser.add_argument("--k", type=int, default=K)
    args = parser.parse_args()
    if message := not_ignored_message():
        print(message, file=sys.stderr)
        return 1
    if args.sheet:
        return write_sheet(args.sheet, args.seed)
    return run(args.cases, args.out, args.k)


if __name__ == "__main__":
    sys.exit(main())
