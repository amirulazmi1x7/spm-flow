"""Page rules on a small made-up book map (no textbook data)."""

import pytest
from pydantic import ValidationError

from bookmap import BookMap, kept_pages, section_pages, topics


def _book(**chapter_changes) -> BookMap:
    chapter = {
        "chapter": 3, "title": "Made-up Chapter", "opener_pages": [20, 21],
        "end_matter_start": 30,
        "sections": [
            {"code": "3.1", "title": "First", "start": 22},
            {"code": "3.2", "title": "Second", "start": 25},
            {"code": "3.3", "title": "Third", "start": 25},
        ],
    } | chapter_changes
    return BookMap.model_validate({"form": 4, "pdf": "x.pdf", "offset": 6, "chapters": [chapter]})


def test_sections_share_their_boundary_page():
    pages = section_pages(_book().chapters[0])
    assert pages["3.1"] == range(22, 26)
    assert pages["3.2"] == range(25, 26)
    assert pages["3.3"] == range(25, 30)


def test_kept_pages_skip_openers_and_end_matter():
    kept = kept_pages(_book())
    assert list(kept) == [22, 23, 24, 25, 26, 27, 28, 29]
    assert kept[25] == ["3.1", "3.2", "3.3"]
    assert kept[29] == ["3.3"]


def test_skip_pages_are_dropped():
    book = BookMap.model_validate(_book().model_dump() | {"skip_pages": [27]})
    assert 27 not in kept_pages(book)


def test_offset():
    book = _book()
    assert book.pdf_page(22) == 28
    assert book.printed_page(28) == 22


def test_topics_rows():
    assert topics(_book())[0] == {
        "form": 4, "chapter": 3, "chapter_title": "Made-up Chapter",
        "section_code": "3.1", "title": "First",
    }


@pytest.mark.parametrize("changes", [
    {"sections": [{"code": "3.1", "title": "A", "start": 25},
                  {"code": "3.2", "title": "B", "start": 22}]},          # out of order
    {"sections": [{"code": "4.1", "title": "A", "start": 22}]},          # wrong chapter
    {"end_matter_start": 25},                                             # not after last start
    {"opener_pages": [22]},                                               # opener inside a section
    {"check_exempt": ["section:3.9"]},                                    # unknown section
    {"check_exempt": ["anything"]},
])
def test_invalid_maps_are_rejected(changes):
    with pytest.raises(ValidationError):
        _book(**changes)


def test_chapters_must_not_overlap():
    first = _book().chapters[0].model_dump()
    second = first | {"chapter": 4, "opener_pages": [29], "sections": [
        {"code": "4.1", "title": "A", "start": 31}], "end_matter_start": 35}
    with pytest.raises(ValidationError):
        BookMap.model_validate({"form": 4, "pdf": "x.pdf", "offset": 6, "chapters": [first, second]})


def test_extra_fields_are_rejected():
    with pytest.raises(ValidationError):
        BookMap.model_validate(_book().model_dump() | {"ofset": 6})
