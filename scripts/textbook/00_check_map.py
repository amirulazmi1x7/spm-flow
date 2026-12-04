"""Step 00: check a hand-written book map against the PDF's text layer. No network, writes nothing.

    scripts/textbook/.venv/Scripts/python scripts/textbook/00_check_map.py --book 4

Checks (docs/plans/textbook-ingestion.md, "00_check_map.py"):
  1. the first opener page shows "Chapter <n>", or the chapter title and the number <n>;
  2. each section's start page shows its code and its title;
  3. the top third of `end_matter_start` shows one of the book's end-matter headings;
  4. every kept page has its printed number in its top or bottom margin (by position).
A "loose" (garble-tolerant) match passes but is listed for a look at the page image, and so is
every check a chapter exempts with `check_exempt`. Exit code 1 on any failure.
"""

import argparse
import re
import sys
from pathlib import Path

from bookmap import END_MATTER, BookMap, Chapter, kept_pages, load, section_pages
from textlayer import find_phrase, has_word, margin_text, open_pdf, page_text, top_text

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
# Any of these at the top of a page starts the end matter. Summary often begins lower on a page
# under main text; then the page is kept and the next page opens with Self Reflection.
END_MATTER_HEADINGS = {
    4: ("Summary", "Self Reflection", "Summative Practice"),
    5: ("Memory Flashback", "Self-reflection", "Summative Practice"),
}


def shows_chapter(text: str, number: int) -> bool:
    """'CHAPTER 10', 'CHAPTER10', '10 Chapter' (the number may sit on its own line)."""
    return re.search(rf"chapter\s*{number}(?!\d)|(?<!\d){number}\s*chapter", text, re.I) is not None


class Report:
    def __init__(self) -> None:
        self.failures: list[str] = []
        self.look: list[str] = []

    def fail(self, message: str) -> None:
        self.failures.append(message)

    def loose(self, message: str) -> None:
        self.look.append(message)


def check_chapter(doc, book: BookMap, chapter: Chapter, report: Report) -> None:
    where = f"Ch {chapter.chapter}"

    if not chapter.opener_pages:
        report.fail(f"{where}: no opener_pages")
    else:
        opener = chapter.opener_pages[0]
        pdf = book.pdf_page(opener)
        text = page_text(doc, pdf)
        # F5 openers often draw the word "Chapter" as artwork; the title and number are text.
        titled = find_phrase(text, chapter.title) == "exact" and has_word(text, str(chapter.chapter))
        if not (shows_chapter(text, chapter.chapter) or titled):
            report.fail(f"{where}: opener p.{opener} (PDF {pdf}) shows neither 'Chapter "
                        f"{chapter.chapter}' nor its title and number")

    for section in chapter.sections:
        pdf = book.pdf_page(section.start)
        label = f"{where} {section.code}: start p.{section.start} (PDF {pdf})"
        if chapter.exempt(f"section:{section.code}"):
            report.loose(f"{label}: exempt, check by eye")
            continue
        text = page_text(doc, pdf)
        if not has_word(text, section.code):
            report.fail(f"{label}: code {section.code} not on the page")
        match = find_phrase(text, section.title)
        if match is None:
            report.fail(f"{label}: title {section.title!r} not on the page")
        elif match == "loose":
            report.loose(f"{label}: title matched loosely")

    pdf = book.pdf_page(chapter.end_matter_start)
    label = f"{where}: end_matter_start p.{chapter.end_matter_start} (PDF {pdf})"
    headings = END_MATTER_HEADINGS[book.form]
    if chapter.exempt(END_MATTER):
        report.loose(f"{label}: exempt, check by eye")
    else:
        top = top_text(doc, pdf)
        matches = {find_phrase(top, heading) for heading in headings}
        if "exact" not in matches:
            if "loose" in matches:
                report.loose(f"{label}: end-matter heading matched loosely")
            else:
                report.fail(f"{label}: none of {', '.join(headings)} in the top third of the page")


def check_book(book: BookMap) -> tuple[Report, dict[int, list[str]]]:
    report = Report()
    pdf_path = ROOT / book.pdf
    if not pdf_path.is_file():
        report.fail(f"PDF not found: {book.pdf}")
        return report, {}
    doc = open_pdf(str(pdf_path))
    for chapter in book.chapters:
        check_chapter(doc, book, chapter, report)

    kept = kept_pages(book)
    for printed in kept:
        pdf = book.pdf_page(printed)
        if not 1 <= pdf <= doc.page_count:
            report.fail(f"p.{printed}: PDF page {pdf} is outside the file (1..{doc.page_count})")
            continue
        if not has_word(margin_text(doc, pdf), str(printed)):
            report.fail(f"p.{printed} (PDF {pdf}): printed number not in the top or bottom margin")
    return report, kept


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--book", type=int, choices=(4, 5), required=True)
    parser.add_argument("--map", type=Path, help="default: book_map/form<book>.yaml")
    args = parser.parse_args()

    book = load(args.map or HERE / "book_map" / f"form{args.book}.yaml")
    report, kept = check_book(book)

    print(f"Form {book.form}: {len(book.chapters)} chapters, offset +{book.offset}")
    for chapter in book.chapters:
        pages = {p for r in section_pages(chapter).values() for p in r} & set(kept)
        print(f"  Ch {chapter.chapter:>2}: {len(pages):>3} kept pages "
              f"(p.{min(pages, default=0)}-{max(pages, default=0)})")
    print(f"  Total kept pages: {len(kept)}")

    if report.look:
        print(f"\nLook at these on the page image ({len(report.look)}):")
        for line in report.look:
            print(f"  - {line}")
    if report.failures:
        print(f"\nFAILED ({len(report.failures)}):")
        for line in report.failures:
            print(f"  - {line}")
        return 1
    print("\nOK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
