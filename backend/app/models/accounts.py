"""Accounts and sign-in sessions."""

from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TimestampMixin, enum

ROLES = ("student", "teacher", "admin")


class User(IdMixin, TimestampMixin, Base):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(sa.String(255), unique=True)
    password_hash: Mapped[str] = mapped_column(sa.String(255))  # argon2
    role: Mapped[str] = mapped_column(enum(*ROLES, name="user_role"))
    # Teachers start unapproved; students and admins are approved.
    approved: Mapped[bool] = mapped_column(default=False, server_default=sa.false())


class UserSession(IdMixin, TimestampMixin, Base):
    """One signed-in browser. The cookie holds a random token; only its hash is stored."""

    __tablename__ = "sessions"

    token_hash: Mapped[str] = mapped_column(sa.String(64), unique=True)  # SHA-256 hex
    user_id: Mapped[int] = mapped_column(sa.ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime] = mapped_column(index=True)
