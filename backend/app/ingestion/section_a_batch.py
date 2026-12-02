"""The Section A batch for the built-in papers: a hand-filled page map file in, review files out.

Reads `content/section-a-page-map.json` (docs/plans/section-a-extraction.md),
and for each paper: creates or updates it with its page map, renders both
PDFs once (PNG, 150 dpi), runs one attempt of the extraction job, and writes
a review file (`<ref prefix>.json`: the draft, its problems and warnings, and
the extraction results with each point's printed wording). Running it again
is the next attempt: saved pages and results are reused.
"""

import json
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.files import files_root, paper_page_path
from app.ingestion.draft import draft_document, paper_warnings, publish_problems, ref_prefix
from app.ingestion.extract_job import FROZEN, Extract, load_page_map, run_extraction
from app.models import ExtractionRun, LlmCall, Paper, PaperPage

Renderer = Callable[[Path, Path, int], list[Path]]  # (pdf, empty folder, dpi) → page PNGs in page order
DPI = 150


class MapPaper(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str
    year: int
    question_pdf: str  # file name in the trials folder
    scheme_pdf: str
    questions: dict  # the page map: {"1": {"question_pages": [...], "scheme_pages": [...]}, ...}
    paper_code: str = "4551/2"
    total_marks: int = 60  # Section A

    @property
    def label(self) -> str:
        return f"{self.source} {self.year}"


class MapFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    section: str
    papers: list[MapPaper]


@dataclass
class PaperReport:
    paper: str  # "Pahang 2026"
    prefix: str = ""
    status: str = ""
    message: str = ""  # why nothing was extracted, or "" when the job ran
    progress: str = ""
    failed: list[str] = field(default_factory=list)
    not_found: list[int] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)  # what blocks publishing
    warnings: list[str] = field(default_factory=list)  # paper-level review warnings
    usage: dict = field(default_factory=dict)  # this run's model calls


def pdftoppm(pdf: Path, out_dir: Path, dpi: int) -> list[Path]:
    """Render every page of `pdf` to PNG with poppler; returns them in page order."""
    out_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(["pdftoppm", "-r", str(dpi), "-png", str(pdf), str(out_dir / "page")],  # noqa: S603, S607
                   check=True, capture_output=True)
    return sorted(out_dir.glob("page-*.png"), key=lambda p: int(p.stem.rsplit("-", 1)[1]))


def render_pages(db: Session, paper: Paper, kind: str, pdf: Path, renderer: Renderer) -> None:
    """Render one PDF of the paper into the files volume, once; later calls reuse the pages."""
    if db.scalar(select(func.count()).where(PaperPage.paper_id == paper.id, PaperPage.kind == kind)):
        return
    with tempfile.TemporaryDirectory() as tmp:
        for page_no, image in enumerate(renderer(pdf, Path(tmp), DPI), start=1):
            relative = str(Path(paper_page_path(paper.id, kind, page_no)).with_suffix(".png"))
            target = files_root() / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(image, target)
            db.add(PaperPage(paper_id=paper.id, kind=kind, page_no=page_no, image_path=relative))
    db.commit()


def prepare_paper(db: Session, entry: MapPaper, trials: Path, renderer: Renderer) -> Paper:
    """Find or create the paper, render its PDFs once, and store its page map from the file."""
    paper = db.scalar(select(Paper).where(Paper.source == entry.source, Paper.year == entry.year,
                                          Paper.paper_code == entry.paper_code, Paper.section == "A"))
    if paper is None:
        paper = Paper(source=entry.source, year=entry.year, paper_code=entry.paper_code, section="A",
                      question_pdf=entry.question_pdf, scheme_pdf=entry.scheme_pdf, status="needs_pages")
        db.add(paper)
        db.flush()
    if paper.status in FROZEN:
        return paper
    paper.total_marks, paper.page_map = entry.total_marks, entry.questions
    db.commit()
    render_pages(db, paper, "question", trials / entry.question_pdf, renderer)
    render_pages(db, paper, "scheme", trials / entry.scheme_pdf, renderer)
    return paper


def write_review_file(db: Session, paper: Paper, path: Path, report: PaperReport) -> None:
    doc, _ = draft_document(db, paper)
    runs = db.scalars(select(ExtractionRun).where(ExtractionRun.paper_id == paper.id))
    extraction: dict[str, dict] = {}
    for run in runs:
        extraction.setdefault(str(run.question_number), {})[run.kind] = (
            run.result if run.status == "done" else {"status": run.status, "error": run.error})
    review = {**doc, "status": paper.status, "problems": report.problems, "warnings": report.warnings,
              "extraction": dict(sorted(extraction.items(), key=lambda item: int(item[0])))}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(review, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def run_batch(sessions: Callable[[], Session], map_file: MapFile, trials: Path, out: Path, *,
              extract_for: Callable[[Session, int], Extract], renderer: Renderer = pdftoppm,
              pause_seconds: float = 2.0, only: str | None = None) -> list[PaperReport]:
    """One attempt for each paper in the file (or only the one named, e.g. "Kedah 2025")."""
    reports = []
    for entry in map_file.papers:
        if only and entry.label != only:
            continue
        report = PaperReport(paper=entry.label, prefix=ref_prefix(entry.source, entry.year))
        reports.append(report)
        with sessions() as db:
            paper = prepare_paper(db, entry, trials, renderer)
            report.status = paper.status
            if paper.status in FROZEN:
                report.message = f"already {paper.status}; not extracted again"
                continue
            try:
                page_map = load_page_map(db, paper)
            except ValidationError as exc:
                report.message = f"page map invalid: {exc.errors()[0]['msg']}"
                continue
            if page_map.incomplete():
                rows = ", ".join(map(str, page_map.incomplete()))
                report.message = f"page map incomplete: questions {rows}"
                continue
            first_call = (db.scalar(select(func.max(LlmCall.id))) or 0) + 1
            try:
                outcome = run_extraction(db, paper.id, extract_for(db, paper.id), pause_seconds=pause_seconds)
            except ValueError as exc:  # e.g. a ref prefix clash, refused before any model call
                report.message = str(exc)
                continue
            report.status, report.progress = paper.status, outcome.progress
            report.failed, report.not_found = outcome.failed, outcome.not_found
            report.problems, report.warnings = publish_problems(db, paper.id), paper_warnings(db, paper.id)
            calls = list(db.scalars(select(LlmCall).where(LlmCall.id >= first_call)))
            report.usage = {"attempts": len(calls), "input_tokens": sum(c.input_tokens for c in calls),
                            "output_tokens": sum(c.output_tokens for c in calls),
                            "cost_usd_estimate": str(sum((c.cost_usd for c in calls), Decimal(0)))}
            write_review_file(db, paper, out / f"{report.prefix}.json", report)
    return reports
