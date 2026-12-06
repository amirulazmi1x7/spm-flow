"""The extract_paper job: Section A, one question at a time (docs/plans/section-a-extraction.md).

For each question 1–8, one request with its question pages and one with its
scheme pages, in that order and one at a time. `extract(kind, number, pages)`
makes a request; the app passes one bound to the model gateway, tests pass a
fake. Each result is saved (committed) as soon as it finishes, and a saved
result is reused while its pages still match the page map.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass, field

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.files import paper_full_page_path, resolve
from app.ingestion.assemble import assemble_question, duplicate_point_ids
from app.ingestion.draft import Refused, check_ref_prefix, delete_draft, write_draft
from app.ingestion.extraction import QuestionExtract, SchemeExtract, extract_question
from app.ingestion.page_map import PageMap
from app.llm import LlmError, LlmGateway, LlmResult
from app.models import ExtractionRun, Paper, PaperPage, Question

QUESTIONS = range(1, 9)
KINDS = ("question", "scheme")
FROZEN = ("published", "unpublished")  # students' attempts point at these rows
REUSABLE = ("done", "not_found")  # sending the same pages again would not change a not-found answer

Extract = Callable[[str, int, list[int]], LlmResult]


@dataclass
class Outcome:
    progress: str = ""  # "7 of 8 questions extracted"
    failed: list[str] = field(default_factory=list)  # "Q6 scheme: timeout"
    not_found: list[int] = field(default_factory=list)  # questions to check in the page map


# Model errors no retry can fix: the configuration is wrong, so the run stops at the first one.
FATAL_ERRORS = frozenset({"vertex_auth_error", "vertex_project_required", "unpriced_model",
                          "mock_response_required", "vertex_http_401", "vertex_http_403", "vertex_http_404"})


def _no_fence(db: Session, progress: str | None = None) -> None:
    return None


def _no_check(db: Session) -> None:
    return None


@dataclass(frozen=True)
class Guard:
    """What the queue handler adds around each step (docs/plans/admin-ingestion.md, "Worker").

    - `fence(db, progress)` renews the job's lease in the current transaction and raises when the
      claim was lost; it runs just before every commit below, so a stale worker commits nothing.
    - `before_request(db)` may refuse a paid request (the site's spending ceiling).
    - `render(paper_id, kind, pages)` makes the missing 150 dpi page images (files only) and
      returns their relative paths; the page records are updated in the next fenced commit.

    The batch script passes no guard: no queue, pages rendered beforehand.
    """

    fence: Callable[..., None] = _no_fence
    before_request: Callable[[Session], None] = _no_check
    render: Callable[[int, str, list[int]], dict[int, str]] | None = None


NO_GUARD = Guard()


def run_extraction(db: Session, paper_id: int, extract: Extract, *, pause_seconds: float = 2.0,
                   last_attempt: bool = True, guard: Guard = NO_GUARD) -> Outcome:
    """One attempt of the job. A failed request doesn't stop the others.

    Afterwards the paper is `needs_check` (draft written) when all 16 results
    are done; `needs_pages` when a question was not found and nothing failed;
    `failed` when a request still fails on the last attempt; otherwise still
    `extracting`, for the next attempt. A configuration error (FATAL_ERRORS)
    is saved, then raised at once.
    """
    paper = refuse_frozen(db, paper_id)
    page_map = load_page_map(db, paper)
    if page_map.incomplete():
        rows = ", ".join(map(str, page_map.incomplete()))
        raise Refused("page_map_incomplete", f"the page map is incomplete: questions {rows}")
    page_map = page_map.to_json()
    check_ref_prefix(db, paper)
    paper.status = "extracting"
    guard.fence(db)
    db.commit()  # nothing may be pending during a model call: the gateway logs it in its own transaction
    made: set[int] = set()  # questions with a request in this attempt (their draft is dropped)
    runs = {(r.kind, r.question_number): r
            for r in db.scalars(select(ExtractionRun).where(ExtractionRun.paper_id == paper_id))}
    outcome = Outcome()
    first_request = True
    for number in QUESTIONS:
        for kind in KINDS:
            pages = page_map[str(number)][f"{kind}_pages"]
            run = runs.get((kind, number))
            if run is not None and run.pages == pages and run.status in REUSABLE:
                continue
            if not first_request:
                time.sleep(pause_seconds)
            first_request = False
            if guard.render is not None:
                _render_missing(db, paper_id, kind, pages, guard)
            guard.before_request(db)
            guard.fence(db)
            db.commit()  # the lease covers the request; new page images are recorded
            fatal: LlmError | None = None
            try:
                result = extract(kind, number, pages)
            except LlmError as exc:
                status, data, model, error = "failed", None, None, exc.code
                fatal = exc if exc.code in FATAL_ERRORS else None
            else:
                data, model = result.data.model_dump(), result.model
                problem = duplicate_point_ids(result.data) if kind == "scheme" else None
                if problem:  # saved as failed, so the next attempt asks again instead of reusing it
                    status, error = "failed", problem
                else:
                    status, error = ("done" if result.data.found else "not_found"), None
            # One short write transaction per result.
            if number not in made:
                delete_draft(db, paper_id, [number])  # rebuilt once both results are in
                made.add(number)
            if run is None:
                run = ExtractionRun(paper_id=paper_id, kind=kind, question_number=number, model="")
                runs[(kind, number)] = run
                db.add(run)
            run.pages, run.status, run.result, run.error = pages, status, data, error
            run.model = model or run.model
            guard.fence(db, _progress(runs))
            db.commit()
            if fatal is not None:
                raise fatal
    outcome.failed = [f"Q{n} {kind}: {runs[(kind, n)].error}" for n in QUESTIONS for kind in KINDS
                      if runs[(kind, n)].status == "failed"]
    outcome.not_found = [n for n in QUESTIONS if any(runs[(kind, n)].status == "not_found" for kind in KINDS)]
    if outcome.failed:
        paper.status = "failed" if last_attempt else "extracting"
    elif outcome.not_found:
        paper.status = "needs_pages"
    else:
        drafted = set(db.scalars(select(Question.number).where(Question.paper_id == paper_id)))
        write_draft(db, paper, [_assemble(runs, page_map, n) for n in QUESTIONS if n not in drafted])
        paper.status = "needs_check"
    outcome.progress = _progress(runs)
    guard.fence(db, outcome.progress)
    db.commit()
    return outcome


def _progress(runs: dict) -> str:
    """"5 of 8 questions extracted": both results current and done (not-found isn't counted)."""
    extracted = sum(all((r := runs.get((kind, n))) is not None and r.status == "done" for kind in KINDS)
                    for n in QUESTIONS)
    return f"{extracted} of {len(QUESTIONS)} questions extracted"


def _render_missing(db: Session, paper_id: int, kind: str, pages: list[int], guard: Guard) -> None:
    """Make sure the request's pages have their 150 dpi image; render those that don't.

    The lease is renewed (and committed) before rendering, which is bounded by the renderer, and
    the new paths are committed under the fence afterwards, so a stale worker records none.
    """
    rows = list(db.scalars(select(PaperPage).where(PaperPage.paper_id == paper_id, PaperPage.kind == kind,
                                                   PaperPage.page_no.in_(pages))))
    missing = [row for row in rows if row.image_path != paper_full_page_path(paper_id, kind, row.page_no)]
    if not missing:
        return
    guard.fence(db)
    db.commit()
    rendered = guard.render(paper_id, kind, [row.page_no for row in missing])  # type: ignore[misc]
    for row in missing:
        row.image_path = rendered[row.page_no]
    guard.fence(db)
    db.commit()


def _assemble(runs: dict, page_map: dict, number: int) -> dict:
    question = QuestionExtract.model_validate(runs[("question", number)].result)
    scheme = SchemeExtract.model_validate(runs[("scheme", number)].result)
    return assemble_question(number, question, scheme, page_map[str(number)])


def reassemble(db: Session, paper_id: int) -> str:
    """Rebuild the whole draft from the saved results, with no model requests.

    For when the assembly rules change. Every question's draft is replaced,
    corrections included. Refused unless all 16 results are done and still
    match the page map.
    """
    paper = refuse_frozen(db, paper_id)
    page_map = load_page_map(db, paper).to_json()
    runs = {(r.kind, r.question_number): r
            for r in db.scalars(select(ExtractionRun).where(ExtractionRun.paper_id == paper_id))}
    missing = [f"Q{n} {kind}" for n in QUESTIONS for kind in KINDS
               if (run := runs.get((kind, n))) is None or run.status != "done"
               or run.pages != page_map[str(n)][f"{kind}_pages"]]
    if missing:
        raise ValueError(f"can't reassemble: not extracted yet: {', '.join(missing)}")
    write_draft(db, paper, [_assemble(runs, page_map, n) for n in QUESTIONS])
    paper.status = "needs_check"
    db.commit()
    return f"{len(QUESTIONS)} of {len(QUESTIONS)} questions reassembled from saved results"


def request_reextract(db: Session, paper_id: int, numbers: list[int]) -> None:
    """Forget the saved results of these questions, so the next run extracts them again.

    Called once, when the admin confirms a re-extract (with creating the job),
    so the job's own retries make only the requests still unfinished. The
    questions' drafts, including corrections, are replaced when they are rebuilt.
    """
    refuse_frozen(db, paper_id)
    db.execute(delete(ExtractionRun).where(ExtractionRun.paper_id == paper_id,
                                           ExtractionRun.question_number.in_(numbers)))


def refuse_frozen(db: Session, paper_id: int) -> Paper:
    """A published or unpublished paper keeps its rows, status and students' history."""
    paper = db.get_one(Paper, paper_id)
    if paper.status in FROZEN:
        raise Refused("paper_frozen", f"paper {paper_id} is {paper.status}; it can't be extracted again")
    return paper


def load_page_map(db: Session, paper: Paper) -> PageMap:
    """The paper's stored map, checked against its rendered pages."""
    counts = dict(db.execute(select(PaperPage.kind, func.max(PaperPage.page_no))
                             .where(PaperPage.paper_id == paper.id).group_by(PaperPage.kind)).all())
    return PageMap.parse(paper.page_map or {}, question_pages=counts.get("question", 0),
                         scheme_pages=counts.get("scheme", 0))


def make_extract(llm: LlmGateway, db: Session, paper_id: int, *, model: str | None = None,
                 mock_reply: Callable[[str, int], dict] | None = None) -> Extract:
    """The app's `extract`: loads the rendered page images in PDF order and asks the model.

    `mock_reply(kind, number)` supplies the canned answer when the gateway is in mock mode.
    """
    def extract(kind: str, number: int, pages: list[int]) -> LlmResult:
        paths = dict(db.execute(select(PaperPage.page_no, PaperPage.image_path)
                                .where(PaperPage.paper_id == paper_id, PaperPage.kind == kind,
                                       PaperPage.page_no.in_(pages))).all())
        return extract_question(llm, kind, number, [resolve(paths[n]).read_bytes() for n in sorted(pages)],
                                model=model, mock_response=mock_reply(kind, number) if mock_reply else None)
    return extract
