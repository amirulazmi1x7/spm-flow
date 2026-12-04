"""Review requests: rules for students asking for a review. (Teacher decisions: next commit.)"""

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.deps import CurrentUser
from app.core.errors import Conflict, NotFound
from app.core.schemas import PaperRef
from app.models import ReviewRequest
from app.reviews import repository as repo
from app.reviews.schemas import ReviewedPoint, ReviewRequestOut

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
