"""Admin paper ingestion over HTTP (docs/plans/admin-ingestion.md).

Poppler is faked (`fake_pdf`): a "PDF" here is `%PDF-1.4` plus `%pages=N`, and rendering writes
a few bytes per page, so these tests run in CI. tests/test_pdf.py covers the real tools. The
model is the fake `extract` of tests/test_extraction_job.py, run through the real worker.
"""

import re
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.core import files
from app.ingestion import pdf, uploads
from app.ingestion.extract_handler import extract_paper_handler
from app.jobs.worker import run_once
from app.models import ExtractionRun, Job, LlmCall, Paper, PaperPage, Question, SchemePoint, SubQuestion
from tests.test_extraction_job import FakeExtract, part, question_reply, scheme_reply, sub

ADMIN = "admin@demo.test"
FULL_MAP = {str(n): {"question_pages": [n + 1], "scheme_pages": [n]} for n in range(1, 9)}


def fake_pdf_bytes(pages: int) -> bytes:
    return b"%PDF-1.4\n%pages=" + str(pages).encode() + b"\n"


@pytest.fixture(autouse=True)
def fake_pdf(monkeypatch):
    def probe(path: Path, deadline) -> int:
        deadline.remaining()
        match = re.search(rb"%pages=(\d+)", path.read_bytes())
        if match is None:
            raise pdf.PdfProblem("pdf_unreadable")
        pages = int(match.group(1))
        if not 1 <= pages <= pdf.MAX_PAGES:
            raise pdf.PdfProblem("too_many_pages")
        return pages

    def render_previews(jobs, deadline) -> None:
        for _, folder, kind, pages in jobs:
            folder.mkdir(parents=True, exist_ok=True)
            for n in range(1, pages + 1):
                (folder / f"{kind}-{n:03d}.png").write_bytes(b"\x89PNG preview")

    def render_page(source: Path, page_no: int, target: Path, timeout: float) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"\x89PNG full")

    monkeypatch.setattr(pdf, "probe", probe)
    monkeypatch.setattr(pdf, "render_previews", render_previews)
    monkeypatch.setattr(pdf, "render_page", render_page)


def upload(client, source: str = "Johor", year: int = 2026, *, question: bytes = fake_pdf_bytes(20),
           scheme: bytes = fake_pdf_bytes(12), question_name: str = "Johor K2.pdf"):
    return client.post("/api/admin/papers", data={"source": source, "year": str(year)},
                       files={"question_pdf": (question_name, question, "application/pdf"),
                              "scheme_pdf": ("Johor K2 Skema.pdf", scheme, "application/pdf")})


def volume() -> Path:
    return files.files_root()


def incoming_is_empty() -> bool:
    folder = volume() / files.INCOMING_DIR
    return not folder.exists() or not any(folder.iterdir())


def worker(extract=None) -> dict:
    return {"extract_paper": extract_paper_handler(make=lambda db, paper_id: extract or FakeExtract(),
                                                   pause_seconds=0)}


def uploaded_and_mapped(client) -> int:
    paper_id = upload(client).json()["id"]
    assert client.put(f"/api/admin/papers/{paper_id}/page-map", json=FULL_MAP).status_code == 200
    return paper_id


# --- upload ----------------------------------------------------------------------------------------

def test_an_upload_is_checked_previewed_and_waits_for_its_page_map(sign_in, seeded):
    client = sign_in(ADMIN)
    response = upload(client)
    assert response.status_code == 201, response.text
    paper = response.json()
    counts = (paper["status"], paper["question_page_count"], paper["scheme_page_count"])
    assert counts == ("needs_pages", 20, 12)
    assert paper["job"] is None and paper["question_pdf"] == "Johor K2.pdf"
    folder = volume() / files.paper_dir(paper["id"])
    assert (folder / "question.pdf").is_file() and (folder / "scheme.pdf").is_file()
    assert (folder / "previews" / "scheme-012.png").is_file()
    assert incoming_is_empty()
    with seeded() as db:
        assert db.scalar(select(func.count()).select_from(Job)) == 0  # no job, no model call
        assert db.scalar(select(func.count()).select_from(LlmCall)) == 0
    image = client.get(f"/api/admin/papers/{paper['id']}/pages/scheme/12")
    assert image.status_code == 200 and image.content == b"\x89PNG preview"


