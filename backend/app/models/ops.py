"""Operational tables: the job queue, the model-call cost log, and Ask-box history."""

from datetime import datetime
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TimestampMixin, enum

JOB_TYPES = ("mark_answer", "extract_paper", "embed_textbook")
JOB_STATUSES = ("queued", "running", "done", "failed")
LLM_CALL_STATUSES = ("ok", "error", "timeout", "invalid_output")


class Job(IdMixin, TimestampMixin, Base):
    __tablename__ = "jobs"
    __table_args__ = (
        sa.Index("ix_jobs_claim", "status", "priority", "created_at"),  # next queued job
        sa.Index("ix_jobs_lease", "status", "locked_until"),  # expired leases
    )

    type: Mapped[str] = mapped_column(enum(*JOB_TYPES, name="job_type"))
    payload: Mapped[dict] = mapped_column(sa.JSON)  # e.g. {"answer_id": 812}
    status: Mapped[str] = mapped_column(enum(*JOB_STATUSES, name="job_status"), default="queued")
    # Higher runs first: marking jobs outrank extraction.
    priority: Mapped[int] = mapped_column(sa.SmallInteger, default=0)
    progress: Mapped[str | None] = mapped_column(sa.String(100))  # e.g. "page 14 of 57"
    attempts: Mapped[int] = mapped_column(sa.SmallInteger, default=0)
    max_attempts: Mapped[int] = mapped_column(sa.SmallInteger, default=3)
    locked_by: Mapped[str | None] = mapped_column(sa.String(100))
    locked_until: Mapped[datetime | None]
    error: Mapped[str | None] = mapped_column(sa.Text)
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]


class LlmCall(IdMixin, TimestampMixin, Base):
    """Every model call, written by llm/ only. Daily limits count these rows."""

    __tablename__ = "llm_calls"
    __table_args__ = (sa.Index(None, "user_id", "created_at"), sa.Index(None, "created_at"))

    purpose: Mapped[str] = mapped_column(sa.String(30))  # marking, ask, explanation, extraction_paper, …
    model: Mapped[str] = mapped_column(sa.String(100))
    user_id: Mapped[int | None] = mapped_column(sa.ForeignKey("users.id", ondelete="SET NULL"))
    input_tokens: Mapped[int] = mapped_column(default=0)
    output_tokens: Mapped[int] = mapped_column(default=0)
    cost_usd: Mapped[Decimal] = mapped_column(sa.Numeric(10, 6), default=Decimal(0))
    latency_ms: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(enum(*LLM_CALL_STATUSES, name="llm_call_status"))
    error: Mapped[str | None] = mapped_column(sa.String(500))  # never student text


class AskMessage(IdMixin, TimestampMixin, Base):
    """One "Ask about this question" exchange; also the cache for identical questions."""

    __tablename__ = "ask_messages"
    __table_args__ = (sa.Index(None, "sub_question_id", "question_hash"),)

    student_id: Mapped[int] = mapped_column(sa.ForeignKey("users.id", ondelete="CASCADE"), index=True)
    sub_question_id: Mapped[int] = mapped_column(sa.ForeignKey("sub_questions.id", ondelete="CASCADE"))
    question: Mapped[str] = mapped_column(sa.Text)
    question_hash: Mapped[str] = mapped_column(sa.String(64))  # SHA-256 of the normalised question
    response: Mapped[dict | None] = mapped_column(sa.JSON)  # {"covered", "sentences": [...]}
    covered: Mapped[bool | None]
    model: Mapped[str] = mapped_column(sa.String(100))
