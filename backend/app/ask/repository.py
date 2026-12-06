"""Queries for "Ask about this question" and "Study this topic first".

A sub-question is visible only if its paper is published; anything else is "not found" (404).
"""

from collections import defaultdict
from datetime import datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import NotFound
from app.models import (
    AskMessage,
    LlmCall,
    Paper,
    Question,
    SchemePoint,
    SchemePointPage,
    SubQuestion,
    TextbookChunk,
    Topic,
)


def published_sub_question(db: Session, sub_question_id: int) -> SubQuestion:
    sub = db.scalar(select(SubQuestion).join(Question).join(Paper, Paper.id == Question.paper_id)
                    .where(SubQuestion.id == sub_question_id, Paper.status == "published"))
    if sub is None:
        raise NotFound("This question isn't available.")
    return sub


def topic(db: Session, topic_id: int | None) -> Topic | None:
    return None if topic_id is None else db.get(Topic, topic_id)


def scheme_points(db: Session, sub_question_id: int) -> list[SchemePoint]:
    return list(db.scalars(select(SchemePoint).where(SchemePoint.sub_question_id == sub_question_id)
                           .order_by(SchemePoint.position)))


def linked_pages(db: Session, sub_question_id: int) -> list[tuple[int, int, int, int]]:
    """(form, printed_page, best rank, number of points) for every page linked to the sub-question's
    scheme points in `scheme_point_pages`."""
    rows = db.execute(
        select(TextbookChunk.form, SchemePointPage.printed_page, SchemePointPage.rank,
               SchemePointPage.scheme_point_id)
        .join(SchemePoint, SchemePoint.id == SchemePointPage.scheme_point_id)
        .join(TextbookChunk, TextbookChunk.id == SchemePointPage.chunk_id)
        .where(SchemePoint.sub_question_id == sub_question_id)
    ).all()
    best: dict[tuple[int, int], int] = {}
    points: dict[tuple[int, int], set[int]] = defaultdict(set)
    for form, page, rank, point_id in rows:
        key = (form, page)
        best[key] = min(rank, best.get(key, rank))
        points[key].add(point_id)
    return [(form, page, best[(form, page)], len(points[(form, page)])) for form, page in best]


def topic_pages(db: Session, topic_id: int) -> list[tuple[int, int]]:
    """(form, printed_page) of every chunk filed under the topic, in page order."""
    pages: set[tuple[int, int]] = set()
    for form, start, end in db.execute(select(TextbookChunk.form, TextbookChunk.page_start,
                                              TextbookChunk.page_end)
                                       .where(TextbookChunk.topic_id == topic_id)):
        pages.update((form, page) for page in range(start, end + 1))
    return sorted(pages)


def cached_answer(db: Session, sub_question_id: int, question_hash: str) -> AskMessage | None:
    return db.scalar(select(AskMessage)
                     .where(AskMessage.sub_question_id == sub_question_id,
                            AskMessage.question_hash == question_hash,
                            AskMessage.covered.is_not(None))  # NULL covered = the model call failed
                     .order_by(AskMessage.id.desc()).limit(1))


def asks_since(db: Session, student_id: int, since: datetime) -> int:
    return db.scalar(select(func.count(AskMessage.id))
                     .where(AskMessage.student_id == student_id, AskMessage.created_at >= since)) or 0


def model_cost_since(db: Session, since: datetime) -> Decimal:
    return Decimal(db.scalar(select(func.coalesce(func.sum(LlmCall.cost_usd), 0))
                             .where(LlmCall.created_at >= since)) or 0)
