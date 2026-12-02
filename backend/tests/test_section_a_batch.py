"""The Section A batch: the hand-filled page map file → papers, page images, extraction, review files.

Mock mode only: a fake renderer instead of pdftoppm and the fake extract from
the job tests, so no PDF and no model is needed.
"""

import json

import pytest

from app.core.config import get_settings
from app.ingestion.section_a_batch import MapFile, run_batch
from tests.test_extraction_job import FakeExtract, full_map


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