def test_an_uploaded_file_name_is_display_text_never_a_path(sign_in):
    client = sign_in(ADMIN)
    paper = upload(client, question_name="../../../etc/passwd.pdf").json()
    assert paper["question_pdf"] == "passwd.pdf"
    assert uploads.display_name("..\\..\\x\x07y.pdf", "question") == "xy.pdf"
    assert uploads.display_name("../", "scheme") == "scheme.pdf"
    assert sorted(p.name for p in (volume() / files.paper_dir(paper["id"])).iterdir()) == [
        "previews", "question.pdf", "scheme.pdf"]


@pytest.mark.parametrize(("question", "status", "code"), [
    (b"hello, not a pdf", 422, "not_a_pdf"),
    (b"", 422, "not_a_pdf"),
    (b"%PDF-1.4\nbroken", 422, "pdf_unreadable"),
    (fake_pdf_bytes(61), 422, "too_many_pages"),
])
def test_bad_pdfs_are_refused_and_leave_nothing_behind(sign_in, seeded, question, status, code):
    response = upload(sign_in(ADMIN), question=question)
    assert (response.status_code, response.json()["error"]["code"]) == (status, code)
    with seeded() as db:
        assert db.scalar(select(func.count()).select_from(Paper).where(Paper.source == "Johor")) == 0
    assert incoming_is_empty()


def test_a_file_over_the_size_limit_is_refused(sign_in, monkeypatch):
    monkeypatch.setattr(uploads, "MAX_BYTES", 30)
    response = upload(sign_in(ADMIN), question=fake_pdf_bytes(3) + b"x" * 40)
    assert (response.status_code, response.json()["error"]["code"]) == (413, "pdf_too_large")
    assert incoming_is_empty()


def test_running_out_of_the_upload_time_budget_is_a_clear_error_and_cleans_up(sign_in, monkeypatch):
    def too_slow(jobs, deadline):
        for _, folder, kind, _ in jobs:  # a partial render, then the budget runs out
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"raw-{kind}-1.png").write_bytes(b"partial")
        raise pdf.PdfProblem("too_slow")

    monkeypatch.setattr(pdf, "render_previews", too_slow)
    response = upload(sign_in(ADMIN))
    assert (response.status_code, response.json()["error"]["code"]) == (422, "upload_too_slow")
    assert incoming_is_empty()


@pytest.mark.parametrize("source", ["   ", "123", "X"])
def test_a_source_that_cannot_name_sub_questions_is_refused(sign_in, source):
    response = upload(sign_in(ADMIN), source)
    assert (response.status_code, response.json()["error"]["code"]) == (422, "invalid_source")


def test_a_missing_field_is_refused(sign_in):
    response = sign_in(ADMIN).post("/api/admin/papers", data={"source": "Johor"},
                                   files={"question_pdf": ("q.pdf", fake_pdf_bytes(2))})
    assert response.status_code == 422


def test_the_same_paper_twice_and_a_clashing_ref_prefix_are_conflicts(sign_in):
    client = sign_in(ADMIN)
    first = upload(client, "Kuala Lumpur").json()
    again = upload(client, "Kuala Lumpur")
    assert (again.status_code, again.json()["error"]["code"]) == (409, "duplicate_paper")
    assert f"paper {first['id']}" in again.json()["error"]["message"]
    clash = upload(client, "Kota Lama")  # also "kl26"
    assert (clash.status_code, clash.json()["error"]["code"]) == (409, "ref_prefix_clash")
    assert incoming_is_empty()


def test_only_admins_reach_the_admin_paper_routes(sign_in):
    admin = sign_in(ADMIN)
    paper_id = upload(admin).json()["id"]
    for email in ("student@demo.test", "teacher@demo.test"):
        client = sign_in(email)
        assert client.get("/api/admin/papers").status_code == 403
        assert upload(client, "Melaka").status_code == 403
        assert client.get(f"/api/admin/papers/{paper_id}/pages/scheme/1").status_code == 403
        assert client.get(f"/api/admin/papers/{paper_id}/extraction").status_code == 403
        assert client.post(f"/api/admin/papers/{paper_id}/extract", json={}).status_code == 403
    assert sign_in("student@demo.test").get(f"/api/papers/{paper_id}").status_code == 404  # not published


