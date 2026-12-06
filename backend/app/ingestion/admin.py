"""The admin's paper workflow after upload (docs/plans/admin-ingestion.md).

Page map, cost estimate, Start (one `extract_paper` job per paper), the extraction check,
draft corrections, publish and unpublish. Every change to a paper takes its row lock
(`SELECT … FOR UPDATE`) first, so Start, corrections, file replacement and publishing on the
same paper run one after another. Routes are in `ingestion/routes.py`.
"""

import threading
from decimal import Decimal
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy import delete, exists, func, select
from sqlalchemy.orm import Session

from app.core import files
from app.core.config import get_settings
from app.core.errors import Conflict, NotFound, ServiceUnavailable, TooManyRequests, Unprocessable
from app.ingestion import pdf
from app.ingestion.assemble import assemble_question
from app.ingestion.draft import Refused, check_ref_prefix, paper_warnings, publish_problems
from app.ingestion.extract_job import FROZEN, KINDS, QUESTIONS, REUSABLE, request_reextract
from app.ingestion.extraction import QuestionExtract, SchemeExtract
from app.ingestion.page_map import QUESTION_NUMBERS, PageMap
from app.ingestion.uploads import LABELS
from app.jobs import queue
from app.llm.gateway import ONLINE_PRICES
from app.llm.usage import DAY, cost_since
from app.models import (
    Answer,
    ExtractionRun,
    Job,
    Paper,
    PaperPage,
    PointVerdict,
    Question,
    SchemePoint,
    SubQuestion,
)
from app.models.base import utcnow

EDITABLE = ("needs_pages", "needs_check", "failed")  # a draft the admin may change
STARTABLE = EDITABLE
# Measured on the five-paper live batch: 80 requests, 176 pages, 281k input and 294k output
# tokens, $3.07; this formula gives $3.09 for it.
INPUT_TOKENS_PER_PAGE = 1600
OUTPUT_TOKENS_PER_REQUEST = 3700
CALLS_PER_REQUEST_AT_MOST = 6  # the gateway's retry (2 calls) × 3 job attempts
ESTIMATE_BASIS = ("Average of the five built-in papers (1,600 input tokens per page, 3,700 output tokens "
                  "per request). One call per request normally; a request that keeps failing can make up "
                  "to 6 calls. Saved results are reused at no cost. Actual cost is logged per call.")
FULL_RENDER_SECONDS = 30
_renders = threading.BoundedSemaphore(2)  # full-size page renders at once in this API process


# --- reading -------------------------------------------------------------------------------------

def _paper(db: Session, paper_id: int, *, lock: bool = False) -> Paper:
    query = select(Paper).where(Paper.id == paper_id)
    paper = db.scalar(query.with_for_update() if lock else query)
    if paper is None:
        raise NotFound("This paper was not found.")
    return paper


def latest_job(db: Session, paper_id: int) -> Job | None:
    return db.scalar(select(Job).where(Job.type == "extract_paper",
                                       Job.payload["paper_id"].as_integer() == paper_id)
                     .order_by(Job.id.desc()).limit(1))


def page_counts(db: Session, paper_id: int) -> dict[str, int]:
    counts = dict(db.execute(select(PaperPage.kind, func.max(PaperPage.page_no))
                             .where(PaperPage.paper_id == paper_id).group_by(PaperPage.kind)).all())
    return {kind: counts.get(kind, 0) for kind in KINDS}


def paper_out(db: Session, paper: Paper) -> dict:
    counts = page_counts(db, paper.id)
    job = latest_job(db, paper.id)
    return {
        "id": paper.id, "source": paper.source, "year": paper.year, "paper_code": paper.paper_code,
        "section": paper.section, "total_marks": paper.total_marks, "status": paper.status,
        "question_pdf": paper.question_pdf, "scheme_pdf": paper.scheme_pdf,
        "question_page_count": counts["question"], "scheme_page_count": counts["scheme"],
        "created_at": paper.created_at, "published_at": paper.published_at,
        "job": None if job is None else {
            "id": job.id, "status": job.status, "progress": job.progress, "attempts": job.attempts,
            "max_attempts": job.max_attempts, "error": job.error,
            "paused_for_budget": (paper.status == "failed" and job.status == "failed"
                                  and job.error == "GiveUp: daily_cap")},
    }


