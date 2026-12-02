"""Column helpers shared by every model file."""

from datetime import UTC, datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base

__all__ = ["Base", "IdMixin", "TimestampMixin", "enum", "utcnow"]


def utcnow() -> datetime:
    """Naive UTC: MySQL DATETIME has no time zone, so every timestamp is UTC."""
    return datetime.now(UTC).replace(tzinfo=None)


def enum(*values: str, name: str) -> sa.Enum:
    """A VARCHAR with a CHECK constraint (enforced by MySQL 8 and SQLite).

    Not a native MySQL ENUM, so the same migration works on both databases.
    Adding a value later is a migration that changes the CHECK constraint.
    """
    return sa.Enum(*values, name=name, native_enum=False, create_constraint=True,
                   length=max(len(v) for v in values), validate_strings=True)


class IdMixin:
    id: Mapped[int] = mapped_column(primary_key=True)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(default=utcnow, server_default=sa.func.now())
