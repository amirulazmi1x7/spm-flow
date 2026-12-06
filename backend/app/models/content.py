"""Trial papers and their answer schemes (the trial-paper format, as tables).

papers → questions → sub_questions → scheme_points, plus page images,
per-page extraction results and the DSKP topic list.
"""

from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TimestampMixin, enum, utcnow

PAPER_STATUSES = ("needs_pages", "extracting", "needs_check", "published", "unpublished", "failed")
PAGE_KINDS = ("question", "scheme")
ANSWER_TYPES = ("text", "drawing", "table", "graph", "calculation")
SCHEME_KINDS = ("exact", "sample", "any_relevant", "f_plus_p")
RULE_TYPES = ("any_n", "all")
EXTRACTION_STATUSES = ("done", "not_found", "failed")


class Topic(IdMixin, Base):
    """One section of the DSKP syllabus list, e.g. Form 4, 9.2."""

    __tablename__ = "topics"
    __table_args__ = (sa.UniqueConstraint("form", "section_code"),)

    form: Mapped[int] = mapped_column(sa.SmallInteger)
    chapter: Mapped[int] = mapped_column(sa.SmallInteger)
    chapter_title: Mapped[str] = mapped_column(sa.String(255))
    section_code: Mapped[str] = mapped_column(sa.String(16))
    title: Mapped[str] = mapped_column(sa.String(255))


class Paper(IdMixin, TimestampMixin, Base):
    __tablename__ = "papers"
    # One paper per identity: a second upload of the same paper is a 409, never a copy.
    __table_args__ = (sa.Index(None, "source", "year", "paper_code", "section", unique=True),)

    source: Mapped[str] = mapped_column(sa.String(100))  # e.g. "Kuala Lumpur"
    year: Mapped[int] = mapped_column(sa.SmallInteger)
    paper_code: Mapped[str] = mapped_column(sa.String(20))  # e.g. "4551/2"
    section: Mapped[str] = mapped_column(sa.String(5))  # "A"
    total_marks: Mapped[int | None] = mapped_column(sa.SmallInteger)
    question_pdf: Mapped[str] = mapped_column(sa.String(255))
    scheme_pdf: Mapped[str] = mapped_column(sa.String(255))
    # Section A page map: {"1": {"question_pages": [2, 3], "scheme_pages": [2]}, ...}, 1-based PDF pages.
    page_map: Mapped[dict | None] = mapped_column(sa.JSON)
    # "needs_pages" = the page map is incomplete, or a question was not found on its pages.
    # "unpublished" = hidden from the library; past attempts stay readable.
    status: Mapped[str] = mapped_column(enum(*PAPER_STATUSES, name="paper_status"), index=True)
    uploaded_by: Mapped[int | None] = mapped_column(sa.ForeignKey("users.id", ondelete="SET NULL"))
    published_at: Mapped[datetime | None]