def test_a_full_size_page_is_rendered_on_request_and_kept(sign_in, seeded):
    admin = sign_in(ADMIN)
    paper_id = upload(admin).json()["id"]
    full = admin.get(f"/api/admin/papers/{paper_id}/pages/question/5?size=full")
    assert full.status_code == 200 and full.content == b"\x89PNG full"
    best_so_far = admin.get(f"/api/admin/papers/{paper_id}/pages/question/5")
    assert best_so_far.content == b"\x89PNG full"
    assert admin.get(f"/api/admin/papers/{paper_id}/pages/question/6").content == b"\x89PNG preview"
    with seeded() as db:
        row = db.scalar(select(PaperPage).where(PaperPage.paper_id == paper_id, PaperPage.kind == "question",
                                                PaperPage.page_no == 5))
        assert row.image_path == files.paper_full_page_path(paper_id, "question", 5)
    assert admin.get(f"/api/admin/papers/{paper_id}/pages/question/21?size=full").status_code == 404


def test_a_failed_full_size_render_keeps_the_preview(sign_in, seeded, monkeypatch):
    admin = sign_in(ADMIN)
    paper_id = upload(admin).json()["id"]

    def broken(source, page_no, target, timeout):
        raise pdf.PdfProblem("render_failed")

    monkeypatch.setattr(pdf, "render_page", broken)
    failed = admin.get(f"/api/admin/papers/{paper_id}/pages/scheme/2?size=full")
    assert (failed.status_code, failed.json()["error"]["code"]) == (503, "render_failed")
    assert admin.get(f"/api/admin/papers/{paper_id}/pages/scheme/2").content == b"\x89PNG preview"


def test_full_size_renders_are_limited_and_built_in_papers_keep_their_images(sign_in, seeded, monkeypatch):
    from app.ingestion import admin as service

    admin = sign_in(ADMIN)
    with seeded() as db:  # the demo seed's paper has page images but no uploaded PDF
        built_in = db.scalar(select(PaperPage).where(PaperPage.kind == "question"))
    response = admin.get(f"/api/admin/papers/{built_in.paper_id}/pages/question/{built_in.page_no}?size=full")
    assert response.status_code == 200

    class Busy:
        def acquire(self, timeout):
            return False

    monkeypatch.setattr(service, "_renders", Busy())
    paper_id = upload(admin).json()["id"]
    busy = admin.get(f"/api/admin/papers/{paper_id}/pages/question/1?size=full")
    assert (busy.status_code, busy.json()["error"]["code"]) == (503, "busy")


def test_only_a_paper_still_failed_shows_the_budget_pause(sign_in, seeded):
    admin = sign_in(ADMIN)
    paper_id = uploaded_and_mapped(admin)
    with seeded() as db:
        db.add(Job(type="extract_paper", payload={"paper_id": paper_id}, status="failed",
                   error="GiveUp: daily_cap"))
        db.get_one(Paper, paper_id).status = "failed"
        db.commit()
    assert admin.get(f"/api/admin/papers/{paper_id}").json()["job"]["paused_for_budget"] is True
    replaced = admin.put(f"/api/admin/papers/{paper_id}/files",
                         files={"question_pdf": ("q.pdf", fake_pdf_bytes(20)),
                                "scheme_pdf": ("s.pdf", fake_pdf_bytes(12))})
    assert replaced.json()["status"] == "needs_pages"
    assert replaced.json()["job"]["paused_for_budget"] is False


# --- page map and Start ----------------------------------------------------------------------------

