"""Queries for practice: attempts, answers and the paper's sub-questions.

Ownership lives here: `owned_attempt` returns an attempt only to its student, and
`sub_question_in_paper` returns a sub-question only if it is on the attempt's paper.
Anything else is "not found" (404), never "forbidden", so IDs reveal nothing.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import NotFound
from app.models import Answer, Attempt, Paper, Question, SubQuestion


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
