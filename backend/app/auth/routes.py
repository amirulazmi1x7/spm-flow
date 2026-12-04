"""Register, sign in, sign out, current user (design-notes §11).

Passwords are stored as argon2 hashes (`auth/passwords.py`). Signing in creates a
session: a random token in an httpOnly cookie, stored in `sessions` only as its
SHA-256. `core/deps.py` reads that cookie on every request.

Demo accounts (backend/seed/accounts.json) sign in with DEMO_PASSWORD; without it
they have no usable password.
"""

import secrets
from datetime import timedelta
from functools import cache

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.auth.passwords import hash_password, verify_password
from app.auth.rate_limit import login_limiter
from app.auth.schemas import LoginRequest, RegisterRequest, UserOut
from app.core.config import get_settings
from app.core.db import get_db
from app.core.deps import CurrentUser, get_current_user, hash_session_token
from app.core.errors import Conflict, TooManyRequests, Unauthorized
from app.models import User, UserSession
from app.models.base import utcnow

router = APIRouter(prefix="/auth", tags=["auth"])


@cache
def _dummy_hash() -> str:
    """Checked when the email is unknown, so unknown and known emails take the same time."""
    return hash_password(secrets.token_urlsafe(16))


def _start_session(db: Session, response: Response, user: User) -> UserOut:
    settings = get_settings()
    token = secrets.token_urlsafe(32)
    db.add(UserSession(token_hash=hash_session_token(token), user_id=user.id,
                       expires_at=utcnow() + timedelta(hours=settings.session_ttl_hours)))
    db.commit()
    response.set_cookie(settings.session_cookie_name, token, max_age=settings.session_ttl_hours * 3600,
                        httponly=True, secure=settings.cookie_secure, samesite="lax", path="/")
    return UserOut(id=user.id, email=user.email, role=user.role, approved=user.approved)


@router.post("/register", status_code=status.HTTP_201_CREATED, response_model=UserOut)
def register(body: RegisterRequest, response: Response, db: Session = Depends(get_db)) -> UserOut:
    """Create an account and sign in. A student by default; `is_teacher` makes an unapproved teacher."""
    email = body.email.strip().lower()
    if db.scalar(select(User.id).where(User.email == email)) is not None:
        raise Conflict("An account with this email already exists.", code="email_taken")
    user = User(email=email, password_hash=hash_password(body.password),
                role="teacher" if body.is_teacher else "student", approved=not body.is_teacher)
    db.add(user)
    db.flush()
    return _start_session(db, response, user)


@router.post("/login", response_model=UserOut)
def login(body: LoginRequest, response: Response, db: Session = Depends(get_db)) -> UserOut:
    """Sign in and set the session cookie.

    401 `invalid_credentials` for a wrong email or password; 429 `rate_limited` after
    5 wrong passwords for the same email in 15 minutes.
    """
    email = body.email.strip().lower()
    if login_limiter.is_locked(email):
        raise TooManyRequests("Too many failed sign-ins. Please wait 15 minutes and try again.")
    user = db.scalar(select(User).where(User.email == email))
    password_ok = verify_password(user.password_hash if user else _dummy_hash(), body.password)
    if user is None or not password_ok:
        login_limiter.record_failure(email)
        raise Unauthorized("Wrong email or password.", code="invalid_credentials")
    login_limiter.clear(email)
    return _start_session(db, response, user)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(request: Request, user: CurrentUser = Depends(get_current_user),
           db: Session = Depends(get_db)) -> Response:
    settings = get_settings()
    token = request.cookies.get(settings.session_cookie_name, "")
    db.execute(delete(UserSession).where(UserSession.token_hash == hash_session_token(token)))
    db.commit()
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    response.delete_cookie(settings.session_cookie_name, path="/")
    return response


@router.get("/me", response_model=UserOut)
def me(user: CurrentUser = Depends(get_current_user)) -> UserOut:
    return UserOut(id=user.id, email=user.email, role=user.role, approved=user.approved)
