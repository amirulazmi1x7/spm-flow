"""Admin: accounts and teacher approvals (spec API table: /admin/users).

A teacher who registers starts with approved = false and gets 403 on teacher endpoints.
`core/deps.py` reads the user from the database on every request, so an approval takes
effect on the teacher's next request, without signing in again.
"""

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.schemas import AdminUserOut
from app.core.db import get_db
from app.core.deps import CurrentUser, Role, require_role
from app.core.errors import Conflict, NotFound
from app.models import User

router = APIRouter(prefix="/admin/users", tags=["admin"])
admin = require_role("admin")


def _out(user: User) -> AdminUserOut:
    return AdminUserOut(id=user.id, email=user.email, role=user.role,  # type: ignore[arg-type]
                        approved=user.approved, created_at=user.created_at)


@router.get("", response_model=list[AdminUserOut])
def list_users(role: Role | None = None, pending: bool = False,
               user: CurrentUser = Depends(admin), db: Session = Depends(get_db)) -> list[AdminUserOut]:
    """Accounts, oldest first. `pending=true` lists only teachers waiting for approval."""
    query = select(User).order_by(User.created_at, User.id)
    if role is not None:
        query = query.where(User.role == role)
    if pending:
        query = query.where(User.role == "teacher", User.approved.is_(False))
    return [_out(u) for u in db.scalars(query)]


@router.post("/{user_id}/approve", response_model=AdminUserOut)
def approve_teacher(user_id: int, user: CurrentUser = Depends(admin),
                    db: Session = Depends(get_db)) -> AdminUserOut:
    """Approve a teacher account. Approving an approved teacher changes nothing.
    409 `not_a_teacher` for students and admins."""
    target = db.get(User, user_id)
    if target is None:
        raise NotFound("This account was not found.")
    if target.role != "teacher":
        raise Conflict("Only teacher accounts need approval.", code="not_a_teacher")
    if not target.approved:
        target.approved = True
        db.commit()
    return _out(target)
