"""Step 06: every scheme point → its top 3 textbook chunks. No network after the first run.

    scripts/textbook/.venv/Scripts/python scripts/textbook/06_link_scheme_points.py

Reads trials/scheme-points.csv and step 04's content/textbook-work/chunks.{jsonl,npy}; writes
content/textbook-work/links.jsonl, one row per (point, rank):
  {ref, point, chunk_key, printed_page, rank, score, cosine}
printed_page is the chunk's page_start. The query is the point text alone (the CSV has no
question stem) and there is no chapter filter (every sub-question's topic is null). Ranking is
`search()` from backend/app/retrieval/search.py, the app's own function. Queries are embedded
with the same model and query prefix as the app. `score` (fused rank) and `cosine` are for the
QA report only; 07_pack.py drops them. Refuses to run unless content/ is ignored by git.
Spec: docs/plans/textbook-ingestion.md, "Scheme point → chunks".
"""

import argparse
import json
import sys
from collections import Counter

import numpy as np

from links import TOP, index_chunks, link, read_points
from paths import ROOT, WORK, not_ignored_message, write_atomic

sys.path.insert(0, str(ROOT / "backend"))
from app.retrieval.search import MODEL, QUERY_PREFIX, search  # noqa: E402 - needs the path above

POINTS = ROOT / "trials" / "scheme-points.csv"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.parse_args()
    if message := not_ignored_message():
        print(message, file=sys.stderr)
        return 1
    rows = [json.loads(line) for line in
            (WORK / "chunks.jsonl").read_text(encoding="utf-8").splitlines()]
    vectors = np.load(WORK / "chunks.npy")
    if len(vectors) != len(rows):
        print(f"chunks.npy has {len(vectors)} rows, chunks.jsonl {len(rows)}; rerun 04",
              file=sys.stderr)
        return 1
    chunks = index_chunks(rows)
    points = read_points(POINTS)

    from fastembed import TextEmbedding  # slow import

    model = TextEmbedding(MODEL)
    queries = np.array(list(model.embed([QUERY_PREFIX + p.text for p in points], batch_size=64)),
                       dtype=np.float32)
    links = link(points, chunks, vectors, queries, search)
    write_atomic(WORK / "links.jsonl", "".join(
        json.dumps(r, ensure_ascii=False) + "\n" for r in links).encode("utf-8"))

    linked = {(r["ref"], r["point"]) for r in links}
    unlinked = [f"{p.ref} {p.point}" for p in points if (p.ref, p.point) not in linked]
    types = {c.key: c.type for c in chunks}
    print(f"{len(points)} points, {len(links)} links, {len(unlinked)} points without a link")
    for rank in range(1, TOP + 1):
        mix = Counter(types[r["chunk_key"]] for r in links if r["rank"] == rank)
        print(f"  rank {rank}: " + ", ".join(f"{t} {n}" for t, n in sorted(mix.items())))
    if unlinked:
        print("  without a link: " + ", ".join(unlinked))
    return 1 if unlinked else 0


if __name__ == "__main__":
    sys.exit(main())
