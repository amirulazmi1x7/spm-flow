"""Checking and rendering uploaded PDFs with poppler (`pdfinfo`, `pdftoppm`).

docs/plans/admin-ingestion.md. An upload is checked and previewed inside the request, so every
subprocess of that operation shares one `Deadline`: each gets only the time left, and the whole
operation fails cleanly (`too_slow`) when the budget runs out. Extraction later renders only the
pages the admin selected at 150 dpi, one page per subprocess, through a temporary file and an
atomic rename, so an interrupted or concurrent render never leaves a partial PNG in place.

Errors are `PdfProblem(code)`: a short code and a fixed message, never text from the PDF.
"""

import os
import re
import secrets
import subprocess
import time
from pathlib import Path

from app.core import files

MAX_PAGES = 60  # the largest real trial PDF has 45
PREVIEW_DPI = 50
FULL_DPI = 150  # the pilot's setting: what the extraction model reads

MESSAGES = {
    "not_a_pdf": "This file is not a PDF.",
    "pdf_unreadable": "This PDF can't be read. Export or scan it again and upload it.",
    "pdf_password_protected": "This PDF needs a password to open. Upload a copy without one.",
    "too_many_pages": f"A PDF must have between 1 and {MAX_PAGES} pages.",
    "too_slow": "Checking and previewing these PDFs took too long. Try again, or upload smaller files.",
    "pdf_missing": "The paper's uploaded PDF is missing.",
    "render_failed": "A page of this PDF couldn't be rendered.",
    "poppler_missing": "The server can't read PDFs (poppler is not installed).",
}


class PdfProblem(Exception):  # noqa: N818 - carries a code for the API and the job record
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code
        self.message = MESSAGES[code]


class Deadline:
    """One time budget shared by several subprocesses."""

    def __init__(self, seconds: float):
        self.end = time.monotonic() + seconds

    def remaining(self) -> float:
        left = self.end - time.monotonic()
        if left <= 0:
            raise PdfProblem("too_slow")
        return left


def _run(command: list[str], timeout: float) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(command, capture_output=True, timeout=timeout, check=False)  # noqa: S603
    except subprocess.TimeoutExpired:
        raise PdfProblem("too_slow") from None
    except FileNotFoundError:
        raise PdfProblem("poppler_missing") from None


def probe(pdf: Path, deadline: Deadline) -> int:
    """The PDF's page count, checked: readable, no open password, 1–MAX_PAGES pages.

    A PDF with only an owner password (no printing, no copying) still opens and renders, so it
    is accepted.
    """
    done = _run(["pdfinfo", str(pdf)], deadline.remaining())
    if done.returncode != 0:
        password = b"password" in done.stderr.lower()
        raise PdfProblem("pdf_password_protected" if password else "pdf_unreadable")
    match = re.search(rb"^Pages:\s+(\d+)\s*$", done.stdout, re.MULTILINE)
    if match is None:
        raise PdfProblem("pdf_unreadable")
    pages = int(match.group(1))
    if not 1 <= pages <= MAX_PAGES:
        raise PdfProblem("too_many_pages")
    return pages


def render_previews(jobs: list[tuple[Path, Path, str, int]], deadline: Deadline) -> None:
    """For each (pdf, folder, kind, pages): every page at PREVIEW_DPI as `folder/{kind}-NNN.png`.

    The PDFs render at the same time, within the one deadline; on a problem every renderer still
    running is killed (the caller deletes the folder).
    """
    processes = []
    try:
        for pdf, folder, kind, _ in jobs:
            folder.mkdir(parents=True, exist_ok=True)
            try:
                processes.append(subprocess.Popen(  # noqa: S603
                    ["pdftoppm", "-r", str(PREVIEW_DPI), "-png", str(pdf), str(folder / f"raw-{kind}")],  # noqa: S607
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
            except FileNotFoundError:
                raise PdfProblem("poppler_missing") from None
        for process in processes:
            try:
                code = process.wait(timeout=deadline.remaining())
            except subprocess.TimeoutExpired:
                raise PdfProblem("too_slow") from None
            if code != 0:
                raise PdfProblem("pdf_unreadable")
    finally:
        for process in processes:
            if process.poll() is None:
                process.kill()
                process.wait()
    for _, folder, kind, pages in jobs:
        raw = sorted(folder.glob(f"raw-{kind}-*.png"), key=lambda p: int(p.stem.rsplit("-", 1)[1]))
        if len(raw) != pages:
            raise PdfProblem("pdf_unreadable")
        for page_no, image in enumerate(raw, start=1):
            image.rename(folder / f"{kind}-{page_no:03d}.png")


def render_page(pdf: Path, page_no: int, target: Path, timeout: float) -> None:
    """Page `page_no` at FULL_DPI into `target`, replaced atomically (temporary file, then rename)."""
    target.parent.mkdir(parents=True, exist_ok=True)
    stem = target.with_name(f"{target.stem}.tmp-{secrets.token_hex(4)}")
    output = stem.with_name(stem.name + ".png")  # pdftoppm -singlefile adds ".png"
    try:
        done = _run(["pdftoppm", "-r", str(FULL_DPI), "-f", str(page_no), "-l", str(page_no),
                     "-singlefile", "-png", str(pdf), str(stem)], timeout)
        if done.returncode != 0 or not output.is_file():
            raise PdfProblem("render_failed")
        os.replace(output, target)
    finally:
        output.unlink(missing_ok=True)


def render_full_pages(paper_id: int, kind: str, pages: list[int], *, seconds: float = 120) -> dict[int, str]:
    """Render these pages of an uploaded paper at FULL_DPI; returns {page: relative path}.

    All pages together get `seconds`. Files only: the caller records the paths.
    """
    pdf = files.files_root() / files.paper_pdf_path(paper_id, kind)  # type: ignore[arg-type]
    if not pdf.is_file():
        raise PdfProblem("pdf_missing")
    deadline = Deadline(seconds)
    done = {}
    for page_no in pages:
        relative = files.paper_full_page_path(paper_id, kind, page_no)
        render_page(pdf, page_no, files.files_root() / relative, deadline.remaining())
        done[page_no] = relative
    return done
