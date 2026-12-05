"""Step 04's chunking rules (made-up text only; a word count stands in for the tokenizer)."""

import pytest

from chunking import (
    Keys,
    Section,
    Unit,
    figure_content,
    numbered_key,
    page_chunks,
    parse_markdown,
    section_chunks,
    split_units,
    standards_for,
)


def words(text: str) -> int:
    return len(text.split())


SECTION = Section(4, 7, "Widgetry", "7.3", "Round Widgets")
MD = """# 7.3 Round Widgets

<!-- p.50 -->

### Spinning

Widgets spin all day.

*FIGURE 7.1 A widget*

<!-- p.51 -->

| Part | Use |
|---|---|
| Axle | Holds it |

More text here."""


def test_parse_markdown_tags_pages_and_kinds():
    units = parse_markdown(MD)
    assert [(u.kind, u.page) for u in units] == [
        ("heading", 50), ("text", 50), ("caption", 50), ("table", 51), ("text", 51)]


def test_text_before_a_page_marker_is_an_error():
    with pytest.raises(ValueError):
        parse_markdown("# 7.3 X\n\nstray text")


def test_header_is_the_first_line_of_content():
    chunks = section_chunks(SECTION, parse_markdown(MD), words, {}, Keys())
    assert len(chunks) == 1
    first = chunks[0]
    assert first.content.startswith("Form 4 › Ch 7 Widgetry › 7.3 Round Widgets\n\n### Spinning")
    assert (first.key, first.type, first.page_start, first.page_end) == ("f4-7.3-01", "text", 50, 51)


def para(n: int, page: int = 1, end: str = ".") -> Unit:
    return Unit(" ".join(["word"] * (n - 1)) + " last" + end, page, "text")


def test_split_at_the_boundary_nearest_the_middle():
    units = [para(30), para(30), para(30), para(30)]
    groups = split_units("H", units, words, limit=70, max_words=1000)
    assert [len(g) for g in groups] == [2, 2]


def test_no_split_after_heading_colon_or_unfinished_sentence():
    units = [para(30), Unit("### Head", 1, "heading"), para(30, end=":"), para(30, end=""), para(30)]
    groups = split_units("H", units, words, limit=110, max_words=1000)
    # the middle boundaries (after the heading, the ':' and the unfinished sentence) are refused
    assert [len(g) for g in groups] == [1, 4]


def test_long_paragraph_splits_between_sentences():
    long = Unit(" ".join(f"Sentence number {i} is here." for i in range(40)), 1, "text")
    groups = split_units("H", [long], words, limit=60, max_words=1000)
    assert len(groups) > 1
    assert all(len(g) == 1 and g[0].text.endswith(".") for g in groups)
    assert " ".join(g[0].text for g in groups) == long.text


def test_word_target_splits_even_when_tokens_fit():
    units = [para(250), para(250)]
    assert len(split_units("H", units, words, limit=10**6, max_words=400)) == 2


def test_big_table_is_its_own_chunk_split_by_rows_with_header_repeated():
    row = "| " + " ".join(["cell"] * 40) + " | x |"
    table = "\n".join(["| Table 7.2 Parts | Use |", "|---|---|"] + [row] * 15)
    units = [Unit("Intro text.", 1, "text"), Unit(table, 2, "table")]
    chunks = section_chunks(SECTION, units, words, {}, Keys())
    assert [c.type for c in chunks] == ["text", "table", "table"]
    tables = [c for c in chunks if c.type == "table"]
    assert tables[0].key == "f4-7.3-tab-7.2-1"
    assert all("| Table 7.2 Parts | Use |" in c.content for c in tables)
    assert all(words(c.content) <= 480 for c in chunks)


def test_small_table_stays_in_the_text():
    units = [Unit("Intro text.", 1, "text"), Unit("| a | b |\n|---|---|\n| c | d |", 1, "table")]
    chunks = section_chunks(SECTION, units, words, {}, Keys())
    assert [c.type for c in chunks] == ["text"]


def test_keys_are_unique():
    keys = Keys()
    assert [keys.take("k"), keys.take("k"), keys.take("k")] == ["k", "k-b", "k-c"]


def test_numbered_key():
    assert numbered_key("FIGURE 7.1 A widget") == "fig-7.1"
    assert numbered_key("*Photograph 7.2 Spin*") == "photo-7.2"
    assert numbered_key("A widget") is None


def test_standards_only_from_the_chunks_section_and_pages():
    page_standards = {1: ["7.3.1", "7.2.4"], 2: ["7.3.10", "7.3.2"], 3: ["7.3.9"]}
    assert standards_for(range(1, 3), "7.3", page_standards) == ["7.3.1", "7.3.2", "7.3.10"]


def test_figure_content_dedupes_and_trims_inner_text_first():
    figure = {"number": "Figure 7.1", "caption": "FIGURE 7.1 A widget",
              "description": "A round widget. It spins.", "labels": ["axle", "rim"],
              "inner_text": ["axle", "hub"] + [f"bit{i}" for i in range(50)], "page": 3}
    full = figure_content("H", figure, words, limit=10**6)
    assert full.splitlines()[2:5] == ["FIGURE 7.1 A widget", "A round widget. It spins.", "Labels: axle; rim"]
    assert "Text in figure: hub / bit0" in full and "axle / hub" not in full
    trimmed = figure_content("H", figure, words, limit=20)
    assert "A round widget." in trimmed and words(trimmed) <= 20


def test_page_baseline_one_chunk_per_page():
    other = Section(4, 7, "Widgetry", "7.4", "Square Widgets")
    by_page = {5: [(SECTION, para(10, 5)), (other, para(10, 5))], 6: [(other, para(10, 6))]}
    chunks = page_chunks(4, by_page, words, {5: ["7.3.1", "7.4.2"]})
    assert [(c.key, c.section_code) for c in chunks] == [("f4-p005", "7.3"), ("f4-p006", "7.4")]
    assert chunks[0].learning_standards == ["7.3.1", "7.4.2"]


def test_table_rows_too_long_alone_are_cut_and_page_tables_split():
    huge = "| " + " ".join(["cell"] * 300) + " |"
    table = Unit("\n".join(["| A | B |", "|---|---|", huge]), 1, "table")
    groups = split_units("H", [table], words, limit=100, max_words=10**9)
    assert len(groups) > 1
    assert all(g[0].text.startswith("| A | B |\n|---|---|") for g in groups)
    assert all(words("H\n\n" + g[0].text) <= 100 for g in groups)