class PaperPage(IdMixin, Base):
    __tablename__ = "paper_pages"
    __table_args__ = (sa.UniqueConstraint("paper_id", "kind", "page_no"),)

    paper_id: Mapped[int] = mapped_column(sa.ForeignKey("papers.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(enum(*PAGE_KINDS, name="page_kind"))
    page_no: Mapped[int] = mapped_column(sa.SmallInteger)  # 1-based page in the PDF
    image_path: Mapped[str] = mapped_column(sa.String(500))  # relative to FILES_DIR


class Question(IdMixin, Base):
    __tablename__ = "questions"
    __table_args__ = (sa.UniqueConstraint("paper_id", "number"),)

    paper_id: Mapped[int] = mapped_column(sa.ForeignKey("papers.id", ondelete="CASCADE"))
    number: Mapped[int] = mapped_column(sa.SmallInteger)
    stem: Mapped[str] = mapped_column(sa.Text)
    diagram_description: Mapped[str | None] = mapped_column(sa.Text)  # checked by the admin
    question_pages: Mapped[list[int]] = mapped_column(sa.JSON)  # page numbers in the question PDF
    scheme_pages: Mapped[list[int]] = mapped_column(sa.JSON)  # page numbers in the scheme PDF


class SubQuestion(IdMixin, Base):
    __tablename__ = "sub_questions"
    __table_args__ = (sa.UniqueConstraint("question_id", "label"),)

    question_id: Mapped[int] = mapped_column(sa.ForeignKey("questions.id", ondelete="CASCADE"))
    # Stable public ID used by the evaluation set and the content pack, e.g. "sel25-2a-iii".
    ref: Mapped[str] = mapped_column(sa.String(40), unique=True)
    label: Mapped[str] = mapped_column(sa.String(10))  # "a(iii)"
    position: Mapped[int] = mapped_column(sa.SmallInteger)
    prompt: Mapped[str] = mapped_column(sa.Text)
    marks: Mapped[int | None] = mapped_column(sa.SmallInteger)  # blank in a draft; publishing needs it
    task: Mapped[str] = mapped_column(sa.String(20))  # command word: name, state, explain, compare, …
    answer_type: Mapped[str] = mapped_column(enum(*ANSWER_TYPES, name="answer_type"))  # only "text" is marked
    scheme_kind: Mapped[str] = mapped_column(enum(*SCHEME_KINDS, name="scheme_kind"))
    rule_type: Mapped[str] = mapped_column(enum(*RULE_TYPES, name="rule_type"))
    rule_n: Mapped[int | None] = mapped_column(sa.SmallInteger)  # n for "any n"
    # Examiner notes: [{"kind": "accept"|"reject", "text": "...", "point_id": "P2"|null}]
    notes: Mapped[list[dict]] = mapped_column(sa.JSON, default=list)
    extraction_warnings: Mapped[list[str]] = mapped_column(sa.JSON, default=list)
    topic_id: Mapped[int | None] = mapped_column(sa.ForeignKey("topics.id", ondelete="SET NULL"), index=True)


class SchemePoint(IdMixin, Base):
    __tablename__ = "scheme_points"
    __table_args__ = (sa.UniqueConstraint("sub_question_id", "code"),)

    sub_question_id: Mapped[int] = mapped_column(sa.ForeignKey("sub_questions.id", ondelete="CASCADE"))
    code: Mapped[str] = mapped_column(sa.String(10))  # P1, F1, D1, …
    position: Mapped[int] = mapped_column(sa.SmallInteger)
    text: Mapped[str] = mapped_column(sa.Text)
    alternatives: Mapped[list[str]] = mapped_column(sa.JSON, default=list)
    mandatory_terms: Mapped[list[str]] = mapped_column(sa.JSON, default=list)
    # F + P: only an explanation carries `pair`, the code of the fact it explains (P1 → "F1").
    pair: Mapped[str | None] = mapped_column(sa.String(10))
    # Prepared at ingestion, so feedback needs no model call.
    hint: Mapped[str | None] = mapped_column(sa.Text)
    explanation: Mapped[str | None] = mapped_column(sa.Text)


class ExtractionRun(IdMixin, TimestampMixin, Base):
    """One extraction request (a question's pages, or its scheme pages), saved as it finishes.

    Reused while `pages` still match the paper's page map, so a re-run makes
    only missing, failed or changed requests.
    """

    __tablename__ = "extraction_runs"
    __table_args__ = (sa.UniqueConstraint("paper_id", "kind", "question_number"),)

    paper_id: Mapped[int] = mapped_column(sa.ForeignKey("papers.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(enum(*PAGE_KINDS, name="extraction_page_kind"))
    question_number: Mapped[int] = mapped_column(sa.SmallInteger)
    pages: Mapped[list[int]] = mapped_column(sa.JSON)  # the pages sent, in order
    status: Mapped[str] = mapped_column(enum(*EXTRACTION_STATUSES, name="extraction_status"))
    result: Mapped[dict | None] = mapped_column(sa.JSON)
    model: Mapped[str] = mapped_column(sa.String(100))
    error: Mapped[str | None] = mapped_column(sa.Text)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow,
                                                 server_default=sa.func.now())
