"""The extract_paper job through the worker: fenced incremental writes, lease renewal, retries,
the spending ceiling and failures that must not be retried (docs/plans/admin-ingestion.md).

The model is a fake `extract`; pages are "rendered" by a fake that only returns paths. Each
`run_once` uses a fresh session, like a worker restart.
"""

from decimal import Decimal

from sqlalchemy import func, select, update

from app.core.files import paper_full_page_path
from app.ingestion.extract_handler import extract_paper_handler
from app.jobs import queue
from app.jobs.worker import run_once
from app.llm import LlmError
from app.models import ExtractionRun, Job, LlmCall, Paper, PaperPage
from app.models.base import utcnow
from tests.test_extraction_job import FakeExtract, add_paper, full_map


def fake_render(calls: list | None = None):
    def render(paper_id: int, kind: str, pages: list[int]) -> dict[int, str]:
        if calls is not None:
            calls.append((kind, list(pages)))
        return {n: paper_full_page_path(paper_id, kind, n) for n in pages}
    return render


def start(sessions, page_map: dict | None = None) -> tuple[int, int]:
    paper_id = add_paper(sessions, page_map or full_map())
    with sessions() as db:
        db.get_one(Paper, paper_id).status = "extracting"
        job = queue.enqueue(db, "extract_paper", {"paper_id": paper_id})
        db.commit()
        return paper_id, job.id


def handlers(extract, render=None, **kwargs) -> dict:
    return {"extract_paper": extract_paper_handler(make=lambda db, paper_id: extract,
                                                   render=render or fake_render(), pause_seconds=0, **kwargs)}


def get(sessions, model, id_):
    with sessions() as db:
        return db.get_one(model, id_)


def saved(sessions, paper_id: int) -> int:
    with sessions() as db:
        return db.scalar(select(func.count()).select_from(ExtractionRun)
                         .where(ExtractionRun.paper_id == paper_id))


def test_a_complete_run_renders_the_selected_pages_reports_progress_and_finishes(sessions):
    paper_id, job_id = start(sessions)
    progress_seen = []
    extract = FakeExtract()

    def watching(kind, number, pages):
        progress_seen.append(get(sessions, Job, job_id).progress)
        return extract(kind, number, pages)

    rendered = []
    assert run_once(sessions, "w1", handlers(watching, fake_render(rendered))) == job_id

    job = get(sessions, Job, job_id)
    assert (job.status, job.progress) == ("done", "8 of 8 questions extracted")
    assert get(sessions, Paper, paper_id).status == "needs_check"
    assert progress_seen[2] == "1 of 8 questions extracted"  # renewed with progress as it goes
    assert rendered[:2] == [("question", [2]), ("scheme", [1])]  # only the selected pages
    with sessions() as db:
        paths = dict(db.execute(select(PaperPage.page_no, PaperPage.image_path)
                                .where(PaperPage.paper_id == paper_id, PaperPage.kind == "question")).all())
    assert paths[2] == paper_full_page_path(paper_id, "question", 2)
    assert paths[20] == "question-20.png"  # not selected: not rendered


def expire(sessions, job_id: int) -> None:
    with sessions() as db:
        db.execute(update(Job).where(Job.id == job_id).values(locked_until=utcnow().replace(year=2000)))
        db.commit()


def test_a_worker_whose_lease_ran_out_saves_nothing_more_and_makes_no_further_request(sessions):
    paper_id, job_id = start(sessions)
    extract = FakeExtract()

    def expiring(kind, number, pages):
        if len(extract.calls) == 2:  # the lease runs out during the third request
            expire(sessions, job_id)
        return extract(kind, number, pages)

    run_once(sessions, "w1", handlers(expiring))
    assert len(extract.calls) == 3  # it noticed at its next write and stopped
    assert saved(sessions, paper_id) == 2  # the third result was rolled back with the fence
    assert get(sessions, Job, job_id).progress == "1 of 8 questions extracted"

    with sessions() as db:  # the next worker reclaims the job and resumes from the saved results
        queue.reclaim_expired(db, {"extract_paper": lambda db, payload: None})
    resumed = FakeExtract()
    run_once(sessions, "w2", handlers(resumed))
    assert resumed.calls[0][:2] == ("question", 2) and len(resumed.calls) == 14
    assert get(sessions, Paper, paper_id).status == "needs_check"


