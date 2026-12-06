"""Load a content pack (or the demo seed, which is a small content pack) into the database.

    python -m app.ingestion.load_content /data/content   # the real content pack, once per machine
    python -m app.ingestion.load_content --startup       # the demo seed, if LOAD_DEMO_SEED (every start)

Safe to run twice: everything already loaded is skipped, never changed.
Papers arrive published. Page images are copied onto the data volume.

Pack layout (every file optional except where a paper needs its pages):

    topics.json                 [{form, chapter, chapter_title, section_code, title}]
    accounts.json               [{email, role, approved}]   (demo seed only)
    papers/<name>.json          one paper in the trial-paper format (ingestion/trial_paper.py)
    papers/<name>/<kind>-<NNN>.<ext>   its page images, kind = question | scheme, NNN = PDF page
    textbook/pages.json         [{form, printed_page, pdf_page, image}]   image: path inside textbook/
    textbook/chunks.json        [{key, form, chapter, section_code, type, content,
                                  page_start, page_end, learning_standards}]
    textbook/scheme_point_pages.json   [{ref, point, chunk_key, printed_page, rank}]
    textbook/scheme_point_explanations.json   [{ref, point, explanation}]   (scripts/textbook step 08)

What counts as already loaded: a topic by (form, section_code) (its titles
are updated, the only thing ever changed); an account
by email; a paper by (source, year, paper_code, section); a textbook page by
(form, printed_page); a chunk by (form, page_start, content); a link by
(scheme point, chunk); an explanation when the point already has one (it is
only filled in, never replaced). Chunk keys only connect the files of one pack.
"""

import argparse
import json
import logging
import re
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.passwords import NO_PASSWORD, hash_password
from app.core import files
from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.ingestion.trial_paper import TrialPaper, sub_question_ref
from app.models import (
    Paper,
    PaperPage,
    Question,
    SchemePoint,
    SchemePointPage,
    SubQuestion,
    TextbookChunk,
    TextbookPage,
    Topic,
    User,
)
from app.models.base import utcnow

log = logging.getLogger("load_content")

SEED_DIR = Path(__file__).resolve().parents[2] / "seed"
PAGE_IMAGE = re.compile(r"^(question|scheme)-(\d{3})\.(webp|png|jpg|svg)$")


