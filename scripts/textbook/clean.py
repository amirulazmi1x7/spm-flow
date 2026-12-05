"""Step 03's pure logic: kept blocks of one page → clean paragraphs, tables, figures.

See docs/plans/textbook-ingestion.md, "Selection and cleaning", and the row 3a plan:
- text per block = the model's `corrected_text`, else the text-layer text;
- `rules.yaml` decides which labels are kept;
- a kept `figure_caption` block is a caption line in the text only when it reads like one
  ("Figure 4.1 …"); any other (text inside a diagram) goes to its figure's record instead;
- layout line breaks are joined, line-end hyphens removed unless the compound is real;
- runs of `table` blocks become one Markdown table (rows by vertical overlap);
- on a page shared by two sections, blocks before the new section's heading belong to the
  earlier one.
No file I/O here; 03_select_clean.py reads and writes.
"""

import re
from dataclasses import dataclass, field
from typing import Any

from textlayer import find_phrase, has_word

CAPTION = re.compile(r"^\s*(figure|table|photograph|photo|graph)\s*\d+\.\d+", re.IGNORECASE)
BULLET = re.compile(r"^\s*([•■▪●◆○°–\-]\s*|\d{1,2}[.)]\s|\(?[a-z][.)]\s|\([ivx]+\)\s)")
BULLET_ONLY = re.compile(r"^\s*[•■▪●◆○°–\-]\s*$")
CLOSING = tuple(".!?:;)]\"'”’")
_COMPOUND = re.compile(r"[A-Za-z]+-[A-Za-z]+")
_LINE_END_HYPHEN = re.compile(r"([A-Za-z]+)-$")
PARAGRAPH_LABELS = {"main_text", "equation"}
MAX_COLUMNS = 12  # Markdown tables wider than this are written as plain rows


@dataclass
class Block:
    id: str
    label: str
    text: str
    bbox: list[float]


@dataclass
class Item:
    """One unit of a section's Markdown: a paragraph, heading, caption or table."""

    kind: str  # "paragraph" | "heading" | "caption" | "table"
    text: str
    block_ids: list[str]


@dataclass
class Figure:
    number: str | None
    caption: str
    description: str
    labels: list[str]
    block_ids: list[str]
    inner_text: list[str] = field(default_factory=list)


def page_blocks(blocks_json: dict[str, Any], result: dict[str, Any]) -> list[Block]:
    """The page's blocks in reading order, each with its label and best text."""
    labelled = {b["id"]: b for b in result["blocks"]}
    out = []
    for raw in blocks_json["blocks"]:
        answer = labelled[raw["id"]]
        text = answer["corrected_text"] if answer["corrected_text"] is not None else raw["text"]
        out.append(Block(raw["id"], answer["label"], text, raw["bbox"]))
    return out


def compounds(texts: list[str]) -> set[str]:
    """Hyphenated words that occur inside a line somewhere ("water-soluble"), lowercased.
    A line-end hyphen is never matched here: nothing follows it on that line."""
    found = set()
    for text in texts:
        for line in text.splitlines():
            found.update(m.lower() for m in _COMPOUND.findall(line))
    return found


def _tidy(line: str) -> str:
    return re.sub(r"\s+", " ", line).strip()


def join_lines(text: str, known_compounds: set[str] = frozenset()) -> str:
    """Joins layout line breaks inside one block. Bullet and numbered lines start a new line;
    a bullet sign alone on its line is joined to the text after it."""
    lines = [_tidy(line) for line in text.splitlines()]
    lines = [line for line in lines if line]
    out: list[str] = []
    for line in lines:
        if not out:
            out.append(line)
            continue
        previous = out[-1]
        if BULLET_ONLY.match(previous):
            out[-1] = f"{previous} {line}"
        elif BULLET.match(line) and not BULLET_ONLY.match(line):
            out.append(line)
        elif BULLET_ONLY.match(line):
            out.append(line)
        else:
            hyphen = _LINE_END_HYPHEN.search(previous)
            if hyphen and line[:1].islower():
                first = re.match(r"[A-Za-z]+", line)
                compound = f"{hyphen.group(1)}-{first.group(0) if first else ''}".lower()
                glue = "-" if compound in known_compounds else ""
                out[-1] = previous[:-1] + glue + line
            else:
                out[-1] = f"{previous} {line}"
    return "\n".join(out)


def continues(previous: str, following: str) -> bool:
    """True when `following` reads as the rest of `previous`'s sentence."""
    return bool(previous) and not previous.rstrip().endswith(CLOSING) and following[:1].islower()


def _cells(block: Block) -> list[str]:
    if " | " in block.text:
        return [_tidy(part) for part in block.text.split(" | ") if _tidy(part)] or [""]
    return [_tidy(block.text)]


def table_markdown(blocks: list[Block]) -> str:
    """One Markdown table from a run of table blocks: rows by vertical overlap, cells by x.
    A single cell is returned as plain text."""
    rows: list[list[Block]] = []
    spans: list[list[float]] = []
    for block in sorted(blocks, key=lambda b: (b.bbox[1], b.bbox[0])):
        y0, y1 = block.bbox[1], block.bbox[3]
        for span, row in zip(spans, rows, strict=True):
            overlap = min(y1, span[1]) - max(y0, span[0])
            if overlap > 0.5 * min(y1 - y0, span[1] - span[0]):
                row.append(block)
                span[0], span[1] = min(span[0], y0), max(span[1], y1)
                break
        else:
            rows.append([block])
            spans.append([y0, y1])
    grid = [[cell for b in sorted(row, key=lambda b: b.bbox[0]) for cell in _cells(b)] for row in rows]
    grid = [[cell.replace("|", "/") for cell in row] for row in grid]
    if sum(len(row) for row in grid) == 1:
        return grid[0][0]
    width = max(len(row) for row in grid)
    if width > MAX_COLUMNS:  # a grid this wide is a layout misread: one line per row instead
        return "\n".join("; ".join(cell for cell in row if cell) for row in grid)
    grid = [row + [""] * (width - len(row)) for row in grid]
    lines = ["| " + " | ".join(grid[0]) + " |", "|" + "---|" * width]
    lines += ["| " + " | ".join(row) + " |" for row in grid[1:]]
    return "\n".join(lines)


