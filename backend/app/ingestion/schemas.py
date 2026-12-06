"""Admin paper ingestion: request and response shapes (docs/plans/admin-ingestion.md).

Together with the routes in `ingestion/routes.py` they are the contract the admin screens use.
Request bodies are allowlists: an unknown field is a 422.
"""

from datetime import datetime
from decimal import Decimal
from typing import Literal, Self

from pydantic import Field, model_validator

from app.core.schemas import ApiModel

PaperStatus = Literal["needs_pages", "extracting", "needs_check", "published", "unpublished", "failed"]
RunState = Literal["done", "not_found", "failed", "stale", "missing"]
AnswerType = Literal["text", "drawing", "table", "graph", "calculation"]
SchemeKind = Literal["exact", "sample", "any_relevant", "f_plus_p"]
POINT_CODE = r"^[A-Z]{1,2}[0-9]{1,2}$"  # P1, F1, D1, … (ingestion/trial_paper.py)


# --- papers and jobs ----------------------------------------------------------------------------

class AdminJob(ApiModel):
    """The paper's latest extraction job."""

    id: int
    status: Literal["queued", "running", "done", "failed"]
    progress: str | None = Field(description='e.g. "5 of 8 questions extracted"')
    attempts: int
    max_attempts: int
    error: str | None = Field(description='Safe code, e.g. "Retry: 1 requests failed", "GiveUp: daily_cap"')
    paused_for_budget: bool = Field(description="Stopped at the site's daily spending limit; Start resumes")


class AdminPaper(ApiModel):
    id: int
    source: str
    year: int
    paper_code: str
    section: str
    total_marks: int | None
    status: PaperStatus
    question_pdf: str = Field(description="The uploaded file's name, for display only")
    scheme_pdf: str
    question_page_count: int
    scheme_page_count: int
    created_at: datetime
    published_at: datetime | None
    job: AdminJob | None


class PageMapRow(ApiModel):
    question_pages: list[int] = Field(max_length=60, description="1-based pages of the question PDF")
    scheme_pages: list[int] = Field(max_length=60, description="1-based pages of the scheme PDF")


class PageMapOut(ApiModel):
    page_map: dict[str, PageMapRow] = Field(description='"1"–"8"; pages sorted, duplicates removed')
    incomplete: list[int] = Field(description="Questions still missing pages from either PDF")


class ExtractionEstimate(ApiModel):
    """What the next run would cost. An estimate, never a model call."""

    model: str
    requests_to_make: int = Field(description="Missing, failed, stale or re-extracted requests")
    requests_reused: int = Field(description="Saved results reused at no cost")
    pages_to_send: int
    estimated_usd: Decimal = Field(description="Normal case: one call per request")
    worst_case_usd: Decimal = Field(description="Retry exposure: up to 6 calls per request "
                                                "(gateway retry × 3 job attempts)")
    would_replace: list[int] = Field(description="Questions whose draft (and corrections) would be rebuilt")
    spend_last_24h_usd: Decimal = Field(description="All model spend on the site, every purpose")
    ceiling_usd: Decimal
    basis: str


# --- review ---------------------------------------------------------------------------------------

class ExtractionRunState(ApiModel):
    state: RunState = Field(description="stale: the page selection changed since this result was saved")
    error: str | None
    model: str | None
    result: dict | None = Field(description="The model output as saved, with diagrams, warnings and "
                                            "each point's printed_text")


class DraftRule(ApiModel):
    """As stored: a draft may still have "any n" without n (publishing refuses it)."""

    type: Literal["any_n", "all"]
    n: int | None


class RuleChange(ApiModel):
    type: Literal["any_n", "all"]
    n: int | None = Field(default=None, ge=1, le=20)

    @model_validator(mode="after")
    def n_only_for_any_n(self) -> Self:
        if (self.type == "any_n") != (self.n is not None):
            raise ValueError('"n" is required for any_n and not allowed for all')
        return self


