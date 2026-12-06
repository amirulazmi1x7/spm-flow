"""Practice summary: scheme points by chapter, first try vs. after feedback."""

from typing import Literal

from pydantic import Field

from app.core.schemas import ApiModel, TextbookPageRef, TopicOut


class PointCount(ApiModel):
    earned: int
    total: int


class IssueCount(ApiModel):
    issue: str  # an Issue value from practice.schemas, e.g. "loose_wording"
    count: int


class TopicResult(ApiModel):
    # A chapter, not a DSKP section: section_code is the chapter number and title its chapter title.
    topic: TopicOut = Field(description="The chapter (summary groups by chapter): section_code is the "
                                        "chapter number and title is the chapter title.")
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
