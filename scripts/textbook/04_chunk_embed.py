"""Step 04: section Markdown + figures → chunks and embeddings. No network after the first run.

    scripts/textbook/.venv/Scripts/python scripts/textbook/04_chunk_embed.py [--no-embed]

Reads step 03's output for both books (content/textbook-work/form<n>/sections, figures.jsonl,
pages.json; run 03 for both books first) and writes under content/textbook-work/:
  chunks.jsonl            section, table and figure chunks, exactly the ChunkRow fields
  chunks.npy              their embeddings (float32, one row per jsonl line, same order)
  chunks_per_page.jsonl   the baseline: one text chunk per printed page + the same figure chunks
  chunks_per_page.npy
Embeddings: BAAI/bge-small-en-v1.5 via fastembed (spec D7; the app must embed queries with the
same model and its query prefix). The first run downloads the model (~67 MB) into fastembed's
cache. Chunk sizes are counted with that model's tokenizer (docs/plans/textbook-ingestion.md,
"Chunking and embedding"). Refuses to run unless content/ is ignored by git.
"""

import argparse
import json
import sys
from collections import defaultdict
from dataclasses import asdict

import numpy as np
import tokenizers
from pydantic import BaseModel, ConfigDict, Field

import chunking
from bookmap import load
from paths import HERE, WORK, not_ignored_message, write_atomic

MODEL = "BAAI/bge-small-en-v1.5"


class ChunkRow(BaseModel):
    """Mirror of ChunkRow in backend/app/ingestion/load_content.py (extra fields forbidden)."""

    model_config = ConfigDict(extra="forbid")
    key: str
    form: int = Field(ge=4, le=5)
    chapter: int
    section_code: str
    type: str = Field(pattern="^(text|figure|table)$")
    content: str
    page_start: int
    page_end: int
    learning_standards: list[str] = []


def load_model():
    from fastembed import TextEmbedding  # slow import; not needed by the tests

    model = TextEmbedding(MODEL)
    counter = tokenizers.Tokenizer.from_str(model.model.tokenizer.to_str())
    counter.no_truncation()
    counter.no_padding()
    return model, counter


def build(form: int, count: chunking.Count) -> tuple[list[chunking.Chunk], list[chunking.Chunk]]:
    """(section + table + figure chunks, per-page chunks + the same figure chunks) of one book."""
    book = load(HERE / "book_map" / f"form{form}.yaml")
    form_dir = WORK / f"form{form}"
    pages = json.loads((form_dir / "pages.json").read_text(encoding="utf-8"))
    page_standards = {int(p): row["learning_standards"] for p, row in pages["pages"].items()}
    figures = defaultdict(list)
    for line in (form_dir / "figures.jsonl").read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        figures[row["section"]].append(row)

    keys = chunking.Keys()
    sections, figure_list = [], []
    by_page: dict[int, list] = defaultdict(list)
    for chapter in book.chapters:
        for s in chapter.sections:
            section = chunking.Section(form, chapter.chapter, chapter.title, s.code, s.title)
            path = form_dir / "sections" / f"ch{chapter.chapter:02d}" / f"{s.code}.md"
            units = chunking.parse_markdown(path.read_text(encoding="utf-8"))
            sections += chunking.section_chunks(section, units, count, page_standards, keys)
            figure_list += chunking.figure_chunks(section, figures[s.code], count, page_standards, keys)
            for unit in units:
                by_page[unit.page].append((section, unit))
    per_page = chunking.page_chunks(form, by_page, count, page_standards)
    return sections + figure_list, per_page + figure_list


def write(name: str, chunks: list[chunking.Chunk], model) -> None:
    rows = [ChunkRow(**asdict(c)).model_dump() for c in chunks]
    keys = [r["key"] for r in rows]
    if len(set(keys)) != len(keys):
        raise SystemExit(f"{name}: duplicate keys")
    write_atomic(WORK / f"{name}.jsonl", "".join(
        json.dumps(r, ensure_ascii=False) + "\n" for r in rows).encode("utf-8"))
    if model is not None:
        vectors = np.array(list(model.embed([c.content for c in chunks], batch_size=64)),
                           dtype=np.float32)
        tmp = WORK / f"{name}.tmp.npy"
        np.save(tmp, vectors)
        tmp.replace(WORK / f"{name}.npy")


def report(name: str, chunks: list[chunking.Chunk], count: chunking.Count) -> int:
    tokens = [count(c.content) for c in chunks]
    over = [c.key for c, t in zip(chunks, tokens, strict=True) if t > chunking.MAX_TOKENS]
    print(f"{name}: {len(chunks)} chunks, max {max(tokens)} tokens, over {chunking.MAX_TOKENS}: {over}")
    by_chapter = defaultdict(lambda: defaultdict(int))
    for c, t in zip(chunks, tokens, strict=True):
        row = by_chapter[(c.form, c.chapter)]
        row[c.type] += 1
        row["words"] += len(c.content.split())
        row["tokens"] += t
    for (form, chapter), row in sorted(by_chapter.items()):
        print(f"  F{form} ch{chapter:>2}: text {row['text']:3d} table {row['table']:2d} "
              f"figure {row['figure']:3d}  words {row['words']:6d}")
    text = [len(c.content.split()) for c in chunks if c.type == "text"]
    if text:
        print(f"  text chunk words: min {min(text)}, median {sorted(text)[len(text) // 2]}, "
              f"max {max(text)}; under 150: {sum(w < 150 for w in text)}")
    return 1 if over else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--no-embed", action="store_true", help="write the jsonl files only")
    args = parser.parse_args()
    if message := not_ignored_message():
        print(message, file=sys.stderr)
        return 1
    model, counter = load_model()

    def count(text: str) -> int:
        return len(counter.encode(text).ids)

    main_chunks, page_chunks = [], []
    for form in (4, 5):
        if not (WORK / f"form{form}" / "pages.json").exists():
            print(f"Form {form}: run 03_select_clean.py first", file=sys.stderr)
            return 1
        sections, per_page = build(form, count)
        main_chunks += sections
        page_chunks += per_page
        missing = json.loads((WORK / f"form{form}" / "pages.json").read_text(encoding="utf-8"))["missing"]
        for row in missing:
            print(f"Form {form}: printed page {row['printed_page']} (PDF {row['pdf_page']}) "
                  "has no extraction result; not in any chunk")
    embedder = None if args.no_embed else model
    write("chunks", main_chunks, embedder)
    write("chunks_per_page", page_chunks, embedder)
    status = report("chunks", main_chunks, count)
    status |= report("chunks_per_page", page_chunks, count)
    return status


if __name__ == "__main__":
    sys.exit(main())