def list_papers(db: Session) -> list[dict]:
    """Every paper, any status, newest first."""
    papers = db.scalars(select(Paper).order_by(Paper.created_at.desc(), Paper.id.desc()))
    return [paper_out(db, p) for p in papers]


def get_paper(db: Session, paper_id: int) -> dict:
    return paper_out(db, _paper(db, paper_id))


def page_image(db: Session, paper_id: int, kind: str, page_no: int, *, full: bool) -> Path:
    """A page of either PDF: the best image so far, or (`full`) the 150 dpi one, rendered now if needed."""
    _paper(db, paper_id)
    row = db.scalar(select(PaperPage).where(PaperPage.paper_id == paper_id, PaperPage.kind == kind,
                                            PaperPage.page_no == page_no))
    if row is None:
        raise NotFound("Page not found.")
    target = files.paper_full_page_path(paper_id, kind, page_no)
    if not full or row.image_path == target:
        return files.resolve(row.image_path)
    if not _renders.acquire(timeout=5):
        raise ServiceUnavailable("Other pages are being rendered. Try again in a moment.", code="busy")
    try:
        _paper(db, paper_id, lock=True)  # a file replacement can't interleave
        row = db.get_one(PaperPage, row.id)
        if row.image_path != target:
            source = files.files_root() / files.paper_pdf_path(paper_id, kind)  # type: ignore[arg-type]
            if not source.is_file():  # a built-in paper: only the images it came with
                db.rollback()
                return files.resolve(row.image_path)
            try:
                pdf.render_page(source, page_no, files.files_root() / target, FULL_RENDER_SECONDS)
            except pdf.PdfProblem as exc:
                db.rollback()
                raise ServiceUnavailable(exc.message, code=exc.code) from None
            row.image_path = target
        db.commit()
        return files.resolve(target)
    finally:
        _renders.release()


# --- page map and estimate -------------------------------------------------------------------------

def _map_json(paper: Paper) -> dict:
    stored = paper.page_map or {}
    return {n: {"question_pages": list(stored.get(n, {}).get("question_pages", [])),
                "scheme_pages": list(stored.get(n, {}).get("scheme_pages", []))} for n in QUESTION_NUMBERS}


def _incomplete(page_map: dict) -> list[int]:
    return [int(n) for n, row in page_map.items() if not row["question_pages"] or not row["scheme_pages"]]


def _refuse_frozen_or_busy(db: Session, paper: Paper) -> None:
    if paper.status in FROZEN or paper.published_at is not None:
        raise Conflict(f"This paper is {LABELS[paper.status]}; its pages and draft can't change.",
                       code="paper_frozen")
    if paper.status == "extracting" or queue.open_job(db, "extract_paper", "paper_id", paper.id):
        raise Conflict("Extraction is running for this paper. Wait for it to finish.",
                       code="extraction_running")


def save_page_map(db: Session, paper_id: int, rows: dict) -> dict:
    paper = _paper(db, paper_id, lock=True)
    _refuse_frozen_or_busy(db, paper)
    counts = page_counts(db, paper_id)
    try:
        page_map = PageMap.parse(rows, question_pages=counts["question"], scheme_pages=counts["scheme"])
    except ValidationError as exc:
        error = exc.errors()[0]
        message = error["msg"].removeprefix("Value error, ")
        raise Unprocessable(f"Page map: {message}", code="page_map_invalid") from None
    paper.page_map = page_map.to_json()
    db.commit()
    return {"page_map": paper.page_map, "incomplete": page_map.incomplete()}


def _runs(db: Session, paper_id: int) -> dict[tuple[str, int], ExtractionRun]:
    return {(r.kind, r.question_number): r
            for r in db.scalars(select(ExtractionRun).where(ExtractionRun.paper_id == paper_id))}


def _state(run: ExtractionRun | None, pages: list[int]) -> str:
    if run is None:
        return "missing"
    if run.pages != pages:
        return "stale"
    return run.status


