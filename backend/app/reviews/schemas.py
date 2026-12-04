"""Teacher review requests, as the student sees them. (Teacher side: next commit.)"""

from datetime import datetime
from typing import Literal

from pydantic import Field

from app.core.schemas import ApiModel, PaperRef

ReviewStatus = Literal["waiting", "kept", "awarded"]


class CreateReviewRequest(ApiModel):
    reason: str = Field(min_length=1, max_length=1000)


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
