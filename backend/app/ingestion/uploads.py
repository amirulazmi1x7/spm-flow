"""Uploading a paper's two PDFs, and replacing them before extraction (docs/plans/admin-ingestion.md).

Both PDFs are written into a fresh `papers/.incoming/{uuid}/` folder on the files volume,
checked with `pdfinfo` and previewed at low resolution, all within one time budget that fits the
deployed request timeout. Only when everything has passed does the folder become
`papers/{paper_id}/` and the rows get written; any failure leaves nothing behind. Uploaded file
names are display text only: every path on disk is generated.
"""

import os
import re
import shutil
import time
import uuid
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import BinaryIO

from sqlalchemy import delete, exists, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import files
from app.core.errors import Conflict, NotFound, PayloadTooLarge, ServiceUnavailable, Unprocessable
from app.ingestion import pdf
from app.ingestion.draft import Refused, check_ref_prefix, ref_prefix
from app.ingestion.trial_paper import REF_PREFIX
from app.jobs import queue
from app.models import Attempt, ExtractionRun, Paper, PaperPage, Question

KINDS = ("question", "scheme")
UPLOAD_SECONDS = 45  # receiving onto disk, both pdfinfo checks and both previews; nginx waits 60 s
MAX_BYTES = 50 * 1024 * 1024  # the largest real trial PDF is 38 MB
CHUNK = 1024 * 1024
STALE_INCOMING_SECONDS = 24 * 3600
LABELS = {"needs_pages": "needs pages", "extracting": "extracting", "needs_check": "needs check",
          "published": "published", "unpublished": "unpublished", "failed": "failed"}


@dataclass(frozen=True)
class Upload:
    """One uploaded file: its claimed name (display only) and its content."""

    filename: str | None
    file: BinaryIO


@dataclass(frozen=True)
class Checked:
    folder: Path  # papers/.incoming/{uuid}: question.pdf, scheme.pdf, previews/{kind}-NNN.png
    pages: dict[str, int]


def display_name(filename: str | None, kind: str) -> str:
    """The uploaded name, for display only: last path part, no control characters, ≤ 200 chars."""
    name = PurePosixPath((filename or "").replace("\\", "/")).name
    name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip()[:200]
    return name if name.strip(".") else f"{kind}.pdf"


def _problem(exc: pdf.PdfProblem, kind: str):
    if exc.code == "poppler_missing":
        return ServiceUnavailable(exc.message, code=exc.code)
    if exc.code == "too_slow":
        return Unprocessable(exc.message, code="upload_too_slow")
    return Unprocessable(f"{kind.capitalize()} PDF: {exc.message}", code=exc.code)


def _receive(upload: Upload, target: Path, kind: str, deadline: pdf.Deadline) -> None:
    size = 0
    with target.open("wb") as out:
        while chunk := upload.file.read(CHUNK):
            if size == 0 and b"%PDF-" not in chunk[:1024]:
                raise Unprocessable(f"{kind.capitalize()} PDF: {pdf.MESSAGES['not_a_pdf']}", code="not_a_pdf")
            size += len(chunk)
            if size > MAX_BYTES:
                raise PayloadTooLarge(f"{kind.capitalize()} PDF: files must be at most "
                                      f"{MAX_BYTES // (1024 * 1024)} MB.", code="pdf_too_large")
            out.write(chunk)
            deadline.remaining()
    if size == 0:
        raise Unprocessable(f"{kind.capitalize()} PDF: {pdf.MESSAGES['not_a_pdf']}", code="not_a_pdf")


def _sweep_incoming(incoming: Path) -> None:
    """Remove folders a killed request left behind (older than a day)."""
    if not incoming.is_dir():
        return
    cutoff = time.time() - STALE_INCOMING_SECONDS
    for folder in incoming.iterdir():
        if folder.stat().st_mtime < cutoff:
            shutil.rmtree(folder, ignore_errors=True)


def check_and_preview(uploads: dict[str, Upload], *, seconds: float = UPLOAD_SECONDS) -> Checked:
    """Receive, check and preview both PDFs into a new incoming folder, within one time budget.

    On any problem the folder is deleted and an AppError raised (413, 422 or 503).
    """
    deadline = pdf.Deadline(seconds)
    incoming = files.files_root() / files.INCOMING_DIR
    _sweep_incoming(incoming)
    folder = incoming / uuid.uuid4().hex
    folder.mkdir(parents=True)
    kind = KINDS[0]
    try:
        for kind in KINDS:
            _receive(uploads[kind], folder / f"{kind}.pdf", kind, deadline)
        pages = {}
        for kind in KINDS:
            pages[kind] = pdf.probe(folder / f"{kind}.pdf", deadline)
        kind = "question and scheme"
        pdf.render_previews([(folder / f"{k}.pdf", folder / "previews", k, pages[k]) for k in KINDS],
                            deadline)
        return Checked(folder=folder, pages=pages)
    except pdf.PdfProblem as exc:
        shutil.rmtree(folder, ignore_errors=True)
        raise _problem(exc, kind) from None
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise


def _pages(paper_id: int, pages: dict[str, int]) -> list[PaperPage]:
    return [PaperPage(paper_id=paper_id, kind=kind, page_no=n,
                      image_path=files.paper_preview_path(paper_id, kind, n))
            for kind in KINDS for n in range(1, pages[kind] + 1)]