class _Row(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TopicRow(_Row):
    form: int = Field(ge=4, le=5)
    chapter: int
    chapter_title: str
    section_code: str
    title: str


class AccountRow(_Row):
    email: str
    role: str = Field(pattern="^(student|teacher|admin)$")
    approved: bool


class TextbookPageRow(_Row):
    form: int = Field(ge=4, le=5)
    printed_page: int
    pdf_page: int
    image: str


class ChunkRow(_Row):
    key: str
    form: int = Field(ge=4, le=5)
    chapter: int
    section_code: str
    type: str = Field(pattern="^(text|figure|table)$")
    content: str
    page_start: int
    page_end: int
    learning_standards: list[str] = []


class LinkRow(_Row):
    ref: str  # sub-question ref
    point: str  # point code
    chunk_key: str
    printed_page: int
    rank: int


class ExplanationRow(_Row):
    ref: str  # sub-question ref
    point: str  # point code
    explanation: str = Field(min_length=1, max_length=1000)


@dataclass
class Report:
    loaded: dict[str, int] = field(default_factory=dict)
    skipped: dict[str, int] = field(default_factory=dict)

    def count(self, what: str, *, loaded: bool) -> None:
        bucket = self.loaded if loaded else self.skipped
        bucket[what] = bucket.get(what, 0) + 1

    def __str__(self) -> str:
        return f"loaded {self.loaded or 'nothing'}; already there {self.skipped or 'nothing'}"


def _read(path: Path, row: type[_Row]) -> list:
    if not path.exists():
        return []
    return [row.model_validate(item) for item in json.loads(path.read_text(encoding="utf-8"))]


def _pack_file(folder: Path, relative: str, where: str) -> Path:
    """A file named in a pack file, which must stay inside `folder` (no `..`, absolute path or link out)."""
    path = (folder / relative).resolve()
    if not path.is_relative_to(folder.resolve()) or not path.is_file():
        raise ValueError(f"{where}: image {relative!r} is not a file inside {folder.name}/")
    return path


def _copy_to_volume(source: Path, relative: str) -> str:
    target = files.files_root() / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    return relative


# --- topics and accounts ---------------------------------------------------------------

def load_topics(db: Session, pack: Path, report: Report) -> None:
    """Topics are reference data: titles are updated, so the demo seed never blocks the real list."""
    for row in _read(pack / "topics.json", TopicRow):
        topic = db.scalar(select(Topic).where(Topic.form == row.form, Topic.section_code == row.section_code))
        if topic is None:
            db.add(Topic(**row.model_dump()))
            report.count("topics", loaded=True)
        elif (topic.chapter, topic.chapter_title, topic.title) != (row.chapter, row.chapter_title, row.title):
            topic.chapter, topic.chapter_title, topic.title = row.chapter, row.chapter_title, row.title
            report.count("topics updated", loaded=True)
        else:
            report.count("topics", loaded=False)
    db.flush()


def load_accounts(db: Session, pack: Path, report: Report, password: str | None) -> None:
    password_hash = hash_password(password) if password else NO_PASSWORD
    for row in _read(pack / "accounts.json", AccountRow):
        exists = db.scalar(select(User.id).where(User.email == row.email))
        if exists is None:
            db.add(User(email=row.email, role=row.role, approved=row.approved, password_hash=password_hash))
        report.count("accounts", loaded=exists is None)
    db.flush()


# --- papers --------------------------------------------------------------------------------

def _topic_id(db: Session, sub, where: str) -> int | None:
    if sub.topic is None:
        return None
    topic_id = db.scalar(select(Topic.id).where(Topic.form == sub.topic.form,
                                                Topic.section_code == sub.topic.section))
    if topic_id is None:
        raise ValueError(f"{where}: unknown topic Form {sub.topic.form} {sub.topic.section}; "
                         "add it to topics.json")
    return topic_id


def load_paper(db: Session, path: Path, report: Report) -> None:
    doc = TrialPaper.model_validate_json(path.read_text(encoding="utf-8"))
    info = doc.paper
    exists = db.scalar(select(Paper.id).where(Paper.source == info.source, Paper.year == info.year,
                                              Paper.paper_code == info.paper_code,
                                              Paper.section == info.section))
    report.count("papers", loaded=exists is None)
    if exists is not None:
        return

    paper = Paper(source=info.source, year=info.year, paper_code=info.paper_code, section=info.section,
                  total_marks=info.total_marks, question_pdf=info.question_pdf, scheme_pdf=info.scheme_pdf,
                  status="published", published_at=utcnow())
    db.add(paper)
    db.flush()

    for q in doc.questions:
        question = Question(paper_id=paper.id, number=q.number, stem=q.stem,
                            diagram_description=q.diagram_description,
                            question_pages=q.pages.question, scheme_pages=q.pages.scheme)
        db.add(question)
        db.flush()
        for position, sub in enumerate(q.sub_questions, start=1):
            ref = sub_question_ref(info.ref_prefix, q.number, sub.label)
            sub_question = SubQuestion(
                question_id=question.id, ref=ref, label=sub.label, position=position, prompt=sub.prompt,
                marks=sub.marks, task=sub.task, answer_type=sub.answer_type, scheme_kind=sub.scheme_kind,
                rule_type=sub.rule.type, rule_n=sub.rule.n,
                notes=[n.model_dump() for n in sub.notes], extraction_warnings=sub.extraction_warnings,
                topic_id=_topic_id(db, sub, f"{path.name} {ref}"),
            )
            db.add(sub_question)
            db.flush()
            for point_position, p in enumerate(sub.points, start=1):
                db.add(SchemePoint(sub_question_id=sub_question.id, code=p.id, position=point_position,
                                   text=p.text, alternatives=p.alternatives,
                                   mandatory_terms=p.mandatory_terms, pair=p.pair,
                                   hint=p.hint, explanation=p.explanation))

    images = path.with_suffix("")  # papers/<name>/
    pages = sorted(images.iterdir()) if images.is_dir() else []
    for image in pages:
        match = PAGE_IMAGE.match(image.name)
        if match is None:
            continue
        kind, page_no = match.group(1), int(match.group(2))
        relative = f"papers/{paper.id}/pages/{image.name}"
        db.add(PaperPage(paper_id=paper.id, kind=kind, page_no=page_no,
                         image_path=_copy_to_volume(image, relative)))
    db.flush()


# --- textbook -------------------------------------------------------------------------------

def load_textbook(db: Session, pack: Path, report: Report) -> None:
    folder = pack / "textbook"
    for row in _read(folder / "pages.json", TextbookPageRow):
        exists = db.scalar(select(TextbookPage.id).where(TextbookPage.form == row.form,
                                                         TextbookPage.printed_page == row.printed_page))
        report.count("textbook pages", loaded=exists is None)
        if exists is None:
            source = _pack_file(folder, row.image, "textbook/pages.json")
            relative = files.textbook_page_path(row.form, row.printed_page)
            relative = str(Path(relative).with_suffix(source.suffix))
            db.add(TextbookPage(form=row.form, printed_page=row.printed_page, pdf_page=row.pdf_page,
                                image_path=_copy_to_volume(source, relative)))

    chunk_ids: dict[str, int] = {}
    for row in _read(folder / "chunks.json", ChunkRow):
        chunk_id = db.scalar(select(TextbookChunk.id).where(
            TextbookChunk.form == row.form, TextbookChunk.page_start == row.page_start,
            TextbookChunk.content == row.content))
        report.count("textbook chunks", loaded=chunk_id is None)
        if chunk_id is None:
            topic_id = db.scalar(select(Topic.id).where(Topic.form == row.form,
                                                        Topic.section_code == row.section_code))
            chunk = TextbookChunk(topic_id=topic_id, **row.model_dump(exclude={"key"}))
            db.add(chunk)
            db.flush()
            chunk_id = chunk.id
        chunk_ids[row.key] = chunk_id

    for row in _read(folder / "scheme_point_pages.json", LinkRow):
        point_id = db.scalar(select(SchemePoint.id).join(SubQuestion)
                             .where(SubQuestion.ref == row.ref, SchemePoint.code == row.point))
        if point_id is None:
            raise ValueError(f"scheme_point_pages: no point {row.ref} {row.point}")
        if row.chunk_key not in chunk_ids:
            raise ValueError(f"scheme_point_pages: no chunk with key {row.chunk_key!r}")
        chunk_id = chunk_ids[row.chunk_key]
        exists = db.scalar(select(SchemePointPage.id).where(SchemePointPage.scheme_point_id == point_id,
                                                            SchemePointPage.chunk_id == chunk_id))
        report.count("scheme point pages", loaded=exists is None)
        if exists is None:
            db.add(SchemePointPage(scheme_point_id=point_id, chunk_id=chunk_id,
                                   printed_page=row.printed_page, rank=row.rank))
    db.flush()


def load_explanations(db: Session, pack: Path, report: Report) -> None:
    """Fill scheme_points.explanation where it is empty; an explanation already there (from the
    paper or an earlier pack) is kept."""
    for row in _read(pack / "textbook" / "scheme_point_explanations.json", ExplanationRow):
        point = db.scalar(select(SchemePoint).join(SubQuestion)
                          .where(SubQuestion.ref == row.ref, SchemePoint.code == row.point))
        if point is None:
            raise ValueError(f"scheme_point_explanations: no point {row.ref} {row.point}")
        empty = point.explanation is None
        if empty:
            point.explanation = row.explanation
        report.count("explanations", loaded=empty)
    db.flush()


# --- whole pack -----------------------------------------------------------------------------

def load_content(db: Session, pack: Path, *, demo_password: str | None = None) -> Report:
    """Load everything in `pack` and commit. On any error nothing is committed."""
    if not pack.is_dir():
        raise FileNotFoundError(f"no content pack at {pack}")
    report = Report()
    try:
        load_topics(db, pack, report)
        load_accounts(db, pack, report, demo_password)
        for paper_file in sorted((pack / "papers").glob("*.json")):
            load_paper(db, paper_file, report)
        load_textbook(db, pack, report)
        load_explanations(db, pack, report)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return report


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    parser = argparse.ArgumentParser(description="Load a content pack, or the demo seed at startup.")
    parser.add_argument("pack", nargs="?", type=Path, help="content pack folder")
    parser.add_argument("--startup", action="store_true",
                        help="load the demo seed (backend/seed/) if LOAD_DEMO_SEED is on")
    args = parser.parse_args(argv)
    if args.startup == (args.pack is not None):
        parser.error("give a content pack folder, or --startup")

    settings = get_settings()
    if args.startup and not settings.load_demo_seed:
        log.info("LOAD_DEMO_SEED is off; nothing to load")
        return 0
    pack = SEED_DIR if args.startup else args.pack
    password = settings.demo_password.get_secret_value() if settings.demo_password else None
    with get_sessionmaker()() as db:
        report = load_content(db, pack, demo_password=password)
    log.info("%s: %s", pack, report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
