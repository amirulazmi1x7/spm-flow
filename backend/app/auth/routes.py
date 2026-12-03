"""Register, sign in, sign out, current user. STUB until Hazim's real sign-in (Dec 2).

What is real already: sessions (a random cookie token, stored as its SHA-256),
the cookie settings, `/logout` and `/me`. What is stubbed: register stores no
password, and login checks no password. Both work only with STUB_AUTH=true
(local development; refused in production at startup). With STUB_AUTH off
they return 503, so a stub can never sign anyone in on the VM.

Stub accounts: any email in DEMO_ACCOUNTS signs in (created on first use),
as does any account made through the stub register.
"""

import secrets
from datetime import timedelta

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.auth.schemas import LoginRequest, RegisterRequest, UserOut
from app.core.config import get_settings
from app.core.db import get_db
from app.core.deps import CurrentUser, get_current_user, hash_session_token
from app.core.errors import Conflict, ServiceUnavailable, Unauthorized
from app.models import User, UserSession
from app.models.base import utcnow

router = APIRouter(prefix="/auth", tags=["auth"])

# email → (role, approved). The demo seed creates the same accounts.
DEMO_ACCOUNTS = {
    "student@demo.test": ("student", True),
    "teacher@demo.test": ("teacher", True),
    "pending.teacher@demo.test": ("teacher", False),
    "admin@demo.test": ("admin", True),
}
# Not an argon2 hash, so real login never accepts it.
STUB_PASSWORD_HASH = "stub:no-password"  # noqa: S105


def _require_stub_auth() -> None:
    if not get_settings().stub_auth:
        raise ServiceUnavailable("Sign-in isn't built yet. For local development set STUB_AUTH=true.",
                                 code="sign_in_not_built")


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
    """Create an account and sign in. Always a student; `is_teacher` makes a pending teacher."""
    _require_stub_auth()
    email = body.email.strip().lower()
    if db.scalar(select(User.id).where(User.email == email)) is not None:
        raise Conflict("An account with this email already exists.", code="email_taken")
    user = User(email=email, password_hash=STUB_PASSWORD_HASH,
                role="teacher" if body.is_teacher else "student", approved=not body.is_teacher)
    db.add(user)
    db.flush()
    return _start_session(db, response, user)


@router.post("/login", response_model=UserOut)
def login(body: LoginRequest, response: Response, db: Session = Depends(get_db)) -> UserOut:
    """Sign in and set the session cookie. (Real version: argon2 check and a rate limit.)"""
    _require_stub_auth()
    email = body.email.strip().lower()
    user = db.scalar(select(User).where(User.email == email))
    if user is None and email in DEMO_ACCOUNTS:
        role, approved = DEMO_ACCOUNTS[email]
        user = User(email=email, password_hash=STUB_PASSWORD_HASH, role=role, approved=approved)
        db.add(user)
        db.flush()
    if user is None:
        raise Unauthorized("Wrong email or password.", code="invalid_credentials")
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
