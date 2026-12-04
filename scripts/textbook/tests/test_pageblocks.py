"""Text blocks and output paths of step 01 (made-up tuples, no textbook data)."""

from pathlib import Path

from pageblocks import build_blocks, output_paths


def test_blocks_keep_reading_order_and_get_their_words():
    blocks = [
        (10, 20, 200, 40, "4.1 Made-up Heading\n", 0, 0),
        (10, 50, 200, 90, "First line of text.\n", 1, 0),
    ]
    words = [
        (10, 20, 30, 40, "4.1", 0, 0, 0),
        (32, 20, 90, 40, "Made-up", 0, 0, 1),
        (92, 20, 150, 40, "Heading", 0, 0, 2),
        (10, 50, 40, 60, "First", 1, 0, 0),
    ]
    result = build_blocks(blocks, words)
    assert [b["id"] for b in result] == ["b1", "b2"]
    assert result[0]["text"] == "4.1 Made-up Heading"
    assert [w[4] for w in result[0]["words"]] == ["4.1", "Made-up", "Heading"]
    assert result[1]["words"] == [[10, 50, 40, 60, "First"]]


def test_image_and_empty_blocks_are_dropped_and_ids_close_up():
    blocks = [
        (0, 0, 10, 10, "<image: DeviceRGB>", 0, 1),
        (0, 10, 10, 20, "  \n ", 1, 0),
        (0, 20, 10, 30, "Kept", 2, 0),
    ]
    result = build_blocks(blocks, [(0, 20, 10, 30, "Kept", 2, 0, 0)])
    assert [(b["id"], b["text"]) for b in result] == [("b1", "Kept")]


def test_coordinates_are_rounded_to_two_decimals():
    result = build_blocks([(1.23456, 2.5, 3.0, 4.999, "x", 0, 0)], [])
    assert result[0]["bbox"] == [1.23, 2.5, 3.0, 5.0]
    assert result[0]["words"] == []


def test_output_paths_png_and_blocks_by_pdf_webp_by_printed():
    out = output_paths(Path("work"), 5, 14, 4)
    assert out.png == Path("work/form5/png/014.png")
    assert out.blocks == Path("work/form5/blocks/014.json")
    assert out.webp == Path("work/form5/webp/004.webp")


def test_page_is_done_only_when_all_three_outputs_exist(tmp_path):
    out = output_paths(tmp_path, 4, 78, 72)
    for path in out.all()[:2]:
        path.parent.mkdir(parents=True)
        path.write_bytes(b"x")
    assert not out.done()
    out.blocks.parent.mkdir(parents=True)
    out.blocks.write_text("{}")
    assert out.done()
