"""Step 03's cleaning rules (made-up text only, no textbook data)."""

from clean import (
    Block,
    Item,
    assign_sections,
    compounds,
    continues,
    figures,
    join_lines,
    own_heading,
    page_blocks,
    page_items,
    split_heading,
    starts_section,
    table_markdown,
)

KEEP = {"main_text", "heading", "figure_caption", "table", "equation"}


def b(id_, label, text, bbox=(0, 0, 10, 10)):
    return Block(id_, label, text, list(bbox))


def test_corrected_text_wins_over_text_layer():
    blocks_json = {"blocks": [{"id": "b1", "bbox": [0, 0, 1, 1], "text": "Gxarbled"},
                              {"id": "b2", "bbox": [0, 1, 1, 2], "text": "Clean words"}]}
    result = {"blocks": [{"id": "b1", "label": "heading", "corrected_text": "Garbled"},
                         {"id": "b2", "label": "main_text", "corrected_text": None}]}
    got = page_blocks(blocks_json, result)
    assert [(x.label, x.text) for x in got] == [("heading", "Garbled"), ("main_text", "Clean words")]


def test_layout_breaks_join_and_bullets_stay_on_their_own_lines():
    text = "The widget turns \nslowly.\n•\t\nFirst point runs \nover two lines.\n• Second point"
    assert join_lines(text) == (
        "The widget turns slowly.\n• First point runs over two lines.\n• Second point")


def test_line_end_hyphen_removed_unless_compound_is_known():
    assert join_lines("a frob-\nnicated part") == "a frobnicated part"
    known = compounds(["the quux-soluble kind"])
    assert join_lines("is quux-\nsoluble here", known) == "is quux-soluble here"
    assert join_lines("Ends with Zed-\nBar") == "Ends with Zed- Bar"  # capital: not a word break


def test_continuation_needs_open_sentence_and_lowercase_start():
    assert continues("the widget is", "made of tin.")
    assert not continues("The widget is done.", "made of tin.")
    assert not continues("the widget is", "Made of tin.")


def test_table_rows_by_vertical_overlap_and_cells_by_x():
    cells = [
        b("b1", "table", "Name", (100, 10, 150, 20)), b("b2", "table", "Kind", (10, 10, 60, 20)),
        b("b3", "table", "Foo", (10, 30, 60, 40)), b("b4", "table", "bar | baz", (100, 31, 150, 41)),
    ]
    assert table_markdown(cells) == "| Kind | Name |  |\n|---|---|---|\n| Foo | bar | baz |"


def test_short_rows_are_padded_and_single_cell_is_plain_text():
    cells = [b("b1", "table", "A", (0, 0, 5, 5)), b("b2", "table", "B", (10, 0, 15, 5)),
             b("b3", "table", "C", (0, 20, 5, 25))]
    assert table_markdown(cells).splitlines()[-1] == "| C |  |"
    assert table_markdown([b("b1", "table", "Lonely cell")]) == "Lonely cell"


def test_items_route_captions_drop_labels_and_keep_table_runs_together():
    blocks = [
        b("b1", "heading", "7.3 Widgets"),
        b("b2", "main_text", "Widgets are small and"),
        b("b3", "page_furniture", "page 9"),
        b("b4", "main_text", "round.\nThey spin."),
        b("b5", "figure_caption", "FIGURE 7.2 A widget"),
        b("b6", "figure_caption", "H"),
        b("b7", "table", "x", (0, 0, 5, 5)),
        b("b8", "feature:hots", "Why do widgets spin?"),
        b("b9", "table", "y", (10, 0, 15, 5)),
        b("b10", "main_text", "After the table."),
    ]
    items, inner = page_items(blocks, KEEP)
    assert [(i.kind, i.text) for i in items] == [
        ("heading", "7.3 Widgets"),
        ("paragraph", "Widgets are small and round. They spin."),
        ("caption", "FIGURE 7.2 A widget"),
        ("table", "| x | y |\n|---|---|"),
        ("paragraph", "After the table."),
    ]
    assert items[1].block_ids == ["b2", "b4"]
    assert inner == ["b6"]


def test_section_heading_match_is_whole_code_or_title():
    assert starts_section("7.3 Widgets", "7.3", "Widgets")
    assert starts_section("7.3", "7.3", "Widgets")
    assert not starts_section("7.3.1 Detail", "7.3", "Widgets")
    assert not starts_section("17.3 Other", "7.3", "Widgets")
    assert starts_section("Wxidgxets", "7.3", "Widgets")  # garbled title, letters in order


def test_shared_page_splits_at_the_new_sections_heading():
    items = [Item("paragraph", "end of old", ["b1"]), Item("heading", "7.3 Widgets", ["b2"]),
             Item("paragraph", "start of new", ["b3"])]
    codes, warnings = assign_sections(items, [("7.2", "Gadgets"), ("7.3", "Widgets")])
    assert codes == ["7.2", "7.3", "7.3"] and warnings == []


def test_missing_heading_assigns_page_to_new_section_with_warning():
    items = [Item("paragraph", "text", ["b1"]), Item("heading", "Something else", ["b2"])]
    codes, warnings = assign_sections(items, [("7.2", "Gadgets"), ("7.3", "Widgets")])
    assert codes == ["7.3", "7.3"] and len(warnings) == 1


def test_single_section_page():
    items = [Item("paragraph", "a", ["b1"])]
    assert assign_sections(items, [("7.2", "Gadgets")]) == (["7.2"], [])


def test_own_heading_only_for_the_sections_code():
    assert own_heading(Item("heading", "7.3 Widgets", []), "7.3")
    assert not own_heading(Item("heading", "Widget parts", []), "7.3")


def test_figures_skip_decorative_and_collect_inner_text():
    blocks = [b("b1", "figure_caption", "FIGURE 7.2 A widget"), b("b2", "figure_caption", "axle"),
              b("b3", "figure_caption", "rim")]
    result = {"figures": [
        {"number": "Figure 7.2", "block_ids": ["b1", "b2", "b3"], "caption": "FIGURE 7.2 A widget",
         "description": "A round widget.", "labels": ["axle", " "], "decorative": False},
        {"number": "", "block_ids": [], "caption": "", "description": None, "labels": [],
         "decorative": True},
    ]}
    got = figures(result, blocks, inner=["b2", "b3"])
    assert len(got) == 1
    assert got[0].number == "Figure 7.2" and got[0].labels == ["axle"]
    assert got[0].inner_text == ["axle", "rim"]


def test_title_match_tolerates_a_plural_ending_but_not_a_different_word():
    assert starts_section("Widget", "7.3", "Widgets")
    assert not starts_section("Wid", "7.3", "Widgets")


def test_heading_running_into_body_text_is_split():
    assert split_heading("7.3 Widgets\nWidgets are round and they spin all day long.") == (
        "7.3 Widgets", "Widgets are round and they spin all day long.")
    assert split_heading("The effects of long\nwidget names") == (
        "The effects of long widget names", "")


def test_very_wide_table_becomes_plain_rows():
    cells = [b(f"b{i}", "table", f"c{i}", (i * 10, 0, i * 10 + 5, 5)) for i in range(14)]
    cells.append(b("b99", "table", "next", (0, 20, 5, 25)))
    assert table_markdown(cells) == "; ".join(f"c{i}" for i in range(14)) + "\nnext"
