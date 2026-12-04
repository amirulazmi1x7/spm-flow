"""Database queries for reviews. No rules here: those live in service.py."""

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.models import (
    Answer,
    Attempt,
    Paper,
    PointVerdict,
    Question,
    ReviewRequest,
    SchemePoint,
    SubQuestion,
)

# One review request with everything needed to describe its point.
type ReviewRow = tuple[ReviewRequest, PointVerdict, SchemePoint, Answer, SubQuestion, Question, Paper]


def _review_rows() -> Select:
    return (
        select(ReviewRequest, PointVerdict, SchemePoint, Answer, SubQuestion, Question, Paper)
        .join(PointVerdict, PointVerdict.id == ReviewRequest.point_verdict_id)
        .join(SchemePoint, SchemePoint.id == PointVerdict.scheme_point_id)
        .join(Answer, Answer.id == PointVerdict.answer_id)
        .join(SubQuestion, SubQuestion.id == Answer.sub_question_id)
        .join(Question, Question.id == SubQuestion.question_id)
        .join(Paper, Paper.id == Question.paper_id)
    )


def verdict_with_owner(db: Session, verdict_id: int) -> tuple[PointVerdict, int] | None:
    """The verdict and the id of the student whose answer it is."""
    row = db.execute(
        select(PointVerdict, Attempt.student_id)
        .join(Answer, Answer.id == PointVerdict.answer_id)
        .join(Attempt, Attempt.id == Answer.attempt_id)
        .where(PointVerdict.id == verdict_id)
    ).one_or_none()
    return None if row is None else (row[0], row[1])


def request_for_verdict(db: Session, verdict_id: int) -> ReviewRequest | None:
    return db.scalar(select(ReviewRequest).where(ReviewRequest.point_verdict_id == verdict_id))


def review_row(db: Session, request_id: int) -> ReviewRow | None:
    row = db.execute(_review_rows().where(ReviewRequest.id == request_id)).one_or_none()
    return None if row is None else tuple(row)  # type: ignore[return-value]


def student_review_rows(db: Session, student_id: int) -> list[ReviewRow]:
    query = (_review_rows().where(ReviewRequest.student_id == student_id)
             .order_by(ReviewRequest.created_at.desc(), ReviewRequest.id.desc()))
    return [tuple(r) for r in db.execute(query).all()]  # type: ignore[misc]
