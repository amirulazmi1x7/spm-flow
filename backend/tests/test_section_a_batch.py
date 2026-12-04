"""The Section A batch: the hand-filled page map file → papers, page images, extraction, review files.

Mock mode only: a fake renderer instead of pdftoppm and the fake extract from
the job tests, so no PDF and no model is needed.
"""

import json

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.ingestion.section_a_batch import MapFile, run_batch
from app.llm import LlmError
from app.models import SubQuestion
from tests.test_extraction_job import FakeExtract, full_map, part, scheme_reply


@pytest.fixture
def volume(tmp_path, monkeypatch):
    monkeypatch.setenv("FILES_DIR", str(tmp_path / "files"))
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


class FakeRenderer:
    """Writes one small PNG per page, like pdftoppm would; counts the PDFs it renders."""

    def __init__(self, pages: int = 12):
        self.pages, self.rendered = pages, []

    def __call__(self, pdf, out_dir, dpi):
        self.rendered.append(pdf.name)
        out_dir.mkdir(parents=True, exist_ok=True)
        paths = [out_dir / f"page-{n}.png" for n in range(1, self.pages + 1)]
        for n, path in enumerate(paths, start=1):
            path.write_bytes(f"{pdf.name} page {n}".encode())
        return paths


def map_file(*papers: dict) -> MapFile:
    return MapFile.model_validate({"section": "A", "papers": list(papers)})


def entry(source: str, questions: dict) -> dict:
    return {"source": source, "year": 2026, "question_pdf": f"{source} K2.pdf",
            "scheme_pdf": f"{source} K2 Skema.pdf", "questions": questions}


def test_an_incomplete_map_creates_the_paper_but_makes_no_model_call(sessions, volume):
    empty = {str(n): {"question_pages": [], "scheme_pages": []} for n in range(1, 9)}
    extracts = []

    reports = run_batch(sessions, map_file(entry("Pahang", empty)), volume / "trials", volume / "out",
                        extract_for=lambda db, paper_id: extracts.append(paper_id) or FakeExtract(),
                        renderer=FakeRenderer(), pause_seconds=0)

    assert extracts == []
    assert reports[0].status == "needs_pages"
    assert reports[0].message == "page map incomplete: questions 1, 2, 3, 4, 5, 6, 7, 8"


def test_a_complete_map_renders_once_extracts_and_writes_a_review_file(sessions, volume):
    renderer, fake = FakeRenderer(), FakeExtract()
    papers = map_file(entry("Pahang", full_map(q1={"question_pages": [2, 3], "scheme_pages": [2]})))

    reports = run_batch(sessions, papers, volume / "trials", volume / "out",
                        extract_for=lambda db, paper_id: fake, renderer=renderer, pause_seconds=0)

    assert renderer.rendered == ["Pahang K2.pdf", "Pahang K2 Skema.pdf"]
    report = reports[0]
    assert (report.prefix, report.status, report.progress) == ("paha26", "needs_check",
                                                              "8 of 8 questions extracted")
    assert report.warnings == ["Section A marks add up to 16, not 60: check for missing or extra parts"]
    review = json.loads((volume / "out" / "paha26.json").read_text())
    assert review["questions"][0]["pages"] == {"question": [2, 3], "scheme": [2]}
    assert review["extraction"]["1"]["scheme"]["sub_questions"][0]["points"][0]["printed_text"] == "Point 1"

    again = FakeExtract()
    run_batch(sessions, papers, volume / "trials", volume / "out", extract_for=lambda db, paper_id: again,
              renderer=renderer, pause_seconds=0)
    assert len(renderer.rendered) == 2 and again.calls == []  # pages and results are reused


def test_only_runs_the_named_paper(sessions, volume):
    full = full_map()
    seen = []
    run_batch(sessions, map_file(entry("Pahang", full), entry("Kedah", full)), volume / "trials",
              volume / "out", extract_for=lambda db, paper_id: seen.append(paper_id) or FakeExtract(),
              renderer=FakeRenderer(), pause_seconds=0, only="Kedah 2026")
    assert len(seen) == 1


def no_model(db, paper_id):
    raise AssertionError("reassembly must not make a model request")


def test_reassembly_rebuilds_the_draft_from_saved_results_and_keeps_the_old_review_file(sessions, volume):
    papers = map_file(entry("Pahang", full_map()))
    run_batch(sessions, papers, volume / "trials", volume / "out",
              extract_for=lambda db, paper_id: FakeExtract(),
              renderer=FakeRenderer(), pause_seconds=0)
    before = (volume / "out" / "paha26.json").read_text()
    with sessions() as db:  # a correction, which reassembly replaces
        db.scalars(select(SubQuestion)).first().marks = 1
        db.commit()

    reports = run_batch(sessions, papers, volume / "trials", volume / "out", extract_for=no_model,
                        renderer=FakeRenderer(), pause_seconds=0, reassemble=True)

    report = reports[0]
    assert report.status == "needs_check"
    assert report.progress == "8 of 8 questions reassembled from saved results"
    assert report.usage == {}
    with sessions() as db:
        assert {s.marks for s in db.scalars(select(SubQuestion))} == {2}
    assert (volume / "out" / "paha26.json").read_text() == before
    assert not (volume / "out" / "previous").exists()  # same draft again: nothing to compare


def test_a_review_file_that_changes_is_kept_for_comparison(sessions, volume):
    papers = map_file(entry("Pahang", full_map()))
    run_batch(sessions, papers, volume / "trials", volume / "out",
              extract_for=lambda db, paper_id: FakeExtract(),
              renderer=FakeRenderer(), pause_seconds=0)
    before = (volume / "out" / "paha26.json").read_text()
    with sessions() as db:
        db.scalars(select(SubQuestion)).first().marks = 1
        db.commit()

    again = FakeExtract()
    run_batch(sessions, papers, volume / "trials", volume / "out", extract_for=lambda db, paper_id: again,
              renderer=FakeRenderer(), pause_seconds=0)  # reuses every result; the corrected draft stays

    assert again.calls == []
    assert [p.read_text() for p in (volume / "out" / "previous").glob("paha26-*.json")] == [before]


def test_reassembly_refuses_until_every_request_is_done(sessions, volume):
    papers = map_file(entry("Pahang", full_map()))
    run_batch(sessions, papers, volume / "trials", volume / "out",
              extract_for=lambda db, paper_id: FakeExtract({("scheme", 6): LlmError("timeout")}),
              renderer=FakeRenderer(), pause_seconds=0)

    reports = run_batch(sessions, papers, volume / "trials", volume / "out", extract_for=no_model,
                        renderer=FakeRenderer(), pause_seconds=0, reassemble=True)

    assert reports[0].message == "can't reassemble: not extracted yet: Q6 scheme"
    assert reports[0].status == "failed"


def test_repair_candidates_are_reported_for_measuring(sessions, volume):
    too_many = part("a", 2, n_points=3) | {"rule": {"type": "all", "n": None}}
    fake = FakeExtract({("scheme", 7): scheme_reply(too_many)})

    reports = run_batch(sessions, map_file(entry("Pahang", full_map())), volume / "trials", volume / "out",
                        extract_for=lambda db, paper_id: fake, renderer=FakeRenderer(), pause_seconds=0)

    expected = ["7a: rule 'all' with 3 points for 2 marks, and no pairs to group them"]
    assert reports[0].repair_candidates == expected
    assert json.loads((volume / "out" / "paha26.json").read_text())["repair_candidates"] == expected