def _drafted(db: Session, paper_id: int) -> set[int]:
    return set(db.scalars(select(Question.number).where(Question.paper_id == paper_id)))


def estimate(db: Session, paper: Paper, forced: list[int] | None = None) -> dict | None:
    """The next run's requests and estimated cost (no model call); None while the map is incomplete."""
    page_map = _map_json(paper)
    if _incomplete(page_map):
        return None
    forced = forced or []
    runs = _runs(db, paper.id)
    to_make = []
    for n in QUESTIONS:
        for kind in KINDS:
            pages = page_map[str(n)][f"{kind}_pages"]
            if n in forced or _state(runs.get((kind, n)), pages) not in REUSABLE:
                to_make.append((n, pages))
    drafted = _drafted(db, paper.id)
    settings = get_settings()
    model = settings.llm_extraction_paper_model
    input_price, output_price = ONLINE_PRICES.get(model, (Decimal(0), Decimal(0)))
    rate = Decimal(1) if settings.google_cloud_location == "global" else Decimal("1.1")
    pages_to_send = sum(len(pages) for _, pages in to_make)
    tokens_cost = (pages_to_send * INPUT_TOKENS_PER_PAGE * input_price
                   + len(to_make) * OUTPUT_TOKENS_PER_REQUEST * output_price) * rate / 1_000_000
    cents = Decimal("0.01")
    return {
        "model": model, "requests_to_make": len(to_make),
        "requests_reused": 2 * len(QUESTIONS) - len(to_make),
        "pages_to_send": pages_to_send, "estimated_usd": tokens_cost.quantize(cents),
        "worst_case_usd": (tokens_cost * CALLS_PER_REQUEST_AT_MOST).quantize(cents),
        "would_replace": sorted({n for n, _ in to_make} & drafted),
        "spend_last_24h_usd": cost_since(db, utcnow() - DAY).quantize(cents),
        "ceiling_usd": settings.site_daily_cost_usd, "basis": ESTIMATE_BASIS,
    }


# --- start ------------------------------------------------------------------------------------------

def start_extraction(db: Session, paper_id: int, *, questions: list[int] | None,
                     confirm_replace: bool) -> dict:
    """Create the paper's extract_paper job (one at a time per paper, under its row lock)."""
    paper = _paper(db, paper_id, lock=True)
    if paper.status in FROZEN or paper.published_at is not None:
        raise Conflict(f"This paper is {LABELS[paper.status]}; it can't be extracted again.",
                       code="paper_frozen")
    if paper.status not in STARTABLE or queue.open_job(db, "extract_paper", "paper_id", paper_id):
        raise Conflict("Extraction is already running for this paper.", code="extraction_running")
    if not sum(page_counts(db, paper_id).values()):
        raise Conflict("This paper has no pages.", code="no_pages")
    incomplete = _incomplete(_map_json(paper))
    if incomplete:
        raise Unprocessable("Every question needs question pages and scheme pages first: questions "
                            + ", ".join(map(str, incomplete)), code="page_map_incomplete")
    try:
        check_ref_prefix(db, paper)
    except Refused as exc:
        raise Conflict(str(exc), code=exc.code) from None
    settings = get_settings()
    if cost_since(db, utcnow() - DAY) >= settings.site_daily_cost_usd:
        raise TooManyRequests("Extraction is paused for today: the site's daily spending limit is reached. "
                              "Saved results are kept; start again tomorrow.", code="daily_limit_reached")
    forced = sorted(set(questions or []))
    plan = estimate(db, paper, forced)
    if plan["would_replace"] and not confirm_replace:
        listed = ", ".join(f"Question {n}" for n in plan["would_replace"])
        raise Conflict(f"Extracting again may replace your corrections to {listed}. Confirm to continue.",
                       code="confirmation_required")
    if forced:
        request_reextract(db, paper_id, forced)  # once, here: the job's retries don't clear them again
    paper.status = "extracting"
    job = queue.enqueue(db, "extract_paper", {"paper_id": paper_id})
    db.commit()
    return {"paper_id": paper_id, "job_id": job.id, "status": paper.status, "estimate": plan}


