"""The two built-in textbooks: page images, retrieval chunks and scheme-point links."""

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, enum

CHUNK_TYPES = ("text", "figure", "table")


class TextbookPage(IdMixin, Base):
    __tablename__ = "textbook_pages"
    __table_args__ = (sa.UniqueConstraint("form", "printed_page"),)

    form: Mapped[int] = mapped_column(sa.SmallInteger)
    printed_page: Mapped[int] = mapped_column(sa.SmallInteger)  # the source of truth for citations
    pdf_page: Mapped[int] = mapped_column(sa.SmallInteger)
    image_path: Mapped[str] = mapped_column(sa.String(500))  # relative to FILES_DIR


class TextbookChunk(IdMixin, Base):
    __tablename__ = "textbook_chunks"
    __table_args__ = (sa.Index(None, "form", "chapter"),)

    topic_id: Mapped[int | None] = mapped_column(sa.ForeignKey("topics.id", ondelete="SET NULL"), index=True)
    form: Mapped[int] = mapped_column(sa.SmallInteger)
    chapter: Mapped[int] = mapped_column(sa.SmallInteger)
    section_code: Mapped[str] = mapped_column(sa.String(16))
    type: Mapped[str] = mapped_column(enum(*CHUNK_TYPES, name="chunk_type"))
    content: Mapped[str] = mapped_column(sa.Text)  # starts with the context header
    page_start: Mapped[int] = mapped_column(sa.SmallInteger)  # printed page numbers
    page_end: Mapped[int] = mapped_column(sa.SmallInteger)
    learning_standards: Mapped[list[str]] = mapped_column(sa.JSON, default=list)
    embedding: Mapped[bytes | None] = mapped_column(sa.LargeBinary)  # float32 vector


class SchemePointPage(IdMixin, Base):
    """Scheme point → textbook chunk, precomputed at ingestion (no search at marking time)."""

    __tablename__ = "scheme_point_pages"
    __table_args__ = (sa.UniqueConstraint("scheme_point_id", "chunk_id"),)

    scheme_point_id: Mapped[int] = mapped_column(sa.ForeignKey("scheme_points.id", ondelete="CASCADE"))
    chunk_id: Mapped[int] = mapped_column(sa.ForeignKey("textbook_chunks.id", ondelete="CASCADE"), index=True)
    printed_page: Mapped[int] = mapped_column(sa.SmallInteger)
    rank: Mapped[int] = mapped_column(sa.SmallInteger)  # 1 = best match
