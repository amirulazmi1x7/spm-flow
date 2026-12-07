"""'Ask about this question' and 'Study this topic first'."""

from app.core.schemas import ApiModel, TextbookPageRef, TopicOut
from app.reviews.schemas import required_text

QUESTION_MAX_LENGTH = 300


class AskRequest(ApiModel):
    question: required_text(QUESTION_MAX_LENGTH)  # type: ignore[valid-type]


class AskSentence(ApiModel):
    """One sentence of the answer. Its quote was found in the chunk, or the sentence was dropped."""

    text: str
    chunk_id: int
    quote: str
    source: TextbookPageRef  # where the quote is: "Source: Biology Form 4, p. 142"


class AskResponse(ApiModel):
    covered: bool  # false: the textbook doesn't cover it; show `message` instead
    sentences: list[AskSentence]
    message: str | None  # e.g. "I couldn't find this in your textbook."
    # Pages to show above the answer: the cited pages, or when nothing was found the pages of the
    # closest passages. Empty for an off-topic question.
    pages: list[TextbookPageRef]


class StudyPages(ApiModel):
    """The textbook pages for a sub-question, best first (at most 8): no scheme, no model call."""

    sub_question_id: int
    topic: TopicOut | None  # null when the sub-question has no topic
    pages: list[TextbookPageRef]  # empty when no page is known
