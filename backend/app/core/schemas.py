"""API shapes shared by several features, and the base class for every API model.

Feature-specific request and response models live in each feature's
`schemas.py`. Together they are the contract in `backend/openapi.json`.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict


class ApiModel(BaseModel):
    """Unknown fields are an error, in requests and in stub fixtures alike."""

    model_config = ConfigDict(extra="forbid")


class ErrorDetail(ApiModel):
    code: str
    message: str


class ErrorResponse(ApiModel):
    """Every error response: `{"error": {"code": "...", "message": "..."}}`."""

    error: ErrorDetail


class TopicOut(ApiModel):
    """One section of the DSKP syllabus, e.g. Form 4, chapter 7, 7.3 Fermentation."""

    form: Literal[4, 5]
    chapter: int
    chapter_title: str
    section_code: str
    title: str


class TextbookPageRef(ApiModel):
    """A textbook page, by its printed page number (the number students see)."""

    form: Literal[4, 5]
    printed_page: int


class PaperRef(ApiModel):
    """Enough to name a paper on screen: "Selangor 2025 · 4551/2 Section A"."""

    id: int
    source: str
    year: int
    paper_code: str
    section: str