def test_a_stale_worker_does_not_record_pages_it_rendered(sessions):
    paper_id, job_id = start(sessions)
    render = fake_render()

    def slow_render(paper_id, kind, pages):
        expire(sessions, job_id)  # the lease runs out while rendering
        return render(paper_id, kind, pages)

    extract = FakeExtract()
    run_once(sessions, "w1", handlers(extract, slow_render))
    assert extract.calls == []  # no paid request after a lost lease
    with sessions() as db:
        full = db.scalar(select(func.count()).select_from(PaperPage)
                         .where(PaperPage.paper_id == paper_id, PaperPage.image_path.like("papers/%")))
    assert full == 0


def test_failed_requests_are_retried_by_the_next_attempt_which_makes_only_those(sessions):
    paper_id, job_id = start(sessions)
    first = FakeExtract({("scheme", 6): LlmError("timeout")})
    run_once(sessions, "w1", handlers(first))
    job = get(sessions, Job, job_id)
    assert (job.status, job.error, job.attempts) == ("queued", "Retry: 1 requests failed", 1)
    assert get(sessions, Paper, paper_id).status == "extracting"

    second = FakeExtract()
    run_once(sessions, "w1", handlers(second))
    assert second.calls == [("scheme", 6, [6])]
    assert get(sessions, Job, job_id).status == "done"
    assert get(sessions, Paper, paper_id).status == "needs_check"


def test_after_the_last_attempt_the_paper_is_failed_and_its_results_are_kept(sessions):
    paper_id, job_id = start(sessions)
    extract = FakeExtract({("question", 3): LlmError("vertex_http_503")})
    for _ in range(3):
        run_once(sessions, "w1", handlers(extract))
    assert [c[:2] for c in extract.calls].count(("question", 3)) == 3  # once per attempt
    assert len(extract.calls) == 16 + 2
    assert get(sessions, Job, job_id).status == "failed"
    assert get(sessions, Paper, paper_id).status == "failed"
    assert saved(sessions, paper_id) == 16  # 15 done, 1 failed: a later Start reuses the 15


def test_the_spending_ceiling_pauses_the_job_without_retrying_and_keeps_results(sessions):
    paper_id, job_id = start(sessions)
    extract = FakeExtract()

    def spending(kind, number, pages):
        result = extract(kind, number, pages)
        if len(extract.calls) == 4:  # the day's spend reaches the $3.00 ceiling (any purpose)
            with sessions() as db:
                db.add(LlmCall(purpose="marking", model="m", cost_usd=Decimal("3.00"), status="ok"))
                db.commit()
        return result

    run_once(sessions, "w1", handlers(spending))
    assert len(extract.calls) == 4  # no paid request after the ceiling
    job = get(sessions, Job, job_id)
    assert (job.status, job.error) == ("failed", "GiveUp: daily_cap")
    assert get(sessions, Paper, paper_id).status == "failed"
    assert saved(sessions, paper_id) == 4


def test_a_configuration_error_stops_at_once_without_retrying(sessions):
    paper_id, job_id = start(sessions)
    extract = FakeExtract({("question", 1): LlmError("vertex_auth_error")})
    run_once(sessions, "w1", handlers(extract))
    assert len(extract.calls) == 1
    job = get(sessions, Job, job_id)
    assert (job.status, job.error) == ("failed", "GiveUp: vertex_auth_error")
    assert get(sessions, Paper, paper_id).status == "failed"
    with sessions() as db:
        run = db.scalar(select(ExtractionRun).where(ExtractionRun.paper_id == paper_id))
    assert (run.status, run.error) == ("failed", "vertex_auth_error")


def test_an_incomplete_page_map_fails_the_job_without_any_request(sessions):
    paper_id, job_id = start(sessions, full_map(q3={"question_pages": [], "scheme_pages": [3]}))
    extract = FakeExtract()
    run_once(sessions, "w1", handlers(extract))
    assert extract.calls == []
    assert get(sessions, Job, job_id).error == "GiveUp: page_map_incomplete"
    assert get(sessions, Paper, paper_id).status == "failed"


def test_the_worker_registers_extract_paper_with_a_lease_longer_than_one_request():
    from app.jobs.handlers import default_handlers

    handler = default_handlers()["extract_paper"]
    assert handler.needs_lease
    assert handler.lease_seconds > 2 * 120 + 1 + 2  # two gateway attempts, its pause, the pause between