def test_an_incomplete_map_is_saved_but_start_needs_every_row(sign_in):
    client = sign_in(ADMIN)
    paper_id = upload(client).json()["id"]
    partial = {**FULL_MAP, "3": {"question_pages": [4, 4, 3], "scheme_pages": []}}
    saved = client.put(f"/api/admin/papers/{paper_id}/page-map", json=partial).json()
    assert saved["incomplete"] == [3] and saved["page_map"]["3"]["question_pages"] == [3, 4]
    start = client.post(f"/api/admin/papers/{paper_id}/extract", json={})
    assert (start.status_code, start.json()["error"]["code"]) == (422, "page_map_incomplete")
    out_of_range = {**FULL_MAP, "1": {"question_pages": [21], "scheme_pages": [1]}}
    bad = client.put(f"/api/admin/papers/{paper_id}/page-map", json=out_of_range)
    assert (bad.status_code, bad.json()["error"]["code"]) == (422, "page_map_invalid")
    assert client.put(f"/api/admin/papers/{paper_id}/page-map", json={"9": FULL_MAP["1"]}).status_code == 422


def test_start_creates_one_job_and_freezes_the_map_while_it_runs(sign_in):
    client = sign_in(ADMIN)
    paper_id = uploaded_and_mapped(client)
    estimate = client.get(f"/api/admin/papers/{paper_id}/extraction").json()["estimate"]
    plan = (estimate["requests_to_make"], estimate["requests_reused"], estimate["pages_to_send"])
    assert plan == (16, 0, 16)
    assert Decimal(estimate["worst_case_usd"]) > Decimal(estimate["estimated_usd"]) > 0

    start = client.post(f"/api/admin/papers/{paper_id}/extract", json={})
    assert start.status_code == 202, start.text
    assert start.json()["status"] == "extracting"
    again = client.post(f"/api/admin/papers/{paper_id}/extract", json={})
    assert (again.status_code, again.json()["error"]["code"]) == (409, "extraction_running")
    moved = client.put(f"/api/admin/papers/{paper_id}/page-map", json=FULL_MAP)
    assert (moved.status_code, moved.json()["error"]["code"]) == (409, "extraction_running")
    polled = client.get(f"/api/admin/papers/{paper_id}").json()
    assert (polled["status"], polled["job"]["id"], polled["job"]["status"]) == (
        "extracting", start.json()["job_id"], "queued")


def test_start_is_refused_at_the_daily_spending_ceiling(sign_in, seeded):
    client = sign_in(ADMIN)
    paper_id = uploaded_and_mapped(client)
    with seeded() as db:
        db.add(LlmCall(purpose="marking", model="m", cost_usd=Decimal("3.00"), status="ok"))
        db.commit()
    response = client.post(f"/api/admin/papers/{paper_id}/extract", json={})
    assert (response.status_code, response.json()["error"]["code"]) == (429, "daily_limit_reached")
    assert client.get(f"/api/admin/papers/{paper_id}").json()["status"] == "needs_pages"


# --- the whole flow --------------------------------------------------------------------------------

def missing_mark_on_question_2() -> FakeExtract:
    return FakeExtract({("question", 2): question_reply(2, sub("a", None)),
                        ("scheme", 2): scheme_reply(part("a", None, n_points=2))})


def extracted(client, seeded, extract=None) -> int:
    paper_id = uploaded_and_mapped(client)
    assert client.post(f"/api/admin/papers/{paper_id}/extract", json={}).status_code == 202
    run_once(seeded, "test-worker", worker(extract))
    return paper_id


