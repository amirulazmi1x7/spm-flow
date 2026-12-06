"""Practice logic: attempts, autosave with answer versions, and building the student's view.

Every write that touches an attempt's answers first locks the attempt row
(`repository.owned_attempt(..., lock=True)`), so two requests on the same attempt
run one after the other. With MySQL at READ COMMITTED (core/db.py), the second
request then sees what the first committed. See docs/plans/practice-marking-flow.md.
"""

from collections import defaultdict

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError, Conflict, TooManyRequests, Unprocessable
from app.core.schemas import PaperRef, TextbookPageRef
from app.jobs import queue
from app.llm.usage import DAY, site_spend_reached
from app.models import Answer, Attempt, Paper, SubQuestion
from app.models.base import utcnow
from app.practice import repository as repo
from app.practice.schemas import (
    AnswerOut,
    AnswerResult,
    AnswerVersionRef,
    AttemptDetail,
    AttemptOut,
    AttemptProgress,
    AttemptStatus,
    MarkQueued,
    MarkWrittenResponse,
    PointExplanation,
    PointResult,
    ReviewBadge,
    SchemePointReveal,
    SubQuestionStatus,
    TextbookPassage,
)

FAILURE_MESSAGE = "Marking is unavailable right now. Your answer is saved; try again in a few minutes."
MARK_JOB = "mark_answer"
MARK_PRIORITY = 10  # marking outranks extraction
NO_EXPLANATION = "No explanation has been prepared for this point yet."
SEE_RELATED_PAGES = " See the related textbook pages."  # right of it on desktop, below on a phone

# --- attempts ---------------------------------------------------------------------------------

def start_attempt(db: Session, student_id: int, paper_id: int, *, start_fresh: bool) -> AttemptDetail:
    """Continue the active attempt (or start one); `start_fresh` closes the active one first."""
    repo.published_paper(db, paper_id)
    active = repo.active_attempt(db, student_id, paper_id)
    if active is not None and not start_fresh:
        return attempt_detail(db, active)
    if active is not None:
        active.status = "closed"
        active.closed_at = utcnow()
        db.flush()
    attempt = Attempt(student_id=student_id, paper_id=paper_id)
    db.add(attempt)
    try:
        db.commit()
    except IntegrityError:
        # Another request made the active attempt first (one active attempt per paper).
        db.rollback()
        if start_fresh:
            raise Conflict("This paper was just restarted. Reload to continue.",
                           code="attempt_conflict") from None
        winner = repo.active_attempt(db, student_id, paper_id)
        if winner is None:
            raise
        return attempt_detail(db, winner)
    return attempt_detail(db, attempt)


def list_attempts(db: Session, student_id: int) -> list[AttemptOut]:
    return [_attempt_out(db, a) for a in repo.student_attempts(db, student_id)]


def get_attempt(db: Session, student_id: int, attempt_id: int) -> AttemptDetail:
    return attempt_detail(db, repo.owned_attempt(db, attempt_id, student_id))


# --- autosave ---------------------------------------------------------------------------------

def save_answer(db: Session, student_id: int, attempt_id: int, sub_question_id: int, body: str) -> AnswerOut:
    """Update the draft; after marking (or a failed marking) start version n + 1.

    Same text as the latest version: nothing changes. While it is queued or being marked: 409.
    """
    attempt = writable_attempt(db, student_id, attempt_id)
    repo.sub_question_in_paper(db, attempt.paper_id, sub_question_id)
    latest = repo.latest_answer(db, attempt.id, sub_question_id)
    if latest is None:
        db.add(Answer(attempt_id=attempt.id, sub_question_id=sub_question_id, version=1, body=body))
    elif latest.body == body:
        pass
    elif latest.marking_status == "draft":
        latest.body = body
    elif latest.marking_status in ("queued", "marking"):
        raise Conflict("This answer is being marked. You can edit it when the marking finishes.",
                       code="being_marked")
    else:  # marked or failed: a rewrite
        db.add(Answer(attempt_id=attempt.id, sub_question_id=sub_question_id, version=latest.version + 1,
                      body=body))
    db.commit()
    return answer_out(repo.answer_versions(db, attempt.id)[sub_question_id])