# --- the extraction check --------------------------------------------------------------------------

def extraction_problems(db: Session, paper: Paper) -> list[str]:
    """Publishing needs every request current and done: none failed, stale, not found or missing."""
    page_map = _map_json(paper)
    problems = [f"question {n}: select its question and scheme pages" for n in _incomplete(page_map)]
    runs = _runs(db, paper.id)
    advice = {"missing": "not extracted yet", "stale": "page selection changed: extract again",
              "failed": "extraction failed: extract again", "not_found": "not found on the selected pages"}
    for n in QUESTIONS:
        if n in _incomplete(page_map):
            continue
        for kind in KINDS:
            state = _state(runs.get((kind, n)), page_map[str(n)][f"{kind}_pages"])
            if state != "done":
                problems.append(f"question {n} {kind}: {advice[state]}")
    return problems


def _printed_texts(runs: dict, page_map: dict, number: int) -> dict[tuple[str, str], str]:
    """(sub-question label, point code) → printed wording, by assembling the saved results again
    in memory (no writes)."""
    question, scheme = runs.get(("question", number)), runs.get(("scheme", number))
    if question is None or scheme is None or question.status != "done" or scheme.status != "done":
        return {}
    assembled = assemble_question(number, QuestionExtract.model_validate(question.result),
                                  SchemeExtract.model_validate(scheme.result), page_map[str(number)])
    return {(sub["label"], p["id"]): p["printed_text"]
            for sub in assembled["sub_questions"] for p in sub["points"]}


def _run_out(run: ExtractionRun | None, pages: list[int]) -> dict:
    state = _state(run, pages)
    if run is None:
        return {"state": state, "error": None, "model": None, "result": None}
    return {"state": state, "error": run.error, "model": run.model or None, "result": run.result}


def _point_out(point: SchemePoint, printed: str | None) -> dict:
    return {"id": point.id, "code": point.code, "position": point.position, "text": point.text,
            "alternatives": point.alternatives or [], "mandatory_terms": point.mandatory_terms or [],
            "pair": point.pair, "printed_text": printed}


def _sub_out(db: Session, sub: SubQuestion, printed: dict) -> dict:
    points = db.scalars(select(SchemePoint).where(SchemePoint.sub_question_id == sub.id)
                        .order_by(SchemePoint.position, SchemePoint.id))
    return {"id": sub.id, "ref": sub.ref, "label": sub.label, "position": sub.position, "prompt": sub.prompt,
            "marks": sub.marks, "task": sub.task, "answer_type": sub.answer_type,
            "scheme_kind": sub.scheme_kind,
            "rule": {"type": sub.rule_type, "n": sub.rule_n if sub.rule_type == "any_n" else None},
            "notes": sub.notes or [], "extraction_warnings": sub.extraction_warnings or [],
            "points": [_point_out(p, printed.get((sub.label, p.code))) for p in points]}


def review(db: Session, paper_id: int) -> dict:
    paper = _paper(db, paper_id)
    page_map = _map_json(paper)
    runs = _runs(db, paper_id)
    questions = {q.number: q for q in db.scalars(select(Question).where(Question.paper_id == paper_id))}
    out = []
    for n in QUESTIONS:
        row = page_map[str(n)]
        question = questions.get(n)
        subs = [] if question is None else list(db.scalars(
            select(SubQuestion).where(SubQuestion.question_id == question.id)
            .order_by(SubQuestion.position, SubQuestion.id)))
        printed = _printed_texts(runs, page_map, n) if subs else {}
        out.append({
            "number": n, "id": question.id if question else None, "stem": question.stem if question else None,
            "diagram_description": question.diagram_description if question else None,
            "question_pages": row["question_pages"], "scheme_pages": row["scheme_pages"],
            "question_run": _run_out(runs.get(("question", n)), row["question_pages"]),
            "scheme_run": _run_out(runs.get(("scheme", n)), row["scheme_pages"]),
            "sub_questions": [_sub_out(db, s, printed) for s in subs],
        })
    frozen = paper.status in FROZEN
    return {
        "paper": paper_out(db, paper), "page_map": page_map, "incomplete": _incomplete(page_map),
        "estimate": None if frozen else estimate(db, paper),
        "problems": [] if frozen else extraction_problems(db, paper) + publish_problems(db, paper_id),
        "warnings": paper_warnings(db, paper_id) if questions else [],
        "questions": out,
    }