def test_upload_extract_check_correct_publish_and_unpublish(sign_in, seeded):
    admin = sign_in(ADMIN)
    paper_id = extracted(admin, seeded, missing_mark_on_question_2())

    review = admin.get(f"/api/admin/papers/{paper_id}/extraction").json()
    assert review["paper"]["status"] == "needs_check"
    assert review["paper"]["job"]["progress"] == "8 of 8 questions extracted"
    q2 = review["questions"][1]
    assert (q2["question_run"]["state"], q2["scheme_run"]["state"]) == ("done", "done")
    assert q2["scheme_run"]["result"]["sub_questions"][0]["points"][0]["printed_text"] == "Point 1"
    part_a = q2["sub_questions"][0]
    assert part_a["marks"] is None and part_a["points"][0]["printed_text"] == "Point 1"
    assert any(p.startswith("2a: marks") for p in review["problems"])
    assert review["estimate"]["requests_to_make"] == 0  # everything is saved and reused

    # Selected pages were rendered at full size for extraction; the rest are still previews.
    full = admin.get(f"/api/admin/papers/{paper_id}/pages/question/3")
    assert full.content == b"\x89PNG full"
    assert admin.get(f"/api/admin/papers/{paper_id}/pages/question/20").content == b"\x89PNG preview"

    blocked = admin.post(f"/api/admin/papers/{paper_id}/publish")
    assert (blocked.status_code, blocked.json()["error"]["code"]) == (422, "publish_blocked")
    student = sign_in("student@demo.test")
    assert paper_id not in [p["id"] for p in student.get("/api/papers").json()]

    # The scan shows 2 marks, any 2 points.
    fixed = admin.patch(f"/api/admin/sub-questions/{part_a['id']}",
                        json={"marks": 2, "rule": {"type": "any_n", "n": 2}})
    assert fixed.status_code == 200 and fixed.json()["marks"] == 2
    published = admin.post(f"/api/admin/papers/{paper_id}/publish")
    assert published.status_code == 200 and published.json()["status"] == "published"
    again = admin.post(f"/api/admin/papers/{paper_id}/publish")  # repeat: no change
    assert again.json()["status"] == "published"

    # A student practises it.
    assert paper_id in [p["id"] for p in student.get("/api/papers").json()]
    attempt = student.post("/api/attempts", json={"paper_id": paper_id}).json()
    sub_id = student.get(f"/api/papers/{paper_id}").json()["questions"][0]["sub_questions"][0]["id"]
    assert student.put(f"/api/attempts/{attempt['id']}/answers/{sub_id}",
                       json={"body": "An answer"}).status_code == 200

    # Published content is frozen.
    frozen = admin.patch(f"/api/admin/sub-questions/{part_a['id']}", json={"marks": 3})
    assert (frozen.status_code, frozen.json()["error"]["code"]) == (409, "not_editable")
    restart = admin.post(f"/api/admin/papers/{paper_id}/extract", json={})
    assert restart.json()["error"]["code"] == "paper_frozen"

    # Unpublish: gone from the library, the student's attempt stays readable.
    hidden = admin.post(f"/api/admin/papers/{paper_id}/unpublish")
    assert hidden.status_code == 200 and hidden.json()["status"] == "unpublished"
    assert admin.post(f"/api/admin/papers/{paper_id}/unpublish").status_code == 200  # repeat: no-op
    assert paper_id not in [p["id"] for p in student.get("/api/papers").json()]
    assert student.get(f"/api/papers/{paper_id}").status_code == 200
    assert student.get(f"/api/attempts/{attempt['id']}").status_code == 200
    assert sign_in("other.student@demo.test").get(f"/api/papers/{paper_id}").status_code == 404
    assert admin.post(f"/api/admin/papers/{paper_id}/publish").json()["status"] == "published"


