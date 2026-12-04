"""Text blocks of one page, and where step 01 writes a page's outputs.

See docs/plans/textbook-ingestion.md, "Rendering and text blocks". Pure functions over the
tuples PyMuPDF returns, so they can be tested without a PDF:
  get_text("blocks"): (x0, y0, x1, y1, text, block_no, block_type)   block_type 0 = text
  get_text("words"):  (x0, y0, x1, y1, word, block_no, line_no, word_no)
Coordinates are PDF points, origin top-left.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Any


def _box(x0: float, y0: float, x1: float, y1: float) -> list[float]:
    return [round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)]


def build_blocks(block_tuples: list[tuple], word_tuples: list[tuple]) -> list[dict[str, Any]]:
    """Text blocks in PyMuPDF's reading order, empty ones dropped, ids b1..bN after dropping,
    each with its words (in the order PyMuPDF gives them)."""
    words: dict[int, list[list]] = {}
    for x0, y0, x1, y1, word, block_no, *_ in word_tuples:
        words.setdefault(block_no, []).append([*_box(x0, y0, x1, y1), word])
    blocks = []
    for x0, y0, x1, y1, text, block_no, block_type in block_tuples:
        if block_type != 0 or not text.strip():
            continue
        blocks.append({
            "id": f"b{len(blocks) + 1}",
            "bbox": _box(x0, y0, x1, y1),
            "text": text.strip(),
            "words": words.get(block_no, []),
        })
    return blocks


@dataclass(frozen=True)
class PageOutputs:
    png: Path
    webp: Path
    blocks: Path

    def all(self) -> tuple[Path, Path, Path]:
        return (self.png, self.webp, self.blocks)

    def done(self) -> bool:
        return all(path.is_file() for path in self.all())


def output_paths(work: Path, form: int, pdf: int, printed: int) -> PageOutputs:
    """PNG and blocks by PDF page (model side), WebP by printed page (viewer side)."""
    book = work / f"form{form}"
    return PageOutputs(
        png=book / "png" / f"{pdf:03d}.png",
        webp=book / "webp" / f"{printed:03d}.webp",
        blocks=book / "blocks" / f"{pdf:03d}.json",
    )