class DraftNote(ApiModel):
    kind: Literal["accept", "reject"]
    text: str = Field(min_length=1, max_length=1000)
    point_id: str | None = Field(default=None, description="A point code of this sub-question, or null")


class DraftPoint(ApiModel):
    id: int
    code: str
    position: int
    text: str
    alternatives: list[str]
    mandatory_terms: list[str]
    pair: str | None
    printed_text: str | None = Field(description="As printed on the scheme (read-only); null for a point "
                                                 "the admin added or renamed")


class DraftSubQuestion(ApiModel):
    id: int
    ref: str
    label: str
    position: int
    prompt: str
    marks: int | None
    task: str
    answer_type: AnswerType
    scheme_kind: SchemeKind
    rule: DraftRule
    notes: list[DraftNote]
    extraction_warnings: list[str]
    points: list[DraftPoint]


class DraftQuestion(ApiModel):
    number: int
    id: int | None = Field(description="null until this question's draft is written")
    stem: str | None
    diagram_description: str | None
    question_pages: list[int] = Field(description="From the page map")
    scheme_pages: list[int]
    question_run: ExtractionRunState
    scheme_run: ExtractionRunState
    sub_questions: list[DraftSubQuestion]


class ExtractionReview(ApiModel):
    paper: AdminPaper
    page_map: dict[str, PageMapRow]
    incomplete: list[int]
    estimate: ExtractionEstimate | None = Field(description="null while the page map is incomplete")
    problems: list[str] = Field(description="What blocks publishing")
    warnings: list[str] = Field(description="Review warnings that don't block publishing")
    questions: list[DraftQuestion]


# --- actions --------------------------------------------------------------------------------------

class ExtractRequest(ApiModel):
    questions: list[int] | None = Field(default=None, max_length=8,
                                        description="Re-extract these questions (forget their results)")
    confirm_replace: bool = Field(default=False, description="Required when a question with a draft "
                                                             "would be rebuilt (see estimate.would_replace)")

    @model_validator(mode="after")
    def section_a(self) -> Self:
        if self.questions is not None and any(not 1 <= n <= 8 for n in self.questions):
            raise ValueError("questions are 1–8")
        return self


class StartOut(ApiModel):
    paper_id: int
    job_id: int
    status: PaperStatus
    estimate: ExtractionEstimate


class QuestionPatch(ApiModel):
    stem: str | None = Field(default=None, min_length=1, max_length=10_000)
    diagram_description: str | None = Field(default=None, max_length=20_000,
                                            description="null clears it")


class DraftQuestionText(ApiModel):
    id: int
    number: int
    stem: str
    diagram_description: str | None


class SubQuestionPatch(ApiModel):
    prompt: str | None = Field(default=None, min_length=1, max_length=5000)
    marks: int | None = Field(default=None, ge=1, le=20)
    task: str | None = Field(default=None, min_length=1, max_length=20)
    answer_type: AnswerType | None = None
    scheme_kind: SchemeKind | None = None
    rule: RuleChange | None = None
    notes: list[DraftNote] | None = Field(default=None, max_length=30)


class NewSchemePoint(ApiModel):
    code: str = Field(pattern=POINT_CODE)
    text: str = Field(min_length=1, max_length=5000)
    alternatives: list[str] = Field(default_factory=list, max_length=30)
    mandatory_terms: list[str] = Field(default_factory=list, max_length=30)
    pair: str | None = Field(default=None, pattern=POINT_CODE,
                             description="F + P: on an explanation, the code of its fact")


class SchemePointPatch(ApiModel):
    code: str | None = Field(default=None, pattern=POINT_CODE,
                             description="Renaming updates the pairs and notes that name it")
    text: str | None = Field(default=None, min_length=1, max_length=5000)
    alternatives: list[str] | None = Field(default=None, max_length=30)
    mandatory_terms: list[str] | None = Field(default=None, max_length=30)
    pair: str | None = Field(default=None, pattern=POINT_CODE, description="null clears it")