def test_corrections_check_their_fields_and_relationships(sign_in, seeded):
    admin = sign_in(ADMIN)
    paper_id = extracted(admin, seeded)
    q1 = admin.get(f"/api/admin/papers/{paper_id}/extraction").json()["questions"][0]
    sub_id = q1["sub_questions"][0]["id"]
    p1, p2 = q1["sub_questions"][0]["points"]

    stem = admin.patch(f"/api/admin/questions/{q1['id']}",
                       json={"stem": "Diagram 1 shows a cell.", "diagram_description": "A labelled cell."})
    assert stem.json()["diagram_description"] == "A labelled cell."
    assert admin.patch(f"/api/admin/questions/{q1['id']}", json={"diagram_description": None}).json()[
        "diagram_description"] is None
    assert admin.patch(f"/api/admin/questions/{q1['id']}", json={"label": "b"}).status_code == 422
    assert admin.patch(f"/api/admin/sub-questions/{sub_id}", json={"ref": "x"}).status_code == 422
    assert admin.patch(f"/api/admin/sub-questions/{sub_id}",
                       json={"rule": {"type": "all", "n": 2}}).status_code == 422
    unknown_note = admin.patch(f"/api/admin/sub-questions/{sub_id}",
                               json={"notes": [{"kind": "reject", "text": "spelling", "point_id": "P9"}]})
    assert unknown_note.status_code == 422

    added = admin.post(f"/api/admin/sub-questions/{sub_id}/scheme-points",
                       json={"code": "F1", "text": "A fact", "alternatives": ["a fact"]})
    assert added.status_code == 201 and added.json()["position"] == 3
    assert admin.post(f"/api/admin/sub-questions/{sub_id}/scheme-points",
                      json={"code": "F1", "text": "Again"}).json()["error"]["code"] == "duplicate_code"
    assert admin.patch(f"/api/admin/scheme-points/{p2['id']}", json={"pair": "F9"}).status_code == 422
    assert admin.patch(f"/api/admin/scheme-points/{p2['id']}", json={"pair": "F1"}).json()["pair"] == "F1"
    assert admin.patch(f"/api/admin/sub-questions/{sub_id}",
                       json={"scheme_kind": "f_plus_p", "rule": {"type": "all"},
                             "notes": [{"kind": "accept", "text": "or similar", "point_id": "F1"}]}
                       ).status_code == 200

    renamed = admin.patch(f"/api/admin/scheme-points/{added.json()['id']}", json={"code": "F2"})
    assert renamed.json()["code"] == "F2"
    with seeded() as db:
        assert db.get_one(SchemePoint, p2["id"]).pair == "F2"
        assert db.get_one(SubQuestion, sub_id).notes[0]["point_id"] == "F2"
    in_use = admin.delete(f"/api/admin/scheme-points/{added.json()['id']}")
    assert (in_use.status_code, in_use.json()["error"]["code"]) == (409, "in_use")
    assert admin.delete(f"/api/admin/scheme-points/{p1['id']}").status_code == 204

    extra = admin.get(f"/api/admin/papers/{paper_id}/extraction").json()["questions"][4]["sub_questions"][0]
    assert admin.delete(f"/api/admin/sub-questions/{extra['id']}").status_code == 204
    problems = admin.get(f"/api/admin/papers/{paper_id}/extraction").json()["problems"]
    assert any(p.startswith("question 5") for p in problems)  # a question needs a sub-question
    with seeded() as db:
        assert db.get(SubQuestion, extra["id"]) is None


def test_re_extracting_a_question_asks_first_and_keeps_other_corrections(sign_in, seeded):
    admin = sign_in(ADMIN)
    paper_id = extracted(admin, seeded)
    questions = admin.get(f"/api/admin/papers/{paper_id}/extraction").json()["questions"]
    for n in (1, 2):
        admin.patch(f"/api/admin/sub-questions/{questions[n - 1]['sub_questions'][0]['id']}",
                    json={"prompt": f"Corrected {n}"})

    ask = admin.post(f"/api/admin/papers/{paper_id}/extract", json={"questions": [2]})
    assert (ask.status_code, ask.json()["error"]["code"]) == (409, "confirmation_required")
    assert "Question 2" in ask.json()["error"]["message"]
    go = admin.post(f"/api/admin/papers/{paper_id}/extract", json={"questions": [2], "confirm_replace": True})
    assert go.status_code == 202 and go.json()["estimate"]["requests_to_make"] == 2
    extract = FakeExtract()
    run_once(seeded, "test-worker", worker(extract))
    assert [c[:2] for c in extract.calls] == [("question", 2), ("scheme", 2)]
    prompts = [q["sub_questions"][0]["prompt"]
               for q in admin.get(f"/api/admin/papers/{paper_id}/extraction").json()["questions"][:2]]
    assert prompts == ["Corrected 1", "Question part a."]


def test_a_changed_page_selection_makes_only_that_request_stale(sign_in, seeded):
    admin = sign_in(ADMIN)
    paper_id = extracted(admin, seeded)
    changed = {**FULL_MAP, "4": {"question_pages": [5], "scheme_pages": [4, 5]}}
    admin.put(f"/api/admin/papers/{paper_id}/page-map", json=changed)
    review = admin.get(f"/api/admin/papers/{paper_id}/extraction").json()
    assert review["questions"][3]["scheme_run"]["state"] == "stale"
    assert "question 4 scheme: page selection changed: extract again" in review["problems"]
    assert admin.post(f"/api/admin/papers/{paper_id}/publish").json()["error"]["code"] == "publish_blocked"
    assert review["estimate"]["requests_to_make"] == 1 and review["estimate"]["would_replace"] == [4]


# --- replacing the PDFs ----------------------------------------------------------------------------

