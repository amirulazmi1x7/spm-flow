"""Queries for practice: attempts, answers and the paper's sub-questions.

Ownership lives here: `owned_attempt` returns an attempt only to its student, and
`sub_question_in_paper` returns a sub-question only if it is on the attempt's paper.
Anything else is "not found" (404), never "forbidden", so IDs reveal nothing.
"""

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import NotFound
from app.marking.build_prompt import PASSAGE_RANKS
from app.models import (
    Answer,
    Attempt,
    Job,
    Paper,
    PointVerdict,
    Question,
    ReviewRequest,
    SchemePoint,
    SchemePointPage,
    SubQuestion,
    TextbookChunk,
    Topic,
)


def published_paper(db: Session, paper_id: int) -> Paper:
    paper = db.get(Paper, paper_id)
    if paper is None or paper.status != "published":
        raise NotFound("This paper isn't available.")
    return paper


def owned_attempt(db: Session, attempt_id: int, student_id: int, *, lock: bool = False) -> Attempt:
    """The attempt, if it belongs to the student. `lock` takes its row lock (MySQL) for writes."""
    query = select(Attempt).where(Attempt.id == attempt_id, Attempt.student_id == student_id)
    if lock:
        query = query.with_for_update()
    attempt = db.scalar(query)
    if attempt is None:
        raise NotFound("Attempt not found.")
    return attempt


def active_attempt(db: Session, student_id: int, paper_id: int) -> Attempt | None:
    return db.scalar(select(Attempt).where(Attempt.student_id == student_id, Attempt.paper_id == paper_id,
                                           Attempt.status == "active"))


def student_attempts(db: Session, student_id: int) -> list[Attempt]:
    return list(db.scalars(select(Attempt).where(Attempt.student_id == student_id)
                           .order_by(Attempt.created_at.desc(), Attempt.id.desc())))


def paper_sub_questions(db: Session, paper_id: int) -> list[SubQuestion]:
    """Every sub-question of the paper, in paper order."""
    return list(db.scalars(select(SubQuestion).join(Question).where(Question.paper_id == paper_id)
                           .order_by(Question.number, SubQuestion.position)))


def sub_question_in_paper(db: Session, paper_id: int, sub_question_id: int) -> SubQuestion:
    sub = db.scalar(select(SubQuestion).join(Question)
                    .where(SubQuestion.id == sub_question_id, Question.paper_id == paper_id))
    if sub is None:
        raise NotFound("This question isn't on this paper.")
    return sub


def answer_versions(db: Session, attempt_id: int) -> dict[int, list[Answer]]:
    """Every answer version in the attempt, by sub-question, oldest version first."""
    versions: dict[int, list[Answer]] = {}
    for answer in db.scalars(select(Answer).where(Answer.attempt_id == attempt_id)
                             .order_by(Answer.sub_question_id, Answer.version)):
        versions.setdefault(answer.sub_question_id, []).append(answer)
    return versions


def latest_answer(db: Session, attempt_id: int, sub_question_id: int) -> Answer | None:
    return db.scalar(select(Answer).where(Answer.attempt_id == attempt_id,
                                          Answer.sub_question_id == sub_question_id)
                     .order_by(Answer.version.desc()).limit(1))


def readable_answer(db: Session, answer_id: int, user_id: int, role: str) -> tuple[Answer, Attempt]:
    """The answer, for its student, or for a teacher when one of its verdicts is under review."""
    found = db.execute(select(Answer, Attempt).join(Attempt, Answer.attempt_id == Attempt.id)
                       .where(Answer.id == answer_id)).first()
    if found is not None:
        answer, attempt = found
        if role == "student" and attempt.student_id == user_id:
            return answer, attempt
        if role == "teacher" and db.scalar(select(ReviewRequest.id).join(PointVerdict)
                                           .where(PointVerdict.answer_id == answer_id).limit(1)):
            return answer, attempt
    raise NotFound("Answer not found.")


def verdicts_with_points(db: Session, answer_id: int) -> list[tuple[PointVerdict, SchemePoint,
                                                                    ReviewRequest | None]]:
    """The answer's verdicts in scheme order, each with its scheme point and review request."""
    rows = db.execute(select(PointVerdict, SchemePoint, ReviewRequest)
                      .join(SchemePoint, PointVerdict.scheme_point_id == SchemePoint.id)
                      .outerjoin(ReviewRequest, ReviewRequest.point_verdict_id == PointVerdict.id)
                      .where(PointVerdict.answer_id == answer_id).order_by(SchemePoint.position))
    return [(v, p, r) for v, p, r in rows]


def owned_verdict(db: Session, verdict_id: int, student_id: int) -> tuple[PointVerdict, SchemePoint]:
    """The verdict and its scheme point, if the verdict is on one of the student's answers."""
    found = db.execute(select(PointVerdict, SchemePoint)
                       .join(SchemePoint, PointVerdict.scheme_point_id == SchemePoint.id)
                       .join(Answer, Answer.id == PointVerdict.answer_id)
                       .join(Attempt, Attempt.id == Answer.attempt_id)
                       .where(PointVerdict.id == verdict_id, Attempt.student_id == student_id)).first()
    if found is None:
        raise NotFound("Verdict not found.")
    return found[0], found[1]


def linked_pages(db: Session, point_ids: list[int]) -> list[tuple[int, int, int]]:
    """(scheme point, form, printed page) of each point's top links (the ones the marker sees),
    per point in rank order, then page order. May repeat a page."""
    if not point_ids:
        return []
    rows = db.execute(select(SchemePointPage.scheme_point_id, TextbookChunk.form,
                             SchemePointPage.printed_page)
                      .join(TextbookChunk, TextbookChunk.id == SchemePointPage.chunk_id)
                      .where(SchemePointPage.scheme_point_id.in_(point_ids),
                             SchemePointPage.rank <= PASSAGE_RANKS)
                      .order_by(SchemePointPage.scheme_point_id, SchemePointPage.rank, TextbookChunk.form,
                                SchemePointPage.printed_page))
    return [(point_id, form, page) for point_id, form, page in rows]


def linked_chunks(db: Session, point_id: int) -> list[tuple[TextbookChunk, int, str | None]]:
    """(chunk, printed page, chapter title) of the point's top links, in rank order (a chunk is
    linked to a point at most once: uq_scheme_point_pages)."""
    rows = db.execute(select(TextbookChunk, SchemePointPage.printed_page, Topic.chapter_title)
                      .join(SchemePointPage, SchemePointPage.chunk_id == TextbookChunk.id)
                      .outerjoin(Topic, Topic.id == TextbookChunk.topic_id)
                      .where(SchemePointPage.scheme_point_id == point_id,
                             SchemePointPage.rank <= PASSAGE_RANKS)
                      .order_by(SchemePointPage.rank, TextbookChunk.id))
    return [(chunk, page, chapter_title) for chunk, page, chapter_title in rows]


def marking_requests_since(db: Session, student_id: int, since: datetime) -> int:
    """The student's marking jobs created since `since`, except failed ones (the allowance)."""
    return db.scalar(select(func.count(Job.id))
                     .join(Answer, Answer.id == Job.payload["answer_id"].as_integer())
                     .join(Attempt, Attempt.id == Answer.attempt_id)
                     .where(Job.type == "mark_answer", Job.status != "failed", Job.created_at >= since,
                            Attempt.student_id == student_id)) or 0
