"""Queries for practice: attempts, answers and the paper's sub-questions.

Ownership lives here: `owned_attempt` returns an attempt only to its student, and
`sub_question_in_paper` returns a sub-question only if it is on the attempt's paper.
Anything else is "not found" (404), never "forbidden", so IDs reveal nothing.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import NotFound
from app.models import (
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
                       .join(Answer, PointVerdict.answer_id == Answer.id)
                       .join(Attempt, Answer.attempt_id == Attempt.id)
                       .where(PointVerdict.id == verdict_id, Attempt.student_id == student_id)).first()
    if found is None:
        raise NotFound("Point not found.")
    return found[0], found[1]


def point_passages(db: Session, point_id: int, limit: int) -> list[tuple[SchemePointPage, TextbookChunk]]:
    """The point's textbook links with their chunks, best rank first, then by chunk id."""
    rows = db.execute(select(SchemePointPage, TextbookChunk)
                      .join(TextbookChunk, SchemePointPage.chunk_id == TextbookChunk.id)
                      .where(SchemePointPage.scheme_point_id == point_id)
                      .order_by(SchemePointPage.rank, SchemePointPage.chunk_id).limit(limit))
    return [(link, chunk) for link, chunk in rows]


def chapter_title(db: Session, form: int, chapter: int) -> str | None:
    """The DSKP chapter title for (form, chapter), from its first topic by section code."""
    return db.scalar(select(Topic.chapter_title).where(Topic.form == form, Topic.chapter == chapter)
                     .order_by(Topic.section_code).limit(1))