# --- corrections (draft only) ----------------------------------------------------------------------

def _editable(db: Session, paper_id: int) -> Paper:
    """Lock the paper; refuse unless its draft may change (never published, no job running)."""
    paper = _paper(db, paper_id, lock=True)
    if paper.status in FROZEN or paper.published_at is not None:
        raise Conflict(f"This paper is {LABELS[paper.status]}; its content can't change.",
                       code="not_editable")
    if paper.status not in EDITABLE or queue.open_job(db, "extract_paper", "paper_id", paper_id):
        raise Conflict("Extraction is running for this paper. Wait for it to finish.", code="not_editable")
    return paper


def _question_of(db: Session, question_id: int) -> Question:
    question = db.get(Question, question_id)
    if question is None:
        raise NotFound("This question was not found.")
    _editable(db, question.paper_id)
    return question


def _sub_of(db: Session, sub_question_id: int) -> tuple[SubQuestion, int]:
    sub = db.get(SubQuestion, sub_question_id)
    if sub is None:
        raise NotFound("This sub-question was not found.")
    paper_id = db.scalar(select(Question.paper_id).where(Question.id == sub.question_id))
    _editable(db, paper_id)
    return sub, paper_id


def _point_of(db: Session, point_id: int) -> tuple[SchemePoint, SubQuestion]:
    point = db.get(SchemePoint, point_id)
    if point is None:
        raise NotFound("This scheme point was not found.")
    sub, _ = _sub_of(db, point.sub_question_id)
    return point, sub


def _codes(db: Session, sub_question_id: int) -> set[str]:
    return set(db.scalars(select(SchemePoint.code).where(SchemePoint.sub_question_id == sub_question_id)))


def correct_question(db: Session, question_id: int, changes: dict) -> dict:
    question = _question_of(db, question_id)
    for field in ("stem", "diagram_description"):
        if field in changes:
            if field == "stem" and changes[field] is None:
                raise Unprocessable("The question text can't be empty.", code="invalid_request")
            setattr(question, field, changes[field])
    db.commit()
    return {"id": question.id, "number": question.number, "stem": question.stem,
            "diagram_description": question.diagram_description}


def correct_sub_question(db: Session, sub_question_id: int, changes: dict) -> dict:
    sub, _ = _sub_of(db, sub_question_id)
    if any(changes.get(f, "") is None for f in ("prompt", "marks", "task", "answer_type", "scheme_kind",
                                                  "rule", "notes")):
        raise Unprocessable("A field can't be set to null.", code="invalid_request")
    if "notes" in changes:  # nested fields left out of the request are absent here (exclude_unset)
        changes["notes"] = [{"kind": n["kind"], "text": n["text"], "point_id": n.get("point_id")}
                            for n in changes["notes"]]
        codes = _codes(db, sub.id)
        unknown = sorted({n["point_id"] for n in changes["notes"] if n["point_id"] is not None} - codes)
        if unknown:
            raise Unprocessable(f"A note names a point this sub-question doesn't have: {', '.join(unknown)}",
                                code="invalid_request")
        sub.notes = changes["notes"]
    if "rule" in changes:
        sub.rule_type, sub.rule_n = changes["rule"]["type"], changes["rule"].get("n")
    for field in ("prompt", "marks", "task", "answer_type", "scheme_kind"):
        if field in changes:
            setattr(sub, field, changes[field])
    db.commit()
    return _sub_out(db, sub, {})


def delete_sub_question(db: Session, sub_question_id: int) -> None:
    sub, _ = _sub_of(db, sub_question_id)
    if db.scalar(select(exists().where(Answer.sub_question_id == sub.id))):
        raise Conflict("Students have answered this sub-question; it can't be deleted.", code="in_use")
    db.execute(delete(SchemePoint).where(SchemePoint.sub_question_id == sub.id))
    db.delete(sub)
    db.commit()


