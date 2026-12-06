"""Read side of papers: the library, a paper's questions (never its scheme) and page images.

A student can open a paper that is published, or one they already have an attempt on
(an unpublished paper leaves the library, but past attempts stay readable).
Anything else is "not found" (404), so IDs reveal nothing.
"""

from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import files
from app.core.deps import CurrentUser
from app.core.errors import NotFound
from app.models import Attempt, Paper, PaperPage, Question, SubQuestion, TextbookPage, Topic

NOT_AVAILABLE = "This paper isn't available."


def _summaries(db: Session, papers: list[Paper]) -> list[dict]:
    """Each paper as `PaperOut`, with its question count and question-PDF page count."""
    ids = [p.id for p in papers]
    if not ids:
        return []
    question_counts = dict(db.execute(select(Question.paper_id, func.count())
                                      .where(Question.paper_id.in_(ids)).group_by(Question.paper_id)).all())
    page_counts = dict(db.execute(select(PaperPage.paper_id, func.count())
                                  .where(PaperPage.paper_id.in_(ids), PaperPage.kind == "question")
                                  .group_by(PaperPage.paper_id)).all())
    return [{
        "id": p.id,
        "source": p.source,
        "year": p.year,
        "paper_code": p.paper_code,
        "section": p.section,
        "total_marks": p.total_marks,
        "question_count": question_counts.get(p.id, 0),
        "question_page_count": page_counts.get(p.id, 0),
    } for p in papers]


def list_papers(db: Session) -> list[dict]:
    """Published papers, newest first."""
    papers = list(db.scalars(select(Paper).where(Paper.status == "published")
                             .order_by(Paper.published_at.desc(), Paper.id.desc())))
    return _summaries(db, papers)


def readable_paper(db: Session, user: CurrentUser, paper_id: int) -> Paper:
    """The paper if it is published, or if this student has an attempt on it; otherwise 404."""
    paper = db.get(Paper, paper_id)
    if paper is None:
        raise NotFound(NOT_AVAILABLE)
    if paper.status == "published":
        return paper
    if user.role == "student" and db.scalar(select(Attempt.id).where(
            Attempt.paper_id == paper_id, Attempt.student_id == user.id).limit(1)) is not None:
        return paper
    raise NotFound(NOT_AVAILABLE)


def _topic(topic: Topic | None) -> dict | None:
    if topic is None:
        return None
    return {"form": topic.form, "chapter": topic.chapter, "chapter_title": topic.chapter_title,
            "section_code": topic.section_code, "title": topic.title}


def get_paper(db: Session, user: CurrentUser, paper_id: int) -> dict:
    """The paper with its questions and sub-questions, in paper order (no scheme)."""
    paper = readable_paper(db, user, paper_id)
    questions = list(db.scalars(select(Question).where(Question.paper_id == paper.id)
                                .order_by(Question.number)))
    subs_by_question: dict[int, list[tuple[SubQuestion, Topic | None]]] = {}
    rows = db.execute(select(SubQuestion, Topic).outerjoin(Topic, SubQuestion.topic_id == Topic.id)
                      .join(Question, SubQuestion.question_id == Question.id)
                      .where(Question.paper_id == paper.id)
                      .order_by(SubQuestion.position, SubQuestion.id)).all()
    for sub, topic in rows:
        subs_by_question.setdefault(sub.question_id, []).append((sub, topic))

    detail = _summaries(db, [paper])[0]
    detail["questions"] = [{
        "id": q.id,
        "number": q.number,
        "stem": q.stem,
        "question_pages": list(q.question_pages or []),
        "sub_questions": [{
            "id": sub.id,
            "ref": sub.ref,
            "label": sub.label,
            "position": sub.position,
            "prompt": sub.prompt,
            "marks": sub.marks or 0,  # publishing requires marks; 0 only for a malformed row
            "task": sub.task,
            "answer_type": sub.answer_type,
            "markable": sub.answer_type == "text",
            "topic": _topic(topic),
        } for sub, topic in subs_by_question.get(q.id, [])],
    } for q in questions]
    return detail


def question_page_file(db: Session, user: CurrentUser, paper_id: int, page_no: int) -> Path:
    """The image file of page `page_no` of a readable paper's question PDF (never the scheme)."""
    paper = readable_paper(db, user, paper_id)
    image_path = db.scalar(select(PaperPage.image_path).where(
        PaperPage.paper_id == paper.id, PaperPage.kind == "question", PaperPage.page_no == page_no))
    if image_path is None:
        raise NotFound("Page not found.")
    return files.resolve(image_path)


def textbook_page_file(db: Session, form: int, printed_page: int) -> Path:
    image_path = db.scalar(select(TextbookPage.image_path).where(
        TextbookPage.form == form, TextbookPage.printed_page == printed_page))
    if image_path is None:
        raise NotFound("Page not found.")
    return files.resolve(image_path)