def page_items(blocks: list[Block], keep: set[str], known_compounds: set[str] = frozenset()
               ) -> tuple[list[Item], list[str]]:
    """Kept blocks → Markdown items in reading order, and the ids of `figure_caption` blocks
    that are not captions (text inside diagrams; they go to their figure)."""
    items: list[Item] = []
    inner: list[str] = []
    table_run: list[Block] = []

    def flush_table() -> None:
        if table_run:
            items.append(Item("table", table_markdown(table_run), [b.id for b in table_run]))
            table_run.clear()

    for block in blocks:
        if block.label not in keep:
            continue  # dropped blocks do not break a table run
        if block.label == "table":
            table_run.append(block)
            continue
        flush_table()
        text = join_lines(block.text, known_compounds)
        if not text:
            continue
        if block.label == "figure_caption":
            if CAPTION.match(text):
                items.append(Item("caption", _tidy(text), [block.id]))
            else:
                inner.append(block.id)
        elif block.label == "heading":
            title, body = split_heading(block.text, known_compounds)
            items.append(Item("heading", title, [block.id]))
            if body:
                items.append(Item("paragraph", body, [block.id]))
        else:
            previous = items[-1] if items else None
            if previous and previous.kind == "paragraph" and continues(previous.text, text):
                previous.text = f"{previous.text} {text}"
                previous.block_ids.append(block.id)
            else:
                items.append(Item("paragraph", text, [block.id]))
    flush_table()
    return items, inner


def split_heading(text: str, known_compounds: set[str] = frozenset()) -> tuple[str, str]:
    """A heading block sometimes runs on into body text ("7.3 Widgets
Widgets are …. "): the
    first line stays the heading and the rest becomes a paragraph when it holds a sentence
    (8+ words with a full stop). Otherwise the lines are one wrapped heading."""
    lines = [line for line in text.splitlines() if line.strip()]
    rest = join_lines("\n".join(lines[1:]), known_compounds)
    if len(rest.split()) >= 8 and "." in rest:
        return _tidy(lines[0]), rest
    return _tidy(join_lines(text, known_compounds)), ""


def _letters(text: str) -> str:
    return "".join(c for c in text.lower() if c.isalpha())


def starts_section(text: str, code: str, title: str) -> bool:
    """A heading that opens section `code`: starts with the code as a whole token ("13.2", not
    "13.2.1"), or is the section's title: garble-tolerant, or the same letters but for a short
    ending ("Enzyme" for "Enzymes")."""
    head = text.strip()[: len(code) + 2]
    if has_word(head, code):
        return True
    if len(text) > len(title) + 20:
        return False
    if find_phrase(text, title) is not None:
        return True
    got, want = _letters(text), _letters(title)
    shorter, longer = sorted((got, want), key=len)
    return bool(shorter) and longer.startswith(shorter) and len(shorter) >= 0.8 * len(longer)


def assign_sections(items: list[Item], sections: list[tuple[str, str]]) -> tuple[list[str], list[str]]:
    """Section code per item on a page in the ranges of `sections` [(code, title), …] (page
    order). A later section starts at its heading; if its heading is not found, it starts at
    the top of the page (warning returned)."""
    warnings = []
    starts = [0]
    for code, title in sections[1:]:
        found = next((i for i, item in enumerate(items) if item.kind == "heading"
                      and i >= starts[-1] and starts_section(item.text, code, title)), None)
        if found is None:
            found = next((i for i, item in enumerate(items) if item.kind == "paragraph"
                          and i >= starts[-1] and has_word(item.text[: len(code) + 2], code)), None)
        if found is None:
            warnings.append(f"heading of {code} not found; whole page from the top assigned to it")
            found = starts[-1]
        starts.append(found)
    codes = []
    for index in range(len(items)):
        current = 0
        for position, start in enumerate(starts):
            if index >= start:
                current = position
        codes.append(sections[current][0])
    return codes, warnings


def own_heading(item: Item, code: str) -> bool:
    """The section's own numbered heading, already the file's title."""
    return item.kind == "heading" and has_word(item.text[: len(code) + 2], code)


def figures(result: dict[str, Any], blocks: list[Block], inner: list[str],
            known_compounds: set[str] = frozenset()) -> list[Figure]:
    """Informative figures of the page, with the printed text found inside each."""
    by_id = {b.id: b for b in blocks}
    inner_set = set(inner)
    out = []
    for figure in result["figures"]:
        if figure["decorative"]:
            continue
        texts = [_tidy(join_lines(by_id[i].text, known_compounds))
                 for i in figure["block_ids"] if i in inner_set and i in by_id]
        out.append(Figure(
            number=figure["number"] or None,
            caption=_tidy(figure["caption"] or ""),
            description=_tidy(figure["description"] or ""),
            labels=[_tidy(label) for label in figure["labels"] if _tidy(label)],
            block_ids=list(figure["block_ids"]),
            inner_text=[t for t in texts if t],
        ))
    return out


def render_item(item: Item) -> str:
    if item.kind == "heading":
        return f"### {item.text}"
    if item.kind == "caption":
        return f"*{item.text}*"
    return item.text


def page_marker(printed: int) -> str:
    return f"<!-- p.{printed} -->"
