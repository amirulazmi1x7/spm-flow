"""Step 04's pure logic: section Markdown + figures → retrieval chunks (`ChunkRow` fields).

See docs/plans/textbook-ingestion.md, "Chunking and embedding", and design-notes §6 "Chunking",
with the row 3a choices:
- every chunk's content (context header included) stays within MAX_TOKENS of the embedding
  model's own tokenizer; the word target is 150-400 words;
- a section that does not fit is split at the paragraph boundary nearest its middle, never
  after a heading, after a paragraph ending in ":" or after an unfinished sentence (when
  another boundary exists); a paragraph that alone is too long is split between sentences;
- no overlap between chunks; a small section stays one chunk (no merge across sections);
- a table over TABLE_WORDS becomes its own `table` chunk, split by rows (header repeated);
- each informative figure is a `figure` chunk.
`count` (text → tokens) is passed in, so tests need no model.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, field

MAX_TOKENS = 480  # bge-small-en-v1.5 reads 512 tokens incl. [CLS]/[SEP]; margin kept
MAX_WORDS = 400
TABLE_WORDS = 150
_MARKER = re.compile(r"^<!-- p\.(\d+) -->$")
_NUMBER = re.compile(r"^\s*(figure|table|photograph|photo|graph)\s*(\d+\.\d+[a-z]?)", re.IGNORECASE)
_PREFIX = {"figure": "fig", "table": "tab", "photograph": "photo", "photo": "photo", "graph": "graph"}
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9•(\"'])")
_CLOSING = tuple(".!?)]\"'”’")

Count = Callable[[str], int]


@dataclass
class Unit:
    """One paragraph-level piece of a section with the printed page it is on."""

    text: str
    page: int
    kind: str  # "text" | "heading" | "caption" | "table"

    @property
    def words(self) -> int:
        return len(self.text.split())


@dataclass
class Chunk:
    key: str
    form: int
    chapter: int
    section_code: str
    type: str
    content: str
    page_start: int
    page_end: int
    learning_standards: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Section:
    form: int
    chapter: int
    chapter_title: str
    code: str
    title: str

    @property
    def header(self) -> str:
        return f"Form {self.form} › Ch {self.chapter} {self.chapter_title} › {self.code} {self.title}"


def parse_markdown(text: str) -> list[Unit]:
    """Step 03's section file → units, each tagged with the page of the last marker above it.
    The file's `# code title` line is skipped (the header carries it)."""
    units, page = [], None
    for part in re.split(r"\n\s*\n", text.strip()):
        part = part.strip()
        if not part or part.startswith("# "):
            continue
        marker = _MARKER.match(part)
        if marker:
            page = int(marker.group(1))
            continue
        if page is None:
            raise ValueError("text before the first page marker")
        if part.startswith("### "):
            kind = "heading"
        elif part.startswith("|"):
            kind = "table"
        elif part.startswith("*") and part.endswith("*"):
            kind = "caption"
        else:
            kind = "text"
        units.append(Unit(part, page, kind))
    return units


def content(header: str, texts: list[str]) -> str:
    return header + "\n\n" + "\n\n".join(texts)


def _break_ok(before: Unit, after: Unit) -> bool:
    """May a chunk end after `before`?"""
    if before.kind == "heading":
        return False
    text = before.text.rstrip()
    if text.endswith(":"):
        return False
    return not (before.kind == "text" and not text.endswith(_CLOSING) and after.kind == "text")


def _sentences(unit: Unit) -> list[Unit]:
    lines = unit.text.split("\n")
    pieces = [s for line in lines for s in _SENTENCE.split(line) if s.strip()]
    if len(pieces) == 1:  # one endless sentence: cut by words
        words = unit.text.split()
        half = len(words) // 2
        pieces = [" ".join(words[:half]), " ".join(words[half:])]
    return [Unit(p, unit.page, unit.kind) for p in pieces]


def _join_sentences(units: list[Unit]) -> list[Unit]:
    """Pieces of one split paragraph go back together as one paragraph."""
    return [Unit(" ".join(u.text for u in units), units[0].page, units[0].kind)] if units else []


