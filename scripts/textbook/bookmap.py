"""The hand-written book map of one textbook, and the page rules that follow from it.

See docs/plans/textbook-ingestion.md, "Book map" and "Page rules". All page numbers in a map
are printed page numbers; `offset` turns them into PDF page numbers (PDF = printed + offset).
"""

import re
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, model_validator

END_MATTER = "end_matter"
_SECTION_EXEMPT = re.compile(r"^section:(\d+\.\d+)$")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Section(_Strict):
    code: str
    title: str
    start: int


class Chapter(_Strict):
    chapter: int
    title: str
    opener_pages: list[int]
    end_matter_start: int
    sections: list[Section]
    check_exempt: list[str] = []

    @model_validator(mode="after")
    def _consistent(self) -> "Chapter":
        where = f"chapter {self.chapter}"
        if not self.sections:
            raise ValueError(f"{where}: no sections")
        starts = [s.start for s in self.sections]
        if starts != sorted(starts):
            raise ValueError(f"{where}: section starts are not in increasing order: {starts}")
        codes = [s.code for s in self.sections]
        for code in codes:
            if not code.startswith(f"{self.chapter}."):
                raise ValueError(f"{where}: section {code} does not belong to this chapter")
        if len(set(codes)) != len(codes):
            raise ValueError(f"{where}: duplicate section codes")
        if self.opener_pages and max(self.opener_pages) >= starts[0]:
            raise ValueError(f"{where}: opener pages must come before the first section")
        if self.end_matter_start <= starts[-1]:
            raise ValueError(f"{where}: end_matter_start must come after the last section start")
        for item in self.check_exempt:
            match = _SECTION_EXEMPT.match(item)
            if item != END_MATTER and not (match and match.group(1) in codes):
                raise ValueError(f"{where}: unknown check_exempt entry {item!r}")
        return self

    def exempt(self, check: str) -> bool:
        return check in self.check_exempt


class BookMap(_Strict):
    form: Literal[4, 5]
    pdf: str
    offset: int
    chapters: list[Chapter]
    skip_pages: list[int] = []

    @model_validator(mode="after")
    def _ordered(self) -> "BookMap":
        numbers = [c.chapter for c in self.chapters]
        if numbers != sorted(set(numbers)):
            raise ValueError(f"chapters must be unique and in order: {numbers}")
        for before, after in zip(self.chapters, self.chapters[1:], strict=False):
            first_after = min(after.opener_pages or [after.sections[0].start])
            if before.end_matter_start >= first_after:
                raise ValueError(
                    f"chapter {before.chapter}: end_matter_start {before.end_matter_start} "
                    f"overlaps chapter {after.chapter}, which starts at {first_after}"
                )
        return self

    def pdf_page(self, printed: int) -> int:
        return printed + self.offset

    def printed_page(self, pdf: int) -> int:
        return pdf - self.offset


def load(path: Path) -> BookMap:
    with path.open(encoding="utf-8") as handle:
        return BookMap.model_validate(yaml.safe_load(handle))


def section_pages(chapter: Chapter) -> dict[str, range]:
    """Printed pages of each section: to the next section's start page inclusive (the two share
    that page), the last one to the page before the end matter."""
    pages = {}
    for index, section in enumerate(chapter.sections):
        if index + 1 < len(chapter.sections):
            last = chapter.sections[index + 1].start
        else:
            last = chapter.end_matter_start - 1
        pages[section.code] = range(section.start, last + 1)
    return pages


def kept_pages(book: BookMap) -> dict[int, list[str]]:
    """Every kept printed page → the section codes it belongs to, in page order."""
    skipped = set(book.skip_pages)
    kept: dict[int, list[str]] = {}
    for chapter in book.chapters:
        skipped_here = skipped | set(chapter.opener_pages)
        for code, pages in section_pages(chapter).items():
            for page in pages:
                if page not in skipped_here:
                    kept.setdefault(page, []).append(code)
    return dict(sorted(kept.items()))


def topics(book: BookMap) -> list[dict[str, object]]:
    """The rows of the content pack's topics.json."""
    return [
        {"form": book.form, "chapter": chapter.chapter, "chapter_title": chapter.title,
         "section_code": section.code, "title": section.title}
        for chapter in book.chapters
        for section in chapter.sections
    ]
