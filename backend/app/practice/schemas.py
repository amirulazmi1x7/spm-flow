"""Attempts, answers, marking status and results, as the student sees them.

Answer versions: saving a draft updates it; saving after it was marked (or
couldn't be marked) creates version n + 1. Earlier versions and their
verdicts are kept.
"""

from datetime import datetime
from typing import Literal

from pydantic import Field

from app.core.schemas import ApiModel, PaperRef, TextbookPageRef

MarkingStatus = Literal["draft", "queued", "marking", "marked", "failed"]  # failed = couldn't be marked
Verdict = Literal["hit", "close", "miss"]
Issue = Literal["none", "absent", "loose_wording", "missing_qualifier", "wrong_term",
                "misspelled_key_term", "incorrect", "contradiction", "rejected_wording"]
ANSWER_MAX_LENGTH = 3000


# --- attempts -----------------------------------------------------------------

class StartAttemptRequest(ApiModel):
    paper_id: int
    # false: return the active attempt if there is one ("Continue").
    # true: close it and start a new one ("Start fresh").
    start_fresh: bool = False


class AttemptProgress(ApiModel):
    answered: int  # sub-questions with a non-empty answer
    marked: int  # sub-questions whose latest version is marked
    markable: int  # text sub-questions in the paper
    marks_awarded: int  # over the latest marked versions, including teacher awards
    marks_marked: int  # marks available in the marked sub-questions
    marks_markable: int  # marks available in all text sub-questions


class AttemptOut(ApiModel):
    id: int
    paper: PaperRef
    status: Literal["active", "closed"]
    created_at: datetime
    closed_at: datetime | None
    progress: AttemptProgress


class AnswerVersionRef(ApiModel):
    answer_id: int
    version: int
    marks_awarded: int | None
    marked_at: datetime | None


class AnswerOut(ApiModel):
    """The latest version of one sub-question's answer."""

    answer_id: int
    sub_question_id: int
    version: int
    body: str
    marking_status: MarkingStatus
    marks_awarded: int | None
    updated_at: datetime
    marked_at: datetime | None
    earlier_versions: list[AnswerVersionRef]


class AttemptDetail(AttemptOut):
    answers: list[AnswerOut]  # sub-questions never answered have no entry


class SaveAnswerRequest(ApiModel):
    body: str = Field(max_length=ANSWER_MAX_LENGTH)


# --- marking --------------------------------------------------------------------

class MarkQueued(ApiModel):
    job_id: int
    answer_id: int
    sub_question_id: int
    marking_status: Literal["queued"]


class MarkWrittenResponse(ApiModel):
    queued: list[MarkQueued]  # one job per answered, unmarked text sub-question


class SubQuestionStatus(ApiModel):
    sub_question_id: int
    answer_id: int | None
    version: int | None
    marking_status: MarkingStatus | None  # None: not answered yet
    marks_awarded: int | None
    failure_message: str | None  # set when failed, e.g. "The marking model is unavailable."


class AttemptStatus(ApiModel):
    """For polling while marking: every 1 s for 5 s, then every 2 s, until nothing is queued or marking."""

    attempt_id: int
    sub_questions: list[SubQuestionStatus]
    still_marking: bool


# --- results ----------------------------------------------------------------------

class ReviewBadge(ApiModel):
    review_request_id: int
    status: Literal["waiting", "kept", "awarded"]
    teacher_comment: str | None
    decided_at: datetime | None


class PointResult(ApiModel):
    verdict_id: int
    code: str  # P1, F1, …
    verdict: Verdict  # ✅ hit · ⚠️ close · ❌ miss
    issue: Issue
    quote: str | None  # the student's own words that the verdict rests on
    reason: str  # one or two sentences for the student
    intended_term: str | None  # the correct spelling, for misspelled_key_term
    note: str | None  # e.g. the lenient F + P note, or "This scheme says: Reject: wrong spelling"
    awarded: bool  # the marking's decision (never changed by a teacher)
    counted: bool  # awarded, or awarded by a teacher on review: what the mark counts
    # The scheme wording, shown for hit and close. None for a miss: the student
    # sees the hint first and fetches the point with GET /verdicts/{id}/scheme-point.
    expected: str | None
    hint: str | None  # set for a miss
    textbook_pages: list[TextbookPageRef]
    review: ReviewBadge | None


class AnswerResult(ApiModel):
    answer_id: int
    attempt_id: int
    sub_question_id: int
    version: int
    body: str
    marking_status: MarkingStatus
    marks: int  # available
    marks_awarded: int | None
    scheme_kind: Literal["exact", "sample", "any_relevant", "f_plus_p"]
    rule_type: Literal["any_n", "all"]
    rule_n: int | None  # "any 3 of 4 points": rule_n = 3, len(points) = 4
    points: list[PointResult]


class SchemePointReveal(ApiModel):
    verdict_id: int
    code: str
    text: str
    alternatives: list[str]


class TextbookPassage(ApiModel):
    chunk_id: int
    form: Literal[4, 5]
    printed_page: int
    chapter_title: str
    section_code: str
    text: str  # the passage to highlight on the page


class PointExplanation(ApiModel):
    verdict_id: int
    code: str
    explanation: str | None  # prepared at ingestion (no model call); None when not prepared
    passages: list[TextbookPassage]
