"""Queries for the practice summary (read only). Spec: docs/plans/practice-summary.md."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    Answer,
    Attempt,
    PointVerdict,
    ReviewRequest,
    SchemePoint,
    SchemePointPage,
    SubQuestion,
    TextbookChunk,
    Topic,
)


def marked_rows(db: Session, student_id: int, attempt_id: int | None) -> list[tuple[Answer, int]]:
    """Every marked `Answer` row (version) of the student's attempts, or of one attempt,
    each with its attempt's paper id."""
    query = (select(Answer, Attempt.paper_id).join(Attempt, Answer.attempt_id == Attempt.id)
             .where(Attempt.student_id == student_id, Answer.marking_status == "marked"))
    if attempt_id is not None:
        query = query.where(Attempt.id == attempt_id)
    return [(answer, paper_id) for answer, paper_id in db.execute(query)]


def sub_questions_with_topics(db: Session, sub_ids: set[int]) -> dict[int, tuple[SubQuestion, Topic | None]]:
    if not sub_ids:
        return {}
    rows = db.execute(select(SubQuestion, Topic).outerjoin(Topic, SubQuestion.topic_id == Topic.id)
                      .where(SubQuestion.id.in_(sub_ids)))
    return {sub.id: (sub, topic) for sub, topic in rows}


def points_by_sub(db: Session, sub_ids: set[int]) -> dict[int, list[SchemePoint]]:
    """Each sub-question's scheme points, in scheme order."""
    found: dict[int, list[SchemePoint]] = {}
    if not sub_ids:
        return found
    for point in db.scalars(select(SchemePoint).where(SchemePoint.sub_question_id.in_(sub_ids))
                            .order_by(SchemePoint.sub_question_id, SchemePoint.position, SchemePoint.id)):
        found.setdefault(point.sub_question_id, []).append(point)
    return found


def rank1_links(db: Session, point_ids: set[int]) -> dict[int, tuple[int, int, int]]:
    """Each point's best textbook link: `{point_id: (form, chapter, printed_page)}`.

    If a point has several rank-1 rows, the one with the lowest chunk id wins. Points with no
    rank-1 link are absent.
    """
    found: dict[int, tuple[int, int, int]] = {}
    if not point_ids:
        return found
    rows = db.execute(select(SchemePointPage.scheme_point_id, TextbookChunk.form, TextbookChunk.chapter,
                             SchemePointPage.printed_page)
                      .join(TextbookChunk, SchemePointPage.chunk_id == TextbookChunk.id)
                      .where(SchemePointPage.scheme_point_id.in_(point_ids), SchemePointPage.rank == 1)
                      .order_by(SchemePointPage.scheme_point_id, SchemePointPage.chunk_id))
    for point_id, form, chapter, page in rows:
        found.setdefault(point_id, (form, chapter, page))
    return found


VerdictRow = tuple[PointVerdict, SchemePoint, ReviewRequest | None]


def verdicts_for(db: Session, answer_ids: set[int]) -> list[VerdictRow]:
    """The verdicts of the given `Answer` rows, each with its scheme point and review request."""
    if not answer_ids:
        return []
    rows = db.execute(select(PointVerdict, SchemePoint, ReviewRequest)
                      .join(SchemePoint, PointVerdict.scheme_point_id == SchemePoint.id)
                      .outerjoin(ReviewRequest, ReviewRequest.point_verdict_id == PointVerdict.id)
                      .where(PointVerdict.answer_id.in_(answer_ids)))
    return [(v, p, r) for v, p, r in rows]


def chapter_titles(db: Session) -> dict[tuple[int, int], str]:
    """`{(form, chapter): chapter_title}` from the DSKP topic list."""
    titles: dict[tuple[int, int], str] = {}
    for form, chapter, title in db.execute(select(Topic.form, Topic.chapter, Topic.chapter_title)
                                           .order_by(Topic.form, Topic.chapter, Topic.section_code)):
        titles.setdefault((form, chapter), title)
    return titles
