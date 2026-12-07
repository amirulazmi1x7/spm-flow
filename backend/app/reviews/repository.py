"""Database queries for reviews. No rules here: those live in service.py."""

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.models import (
    AcceptedWording,
    Answer,
    Attempt,
    Paper,
    PointVerdict,
    Question,
    ReviewRequest,
    SchemePoint,
    SchemePointPage,
    SubQuestion,
    TextbookChunk,
    Topic,
    User,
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


def queue_rows(db: Session, status: str | None) -> list[ReviewRow]:
    query = _review_rows()
    if status is not None:
        query = query.where(ReviewRequest.status == status)
    if status == "waiting":  # oldest first: the longest wait is decided first
        query = query.order_by(ReviewRequest.created_at, ReviewRequest.id)
    else:
        query = query.order_by(ReviewRequest.created_at.desc(), ReviewRequest.id.desc())
    return [tuple(r) for r in db.execute(query).all()]  # type: ignore[misc]


def topic(db: Session, topic_id: int | None) -> Topic | None:
    return None if topic_id is None else db.get(Topic, topic_id)


def points_with_verdicts(db: Session, answer: Answer) -> list[tuple[SchemePoint, PointVerdict | None]]:
    """Every scheme point of the answer's sub-question, in scheme order, with its verdict on this answer."""
    rows = db.execute(
        select(SchemePoint, PointVerdict)
        .outerjoin(PointVerdict, (PointVerdict.scheme_point_id == SchemePoint.id)
                   & (PointVerdict.answer_id == answer.id))
        .where(SchemePoint.sub_question_id == answer.sub_question_id)
        .order_by(SchemePoint.position, SchemePoint.id)
    ).all()
    return [(r[0], r[1]) for r in rows]


def awarded_review_verdict_ids(db: Session, answer_id: int) -> set[int]:
    """Verdicts on this answer that a teacher awarded on review."""
    return set(db.scalars(
        select(ReviewRequest.point_verdict_id)
        .join(PointVerdict, PointVerdict.id == ReviewRequest.point_verdict_id)
        .where(PointVerdict.answer_id == answer_id, ReviewRequest.status == "awarded")
    ))


def wording_for_request(db: Session, request_id: int) -> AcceptedWording | None:
    """The wording a teacher suggested when deciding this request (newest, if there were ever two)."""
    return db.scalar(select(AcceptedWording).where(AcceptedWording.review_request_id == request_id)
                     .order_by(AcceptedWording.id.desc()).limit(1))


def passages(db: Session, scheme_point_id: int) -> list[TextbookChunk]:
    return list(db.scalars(
        select(TextbookChunk)
        .join(SchemePointPage, SchemePointPage.chunk_id == TextbookChunk.id)
        .where(SchemePointPage.scheme_point_id == scheme_point_id)
        .order_by(SchemePointPage.rank, TextbookChunk.id)
    ))


# One accepted wording with its scheme point and the email of the teacher who suggested it.
type WordingRow = tuple[AcceptedWording, SchemePoint, SubQuestion, Question, Paper, str | None]


def _wording_rows() -> Select:
    return (
        select(AcceptedWording, SchemePoint, SubQuestion, Question, Paper, User.email)
        .join(SchemePoint, SchemePoint.id == AcceptedWording.scheme_point_id)
        .join(SubQuestion, SubQuestion.id == SchemePoint.sub_question_id)
        .join(Question, Question.id == SubQuestion.question_id)
        .join(Paper, Paper.id == Question.paper_id)
        .outerjoin(User, User.id == AcceptedWording.suggested_by)
    )


def wording_rows(db: Session, status: str) -> list[WordingRow]:
    """Pending wordings oldest first (a queue); decided ones newest first."""
    if status == "pending":
        order = (AcceptedWording.created_at, AcceptedWording.id)
    else:
        order = (AcceptedWording.decided_at.desc(), AcceptedWording.id.desc())
    query = _wording_rows().where(AcceptedWording.status == status).order_by(*order)
    return [tuple(r) for r in db.execute(query).all()]  # type: ignore[misc]


def wording_row(db: Session, wording_id: int) -> WordingRow | None:
    row = db.execute(_wording_rows().where(AcceptedWording.id == wording_id)).first()
    return None if row is None else tuple(row)  # type: ignore[return-value]


def approved_wordings(db: Session, scheme_point_ids: list[int]) -> list[tuple[int, str]]:
    if not scheme_point_ids:
        return []
    query = (select(AcceptedWording.scheme_point_id, AcceptedWording.wording)
             .where(AcceptedWording.scheme_point_id.in_(scheme_point_ids),
                    AcceptedWording.status == "approved")
             .order_by(AcceptedWording.id))
    return [(r[0], r[1]) for r in db.execute(query).all()]