def writable_attempt(db: Session, student_id: int, attempt_id: int) -> Attempt:
    """The student's attempt, locked for this transaction; 409 if it was closed by "Start fresh"."""
    attempt = repo.owned_attempt(db, attempt_id, student_id, lock=True)
    if attempt.status != "active":
        raise Conflict("This attempt was closed when you started the paper again.", code="attempt_closed")
    return attempt


# --- marking requests ---------------------------------------------------------------------------

class MarkingAllowance:
    """The student's daily marking allowance and the site's spending ceiling
    (docs/plans/marking-limits.md). Read once per request, after the attempt row is locked."""

    def __init__(self, db: Session, student_id: int):
        settings = get_settings()
        self.limit = settings.marking_daily_per_student
        self.used = repo.marking_requests_since(db, student_id, utcnow() - DAY)
        self.site_paused = site_spend_reached(db, settings.site_daily_cost_usd)

    def take(self) -> None:
        """Use one slot for a new marking job, or refuse with 429 `daily_limit_reached`."""
        if self.site_paused:
            raise TooManyRequests("Marking is paused for today. Your answer is saved; try again tomorrow.",
                                  code="daily_limit_reached")
        if self.used >= self.limit:
            raise TooManyRequests(f"You've reached today's marking limit ({self.limit} answers). Your answer "
                                  "is saved; try again tomorrow.", code="daily_limit_reached")
        self.used += 1


def request_marking(db: Session, student_id: int, attempt_id: int, sub_question_id: int) -> MarkQueued:
    """Queue the latest version for marking; while it is queued or marking, return its job."""
    attempt = writable_attempt(db, student_id, attempt_id)
    sub = repo.sub_question_in_paper(db, attempt.paper_id, sub_question_id)
    queued, _ = _queue_marking(db, attempt, sub, MarkingAllowance(db, student_id))
    db.commit()
    return queued


def mark_written(db: Session, student_id: int, attempt_id: int) -> MarkWrittenResponse:
    """Queue every answered, unmarked text sub-question; skip the rest. Returns the new jobs only.

    Stops at the daily allowance or the site ceiling; 429 only if it could queue none of them.
    """
    attempt = writable_attempt(db, student_id, attempt_id)
    allowance = MarkingAllowance(db, student_id)
    created, refused = [], None
    for sub in repo.paper_sub_questions(db, attempt.paper_id):
        try:
            queued, new = _queue_marking(db, attempt, sub, allowance)
        except TooManyRequests as exc:  # nothing more can be queued today
            refused = exc
            break
        except AppError:  # blank, not text, or already marked
            continue
        if new:
            created.append(queued)
    if refused is not None and not created:
        raise refused
    db.commit()
    return MarkWrittenResponse(queued=created)


def _queue_marking(db: Session, attempt: Attempt, sub: SubQuestion,
                   allowance: MarkingAllowance) -> tuple[MarkQueued, bool]:
    """The answer and its job change in the caller's transaction. Returns (job, created now).
    Only a new job uses the allowance; an open one is returned as it is."""
    if sub.answer_type != "text":
        raise Unprocessable("Only written answers are marked by the app.", code="not_markable")
    answer = repo.latest_answer(db, attempt.id, sub.id)
    if answer is None or not answer.body.strip():
        raise Unprocessable("Write an answer before marking it.", code="empty_answer")
    if answer.marking_status in ("queued", "marking"):
        job = queue.open_job(db, MARK_JOB, "answer_id", answer.id)
        if job is not None:
            return MarkQueued(job_id=job.id, answer_id=answer.id, sub_question_id=sub.id,
                              marking_status="queued"), False
        # The worker finished (marked or failed) between reading the answer and looking up its
        # job: decide on the answer as it is now.
        db.refresh(answer)
    if answer.marking_status == "marked":
        raise Conflict("This answer is already marked. Edit it to write a new version.",
                       code="already_marked")
    if answer.marking_status in ("queued", "marking"):  # no open job: shouldn't happen
        raise Conflict("This answer is being marked.", code="being_marked")
    # draft, or failed: mark this version (again)
    allowance.take()
    answer.marking_status = "queued"
    job = queue.enqueue(db, MARK_JOB, {"answer_id": answer.id}, priority=MARK_PRIORITY)
    return MarkQueued(job_id=job.id, answer_id=answer.id, sub_question_id=sub.id,
                      marking_status="queued"), True


