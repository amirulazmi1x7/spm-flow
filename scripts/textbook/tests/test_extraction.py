"""Request, cache key, schema, checks, cost and budget of step 02 (made-up pages only)."""

import json

import pytest

from extraction import (
    Budget,
    CheckFailed,
    build_request,
    cache_key,
    cost,
    parse,
    system_text,
    to_pdf_points,
    user_text,
    worst_case,
)
from labels import LabelList

TEMPLATE = (
    "Form {form}. Labels:\n{labels}\nShared rule {kept braces}.\n"
    "<!-- variant: blocks -->\nBLOCKS PART\n<!-- variant: image -->\nIMAGE PART\n"
)
LABELS = LabelList.model_validate({"form": 4, "labels": [
    {"id": "main_text", "description": "Body text."},
    {"id": "feature:made_up", "printed_name": "Made Up!", "description": "A box.",
     "look": "green tab"},
]})
PAGE = {
    "pdf_page": 30, "printed_page": 24, "width": 500.0, "height": 700.0,
    "blocks": [
        {"id": "b1", "text": "1.1  Made-up\n heading", "bbox": [0, 0, 1, 1], "words": []},
        {"id": "b2", "text": "Some text.", "bbox": [0, 0, 1, 1], "words": []},
    ],
}


def _request(variant="blocks", png=b"png"):
    return build_request(TEMPLATE, LABELS, PAGE, png, variant)


def _answer(**changes) -> str:
    data = {
        "printed_page": 24, "sections": ["1.1"], "learning_standards": [],
        "blocks": [{"id": "b1", "label": "main_text", "corrected_text": None},
                   {"id": "b2", "label": "feature:made_up", "corrected_text": None}],
        "figures": [{"number": "Figure 1.1", "block_ids": ["b2"], "caption": "A cell",
                     "description": "Shows a cell.", "labels": ["nucleus"], "decorative": False}],
    } | changes
    return json.dumps(data)


# --- prompt and user text

def test_system_text_keeps_only_the_variant_section_and_fills_labels():
    text = system_text(TEMPLATE, LABELS, "blocks")
    assert "BLOCKS PART" in text and "IMAGE PART" not in text
    assert text.startswith("Form 4.")
    assert '- `feature:made_up` ("Made Up!"): A box. Looks like: green tab.' in text
    assert "{kept braces}" in text
    assert "IMAGE PART" in system_text(TEMPLATE, LABELS, "image")


def test_user_text_collapses_whitespace_and_is_empty_for_image():
    assert user_text(PAGE["blocks"], "blocks") == "[b1] 1.1 Made-up heading\n[b2] Some text."
    assert user_text(PAGE["blocks"], "image") == ""


# --- cache key

def test_key_is_stable_and_12_hex():
    assert _request().key == _request().key
    assert len(_request().key) == 12
    int(_request().key, 16)


@pytest.mark.parametrize("change", [
    {"model": "other"}, {"location": "us-central1"}, {"media_resolution": "LOW"},
    {"thinking": "LOW"}, {"max_output_tokens": 1}, {"temperature": 0.5},
])
def test_every_setting_changes_the_key(change):
    args = ("sys", "user", b"png", {"type": "object"})
    assert cache_key(*args, **change) != cache_key(*args)


def test_text_image_and_schema_change_the_key():
    base = cache_key("sys", "user", b"png", {"a": 1})
    assert cache_key("sys2", "user", b"png", {"a": 1}) != base
    assert cache_key("sys", "user2", b"png", {"a": 1}) != base
    assert cache_key("sys", "user", b"png2", {"a": 1}) != base
    assert cache_key("sys", "user", b"png", {"a": 2}) != base


def test_word_positions_are_not_in_the_key():
    moved = json.loads(json.dumps(PAGE))
    moved["blocks"][0]["words"] = [[1, 2, 3, 4, "x"]]
    moved["blocks"][0]["bbox"] = [9, 9, 9, 9]
    assert build_request(TEMPLATE, LABELS, moved, b"png", "blocks").key == _request().key


def test_variants_have_different_keys():
    assert _request("blocks").key != _request("image").key


# --- schema and checks

def test_valid_answer_parses():
    data, warnings = parse(_request(), _answer(), "STOP")
    assert [b["label"] for b in data["blocks"]] == ["main_text", "feature:made_up"]
    assert warnings == []


def test_schema_limits_ids_and_labels():
    schema = json.dumps(_request().schema)
    assert '"b1"' in schema and '"feature:made_up"' in schema
    bad_label = _answer(blocks=[{"id": "b1", "label": "invented", "corrected_text": None},
                                {"id": "b2", "label": "main_text", "corrected_text": None}])
    with pytest.raises(CheckFailed) as info:
        parse(_request(), bad_label, "STOP")
    assert info.value.code == "schema_invalid"
    bad_id = _answer(blocks=[{"id": "b9", "label": "main_text", "corrected_text": None}])
    with pytest.raises(CheckFailed, match="schema_invalid"):
        parse(_request(), bad_id, "STOP")


def test_missing_and_duplicate_blocks_fail():
    one = [{"id": "b1", "label": "main_text", "corrected_text": None}]
    with pytest.raises(CheckFailed) as info:
        parse(_request(), _answer(blocks=one), "STOP")
    assert (info.value.code, info.value.detail) == ("missing_blocks", "b2")
    twice = [*one, *one, {"id": "b2", "label": "main_text", "corrected_text": None}]
    with pytest.raises(CheckFailed, match="duplicate_blocks"):
        parse(_request(), _answer(blocks=twice), "STOP")


def test_unparseable_and_truncated_output_fail():
    with pytest.raises(CheckFailed, match="json_invalid"):
        parse(_request(), '{"printed_page": 24, "sect', "STOP")
    with pytest.raises(CheckFailed, match="truncated"):
        parse(_request(), _answer(), "MAX_TOKENS")


def test_wrong_printed_page_is_a_warning():
    _, warnings = parse(_request(), _answer(printed_page=25), "STOP")
    assert warnings == ["printed_page 25 != expected 24"]


def test_image_variant_converts_boxes_to_points():
    answer = json.dumps({
        "printed_page": 24, "sections": [], "learning_standards": [], "figures": [],
        "blocks": [{"label": "main_text", "text": "Some text.", "bbox": [100, 200, 300, 400]}],
    })
    data, _ = parse(_request("image"), answer, "STOP")
    assert data["blocks"][0]["bbox"] == [100.0, 70.0, 200.0, 210.0]


def test_box_outside_the_page_fails():
    assert to_pdf_points([0, 0, 1000, 1000], 500, 700) == [0, 0, 500, 700]
    with pytest.raises(CheckFailed, match="bad_bbox"):
        to_pdf_points([300, 0, 200, 10], 500, 700)


# --- cost and budget

def test_cost_bills_thinking_as_output_and_discounts_cache():
    assert cost(1_000_000, 0, 0) == pytest.approx(1.50)
    assert cost(0, 500_000, 500_000) == pytest.approx(9.00)
    assert cost(1_000_000, 0, 0, cached_tokens=1_000_000) == pytest.approx(0.15)


def test_worst_case_matches_the_spec():
    assert worst_case() == pytest.approx(0.162, abs=0.001)
    assert worst_case(10_000) > worst_case()


def test_budget_counts_calls_in_flight():
    budget = Budget(0.5)
    assert budget.reserve(0.2)
    assert budget.reserve(0.2)
    assert not budget.reserve(0.2)
    budget.settle(0.2, 0.01)
    assert budget.reserve(0.2)
    assert budget.spent == pytest.approx(0.01)
