"""Logic for "Study this topic first" and "Ask about this question" (design-notes §19)."""

import hashlib
from collections.abc import Callable

from sqlalchemy.orm import Session

from app.ask import limits
from app.ask import repository as repo
from app.ask.checks import checked_sentences
from app.ask.prompt import (
    PROMPT_VERSION,
    SYSTEM_INSTRUCTION,
    AskModelOutput,
    Passage,
    build_prompt,
    mock_output,
)
from app.ask.schemas import AskResponse, AskSentence, StudyPages
from app.core.config import get_settings
from app.core.errors import ServiceUnavailable, TooManyRequests
from app.core.schemas import TextbookPageRef, TopicOut
from app.llm.gateway import LlmError, LlmGateway
from app.llm.usage import site_spend_reached
from app.models import AskMessage, Topic
from app.models.base import utcnow
from app.retrieval.index import SearchHit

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


# --- Ask about this question --------------------------------------------------------------

NOT_FOUND_MESSAGE = "I couldn't find this in your textbook. Try reading these pages."
OFF_TOPIC_MESSAGE = "I can only answer questions about biology in your textbook."
UNAVAILABLE_MESSAGE = "Ask is unavailable right now. Try again in a few minutes."
PASSAGES = 5  # retrieved chunks given to the model
CLOSEST_PAGES = 3  # chunks whose pages are shown when nothing was found

Search = Callable[..., list[SearchHit]]


def question_hash(question: str, model: str) -> str:
    """Cache key: the same question (case and spaces ignored) under the same prompt and model."""
    normalised = " ".join(question.split()).casefold()
    return hashlib.sha256(f"{PROMPT_VERSION}|{model}|{normalised}".encode()).hexdigest()


def _check_limits(db: Session, student_id: int) -> None:
    now = utcnow()
    if repo.asks_since(db, student_id, now - limits.BURST_WINDOW) >= limits.PER_STUDENT_BURST:
        raise TooManyRequests("You've asked a lot in the last few minutes. Wait a little and try again.")
    if repo.asks_since(db, student_id, now - limits.DAY) >= limits.PER_STUDENT_DAILY:
        raise TooManyRequests("You've reached today's limit for questions. Try again tomorrow.",
                              code="daily_limit_reached")
    if site_spend_reached(db, get_settings().site_daily_cost_usd):
        raise TooManyRequests("Ask is paused for today. Try again tomorrow.", code="daily_limit_reached")


def _pages(hits: list[SearchHit]) -> list[TextbookPageRef]:
    seen: list[TextbookPageRef] = []
    for hit in hits:
        page = TextbookPageRef(form=hit.form, printed_page=hit.page_start)  # type: ignore[arg-type]
        if page not in seen:
            seen.append(page)
    return seen


def ask(db: Session, student_id: int, sub_question_id: int, question: str, *,
        search: Search, gateway: LlmGateway) -> AskResponse:
    """Answer from retrieved textbook passages only; every sentence's quote is checked in code.

    Order: 404 → cache (no model call, no row, no limit used) → limits (429) → search → model
    (503 on failure; the attempt still counts) → quote checks → stored in `ask_messages`.
    """
    sub = repo.published_sub_question(db, sub_question_id)
    settings = gateway.settings
    model = "mock" if settings.model_provider == "mock" else settings.llm_ask_model
    key = question_hash(question, model)
    cached = repo.cached_answer(db, sub.id, key)
    if cached is not None:
        return AskResponse.model_validate(cached.response)

    _check_limits(db, student_id)
    hits = search(db, f"{question}\n{sub.prompt}", k=PASSAGES)
    passages = [Passage(hit.chunk_id, hit.text) for hit in hits]
    points = [point.text for point in repo.scheme_points(db, sub.id)]
    try:
        result = gateway.generate(
            "ask", build_prompt(question, sub.prompt, points, passages), AskModelOutput,
            system_instruction=SYSTEM_INSTRUCTION, user_id=student_id,
            mock_response=mock_output(passages),
        )
    except LlmError:
        db.add(AskMessage(student_id=student_id, sub_question_id=sub.id, question=question,
                          question_hash=key, response=None, covered=None, model=model))
        db.commit()
        raise ServiceUnavailable(UNAVAILABLE_MESSAGE) from None

    by_id = {hit.chunk_id: hit for hit in hits}
    output = result.data
    kept = [] if output.off_topic else checked_sentences(output.sentences,
                                                         {hit.chunk_id: hit.text for hit in hits})
    if output.covered and kept:
        cited = [by_id[s.chunk_id] for s in kept]
        response = AskResponse(
            covered=True,
            sentences=[AskSentence(text=s.text, chunk_id=s.chunk_id, quote=s.quote,
                                   source=_pages([by_id[s.chunk_id]])[0]) for s in kept],
            message=None, pages=_pages(cited))
    elif output.off_topic:
        response = AskResponse(covered=False, sentences=[], message=OFF_TOPIC_MESSAGE, pages=[])
    else:
        response = AskResponse(covered=False, sentences=[], message=NOT_FOUND_MESSAGE,
                               pages=_pages(hits[:CLOSEST_PAGES]))
    db.add(AskMessage(student_id=student_id, sub_question_id=sub.id, question=question,
                      question_hash=key, response=response.model_dump(mode="json"),
                      covered=response.covered, model=result.model))
    db.commit()
    return response