# --- status and results ---------------------------------------------------------------------------

def attempt_status(db: Session, student_id: int, attempt_id: int) -> AttemptStatus:
    """Every sub-question of the paper with its latest version, for polling while marking."""
    attempt = repo.owned_attempt(db, attempt_id, student_id)
    versions = repo.answer_versions(db, attempt.id)
    rows = []
    for sub in repo.paper_sub_questions(db, attempt.paper_id):
        latest = versions[sub.id][-1] if sub.id in versions else None
        rows.append(SubQuestionStatus(
            sub_question_id=sub.id,
            answer_id=latest.id if latest else None,
            version=latest.version if latest else None,
            marking_status=latest.marking_status if latest else None,
            marks_awarded=latest.marks_awarded if latest else None,
            failure_message=FAILURE_MESSAGE if latest and latest.marking_status == "failed" else None,
        ))
    return AttemptStatus(attempt_id=attempt.id, sub_questions=rows,
                         still_marking=any(r.marking_status in ("queued", "marking") for r in rows))


def answer_result(db: Session, user_id: int, role: str, answer_id: int) -> AnswerResult:
    """Verdicts per scheme point. The scheme wording is shown for hit and close; a miss gets its hint.

    Every point lists its related textbook pages (the top `scheme_point_pages` links, which the
    marker also sees): found by search at ingestion, not checked to support the point.
    """
    answer, attempt = repo.readable_answer(db, answer_id, user_id, role)
    sub = db.get_one(SubQuestion, answer.sub_question_id)
    rows = repo.verdicts_with_points(db, answer.id)
    pages = textbook_pages(db, [point.id for _, point, _ in rows])
    points = []
    for verdict, point, review in rows:
        shown = verdict.verdict in ("hit", "close")
        point_pages = pages.get(point.id, [])
        points.append(PointResult(
            verdict_id=verdict.id, code=point.code, verdict=verdict.verdict, issue=verdict.issue,
            quote=verdict.quote, reason=verdict.reason, intended_term=verdict.intended_term,
            note=verdict.note, awarded=verdict.awarded,
            counted=verdict.awarded or (review is not None and review.status == "awarded"),
            expected=point.text if shown else None,
            hint=None if shown else miss_hint(point.hint, point_pages),
            textbook_pages=point_pages,
            review=None if review is None else ReviewBadge(
                review_request_id=review.id, status=review.status, teacher_comment=review.teacher_comment,
                decided_at=review.decided_at),
        ))
    return AnswerResult(
        answer_id=answer.id, attempt_id=attempt.id, sub_question_id=sub.id, version=answer.version,
        body=answer.body, marking_status=answer.marking_status, marks=sub.marks or 0,
        marks_awarded=answer.marks_awarded, scheme_kind=sub.scheme_kind, rule_type=sub.rule_type,
        rule_n=sub.rule_n, points=points,
    )


def textbook_pages(db: Session, point_ids: list[int]) -> dict[int, list[TextbookPageRef]]:
    """Each point's related pages: best link first, then page order, each page once."""
    pages: dict[int, list[TextbookPageRef]] = defaultdict(list)
    seen: dict[int, set[tuple[int, int]]] = defaultdict(set)
    for point_id, form, page in repo.linked_pages(db, point_ids):
        if (form, page) not in seen[point_id]:
            seen[point_id].add((form, page))
            pages[point_id].append(TextbookPageRef(form=form, printed_page=page))  # type: ignore[arg-type]
    return pages


