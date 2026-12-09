"""Teacher review requests: the student's view, the teacher's queue and review screen, and the decision."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import StringConstraints

from app.core.schemas import ApiModel, PaperRef, TopicOut
from app.models.reviews import WORDING_MAX_LENGTH

ReviewStatus = Literal["waiting", "kept", "awarded"]
Verdict = Literal["hit", "close", "miss"]


def required_text(max_length: int) -> type[str]:
    """Free text that is trimmed before the length check, so spaces-only input is a 422."""
    return Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=max_length)]  # type: ignore[return-value]


class CreateReviewRequest(ApiModel):
    reason: required_text(1000)  # type: ignore[valid-type]


class ReviewedPoint(ApiModel):
    answer_id: int
    paper: PaperRef
    question_number: int
    sub_question_label: str  # "a(iii)"
    code: str  # P4


class ReviewRequestOut(ApiModel):
    id: int
    verdict_id: int
    point: ReviewedPoint
    reason: str
    status: ReviewStatus
    teacher_comment: str | None
    created_at: datetime
    decided_at: datetime | None


# --- teacher -----------------------------------------------------------------------


class ReviewQueueItem(ApiModel):
    """One row of the teacher's review queue."""

    id: int
    verdict_id: int
    point: ReviewedPoint
    topic: TopicOut | None
    ai_verdict: Verdict
    ai_awarded: bool
    reason: str  # the student's
    status: ReviewStatus
    created_at: datetime
    decided_at: datetime | None


class ReviewSubQuestion(ApiModel):
    prompt: str
    marks: int
    rule_type: Literal["any_n", "all"]
    rule_n: int | None


class ReviewPoint(ApiModel):
    """One scheme point of the sub-question with the AI's verdict on it (None if it has no verdict)."""

    code: str
    text: str
    verdict: Verdict | None
    issue: str | None
    quote: str | None
    reason: str | None  # the AI's
    awarded: bool  # by the AI's marking (code rules)
    counted: bool  # awarded by the AI, or by a teacher on review
    is_reviewed_point: bool


class ReviewPassage(ApiModel):
    """A textbook passage linked to the reviewed point (scheme_point_pages)."""

    chunk_id: int
    form: Literal[4, 5]
    page_start: int
    page_end: int
    content: str


class ReviewWording(ApiModel):
    """The wording the deciding teacher sent to an admin, and where it stands. Student-written text:
    render it as plain text."""

    wording: str
    status: Literal["pending", "approved", "rejected"]


class ReviewDetail(ReviewQueueItem):
    """Everything the teacher needs to decide one request."""

    sub_question: ReviewSubQuestion
    answer_body: str
    answer_marks_awarded: int | None
    points: list[ReviewPoint]
    passages: list[ReviewPassage]
    teacher_comment: str | None
    suggested_wording: ReviewWording | None  # null when the teacher suggested none


class DecisionRequest(ApiModel):
    decision: Literal["keep", "award"]
    comment: required_text(1000)  # type: ignore[valid-type]
    # Sent to an admin as an accepted wording for this point (pending until approved).
    suggested_wording: required_text(WORDING_MAX_LENGTH) | None = None  # type: ignore[valid-type]


# --- admin: accepted wordings ------------------------------------------------------

WordingStatus = Literal["pending", "approved", "rejected"]


class WordingPoint(ApiModel):
    """The scheme point a wording was suggested for, enough for the admin to judge it."""

    scheme_point_id: int
    code: str  # P4
    text: str  # the point's printed wording
    paper: PaperRef
    question_number: int
    sub_question_label: str  # "a(iii)"
    sub_question_prompt: str


class AcceptedWordingOut(ApiModel):
    """A wording a teacher suggested. `wording` is the exact stored text: it starts as student text,
    so the admin sees it unchanged before approving (render it as plain text)."""

    id: int
    wording: str
    status: WordingStatus
    point: WordingPoint
    suggested_by_email: str | None
    review_request_id: int | None
    created_at: datetime
    decided_at: datetime | None


class WordingDecisionRequest(ApiModel):
    decision: Literal["approve", "reject"]
