"""Review requests: rules for students asking for a review and teachers deciding one.

A teacher's award never changes the AI's verdict (`point_verdicts`): it lives on the review
request, and the answer's `marks_awarded` is recounted with it. The AI verdict stays as it was,
for the evaluation.
"""

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.deps import CurrentUser
from app.core.errors import Conflict, NotFound
from app.core.schemas import PaperRef, TopicOut
from app.models import AcceptedWording, Answer, ReviewRequest, SubQuestion
from app.models.base import utcnow
from app.reviews import repository as repo
from app.reviews.schemas import (
    DecisionRequest,
    ReviewDetail,
    ReviewedPoint,
    ReviewPassage,
    ReviewPoint,
    ReviewQueueItem,
    ReviewRequestOut,
    ReviewSubQuestion,
)

# --- student -----------------------------------------------------------------------


def create_request(db: Session, user: CurrentUser, verdict_id: int, reason: str) -> ReviewRequestOut:
    found = repo.verdict_with_owner(db, verdict_id)
    if found is None or found[1] != user.id:  # someone else's verdict looks the same as a missing one
        raise NotFound("This point was not found.")
    verdict = found[0]
    if verdict.awarded:
        raise Conflict("You already have this point.", code="already_awarded")
    already = Conflict("You already asked a teacher to review this point.", code="already_requested")
    if repo.request_for_verdict(db, verdict_id) is not None:
        raise already

    request = ReviewRequest(point_verdict_id=verdict_id, student_id=user.id, reason=reason.strip(),
                            status="waiting")
    db.add(request)
    try:
        db.commit()
    except IntegrityError:  # two requests for the same point at the same moment
        db.rollback()
        raise already from None
    row = repo.review_row(db, request.id)
    assert row is not None  # noqa: S101 - just created
    return _request_out(row)


def my_requests(db: Session, user: CurrentUser) -> list[ReviewRequestOut]:
    return [_request_out(row) for row in repo.student_review_rows(db, user.id)]


# --- teacher -----------------------------------------------------------------------


def queue(db: Session, status: str | None) -> list[ReviewQueueItem]:
    return [ReviewQueueItem(**_queue_fields(db, row)) for row in repo.queue_rows(db, status)]


def detail(db: Session, request_id: int) -> ReviewDetail:
    row = repo.review_row(db, request_id)
    if row is None:
        raise NotFound("This review request was not found.")
    return _detail(db, row)


def decide(db: Session, teacher: CurrentUser, request_id: int, body: DecisionRequest) -> ReviewDetail:
    row = repo.review_row(db, request_id)
    if row is None:
        raise NotFound("This review request was not found.")
    request, verdict, point, answer, sub, _question, _paper = row
    if request.status != "waiting":
        raise Conflict("This request has already been decided.", code="already_decided")

    request.status = "awarded" if body.decision == "award" else "kept"
    request.teacher_id = teacher.id
    request.teacher_comment = body.comment.strip()
    request.decided_at = utcnow()
    if body.suggested_wording is not None:
        db.add(AcceptedWording(scheme_point_id=point.id, wording=body.suggested_wording.strip(),
                               status="pending", suggested_by=teacher.id, review_request_id=request.id))
    db.flush()
    if request.status == "awarded":
        answer.marks_awarded = recount_marks(db, answer, sub)
    db.commit()
    return _detail(db, row)


def recount_marks(db: Session, answer: Answer, sub: SubQuestion) -> int:
    """The answer's marks, counting points the AI awarded plus points a teacher awarded on review."""
    teacher_awarded = repo.awarded_review_verdict_ids(db, answer.id)
    counted = [verdict is not None and (verdict.awarded or verdict.id in teacher_awarded)
               for _point, verdict in repo.points_with_verdicts(db, answer)]
    return _count_marks(counted, rule_type=sub.rule_type, rule_n=sub.rule_n, marks=sub.marks)


def _count_marks(awarded: list[bool], *, rule_type: str, rule_n: int | None, marks: int | None) -> int:
    """Same rule as `count_marks` in marking/rules.py (Khayyum, on `skeleton/demo-seed`, not on main yet).

    TODO(hazim): import `app.marking.rules.count_marks` instead once that branch is merged,
    so marking and reviews can never count differently.
    """
    total = sum(1 for a in awarded if a)
    if rule_type == "any_n" and rule_n is not None:
        total = min(total, rule_n)
    if marks is not None:
        total = min(total, marks)
    return total


# --- shapes ------------------------------------------------------------------------


def _reviewed_point(row: repo.ReviewRow) -> ReviewedPoint:
    _request, _verdict, point, answer, sub, question, paper = row
    return ReviewedPoint(
        answer_id=answer.id,
        paper=PaperRef(id=paper.id, source=paper.source, year=paper.year, paper_code=paper.paper_code,
                       section=paper.section),
        question_number=question.number, sub_question_label=sub.label, code=point.code)


def _request_out(row: repo.ReviewRow) -> ReviewRequestOut:
    request, verdict = row[0], row[1]
    return ReviewRequestOut(id=request.id, verdict_id=verdict.id, point=_reviewed_point(row),
                            reason=request.reason, status=request.status,  # type: ignore[arg-type]
                            teacher_comment=request.teacher_comment, created_at=request.created_at,
                            decided_at=request.decided_at)


def _queue_fields(db: Session, row: repo.ReviewRow) -> dict:
    request, verdict, _point, _answer, sub, _question, _paper = row
    topic = repo.topic(db, sub.topic_id)
    return {
        "id": request.id, "verdict_id": verdict.id, "point": _reviewed_point(row),
        "topic": None if topic is None else TopicOut(
            form=topic.form, chapter=topic.chapter, chapter_title=topic.chapter_title,  # type: ignore[arg-type]
            section_code=topic.section_code, title=topic.title),
        "ai_verdict": verdict.verdict, "ai_awarded": verdict.awarded, "reason": request.reason,
        "status": request.status, "created_at": request.created_at, "decided_at": request.decided_at,
    }


def _detail(db: Session, row: repo.ReviewRow) -> ReviewDetail:
    request, verdict, point, answer, sub, _question, _paper = row
    teacher_awarded = repo.awarded_review_verdict_ids(db, answer.id)
    points = [
        ReviewPoint(
            code=p.code, text=p.text,
            verdict=None if v is None else v.verdict,  # type: ignore[arg-type]
            issue=None if v is None else v.issue, quote=None if v is None else v.quote,
            reason=None if v is None else v.reason, awarded=v is not None and v.awarded,
            counted=v is not None and (v.awarded or v.id in teacher_awarded),
            is_reviewed_point=p.id == point.id)
        for p, v in repo.points_with_verdicts(db, answer)
    ]
    return ReviewDetail(
        **_queue_fields(db, row),
        sub_question=ReviewSubQuestion(prompt=sub.prompt, marks=sub.marks,
                                       rule_type=sub.rule_type, rule_n=sub.rule_n),  # type: ignore[arg-type]
        answer_body=answer.body, answer_marks_awarded=answer.marks_awarded, points=points,
        passages=[ReviewPassage(chunk_id=c.id, form=c.form, page_start=c.page_start,  # type: ignore[arg-type]
                                page_end=c.page_end, content=c.content)
                  for c in repo.passages(db, point.id)],
        teacher_comment=request.teacher_comment,
    )
