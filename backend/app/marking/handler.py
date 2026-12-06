"""The `mark_answer` job: mark one answer version and store its verdicts.

`run` reads the answer, marks it as `marking`, and calls the marker without writing the
result; the worker then commits the returned `apply` together with the job's completion,
so a worker whose lease expired can't store a late result (jobs/queue.py). Running a job
twice is safe: `apply` replaces the version's verdicts.

When the model gateway gives up (`LlmError`, after its own single retry), the handler raises
`GiveUp`, so the job and the answer fail at once and polling stops: a normal attempt makes at
most two model calls. A worker crash is still retried after its lease expires.

**Marking cache** (marking/cache.py, docs/plans/feedback-and-cache.md): `run` loads the marking
context and the marking configuration (prompt version, thinking: marking/config.py) once, computes
the cache key from them and passes the same two to the marker, so the key always describes the
inputs that produced the result. On a hit the source answer's AI
verdicts are copied (no model call); either way `apply` stores the verdicts with their key, and
commits only with the job's completion, so a worker that lost its lease stores neither.

**Site ceiling** (docs/plans/marking-limits.md): before a model call (not before a cache hit) the
day's model spend is checked again, since it may have risen while the job waited; at the ceiling
the job fails at once (`GiveUp("daily_cap")`).
"""

import logging
from collections.abc import Callable

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.jobs.handlers import Apply, GiveUp, Handler
from app.llm import LlmError
from app.llm.usage import site_spend_reached
from app.marking.cache import cached_result, marking_key, selected_model
from app.marking.config import marking_config
from app.marking.service import MarkingResult, load_context, mark_sub_question
from app.models import Answer, Attempt, PointVerdict, SchemePoint
from app.models.base import utcnow

log = logging.getLogger("worker")

Marker = Callable[..., MarkingResult]  # (db, sub_question_id, answer_text, *, user_id, context, config)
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
        settings = get_settings()
        context = load_context(db, sub_question_id, body)  # once: for the key and for the marker
        config = marking_config(settings)  # likewise

        def key_for(model: str) -> str:
            return marking_key(context, config, sub_question_id=sub_question_id, answer_text=body,
                               provider=settings.model_provider, model=model)

        key = key_for(selected_model(settings))
        hit = cached_result(db, key, context, exclude_answer_id=answer_id)
        if hit is None and site_spend_reached(db, settings.site_daily_cost_usd):
            raise GiveUp("daily_cap")  # spend rose while the job waited; a cache hit is still free
        _set_status(db, answer_id, "marking", ("queued",))
        db.commit()  # nothing may be pending during the model call

        if hit is not None:
            result, source_id = hit
            log.info("answer %s: marking cache hit (answer %s)", answer_id, source_id)
        else:
            try:  # user_id: usage log only
                result = marker(db, sub_question_id, body, user_id=student_id, context=context, config=config)
            except LlmError as exc:
                raise GiveUp(exc.code) from None
            key = key_for(result.model)  # the model that actually marked

        def apply(db: Session) -> None:
            _store(db, answer_id, sub_question_id, result, key)

        return apply

    def on_failed(db: Session, payload: dict) -> None:
        """No attempts left: the student sees "couldn't be marked" and the poll stops."""
        _set_status(db, payload["answer_id"], "failed", IN_PROGRESS)

    return Handler(run=run, on_failed=on_failed, lease_seconds=lease_seconds)


def _set_status(db: Session, answer_id: int, status: str, only_from: tuple[str, ...]) -> None:
    db.execute(update(Answer).where(Answer.id == answer_id, Answer.marking_status.in_(only_from))
               .values(marking_status=status, updated_at=Answer.updated_at)  # not a student edit
               .execution_options(synchronize_session=False))


def _store(db: Session, answer_id: int, sub_question_id: int, result: MarkingResult,
           key: str | None = None) -> None:
    """Replace the version's verdicts with `result` and mark it; `key` makes the result reusable."""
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
                       marking_key=key, updated_at=Answer.updated_at)
               .execution_options(synchronize_session=False))
    db.flush()


def _fit(text: str | None, limit: int) -> str | None:
    """Cut text to its column (MySQL refuses longer values, which would fail a paid-for result)."""
    if text is None or len(text) <= limit:
        return text
    return text[:limit - 1] + "…"
