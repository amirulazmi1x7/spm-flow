"""PageMap: the admin's Section A page selection (docs/plans/section-a-extraction.md, "Page map")."""

import pytest
from pydantic import ValidationError

from app.ingestion.page_map import PageMap

COUNTS = {"question": 20, "scheme": 12}


def rows(**overrides) -> dict:
    page_map = {str(n): {"question_pages": [n + 1], "scheme_pages": [n]} for n in range(1, 9)}
    page_map.update({k.removeprefix("q"): v for k, v in overrides.items()})
    return page_map


def parse(raw: dict) -> PageMap:
    return PageMap.parse(raw, question_pages=COUNTS["question"], scheme_pages=COUNTS["scheme"])


def test_pages_are_stored_sorted_without_repeats_and_may_be_shared():
    page_map = parse(rows(q1={"question_pages": [3, 2, 3], "scheme_pages": [2]},
                          q2={"question_pages": [4], "scheme_pages": [3, 2]}))
    assert page_map.to_json()["1"] == {"question_pages": [2, 3], "scheme_pages": [2]}
    assert page_map.to_json()["2"]["scheme_pages"] == [2, 3]
    assert page_map.incomplete() == []


def test_an_incomplete_map_can_be_saved_but_names_the_rows_to_finish():
    page_map = parse(rows(q3={"question_pages": [4], "scheme_pages": []},
                          q7={"question_pages": [], "scheme_pages": []}))
    assert page_map.incomplete() == [3, 7]


@pytest.mark.parametrize("raw", [
    {k: v for k, v in rows().items() if k != "8"},  # a question missing
    {**rows(), "9": {"question_pages": [10], "scheme_pages": [9]}},  # Section A has eight
    rows(q1={"question_pages": [21], "scheme_pages": [1]}),  # beyond the question PDF
    rows(q1={"question_pages": [2], "scheme_pages": [0]}),  # pages start at 1
    rows(q1={"question_pages": [2]}),  # scheme pages missing
])
def test_invalid_maps_are_refused(raw):
    with pytest.raises(ValidationError):
        parse(raw)
