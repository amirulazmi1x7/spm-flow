"""Step 01: render the kept pages and save their text blocks. No network.

    scripts/textbook/.venv/Scripts/python scripts/textbook/01_render.py --book 4 [--pages 78,84]

For each kept page of the book map (docs/plans/textbook-ingestion.md, "Rendering and text
blocks"), writes under content/textbook-work/form<n>/:
  png/{pdf:03d}.png         150 dpi, the model's input
  webp/{printed:03d}.webp   150 dpi, quality 80, for the viewer
  blocks/{pdf:03d}.json     text blocks + word positions from the PDF text layer
Pages whose three outputs already exist are skipped. Refuses to run unless content/ is ignored
by git (spec D3): these files are copyrighted. Exit code 1 if any page failed.
"""

import argparse
import io
import json
import os
import subprocess
import sys
from pathlib import Path

from PIL import Image

from bookmap import BookMap, kept_pages, load
from pageblocks import build_blocks, output_paths
from textlayer import open_pdf

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
WORK = ROOT / "content" / "textbook-work"
DPI = 150
WEBP_QUALITY = 80


def ignored_by_git(path: Path) -> bool:
    result = subprocess.run(  # noqa: S603 - fixed argv, no shell
        ["git", "check-ignore", "-q", str(path)],  # noqa: S607 - git from PATH
        cwd=ROOT, check=False,
    )
    return result.returncode == 0


def _write(path: Path, data: bytes) -> None:
    """Write to a temporary name, then rename, so a crash never leaves a half file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def render_page(doc, book: BookMap, printed: int) -> int:
    """Writes the three outputs of one page; returns its number of text blocks."""
    pdf = book.pdf_page(printed)
    out = output_paths(WORK, book.form, pdf, printed)
    page = doc[pdf - 1]

    pix = page.get_pixmap(dpi=DPI)
    png = pix.tobytes("png")
    _write(out.png, png)

    webp = io.BytesIO()
    Image.open(io.BytesIO(png)).save(webp, format="WEBP", quality=WEBP_QUALITY)
    _write(out.webp, webp.getvalue())

    blocks = build_blocks(page.get_text("blocks"), page.get_text("words"))
    record = {
        "pdf_page": pdf,
        "printed_page": printed,
        "width": round(page.rect.width, 2),
        "height": round(page.rect.height, 2),
        "blocks": blocks,
    }
    _write(out.blocks, json.dumps(record, ensure_ascii=False).encode("utf-8"))  # written last
    return len(blocks)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--book", type=int, choices=(4, 5), required=True)
    parser.add_argument("--map", type=Path, help="default: book_map/form<book>.yaml")
    parser.add_argument("--pages", help="PDF pages to render, e.g. 78,84 (must be kept pages)")
    args = parser.parse_args()

    if not ignored_by_git(WORK):
        print(f"Refusing to run: {WORK.relative_to(ROOT)} is not ignored by git (spec D3).")
        return 1

    book = load(args.map or HERE / "book_map" / f"form{args.book}.yaml")
    kept = list(kept_pages(book))
    if args.pages:
        wanted = {int(p) for p in args.pages.split(",")}
        unknown = sorted(wanted - {book.pdf_page(p) for p in kept})
        if unknown:
            print(f"Not kept pages of form {book.form}: PDF {unknown}")
            return 1
        kept = [p for p in kept if book.pdf_page(p) in wanted]

    doc = open_pdf(str(ROOT / book.pdf))
    rendered = skipped = blocks_total = 0
    empty: list[int] = []
    failed: list[str] = []
    for printed in kept:
        pdf = book.pdf_page(printed)
        if output_paths(WORK, book.form, pdf, printed).done():
            skipped += 1
            continue
        try:
            count = render_page(doc, book, printed)
        except Exception as error:  # noqa: BLE001 - report every failing page, then exit 1
            failed.append(f"PDF {pdf} (p.{printed}): {type(error).__name__}: {error}")
            continue
        rendered += 1
        blocks_total += count
        if count == 0:
            empty.append(pdf)

    print(f"Form {book.form}: {len(kept)} kept pages; rendered {rendered}, skipped {skipped} "
          f"(already done); {blocks_total} text blocks in the rendered pages")
    if empty:
        print(f"Pages with no text blocks (image only?): PDF {empty}")
    if failed:
        print(f"\nFAILED ({len(failed)}):")
        for line in failed:
            print(f"  - {line}")
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
