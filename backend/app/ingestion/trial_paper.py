"""The trial-paper format: one JSON document per paper (spec: "Trial-paper format").

Extraction produces it, the admin checks it, the content pack and the demo
seed store it, and `load_content` reads it. It maps one-to-one onto
papers → questions → sub_questions → scheme_points.

The checks here are structural only (the document is internally
consistent). Checks against the scan, such as "do the marks add up to the
paper total", are the extraction checks and produce warnings, not errors.
"""

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

POINT_CODE = r"^[A-Z]{1,2}[0-9]{1,2}$"  # P1, F1, D1, …
REF_PREFIX = r"^[a-z]{2,6}[0-9]{2}$"  # sel25, kl26, demo26


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TopicRef(Strict):
    form: Literal[4, 5]
    chapter: int = Field(ge=1)
    section: str  # "9.2"


class Rule(Strict):
    type: Literal["any_n", "all"]
    n: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def n_only_for_any_n(self) -> Self:
        if (self.type == "any_n") != (self.n is not None):
            raise ValueError('"n" is required for any_n and not allowed for all')
        return self


class Point(Strict):
    id: str = Field(pattern=POINT_CODE)
    text: str = Field(min_length=1)
    alternatives: list[str] = []
    mandatory_terms: list[str] = []
    # F + P: only an explanation carries `pair`, the id of the fact it explains (P1 → "F1").
    pair: str | None = Field(default=None, pattern=POINT_CODE)
    # Prepared at ingestion, so feedback needs no model call. Optional in an extraction.
    hint: str | None = None
    explanation: str | None = None


class Note(Strict):
    """An examiner note: "Accept: …" / "Reject: wrong spelling". point_id None = whole sub-question."""

    kind: Literal["accept", "reject"]
    text: str = Field(min_length=1)
    point_id: str | None = None


class SubQuestion(Strict):
    label: str = Field(pattern=r"^[a-z](\([ivx]+\))?$")  # "b", "a(iii)"
    prompt: str = Field(min_length=1)
    marks: int = Field(ge=1)
    task: str  # command word: name, state, explain, compare, …
    answer_type: Literal["text", "drawing", "table", "graph", "calculation"]
    topic: TopicRef | None
    scheme_kind: Literal["exact", "sample", "any_relevant", "f_plus_p"]
    rule: Rule
    points: list[Point] = Field(min_length=1)
    notes: list[Note] = []
    extraction_warnings: list[str] = []

    @model_validator(mode="after")
    def consistent(self) -> Self:
        ids = [p.id for p in self.points]
        if len(ids) != len(set(ids)):
            raise ValueError(f"{self.label}: point ids repeat: {ids}")
        for point in self.points:
            if point.pair is not None and point.pair not in ids:
                raise ValueError(f"{self.label}: {point.id} pairs with unknown point {point.pair}")
        for note in self.notes:
            if note.point_id is not None and note.point_id not in ids:
                raise ValueError(f"{self.label}: a note refers to unknown point {note.point_id}")
        if self.rule.n is not None and self.rule.n > len(self.points):
            raise ValueError(f"{self.label}: any {self.rule.n} of only {len(self.points)} points")
        if self.scheme_kind == "f_plus_p" and not any(p.pair for p in self.points):
            raise ValueError(f"{self.label}: f_plus_p but no point has a pair")
        return self


class Pages(Strict):
    question: list[int] = Field(min_length=1)  # 1-based pages of the question PDF
    scheme: list[int] = Field(min_length=1)


class Question(Strict):
    number: int = Field(ge=1)
    pages: Pages
    stem: str
    diagram_description: str | None = None
    sub_questions: list[SubQuestion] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_labels(self) -> Self:
        labels = [s.label for s in self.sub_questions]
        if len(labels) != len(set(labels)):
            raise ValueError(f"question {self.number}: sub-question labels repeat: {labels}")
        return self


class PaperInfo(Strict):
    source: str  # "Kuala Lumpur"
    year: int = Field(ge=2000, le=2100)
    paper_code: str  # "4551/2"
    section: str  # "A"
    total_marks: int | None = None
    question_pdf: str
    scheme_pdf: str
    # Start of every sub-question's public ref: "sel25" → "sel25-2a-iii".
    ref_prefix: str = Field(pattern=REF_PREFIX)


class TrialPaper(Strict):
    paper: PaperInfo
    questions: list[Question] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_numbers(self) -> Self:
        numbers = [q.number for q in self.questions]
        if len(numbers) != len(set(numbers)):
            raise ValueError(f"question numbers repeat: {numbers}")
        return self


def sub_question_ref(ref_prefix: str, number: int, label: str) -> str:
    """The stable public ID: ("sel25", 2, "a(iii)") → "sel25-2a-iii"; ("kl26", 2, "b") → "kl26-2b"."""
    return f"{ref_prefix}-{number}{label.replace('(', '-').replace(')', '')}"
