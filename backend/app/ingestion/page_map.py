"""The Section A page map: which PDF pages hold each question and its scheme.

Stored in `papers.page_map`; filled in by the admin on Assign pages, or by
hand for the built-in papers (docs/plans/section-a-extraction.md, "Page map").
Pages are 1-based PDF page numbers, stored sorted (the order they are sent in);
a page may belong to more than one question.
"""

from typing import Self

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator, model_validator

QUESTION_NUMBERS = [str(n) for n in range(1, 9)]


class Row(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question_pages: list[int]
    scheme_pages: list[int]

    @field_validator("question_pages", "scheme_pages")
    @classmethod
    def sorted_and_in_the_pdf(cls, pages: list[int], info: ValidationInfo) -> list[int]:
        kind = info.field_name.removesuffix("_pages")
        count = (info.context or {}).get(kind)
        for page in pages:
            if page < 1 or (count is not None and page > count):
                raise ValueError(f"page {page} is not in the {kind} PDF (1–{count})")
        return sorted(set(pages))


class PageMap(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rows: dict[str, Row] = Field(description='"1"–"8"')

    @model_validator(mode="after")
    def eight_questions(self) -> Self:
        if sorted(self.rows, key=int) != QUESTION_NUMBERS:
            raise ValueError(f"the page map needs exactly questions 1–8, not {sorted(self.rows, key=int)}")
        return self

    @classmethod
    def parse(cls, raw: dict, *, question_pages: int, scheme_pages: int) -> Self:
        """Validate a stored or submitted map against the two PDFs' page counts."""
        return cls.model_validate({"rows": raw}, context={"question": question_pages, "scheme": scheme_pages})

    def incomplete(self) -> list[int]:
        """Questions still missing pages from either PDF; Start extraction needs none."""
        return [int(n) for n, row in self.rows.items() if not row.question_pages or not row.scheme_pages]

    def to_json(self) -> dict:
        return {n: self.rows[n].model_dump() for n in QUESTION_NUMBERS}