def test_the_pdfs_can_be_replaced_until_extraction_starts(sign_in, seeded):
    admin = sign_in(ADMIN)
    paper_id = upload(admin).json()["id"]
    admin.put(f"/api/admin/papers/{paper_id}/page-map", json=FULL_MAP)
    replaced = admin.put(f"/api/admin/papers/{paper_id}/files",
                         files={"question_pdf": ("right.pdf", fake_pdf_bytes(30)),
                                "scheme_pdf": ("right skema.pdf", fake_pdf_bytes(15))})
    assert replaced.status_code == 200, replaced.text
    body = replaced.json()
    assert (body["question_page_count"], body["scheme_page_count"]) == (30, 15)
    assert body["question_pdf"] == "right.pdf"
    assert admin.get(f"/api/admin/papers/{paper_id}/extraction").json()["incomplete"] == list(range(1, 9))
    assert (volume() / files.paper_preview_path(paper_id, "question", 30)).is_file()
    assert incoming_is_empty()
    page = admin.get(f"/api/admin/papers/{paper_id}/pages/question/30")  # same URL scheme, new scan
    assert page.status_code == 200 and page.headers["cache-control"] == "private, no-store"
    assert page.headers["x-content-type-options"] == "nosniff" and "sandbox" in page.headers[
        "content-security-policy"]

    admin.put(f"/api/admin/papers/{paper_id}/page-map", json=FULL_MAP)
    admin.post(f"/api/admin/papers/{paper_id}/extract", json={})
    run_once(seeded, "test-worker", worker())
    refused = admin.put(f"/api/admin/papers/{paper_id}/files",
                        files={"question_pdf": ("q.pdf", fake_pdf_bytes(3)),
                               "scheme_pdf": ("s.pdf", fake_pdf_bytes(3))})
    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "not_replaceable")


def test_a_failed_replacement_keeps_the_original_upload(sign_in, seeded):
    admin = sign_in(ADMIN)
    paper_id = upload(admin).json()["id"]
    before = sorted(p.name for p in (volume() / files.paper_dir(paper_id) / "previews").iterdir())
    failed = admin.put(f"/api/admin/papers/{paper_id}/files",
                       files={"question_pdf": ("q.pdf", b"%PDF-1.4 broken"),
                              "scheme_pdf": ("s.pdf", fake_pdf_bytes(3))})
    assert (failed.status_code, failed.json()["error"]["code"]) == (422, "pdf_unreadable")
    assert sorted(p.name for p in (volume() / files.paper_dir(paper_id) / "previews").iterdir()) == before
    with seeded() as db:
        pages = select(func.count()).select_from(PaperPage).where(PaperPage.paper_id == paper_id)
        assert db.scalar(pages) == 32
    assert incoming_is_empty()


def test_nothing_is_deleted_from_a_published_paper(sign_in, seeded):
    admin = sign_in(ADMIN)
    with seeded() as db:  # the demo seed's published paper
        paper = db.scalar(select(Paper).where(Paper.status == "published"))
        sub_id = db.scalar(select(SubQuestion.id).join(Question).where(Question.paper_id == paper.id))
        point_id = db.scalar(select(SchemePoint.id).where(SchemePoint.sub_question_id == sub_id))
        runs = db.scalar(select(func.count()).select_from(ExtractionRun))
    assert admin.delete(f"/api/admin/sub-questions/{sub_id}").json()["error"]["code"] == "not_editable"
    assert admin.delete(f"/api/admin/scheme-points/{point_id}").json()["error"]["code"] == "not_editable"
    replace = admin.put(f"/api/admin/papers/{paper.id}/files",
                        files={"question_pdf": ("q.pdf", fake_pdf_bytes(3)),
                               "scheme_pdf": ("s.pdf", fake_pdf_bytes(3))})
    assert replace.json()["error"]["code"] == "not_replaceable"
    remap = admin.put(f"/api/admin/papers/{paper.id}/page-map", json=FULL_MAP)
    assert remap.json()["error"]["code"] == "paper_frozen"
    with seeded() as db:
        assert db.get(SubQuestion, sub_id) is not None and db.get(SchemePoint, point_id) is not None
        assert db.scalar(select(func.count()).select_from(ExtractionRun)) == runs
