"""Step 07: write the content pack that backend/app/ingestion/load_content.py reads. No network.

    scripts/textbook/.venv/Scripts/python scripts/textbook/07_pack.py

Reads the book maps, step 01's viewer images (content/textbook-work/form<n>/webp/), step 04's
chunks.jsonl and step 06's links.jsonl; writes content/pack/:
  topics.json                       from the book maps
  textbook/pages.json               kept pages with an image (a page without text still gets one)
  textbook/form<n>/<printed>.webp   the viewer images
  textbook/chunks.json              chunks.jsonl as is (no vectors: the app embeds, spec D7)
  textbook/scheme_point_pages.json  links.jsonl without score and cosine
  textbook/scheme_point_explanations.json  step 08's explanations.jsonl without grounded (only
                                    if step 08 has run)
content/pack/textbook/ is rebuilt from scratch each run. Load order on a machine: the trial
papers first, then this pack (spec D8). Refuses to run unless content/ is ignored by git.
Spec: docs/plans/textbook-ingestion.md, "Content pack".
"""

import argparse
import json
import shutil
import sys
from collections import Counter

from bookmap import load
from pack import (
    chunk_rows,
    explanation_rows,
    link_rows,
    pack_files,
    page_rows,
    pages_outside_chunks,
    topic_rows,
)
from paths import HERE, ROOT, WORK, not_ignored_message, write_atomic

PACK = ROOT / "content" / "pack"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.parse_args()
    if message := not_ignored_message(PACK):
        print(message, file=sys.stderr)
        return 1
    books = [load(HERE / "book_map" / f"form{form}.yaml") for form in (4, 5)]
    chunks = chunk_rows(json.loads(line) for line in
                        (WORK / "chunks.jsonl").read_text(encoding="utf-8").splitlines())
    links = link_rows((json.loads(line) for line in
                       (WORK / "links.jsonl").read_text(encoding="utf-8").splitlines()),
                      {c["key"] for c in chunks})
    explanations = None
    if (WORK / "explanations.jsonl").exists():
        explanations = explanation_rows(
            (json.loads(line) for line in
             (WORK / "explanations.jsonl").read_text(encoding="utf-8").splitlines()),
            {(r["ref"], r["point"]) for r in links})
    else:
        print("no explanations.jsonl (step 08 has not run): packing without explanations")

    pages, no_image = [], []
    for book in books:
        webp = WORK / f"form{book.form}" / "webp"
        have = {int(p.stem) for p in webp.glob("*.webp")}
        rows, missing = page_rows(book, have)
        pages += rows
        no_image += [(book.form, p) for p in missing]
    if no_image:
        print(f"kept pages without a viewer image (run 01): {no_image}", file=sys.stderr)
        return 1
    if outside := pages_outside_chunks(pages, chunks):
        print(f"chunk pages that are not kept pages: {outside}", file=sys.stderr)
        return 1

    textbook = PACK / "textbook"
    if textbook.exists():
        shutil.rmtree(textbook)
    for row in pages:
        target = textbook / row["image"]
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(WORK / f"form{row['form']}" / "webp" / f"{row['printed_page']:03d}.webp", target)
    for relative, rows in pack_files(topic_rows(books), pages, chunks, links, explanations).items():
        write_atomic(PACK / relative,
                     (json.dumps(rows, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))

    size = sum(p.stat().st_size for p in PACK.rglob("*") if p.is_file())
    per_form = Counter(p["form"] for p in pages)
    print(f"wrote {PACK.relative_to(ROOT)}: topics {sum(1 for _ in topic_rows(books))}, "
          f"pages F4 {per_form[4]} / F5 {per_form[5]}, chunks {len(chunks)}, "
          f"links {len(links)}, explanations {len(explanations or [])}; {size / 1e6:.0f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
