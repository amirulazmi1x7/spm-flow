"""Step 03: kept, labelled blocks → clean Markdown per section. No network, nothing billed.

    scripts/textbook/.venv/Scripts/python scripts/textbook/03_select_clean.py --book 4

Reads, for each kept page of the book map, blocks/{pdf}.json and the `blocks`-variant result in
extract/ (docs/plans/textbook-ingestion.md, "Selection and cleaning"). Writes under
content/textbook-work/form<n>/ (replacing earlier output of this step):
  sections/ch07/7.3.md      clean Markdown per section, <!-- p.N --> before each page's text
  positions/{printed}.json  kept blocks with id, label, section, route and bbox (spec D4)
  figures.jsonl             informative figures: section, page, caption, description, labels,
                            printed text inside the figure
  pages.json                per printed page: pdf page, sections, learning standards; and the
                            kept pages with no valid result ("missing")
Pages without a result are listed and skipped. Refuses to run unless content/ is ignored by git.
"""

import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import Any

import clean
from bookmap import BookMap, kept_pages, load
from labels import load_rules
from paths import HERE, WORK, not_ignored_message, write_atomic


def find_result(form_dir: Path, pdf: int) -> dict[str, Any] | None:
    """The page's parsed `blocks`-variant result; None if there is none. More than one (an old
    cache key) is an error: the run cannot know which is current."""
    found = []
    for path in sorted((form_dir / "extract").glob(f"{pdf:03d}.*.json")):
        if path.name.endswith(".raw.json"):
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["variant"] == "blocks":
            found.append(data)
    if len(found) > 1:
        raise SystemExit(f"PDF page {pdf}: {len(found)} blocks results; move the stale one aside")
    return found[0] if found else None


def _dump(path: Path, data: Any) -> None:
    write_atomic(path, (json.dumps(data, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))


def run(book: BookMap, keep: set[str]) -> int:
    form_dir = WORK / f"form{book.form}"
    titles = {s.code: (s.title, c.chapter) for c in book.chapters for s in c.sections}
    pages = kept_pages(book)

    loaded: dict[int, tuple[list[clean.Block], dict[str, Any], dict[str, Any]]] = {}
    missing = []
    for printed in pages:
        pdf = book.pdf_page(printed)
        result = find_result(form_dir, pdf)
        if result is None:
            missing.append({"printed_page": printed, "pdf_page": pdf})
            continue
        blocks_json = json.loads((form_dir / "blocks" / f"{pdf:03d}.json").read_text(encoding="utf-8"))
        loaded[printed] = (clean.page_blocks(blocks_json, result["result"]), result, blocks_json)

    known = clean.compounds([b.text for blocks, _, _ in loaded.values() for b in blocks])

    sections: dict[str, list[str]] = {code: [] for code in titles}
    figure_rows, page_rows, warnings = [], {}, []
    for printed, (blocks, result, blocks_json) in loaded.items():
        codes = pages[printed]
        items, inner = clean.page_items(blocks, keep, known)
        item_codes, page_warnings = clean.assign_sections(items, [(c, titles[c][0]) for c in codes])
        warnings += [f"p.{printed}: {w}" for w in page_warnings]

        section_of_block = {}
        last_code = None
        for item, code in zip(items, item_codes, strict=True):
            section_of_block.update(dict.fromkeys(item.block_ids, code))
            if clean.own_heading(item, code):
                continue
            if code != last_code:
                sections[code].append(clean.page_marker(printed))
                last_code = code
            sections[code].append(clean.render_item(item))

        for figure in clean.figures(result["result"], blocks, inner, known):
            first = next((section_of_block[i] for i in figure.block_ids if i in section_of_block),
                         None)
            code = first or (item_codes[-1] if item_codes else codes[-1])
            for block_id in figure.block_ids:
                section_of_block.setdefault(block_id, code)
            figure_rows.append({"section": code, "page": printed, **figure.__dict__})

        inner_set = set(inner)
        positions = [{"id": b.id, "label": b.label, "section": section_of_block.get(b.id, codes[-1]),
                      "route": "figure" if b.id in inner_set else "text", "bbox": b.bbox}
                     for b in blocks if b.label in keep]
        _dump(form_dir / "positions" / f"{printed:03d}.json",
              {"form": book.form, "printed_page": printed, "pdf_page": book.pdf_page(printed),
               "width": blocks_json["width"], "height": blocks_json["height"], "blocks": positions})
        page_rows[printed] = {"pdf_page": book.pdf_page(printed), "sections": codes,
                              "learning_standards": result["result"]["learning_standards"]}

    for code, parts in sections.items():
        title, chapter = titles[code]
        text = f"# {code} {title}\n\n" + "\n\n".join(parts) + "\n"
        write_atomic(form_dir / "sections" / f"ch{chapter:02d}" / f"{code}.md", text.encode("utf-8"))
    write_atomic(form_dir / "figures.jsonl", "".join(
        json.dumps(row, ensure_ascii=False) + "\n" for row in figure_rows).encode("utf-8"))
    _dump(form_dir / "pages.json", {"form": book.form, "pages": page_rows, "missing": missing})

    words = {code: sum(len(p.split()) for p in parts if not p.startswith("<!--"))
             for code, parts in sections.items()}
    print(f"Form {book.form}: {len(loaded)} of {len(pages)} kept pages, {len(sections)} sections, "
          f"{sum(words.values())} words, {len(figure_rows)} figures")
    for code, count in words.items():
        flag = "  (empty)" if count == 0 else ""
        print(f"  {code:>6} {count:6d} words{flag}")
    for row in missing:
        print(f"  MISSING: printed {row['printed_page']} (PDF {row['pdf_page']}): no valid result")
    for warning in warnings:
        print(f"  WARNING {warning}")
    return 1 if any(count == 0 for count in words.values()) else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--book", type=int, choices=[4, 5], required=True)
    args = parser.parse_args()
    if message := not_ignored_message():
        print(message, file=sys.stderr)
        return 1
    book = load(HERE / "book_map" / f"form{args.book}.yaml")
    keep = set(load_rules(HERE / "rules.yaml").keep)
    form_dir = WORK / f"form{book.form}"
    for generated in ("sections", "positions"):
        if (form_dir / generated).exists():
            shutil.rmtree(form_dir / generated)
    return run(book, keep)


if __name__ == "__main__":
    sys.exit(main())
