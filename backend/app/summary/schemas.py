"""Practice summary: scheme points by topic, first try vs. after feedback."""

from typing import Literal

from app.core.schemas import ApiModel, TextbookPageRef, TopicOut


class PointCount(ApiModel):
    earned: int
    total: int


class IssueCount(ApiModel):
    issue: str  # an Issue value from practice.schemas, e.g. "loose_wording"
    count: int


class TopicResult(ApiModel):
    topic: TopicOut
    first_try: PointCount  # the first marked version of each answer (teacher awards included)
    after_feedback: PointCount | None  # the latest marked versions; None if nothing was rewritten
    paper_count: int
    enough_practice: bool  # false: show "Not enough practice yet" instead of a result
    common_issues: list[IssueCount]  # most common first
    pages_to_read: list[TextbookPageRef]


class WordingToPractise(ApiModel):
    you_wrote: str
    scheme_expects: str


class PracticeSummary(ApiModel):
    scope: Literal["attempt", "all"]
    attempt_id: int | None  # set when scope is "attempt"
    topics: list[TopicResult]
    wording_to_practise: list[WordingToPractise]
    disclaimer: str