def split_units(header: str, units: list[Unit], count: Count, *, limit: int = MAX_TOKENS,
                max_words: int = MAX_WORDS, _sentence_level: bool = False) -> list[list[Unit]]:
    """Units → groups whose content fits, split at the allowed boundary nearest the middle."""
    texts = [u.text for u in units]
    words = sum(u.words for u in units)
    if count(content(header, texts)) <= limit and words <= max_words:
        return [units]
    if len(units) == 1:
        if units[0].kind == "table":  # split by rows, header repeated
            pieces = _table_rows(units[0].text, header, count, limit)
            return [[Unit(p, units[0].page, "table")] for p in pieces]
        pieces = _sentences(units[0])
        if len(pieces) == 1:
            return [units]
        groups = split_units(header, pieces, count, limit=limit, max_words=max_words,
                             _sentence_level=True)
        return [_join_sentences(g) for g in groups]
    sizes = [count(u.text) for u in units]
    total = sum(sizes)
    allowed = [i for i in range(1, len(units))
               if _sentence_level or _break_ok(units[i - 1], units[i])]
    candidates = allowed or list(range(1, len(units)))
    best = min(candidates, key=lambda i: abs(2 * sum(sizes[:i]) - total))
    return (split_units(header, units[:best], count, limit=limit, max_words=max_words,
                        _sentence_level=_sentence_level)
            + split_units(header, units[best:], count, limit=limit, max_words=max_words,
                          _sentence_level=_sentence_level))


def standards_for(pages: range | list[int], code: str, page_standards: dict[int, list[str]]) -> list[str]:
    """Learning-standard codes printed on the chunk's pages that belong to its section."""
    found = {s for p in pages for s in page_standards.get(p, []) if s.startswith(code + ".")}
    return sorted(found, key=lambda s: [int(x) if x.isdigit() else x for x in s.split(".")])


def numbered_key(text: str) -> str | None:
    """'Figure 4.1 …' → 'fig-4.1'; None if the text carries no number."""
    match = _NUMBER.match(text.lstrip("*"))
    if not match:
        return None
    return f"{_PREFIX[match.group(1).lower()]}-{match.group(2).lower()}"


class Keys:
    """Unique chunk keys: a repeat gets -b, -c, …"""

    def __init__(self) -> None:
        self.used: set[str] = set()

    def take(self, key: str) -> str:
        candidate, suffix = key, ord("b")
        while candidate in self.used:
            candidate = f"{key}-{chr(suffix)}"
            suffix += 1
        self.used.add(candidate)
        return candidate


def _table_rows(text: str, header: str, count: Count, limit: int) -> list[str]:
    """A Markdown table → pieces that fit, each repeating the table's first row."""
    lines = text.split("\n")
    head = lines[:2]

    def fit(row: str) -> list[str]:  # a row that alone is too long is cut between words
        words = row.split()
        if len(words) < 2 or count(content(header, ["\n".join([*head, row])])) <= limit:
            return [row]
        half = len(words) // 2
        return fit(" ".join(words[:half])) + fit(" ".join(words[half:]))

    rows = [piece for row in lines[2:] for piece in fit(row)]
    pieces, current = [], []
    for row in rows:
        trial = "\n".join(head + current + [row])
        if current and count(content(header, [trial])) > limit:
            pieces.append("\n".join(head + current))
            current = []
        current.append(row)
    pieces.append("\n".join(head + current))
    return pieces