def miss_hint(prepared: str | None, pages: list[TextbookPageRef]) -> str | None:
    """The prepared hint; without one, a pointer to the first related page (never the scheme text);
    without a page, None (the student can still reveal the scheme point)."""
    if prepared and prepared.strip():
        return prepared
    if pages:
        return f"Read Form {pages[0].form}, page {pages[0].printed_page} of your textbook, then try again."
    return None


# --- feedback on one point ------------------------------------------------------------------------

def reveal_scheme_point(db: Session, student_id: int, verdict_id: int) -> SchemePointReveal:
    """The full scheme point of the student's own verdict (after the hint). No model call."""
    verdict, point = repo.owned_verdict(db, verdict_id, student_id)
    return SchemePointReveal(verdict_id=verdict.id, code=point.code, text=point.text,
                             alternatives=list(point.alternatives or []))


def point_explanation(db: Session, student_id: int, verdict_id: int) -> PointExplanation:
    """The explanation prepared at ingestion and the point's related passages. No model call.

    A prepared explanation is shown as it is, including one that only restates the point (no
    supporting passage was found for it). Only a point with no explanation gets the fallback.
    """
    verdict, point = repo.owned_verdict(db, verdict_id, student_id)
    passages = [TextbookPassage(chunk_id=chunk.id, form=chunk.form, printed_page=page,  # type: ignore[arg-type]
                                chapter_title=chapter_title or f"Chapter {chunk.chapter}",
                                section_code=chunk.section_code, text=chunk.content)
                for chunk, page, chapter_title in repo.linked_chunks(db, point.id)]
    explanation = point.explanation
    if not (explanation and explanation.strip()):
        explanation = NO_EXPLANATION + (SEE_RELATED_PAGES if passages else "")
    return PointExplanation(verdict_id=verdict.id, code=point.code, explanation=explanation,
                            passages=passages)


# --- the student's view -----------------------------------------------------------------------

def attempt_detail(db: Session, attempt: Attempt) -> AttemptDetail:
    versions = repo.answer_versions(db, attempt.id)
    out = _attempt_out(db, attempt, versions)
    return AttemptDetail(**out.model_dump(), answers=[answer_out(v) for v in versions.values()])


def answer_out(versions: list[Answer]) -> AnswerOut:
    """The latest version, with references to the earlier ones."""
    latest = versions[-1]
    return AnswerOut(
        answer_id=latest.id, sub_question_id=latest.sub_question_id, version=latest.version,
        body=latest.body, marking_status=latest.marking_status, marks_awarded=latest.marks_awarded,
        updated_at=latest.updated_at, marked_at=latest.marked_at,
        earlier_versions=[AnswerVersionRef(answer_id=v.id, version=v.version, marks_awarded=v.marks_awarded,
                                           marked_at=v.marked_at) for v in versions[:-1]],
    )


def _attempt_out(db: Session, attempt: Attempt,
                 versions: dict[int, list[Answer]] | None = None) -> AttemptOut:
    if versions is None:
        versions = repo.answer_versions(db, attempt.id)
    paper = db.get_one(Paper, attempt.paper_id)
    return AttemptOut(
        id=attempt.id,
        paper=PaperRef(id=paper.id, source=paper.source, year=paper.year, paper_code=paper.paper_code,
                       section=paper.section),
        status=attempt.status, created_at=attempt.created_at, closed_at=attempt.closed_at,
        progress=_progress(repo.paper_sub_questions(db, paper.id), versions),
    )


def _progress(subs: list[SubQuestion], versions: dict[int, list[Answer]]) -> AttemptProgress:
    markable = [s for s in subs if s.answer_type == "text"]
    latest = {sid: v[-1] for sid, v in versions.items()}
    marked = [s for s in markable if s.id in latest and latest[s.id].marking_status == "marked"]
    return AttemptProgress(
        answered=sum(1 for a in latest.values() if a.body.strip()),
        marked=len(marked),
        markable=len(markable),
        marks_awarded=sum(latest[s.id].marks_awarded or 0 for s in marked),
        marks_marked=sum(s.marks or 0 for s in marked),
        marks_markable=sum(s.marks or 0 for s in markable),
    )
