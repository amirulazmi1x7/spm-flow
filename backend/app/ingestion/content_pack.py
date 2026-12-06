"""Export the reviewed trial papers into the content pack's `papers/` folder.

docs/plans/feedback-and-cache.md ("Content pack"). The approved snapshot is the reviewed export
(`content/section-a/export/<prefix>.json`); the extraction database it came from must still agree
with it. Any difference stops the export before anything is written, so a regenerated draft can
never silently replace reviewed content. The rest of the pack (topics, textbook) is not touched.

    papers/<prefix>.json            the approved snapshot, byte for byte
    papers/<prefix>/<kind>-NNN.ext  the paper's page images (load_content.PAGE_IMAGE)
"""

import json
import shutil
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ingestion.draft import draft_document
from app.ingestion.load_content import PAGE_IMAGE
from app.ingestion.trial_paper import TrialPaper
from app.models import Paper, PaperPage

_MISSING = object()


class SnapshotMismatch(Exception):  # noqa: N818 - reads as "the snapshot doesn't match"
    def __init__(self, problems: list[str]):
        super().__init__(f"{len(problems)} problem(s); nothing was exported")
        self.problems = problems


@dataclass(frozen=True)
class ExportedPaper:
    prefix: str
    sub_questions: int
    points: int
    images: int


def differences(draft: dict, approved: dict) -> list[str]:
    """Where the database draft and the approved snapshot differ, as field paths (no content)."""
    return list(_diff(TrialPaper.model_validate(draft).model_dump(),
                      TrialPaper.model_validate(approved).model_dump(), ""))


def _diff(a, b, path: str):
    if isinstance(a, dict) and isinstance(b, dict):
        for key in sorted(set(a) | set(b)):
            yield from _diff(a.get(key, _MISSING), b.get(key, _MISSING), f"{path}.{key}" if path else key)
    elif isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            yield f"{path}: {len(a)} in the database, {len(b)} in the approved export"
        for i, (x, y) in enumerate(zip(a, b, strict=False)):
            yield from _diff(x, y, f"{path}[{i}]")
    elif a != b:
        yield f"{path}: differs"


def export_papers(db: Session, files_dir: Path, approved_dir: Path, out_dir: Path) -> list[ExportedPaper]:
    """Check every paper in `db` against its approved snapshot, then copy the snapshots and page
    images into `out_dir/papers/`. Raises `SnapshotMismatch` (writing nothing) on any problem."""
    problems: list[str] = []
    found: dict[str, tuple[Paper, Path, TrialPaper]] = {}
    in_database: set[str] = set()
    for paper in db.scalars(select(Paper).order_by(Paper.id)):
        draft, _ = draft_document(db, paper)
        prefix = draft["paper"]["ref_prefix"]
        in_database.add(prefix)
        approved_path = approved_dir / f"{prefix}.json"
        if not approved_path.is_file():
            problems.append(f"{prefix}: no approved export {approved_path.name}")
            continue
        try:
            approved = json.loads(approved_path.read_text(encoding="utf-8"))
            problems += [f"{prefix}: {d}" for d in differences(draft, approved)]
            found[prefix] = (paper, approved_path, TrialPaper.model_validate(approved))
        except (ValueError, ValidationError) as exc:  # bad JSON or an invalid paper
            problems.append(f"{prefix}: {approved_path.name} is not a valid trial paper "
                            f"({type(exc).__name__})")
    for extra in sorted({p.stem for p in approved_dir.glob("*.json")} - in_database):
        problems.append(f"{extra}: approved export has no paper in the database")
    if not in_database:
        problems.append("no papers in the extraction database")

    root = files_dir.resolve()
    images: dict[str, list[tuple[Path, str]]] = {}
    for prefix, (paper, _, _) in found.items():
        images[prefix] = []
        for page in db.scalars(select(PaperPage).where(PaperPage.paper_id == paper.id)
                               .order_by(PaperPage.kind, PaperPage.page_no)):
            source = (root / page.image_path).resolve()
            name = Path(page.image_path).name
            match = PAGE_IMAGE.match(name)
            if not source.is_relative_to(root) or not source.is_file():
                problems.append(f"{prefix}: page image {page.image_path} is missing")
            elif match is None or (match.group(1), int(match.group(2))) != (page.kind, page.page_no):
                problems.append(f"{prefix}: page image {name} doesn't match {page.kind} page {page.page_no}")
            else:
                images[prefix].append((source, name))
    problems += _stale_files(out_dir / "papers", {prefix: {name for _, name in found_images}
                                                  for prefix, found_images in images.items()})
    if problems:
        raise SnapshotMismatch(problems)

    exported = []
    for prefix, (_, approved_path, doc) in found.items():
        target = out_dir / "papers" / prefix
        target.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(approved_path, out_dir / "papers" / f"{prefix}.json")
        for source, name in images[prefix]:
            shutil.copyfile(source, target / name)
        subs = [s for q in doc.questions for s in q.sub_questions]
        exported.append(ExportedPaper(prefix=prefix, sub_questions=len(subs),
                                      points=sum(len(s.points) for s in subs), images=len(images[prefix])))
    return exported


def _stale_files(papers_dir: Path, expected: dict[str, set[str]]) -> list[str]:
    """Files already in the pack's papers/ folder that this export wouldn't write. load_content
    would load them (an extra paper, or extra pages), so they stop the export; nothing is deleted."""
    if not papers_dir.is_dir():
        return []
    stale = []
    for path in sorted(papers_dir.iterdir()):
        if path.is_file() and not (path.suffix == ".json" and path.stem in expected):
            stale.append(f"papers/{path.name}")
        elif path.is_dir():
            stale += [f"papers/{path.name}/{f.name}" for f in sorted(path.iterdir())
                      if f.name not in expected.get(path.name, set())]
    return [f"{name}: already in the pack but not in this export; remove it first" for name in stale]