def section_chunks(section: Section, units: list[Unit], count: Count,
                   page_standards: dict[int, list[str]], keys: Keys) -> list[Chunk]:
    """Text chunks and big-table chunks of one section."""
    prefix = f"f{section.form}-{section.code}"
    header = section.header
    chunks: list[Chunk] = []
    text_units: list[Unit] = []
    table_counter = 0
    for index, unit in enumerate(units):
        if unit.kind == "table" and unit.words > TABLE_WORDS:
            previous = units[index - 1].text if index else ""
            number = numbered_key(unit.text.strip("| ")) or numbered_key(previous)
            table_counter += 1
            base = f"{prefix}-{number}" if number else f"{prefix}-tab-p{unit.page:03d}-{table_counter}"
            pieces = _table_rows(unit.text, header, count, MAX_TOKENS)
            for n, piece in enumerate(pieces, start=1):
                key = base if len(pieces) == 1 else f"{base}-{n}"
                chunks.append(Chunk(keys.take(key), section.form, section.chapter, section.code,
                                    "table", content(header, [piece]), unit.page, unit.page,
                                    standards_for([unit.page], section.code, page_standards)))
            continue
        text_units.append(unit)
    groups = split_units(header, text_units, count) if text_units else []
    groups = [g for g in groups if any(u.kind != "heading" for u in g)] or groups
    text_chunks = []
    for n, group in enumerate(groups, start=1):
        pages = [u.page for u in group]
        text_chunks.append(Chunk(
            keys.take(f"{prefix}-{n:02d}"), section.form, section.chapter, section.code, "text",
            content(header, [u.text for u in group]), min(pages), max(pages),
            standards_for(range(min(pages), max(pages) + 1), section.code, page_standards)))
    return text_chunks + chunks


def figure_content(header: str, figure: dict, count: Count, limit: int = MAX_TOKENS) -> str:
    """Caption, description, labels and the printed text inside the figure, cut to fit."""
    caption = figure["caption"] or figure["number"] or "Figure"
    labels = figure["labels"]
    seen = {x.lower() for x in labels} | {caption.lower()}
    inner = []
    for text in figure["inner_text"]:
        if text.lower() not in seen:
            seen.add(text.lower())
            inner.append(text)

    def build(description: str, inner_part: list[str]) -> str:
        lines = [caption]
        if description:
            lines.append(description)
        if labels:
            lines.append("Labels: " + "; ".join(labels))
        if inner_part:
            lines.append("Text in figure: " + " / ".join(inner_part))
        return content(header, ["\n".join(lines)])

    description = figure["description"]
    while inner and count(build(description, inner)) > limit:
        inner.pop()
    sentences = _SENTENCE.split(description) if description else []
    while len(sentences) > 1 and count(build(" ".join(sentences), inner)) > limit:
        sentences.pop()
    return build(" ".join(sentences), inner)


def figure_chunks(section: Section, figures: list[dict], count: Count,
                  page_standards: dict[int, list[str]], keys: Keys) -> list[Chunk]:
    prefix = f"f{section.form}-{section.code}"
    out = []
    for n, figure in enumerate(figures, start=1):
        number = numbered_key(figure["number"] or "") or numbered_key(figure["caption"] or "")
        key = f"{prefix}-{number}" if number else f"{prefix}-fig-p{figure['page']:03d}-{n}"
        out.append(Chunk(keys.take(key), section.form, section.chapter, section.code, "figure",
                         figure_content(section.header, figure, count), figure["page"],
                         figure["page"], standards_for([figure["page"]], section.code, page_standards)))
    return out


def page_chunks(form: int, by_page: dict[int, list[tuple[Section, Unit]]], count: Count,
                page_standards: dict[int, list[str]]) -> list[Chunk]:
    """The baseline: one text chunk per printed page (split only if over the cap), under the
    header of the page's first section."""
    out = []
    for page, entries in sorted(by_page.items()):
        section = entries[0][0]
        units = [u for _, u in entries]
        groups = split_units(section.header, units, count, max_words=10**9)
        for n, group in enumerate(groups, start=1):
            key = f"f{form}-p{page:03d}" + (f"-{n}" if len(groups) > 1 else "")
            codes = sorted({s.code for s, _ in entries})
            standards = sorted({x for c in codes for x in standards_for([page], c, page_standards)})
            out.append(Chunk(key, form, section.chapter, section.code, "text",
                             content(section.header, [u.text for u in group]), page, page, standards))
    return out
