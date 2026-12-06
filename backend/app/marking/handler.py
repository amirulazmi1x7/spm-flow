"""The `mark_answer` job: mark one answer version and store its verdicts.

`run` reads the answer, marks it as `marking`, and calls the marker without writing the
result; the worker then commits the returned `apply` together with the job's completion,
so a worker whose lease expired can't store a late result (jobs/queue.py). Running a job
twice is safe: `apply` replaces the version's verdicts.

When the model gateway gives up (`LlmError`, after its own single retry), the handler raises
`GiveUp`, so the job and the answer fail at once and polling stops: a normal attempt makes at
most two model calls. A worker crash is still retried after its lease expires.
"""

from collections.abc import Callable

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.jobs.handlers import Apply, GiveUp, Handler
from app.llm import LlmError
from app.marking.service import MarkingResult, mark_sub_question
from app.models import Answer, Attempt, PointVerdict, SchemePoint
from app.models.base import utcnow

Marker = Callable[..., MarkingResult]  # (db, sub_question_id, answer_text, *, user_id) → result
LEASE_SECONDS = 120  # the slowest real marking: two 30 s calls, plus margin
IN_PROGRESS = ("queued", "marking")


def mark_answer_handler(marker: Marker = mark_sub_question, *, lease_seconds: int = LEASE_SECONDS) -> Handler:
    def run(db: Session, payload: dict) -> Apply:
        answer_id = payload["answer_id"]
        answer = db.get(Answer, answer_id)
        if answer is None or answer.marking_status not in IN_PROGRESS:
            return lambda db: None  # deleted, or already settled by an earlier run
        sub_question_id, body = answer.sub_question_id, answer.body
        student_id = db.scalar(select(Attempt.student_id).where(Attempt.id == answer.attempt_id))
        _set_status(db, answer_id, "marking", ("queued",))
        db.commit()  # nothing may be pending during the model call

        try:
            result = marker(db, sub_question_id, body, user_id=student_id)  # user_id: usage log only
        except LlmError as exc:
            raise GiveUp(exc.code) from None

        def apply(db: Session) -> None:
            _store(db, answer_id, sub_question_id, result)

        return apply

    def on_failed(db: Session, payload: dict) -> None:
        """No attempts left: the student sees "couldn't be marked" and the poll stops."""
        _set_status(db, payload["answer_id"], "failed", IN_PROGRESS)

    return Handler(run=run, on_failed=on_failed, lease_seconds=lease_seconds)


def _set_status(db: Session, answer_id: int, status: str, only_from: tuple[str, ...]) -> None:
    db.execute(update(Answer).where(Answer.id == answer_id, Answer.marking_status.in_(only_from))
               .values(marking_status=status, updated_at=Answer.updated_at)  # not a student edit
               .execution_options(synchronize_session=False))


def _store(db: Session, answer_id: int, sub_question_id: int, result: MarkingResult) -> None:
    point_ids = dict(db.execute(select(SchemePoint.code, SchemePoint.id)
                                .where(SchemePoint.sub_question_id == sub_question_id)).all())
    db.execute(delete(PointVerdict).where(PointVerdict.answer_id == answer_id))
    db.add_all(PointVerdict(answer_id=answer_id, scheme_point_id=point_ids[p.code], verdict=p.verdict,
                            issue=p.issue, quote=p.quote, quote_found=p.quote_found,
                            intended_term=_fit(p.intended_term, 100), awarded=p.awarded,
                            note=_fit(p.note, 255), reason=_fit(p.reason, 300) or "",
                            model=result.model, prompt_version=result.prompt_version)
               for p in result.points)
    db.execute(update(Answer).where(Answer.id == answer_id)
               .values(marking_status="marked", marks_awarded=result.marks_awarded, marked_at=utcnow(),
                       updated_at=Answer.updated_at)
               .execution_options(synchronize_session=False))
    db.flush()


def _fit(text: str | None, limit: int) -> str | None:
    """Cut text to its column (MySQL refuses longer values, which would fail a paid-for result)."""
    if text is None or len(text) <= limit:
        return text
    return text[:limit - 1] + "…"
