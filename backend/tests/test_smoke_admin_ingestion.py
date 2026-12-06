"""Smoke test: a sixth paper from upload to a student's library, as the admin screens drive it.

Upload synthetic PDFs → assign pages → Start → the ingestion worker (the gateway's fake model,
MODEL_PROVIDER=mock, "[mock]" answers) → check the draft → correct a field → publish → a student
sees the paper → unpublish. Runs with poppler faked everywhere, and with the real pdfinfo and
pdftoppm where they are installed. No paid call: the gateway is in mock mode.
"""

import shutil

import pytest
from sqlalchemy import func, select

from app.core.config import Settings
from app.ingestion import pdf
from app.ingestion.extract_handler import extract_paper_handler
from app.jobs.worker import run_once
from app.llm import LlmGateway
from app.models import LlmCall
from tests.test_admin_papers import ADMIN, FULL_MAP, fake_pdf_bytes
from tests.test_pdf import synthetic_pdf

REAL_POPPLER = shutil.which("pdfinfo") is not None and shutil.which("pdftoppm") is not None


@pytest.fixture(params=["fake-poppler", pytest.param("real-poppler", marks=pytest.mark.skipif(
    not REAL_POPPLER, reason="needs poppler (pdfinfo, pdftoppm)"))])
def pdfs(request, monkeypatch) -> tuple[bytes, bytes]:
    if request.param == "real-poppler":
        return synthetic_pdf(10, label="Question page"), synthetic_pdf(9, label="Scheme page")
    _fake(monkeypatch)
    return fake_pdf_bytes(10), fake_pdf_bytes(9)


def _fake(monkeypatch) -> None:
    import re

    def probe(path, deadline):
        return int(re.search(rb"%pages=(\d+)", path.read_bytes()).group(1))

    def render_previews(jobs, deadline):
        for _, folder, kind, pages in jobs:
            folder.mkdir(parents=True, exist_ok=True)
            for n in range(1, pages + 1):
                (folder / f"{kind}-{n:03d}.png").write_bytes(b"\x89PNG preview")

    def render_page(source, page_no, target, timeout):
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"\x89PNG full")

    monkeypatch.setattr(pdf, "probe", probe)
    monkeypatch.setattr(pdf, "render_previews", render_previews)
    monkeypatch.setattr(pdf, "render_page", render_page)


def test_a_sixth_paper_goes_from_upload_to_the_library_and_back_out(sign_in, seeded, pdfs):
    question, scheme = pdfs
    admin = sign_in(ADMIN)

    paper = admin.post("/api/admin/papers", data={"source": "Terengganu", "year": "2026"},
                       files={"question_pdf": ("Terengganu K2.pdf", question, "application/pdf"),
                              "scheme_pdf": ("Terengganu K2 Skema.pdf", scheme, "application/pdf")})
    assert paper.status_code == 201, paper.text
    paper_id = paper.json()["id"]
    assert (paper.json()["question_page_count"], paper.json()["scheme_page_count"]) == (10, 9)

    assert admin.put(f"/api/admin/papers/{paper_id}/page-map", json=FULL_MAP).json()["incomplete"] == []
    assert admin.post(f"/api/admin/papers/{paper_id}/extract", json={}).status_code == 202
    gateway = LlmGateway(Settings(model_provider="mock"), seeded)
    handlers = {"extract_paper": extract_paper_handler(llm=gateway, pause_seconds=0)}
    run_once(seeded, "smoke-ingestion-worker", handlers)

    review = admin.get(f"/api/admin/papers/{paper_id}/extraction").json()
    assert review["paper"]["status"] == "needs_check", review["paper"]
    assert review["questions"][0]["stem"] == "[mock] Question 1"
    assert review["questions"][0]["sub_questions"][0]["points"][0]["printed_text"] == "[mock] point 1"
    assert review["problems"] == []
    with seeded() as db:
        calls = select(func.count()).select_from(LlmCall).where(LlmCall.purpose == "extraction_paper")
        assert db.scalar(calls) == 16  # the fake model, logged like real calls
    page = admin.get(f"/api/admin/papers/{paper_id}/pages/question/2?size=full")
    assert page.status_code == 200 and page.content[:4] == b"\x89PNG"

    sub_id = review["questions"][0]["sub_questions"][0]["id"]
    assert admin.patch(f"/api/admin/sub-questions/{sub_id}",
                       json={"prompt": "Name the organelle labelled P."}).status_code == 200
    assert admin.post(f"/api/admin/papers/{paper_id}/publish").json()["status"] == "published"

    student = sign_in("student@demo.test")
    assert paper_id in [p["id"] for p in student.get("/api/papers").json()]
    detail = student.get(f"/api/papers/{paper_id}").json()
    assert detail["questions"][0]["sub_questions"][0]["prompt"] == "Name the organelle labelled P."
    assert student.get(f"/api/papers/{paper_id}/pages/2").status_code == 200

    assert admin.post(f"/api/admin/papers/{paper_id}/unpublish").json()["status"] == "unpublished"
    assert paper_id not in [p["id"] for p in student.get("/api/papers").json()]
