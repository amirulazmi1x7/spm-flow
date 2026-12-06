"""Step 07: content pack rows (a made-up book map and made-up chunks)."""

import ast
from pathlib import Path

import pytest
from pydantic import ValidationError

import pack
from bookmap import BookMap

LOAD_CONTENT = Path(__file__).resolve().parents[3] / "backend" / "app" / "ingestion" / "load_content.py"


def book() -> BookMap:
    chapter = {"chapter": 3, "title": "Made-up Chapter", "opener_pages": [20], "end_matter_start": 26,
               "sections": [{"code": "3.1", "title": "First", "start": 22},
                            {"code": "3.2", "title": "Second", "start": 24}]}
    return BookMap.model_validate({"form": 4, "pdf": "x.pdf", "offset": 6, "chapters": [chapter]})


def chunk(key="f4-3.1-01", start=22, end=23, **changes):
    return {"key": key, "form": 4, "chapter": 3, "section_code": "3.1", "type": "text",
            "content": "Widgets spin.", "page_start": start, "page_end": end,
            "learning_standards": ["3.1.1"]} | changes


def link(key="f4-3.1-01", rank=1):
    return {"ref": "zz-1a", "point": "F1", "chunk_key": key, "printed_page": 22, "rank": rank,
            "score": 0.0328, "cosine": 0.71}


def backend_fields(class_name: str) -> list[str]:
    """Field names of a row model in load_content.py, read from its source (no backend imports)."""
    tree = ast.parse(LOAD_CONTENT.read_text(encoding="utf-8"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == class_name)
    return [s.target.id for s in cls.body if isinstance(s, ast.AnnAssign)]


@pytest.mark.parametrize("name", ["TopicRow", "TextbookPageRow", "ChunkRow", "LinkRow",
                                  "ExplanationRow"])
def test_rows_mirror_load_content(name):
    assert list(getattr(pack, name).model_fields) == backend_fields(name)


def test_topic_rows():
    base = {"form": 4, "chapter": 3, "chapter_title": "Made-up Chapter"}
    assert pack.topic_rows([book()]) == [base | {"section_code": "3.1", "title": "First"},
                                         base | {"section_code": "3.2", "title": "Second"}]


def test_page_rows_list_kept_pages_and_missing_images():
    rows, missing = pack.page_rows(book(), have_image={22, 23, 24})
    assert rows[0] == {"form": 4, "printed_page": 22, "pdf_page": 28, "image": "form4/022.webp"}
    assert [r["printed_page"] for r in rows] == [22, 23, 24]
    assert missing == [25]


def test_chunk_rows_reject_extra_fields_and_duplicates():
    assert pack.chunk_rows([chunk()]) == [chunk()]
    with pytest.raises(ValidationError):
        pack.chunk_rows([chunk(embedding=[0.1])])
    with pytest.raises(ValueError, match="duplicate chunk keys"):
        pack.chunk_rows([chunk(), chunk()])


def test_link_rows_drop_scores_and_need_a_packed_chunk():
    assert pack.link_rows([link()], {"f4-3.1-01"}) == [
        {"ref": "zz-1a", "point": "F1", "chunk_key": "f4-3.1-01", "printed_page": 22, "rank": 1}]
    with pytest.raises(ValueError, match="no chunk 'f4-9.9-01'"):
        pack.link_rows([link("f4-9.9-01")], {"f4-3.1-01"})


def test_pages_outside_chunks():
    pages = [{"form": 4, "printed_page": p} for p in (22, 23)]
    assert pack.pages_outside_chunks(pages, [chunk(start=22, end=23)]) == []
    assert pack.pages_outside_chunks(pages, [chunk(start=23, end=24)]) == [(4, 24)]


def test_explanation_rows_drop_grounded_and_need_a_linked_point():
    row = {"ref": "zz-1a", "point": "F1", "explanation": "Widgets spin fast.", "grounded": False}
    linked = {("zz-1a", "F1")}
    assert pack.explanation_rows([row], linked) == [
        {"ref": "zz-1a", "point": "F1", "explanation": "Widgets spin fast."}]
    with pytest.raises(ValueError, match="not in the links"):
        pack.explanation_rows([row | {"point": "F2"}], linked)
    with pytest.raises(ValueError, match="duplicate"):
        pack.explanation_rows([row, row], linked)
    with pytest.raises(ValidationError):
        pack.explanation_rows([row | {"explanation": ""}], linked)


def test_pack_files_layout():
    files = pack.pack_files([1], [2], [3], [4])
    assert {str(p).replace("\\", "/"): v for p, v in files.items()} == {
        "topics.json": [1], "textbook/pages.json": [2], "textbook/chunks.json": [3],
        "textbook/scheme_point_pages.json": [4]}
    with_explanations = pack.pack_files([1], [2], [3], [4], [5])
    assert with_explanations[Path("textbook/scheme_point_explanations.json")] == [5]