def _check_pair(pair: str | None, own: str, codes: set[str]) -> None:
    if pair is not None and (pair == own or pair not in codes):
        raise Unprocessable(f"{own} can only pair with another point of this sub-question, not {pair}.",
                            code="invalid_request")


def add_point(db: Session, sub_question_id: int, values: dict) -> dict:
    sub, _ = _sub_of(db, sub_question_id)
    codes = _codes(db, sub.id)
    if values["code"] in codes:
        raise Conflict(f"This sub-question already has a point {values['code']}.", code="duplicate_code")
    _check_pair(values["pair"], values["code"], codes)
    position = (db.scalar(select(func.max(SchemePoint.position)).where(SchemePoint.sub_question_id == sub.id))
                or 0) + 1
    point = SchemePoint(sub_question_id=sub.id, position=position, **values)
    db.add(point)
    db.commit()
    return _point_out(point, None)


def correct_point(db: Session, point_id: int, changes: dict) -> dict:
    point, sub = _point_of(db, point_id)
    if any(changes.get(f, "") is None for f in ("code", "text", "alternatives", "mandatory_terms")):
        raise Unprocessable("A field can't be set to null.", code="invalid_request")
    codes = _codes(db, sub.id)
    old, new = point.code, changes.get("code", point.code)
    if new != old:
        if new in codes:
            raise Conflict(f"This sub-question already has a point {new}.", code="duplicate_code")
        for other in db.scalars(select(SchemePoint).where(SchemePoint.sub_question_id == sub.id,
                                                          SchemePoint.pair == old)):
            other.pair = new
        sub.notes = [{**n, "point_id": new if n.get("point_id") == old else n.get("point_id")}
                     for n in sub.notes or []]
        codes = (codes - {old}) | {new}
        point.code = new
    if "pair" in changes:
        _check_pair(changes["pair"], new, codes)
        point.pair = changes["pair"]
    for field in ("text", "alternatives", "mandatory_terms"):
        if field in changes:
            setattr(point, field, changes[field])
    db.commit()
    return _point_out(point, None)


def delete_point(db: Session, point_id: int) -> None:
    point, sub = _point_of(db, point_id)
    named = db.scalar(select(exists().where(SchemePoint.sub_question_id == sub.id,
                                            SchemePoint.pair == point.code)))
    if named or any(n.get("point_id") == point.code for n in sub.notes or []):
        raise Conflict(f"A pair or note still names {point.code}; change it first.", code="in_use")
    if db.scalar(select(exists().where(PointVerdict.scheme_point_id == point.id))):
        raise Conflict("Answers were marked against this point; it can't be deleted.", code="in_use")
    db.delete(point)
    db.commit()


# --- publish / unpublish ---------------------------------------------------------------------------

def publish(db: Session, paper_id: int) -> dict:
    paper = _paper(db, paper_id, lock=True)
    if paper.status == "unpublished":
        paper.status = "published"  # its rows were frozen when it was first published
    elif paper.status == "needs_check" and not queue.open_job(db, "extract_paper", "paper_id", paper_id):
        problems = extraction_problems(db, paper) + publish_problems(db, paper_id)
        if problems:
            db.rollback()
            more = " (see the extraction check for the rest)." if len(problems) > 1 else "."
            raise Unprocessable(f"{len(problems)} problem{'s' if len(problems) != 1 else ''} block "
                                f"publishing: {problems[0]}{more}", code="publish_blocked")
        paper.status, paper.published_at = "published", utcnow()
    elif paper.status != "published":
        db.rollback()
        raise Conflict(f"This paper is {LABELS[paper.status]}; only a checked paper can be published.",
                       code="not_ready")
    db.commit()
    return paper_out(db, paper)


def unpublish(db: Session, paper_id: int) -> dict:
    """Hide the paper from the library; answers, verdicts and reviews stay."""
    paper = _paper(db, paper_id, lock=True)
    if paper.status == "published":
        paper.status = "unpublished"
    elif paper.status != "unpublished":
        db.rollback()
        raise Conflict(f"This paper is {LABELS[paper.status]}, not published.", code="not_published")
    db.commit()
    return paper_out(db, paper)
