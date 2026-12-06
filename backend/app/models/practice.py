"""Attempts, answer versions and the marking verdicts per scheme point."""

from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TimestampMixin, enum, utcnow

ATTEMPT_STATUSES = ("active", "closed")
MARKING_STATUSES = ("draft", "queued", "marking", "marked", "failed")  # failed = "couldn't be marked"
VERDICTS = ("hit", "close", "miss")
ISSUES = ("none", "absent", "loose_wording", "missing_qualifier", "wrong_term",
          "misspelled_key_term", "incorrect", "contradiction", "rejected_wording")


class Attempt(IdMixin, TimestampMixin, Base):
    __tablename__ = "attempts"
    __table_args__ = (
        # One active attempt per student and paper, enforced by the database even
        # for two simultaneous "Start fresh" requests. `active_key` is 1 for the
        # active attempt and NULL otherwise; NULLs never collide in a unique index.
        sa.UniqueConstraint("student_id", "paper_id", "active_key", name="uq_attempts_one_active"),
    )

    student_id: Mapped[int] = mapped_column(sa.ForeignKey("users.id", ondelete="CASCADE"), index=True)
    paper_id: Mapped[int] = mapped_column(sa.ForeignKey("papers.id"))
    status: Mapped[str] = mapped_column(enum(*ATTEMPT_STATUSES, name="attempt_status"), default="active")
    active_key: Mapped[int | None] = mapped_column(
        sa.SmallInteger, sa.Computed("CASE WHEN status = 'active' THEN 1 ELSE NULL END", persisted=True)
    )
    closed_at: Mapped[datetime | None]  # set by "Start fresh"


class Answer(IdMixin, TimestampMixin, Base):
    """One version of one sub-question's answer. A rewrite after marking is version n + 1."""

    __tablename__ = "answers"
    __table_args__ = (sa.UniqueConstraint("attempt_id", "sub_question_id", "version"),)

    attempt_id: Mapped[int] = mapped_column(sa.ForeignKey("attempts.id", ondelete="CASCADE"))
    sub_question_id: Mapped[int] = mapped_column(sa.ForeignKey("sub_questions.id"), index=True)
    version: Mapped[int] = mapped_column(sa.SmallInteger, default=1)
    body: Mapped[str] = mapped_column(sa.Text, default="")
    marks_awarded: Mapped[int | None] = mapped_column(sa.SmallInteger)  # computed by code from verdicts
    marking_status: Mapped[str] = mapped_column(enum(*MARKING_STATUSES, name="marking_status"),
                                                default="draft")
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow,
                                                 server_default=sa.func.now())
    marked_at: Mapped[datetime | None]
    # Marking-cache key of the inputs this version was marked with (marking/cache.py); set only
    # together with a complete result, so a keyed answer's verdicts can be reused.
    marking_key: Mapped[str | None] = mapped_column(sa.String(64), index=True)


class PointVerdict(IdMixin, TimestampMixin, Base):
    """The AI's verdict on one scheme point, after the code checks. Never edited by a teacher:
    a teacher's award lives on the review request, so the AI verdict stays for the evaluation."""

    __tablename__ = "point_verdicts"
    __table_args__ = (sa.UniqueConstraint("answer_id", "scheme_point_id"),)

    answer_id: Mapped[int] = mapped_column(sa.ForeignKey("answers.id", ondelete="CASCADE"))
    scheme_point_id: Mapped[int] = mapped_column(sa.ForeignKey("scheme_points.id"), index=True)
    verdict: Mapped[str] = mapped_column(enum(*VERDICTS, name="verdict"))
    issue: Mapped[str] = mapped_column(enum(*ISSUES, name="verdict_issue"))
    quote: Mapped[str | None] = mapped_column(sa.Text)
    quote_found: Mapped[bool] = mapped_column(default=False)
    intended_term: Mapped[str | None] = mapped_column(sa.String(100))  # for misspelled_key_term
    awarded: Mapped[bool] = mapped_column(default=False)  # decided by code (rules.py)
    note: Mapped[str | None] = mapped_column(sa.String(255))  # e.g. the lenient F + P note
    reason: Mapped[str] = mapped_column(sa.String(300))
    model: Mapped[str] = mapped_column(sa.String(100))
    prompt_version: Mapped[str] = mapped_column(sa.String(20))
