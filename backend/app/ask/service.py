"""Logic for "Study this topic first" and "Ask about this question" (design-notes §19)."""

from sqlalchemy.orm import Session

from app.ask import repository as repo
from app.ask.schemas import StudyPages
from app.core.schemas import TextbookPageRef, TopicOut
from app.models import Topic

STUDY_PAGES_MAX = 8


def topic_out(topic: Topic | None) -> TopicOut | None:
    if topic is None:
        return None
    return TopicOut(form=topic.form, chapter=topic.chapter, chapter_title=topic.chapter_title,  # type: ignore[arg-type]
                    section_code=topic.section_code, title=topic.title)


def study_pages(db: Session, sub_question_id: int) -> StudyPages:
    """The textbook pages to read before answering: no scheme text, no model call.

    Pages come from `scheme_point_pages` (precomputed at ingestion), merged over all the
    sub-question's points: best rank first, then pages more points link to, then page order.
    Without links (no content pack loaded), the pages of the sub-question's topic.
    """
    sub = repo.published_sub_question(db, sub_question_id)
    linked = repo.linked_pages(db, sub.id)
    if linked:
        ordered = sorted(linked, key=lambda row: (row[2], -row[3], row[0], row[1]))
        pages = [(form, page) for form, page, _, _ in ordered]
    elif sub.topic_id is not None:
        pages = repo.topic_pages(db, sub.topic_id)
    else:
        pages = []
    return StudyPages(
        sub_question_id=sub.id,
        topic=topic_out(repo.topic(db, sub.topic_id)),
        pages=[TextbookPageRef(form=form, printed_page=page)  # type: ignore[arg-type]
               for form, page in pages[:STUDY_PAGES_MAX]],
    )
