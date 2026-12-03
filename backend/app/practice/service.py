"""Practice logic: attempts, autosave with answer versions, and building the student's view.

Every write that touches an attempt's answers first locks the attempt row
(`repository.owned_attempt(..., lock=True)`), so two requests on the same attempt
run one after the other. With MySQL at READ COMMITTED (core/db.py), the second
request then sees what the first committed. See docs/plans/practice-marking-flow.md.
"""

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import Conflict
from app.core.schemas import PaperRef
from app.models import Answer, Attempt, Paper, SubQuestion
from app.models.base import utcnow
from app.practice import repository as repo
from app.practice.schemas import (
    AnswerOut,
    AnswerVersionRef,
    AttemptDetail,
    AttemptOut,
    AttemptProgress,
)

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
