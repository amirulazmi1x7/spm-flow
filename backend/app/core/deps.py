"""Who is calling: `get_current_user` and `require_role(...)`.

Every route except sign-in, register and health depends on one of these.
The user and role are read from the database on every request, so a role
change or a teacher approval takes effect immediately.

    @router.get("/attempts")
    def my_attempts(user: CurrentUser = Depends(require_role("student"))): ...

The session cookie is created by auth/ (sign-in); this module only reads it.
Switching to another sign-in provider later means rewriting
`get_current_user` only.
"""

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db
from app.core.errors import Forbidden, Unauthorized
from app.models import User, UserSession
from app.models.base import utcnow

Role = Literal["student", "teacher", "admin"]


@dataclass(frozen=True)
class CurrentUser:
    id: int
    email: str
    role: Role
    approved: bool


def hash_session_token(token: str) -> str:
    """The database stores only this hash, never the cookie value itself."""
    return hashlib.sha256(token.encode()).hexdigest()


def get_current_user(request: Request, db: Session = Depends(get_db)) -> CurrentUser:
    """The signed-in user, or 401 if the session cookie is missing, unknown or expired."""
    token = request.cookies.get(get_settings().session_cookie_name)
    if not token:
        raise Unauthorized("Please sign in.")
    row = db.execute(
        select(User)
        .join(UserSession, UserSession.user_id == User.id)
        .where(UserSession.token_hash == hash_session_token(token), UserSession.expires_at > utcnow())
    ).scalar_one_or_none()
    if row is None:
        raise Unauthorized("Your session has expired. Please sign in again.")
    return CurrentUser(id=row.id, email=row.email, role=row.role, approved=row.approved)  # type: ignore[arg-type]


def require_role(*roles: Role) -> Callable[..., CurrentUser]:
    """Dependency that allows only the given roles (403 otherwise).

    Teachers must also be approved by an admin. The returned function is
    tagged with `allowed_roles`, so tests can check every route's roles.
    """
    if not roles:
        raise ValueError("require_role needs at least one role")

    def dependency(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if user.role not in roles:
            raise Forbidden("You don't have access to this page.")
        if user.role == "teacher" and not user.approved:
            raise Forbidden("Your teacher account is waiting for an admin's approval.",
                            code="teacher_not_approved")
        return user

    dependency.allowed_roles = frozenset(roles)  # type: ignore[attr-defined]
    return dependency