def _duplicate(db: Session, source: str, year: int, paper_code: str) -> Paper | None:
    return db.scalar(select(Paper).where(Paper.source == source, Paper.year == year,
                                         Paper.paper_code == paper_code, Paper.section == "A"))


def _refuse_duplicate(db: Session, source: str, year: int, paper_code: str) -> None:
    if (other := _duplicate(db, source, year, paper_code)) is not None:
        raise Conflict(f"{source} {year} {paper_code} is already uploaded (paper {other.id}, "
                       f"{LABELS[other.status]}).", code="duplicate_paper")


def upload_paper(db: Session, *, user_id: int, source: str, year: int, paper_code: str,
                 total_marks: int | None, question: Upload, scheme: Upload) -> Paper:
    """Create a paper in `needs_pages` from its two PDFs (previews ready, no job, no model call)."""
    if not re.fullmatch(REF_PREFIX, ref_prefix(source, year)):  # it names every sub-question
        raise Unprocessable("The source must be a place or school name with letters, e.g. \"Johor\".",
                            code="invalid_source")
    _refuse_duplicate(db, source, year, paper_code)  # before the slow part
    db.rollback()  # no transaction held open while the files are checked (up to 45 s)
    checked = check_and_preview({"question": question, "scheme": scheme})
    final: Path | None = None
    try:
        _refuse_duplicate(db, source, year, paper_code)
        paper = Paper(source=source, year=year, paper_code=paper_code, section="A", total_marks=total_marks,
                      question_pdf=display_name(question.filename, "question"),
                      scheme_pdf=display_name(scheme.filename, "scheme"), status="needs_pages",
                      uploaded_by=user_id)
        db.add(paper)
        db.flush()
        check_ref_prefix(db, paper)
        final = files.files_root() / files.paper_dir(paper.id)
        if final.exists():  # left by an earlier insert that was rolled back and had this id
            shutil.rmtree(final)
        os.replace(checked.folder, final)
        db.add_all(_pages(paper.id, checked.pages))
        db.commit()
        return paper
    except IntegrityError:  # the same paper uploaded at the same moment (unique identity)
        db.rollback()
        _remove(final)
        raise Conflict(f"{source} {year} {paper_code} is already uploaded.", code="duplicate_paper") from None
    except Refused as exc:
        db.rollback()
        _remove(final)
        raise Conflict(f"{exc} (the source name decides the sub-question IDs).", code=exc.code) from None
    except BaseException:
        db.rollback()
        _remove(final)
        raise
    finally:
        shutil.rmtree(checked.folder, ignore_errors=True)


def _remove(folder: Path | None) -> None:
    if folder is not None:
        shutil.rmtree(folder, ignore_errors=True)


def replace_problem(db: Session, paper: Paper) -> str | None:
    """Why this paper's PDFs can't be replaced, or None: only an upload nothing depends on yet."""
    if paper.status in ("extracting", "published", "unpublished") or paper.published_at is not None:
        return f"the paper is {LABELS[paper.status]}"
    for column, what in ((ExtractionRun.paper_id, "saved extraction results"),
                         (Question.paper_id, "a draft"), (Attempt.paper_id, "student attempts")):
        if db.scalar(select(exists().where(column == paper.id))):
            return f"it has {what}"
    if queue.open_job(db, "extract_paper", "paper_id", paper.id) is not None:
        return "an extraction job is open"
    return None


def replace_files(db: Session, paper_id: int, *, question: Upload, scheme: Upload) -> Paper:
    """Swap both PDFs of an upload nothing depends on yet; the page map and pages start again.

    The new files are fully checked before anything of the original is touched; a failure at
    any point leaves the original upload as it was.
    """
    paper = db.get(Paper, paper_id)
    if paper is None:
        raise NotFound("This paper was not found.")
    if (why := replace_problem(db, paper)) is not None:
        raise Conflict(f"The PDFs can't be replaced: {why}.", code="not_replaceable")
    db.rollback()
    checked = check_and_preview({"question": question, "scheme": scheme})
    root = files.files_root()
    final = root / files.paper_dir(paper_id)
    aside = root / files.INCOMING_DIR / f"{uuid.uuid4().hex}-replaced"
    moved_aside = moved_in = False
    try:
        paper = db.scalar(select(Paper).where(Paper.id == paper_id).with_for_update())
        if (why := replace_problem(db, paper)) is not None:
            raise Conflict(f"The PDFs can't be replaced: {why}.", code="not_replaceable")
        db.execute(delete(PaperPage).where(PaperPage.paper_id == paper_id))
        db.add_all(_pages(paper_id, checked.pages))
        paper.page_map, paper.status = None, "needs_pages"
        paper.question_pdf = display_name(question.filename, "question")
        paper.scheme_pdf = display_name(scheme.filename, "scheme")
        db.flush()
        if final.exists():
            os.replace(final, aside)
            moved_aside = True
        os.replace(checked.folder, final)
        moved_in = True
        db.commit()
        return paper
    except BaseException:
        db.rollback()
        if moved_in:
            shutil.rmtree(final, ignore_errors=True)
        if moved_aside:
            os.replace(aside, final)
            moved_aside = False
        raise
    finally:
        shutil.rmtree(checked.folder, ignore_errors=True)
        if moved_aside:
            shutil.rmtree(aside, ignore_errors=True)
