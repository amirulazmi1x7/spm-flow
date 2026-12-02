"""Teacher reviews of single points, and wordings teachers suggest for a scheme point."""

from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TimestampMixin, enum

REVIEW_STATUSES = ("waiting", "kept", "awarded")
WORDING_STATUSES = ("pending", "approved", "rejected")
WORDING_MAX_LENGTH = 500  # accepted wordings go into every marking prompt for their point


class ReviewRequest(IdMixin, TimestampMixin, Base):
    __tablename__ = "review_requests"

    point_verdict_id: Mapped[int] = mapped_column(
        sa.ForeignKey("point_verdicts.id", ondelete="CASCADE"), unique=True  # at most one per verdict
    )
    student_id: Mapped[int] = mapped_column(sa.ForeignKey("users.id", ondelete="CASCADE"), index=True)
    teacher_id: Mapped[int | None] = mapped_column(sa.ForeignKey("users.id", ondelete="SET NULL"))
    reason: Mapped[str] = mapped_column(sa.Text)
    status: Mapped[str] = mapped_column(enum(*REVIEW_STATUSES, name="review_status"),
                                        default="waiting", index=True)
    teacher_comment: Mapped[str | None] = mapped_column(sa.Text)
    decided_at: Mapped[datetime | None]


class AcceptedWording(IdMixin, TimestampMixin, Base):
    __tablename__ = "accepted_wordings"

    scheme_point_id: Mapped[int] = mapped_column(sa.ForeignKey("scheme_points.id", ondelete="CASCADE"),
                                                 index=True)
    wording: Mapped[str] = mapped_column(sa.String(WORDING_MAX_LENGTH))
    status: Mapped[str] = mapped_column(enum(*WORDING_STATUSES, name="wording_status"),
                                        default="pending", index=True)
    suggested_by: Mapped[int | None] = mapped_column(sa.ForeignKey("users.id", ondelete="SET NULL"))
    review_request_id: Mapped[int | None] = mapped_column(
        sa.ForeignKey("review_requests.id", ondelete="SET NULL"))
    decided_by: Mapped[int | None] = mapped_column(sa.ForeignKey("users.id", ondelete="SET NULL"))
    decided_at: Mapped[datetime | None]
