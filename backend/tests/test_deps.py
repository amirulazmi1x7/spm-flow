"""get_current_user and require_role: 401 without a session, 403 for the wrong role."""

from datetime import timedelta

import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.db import get_db
from app.core.deps import CurrentUser, get_current_user, hash_session_token, require_role
from app.core.errors import register_error_handlers
from app.models import User, UserSession
from app.models.base import utcnow


@pytest.fixture
def app_and_db(db_session):
    router = APIRouter()

    @router.get("/me")
    def me(user: CurrentUser = Depends(get_current_user)) -> dict:
        return {"id": user.id, "role": user.role}

    @router.get("/teacher-only")
    def teacher_only(user: CurrentUser = Depends(require_role("teacher"))) -> dict:
        return {"ok": True}

    app = FastAPI()
    register_error_handlers(app)
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db_session
    return TestClient(app), db_session


def sign_in(db, client, *, role: str, approved: bool = True, expires_in=timedelta(hours=1)) -> User:
    user = User(email=f"{role}{approved}@example.test", password_hash="x", role=role, approved=approved)
    db.add(user)
    db.flush()
    token = f"token-{user.id}"
    db.add(UserSession(token_hash=hash_session_token(token), user_id=user.id,
                       expires_at=utcnow() + expires_in))
    db.flush()
    client.cookies.set(get_settings().session_cookie_name, token)
    return user


def test_no_cookie_is_401(app_and_db):
    client, _ = app_and_db
    response = client.get("/me")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "not_signed_in"


def test_valid_session_returns_user(app_and_db):
    client, db = app_and_db
    user = sign_in(db, client, role="student")
    assert client.get("/me").json() == {"id": user.id, "role": "student"}


def test_expired_session_is_401(app_and_db):
    client, db = app_and_db
    sign_in(db, client, role="student", expires_in=timedelta(seconds=-1))
    assert client.get("/me").status_code == 401


def test_unknown_token_is_401(app_and_db):
    client, _ = app_and_db
    client.cookies.set(get_settings().session_cookie_name, "made-up")
    assert client.get("/me").status_code == 401


def test_wrong_role_is_403(app_and_db):
    client, db = app_and_db
    sign_in(db, client, role="student")
    assert client.get("/teacher-only").status_code == 403


def test_unapproved_teacher_is_403(app_and_db):
    client, db = app_and_db
    sign_in(db, client, role="teacher", approved=False)
    response = client.get("/teacher-only")
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "teacher_not_approved"


def test_approved_teacher_is_allowed(app_and_db):
    client, db = app_and_db
    sign_in(db, client, role="teacher", approved=True)
    assert client.get("/teacher-only").json() == {"ok": True}


def test_require_role_records_allowed_roles():
    assert require_role("admin").allowed_roles == frozenset({"admin"})
    with pytest.raises(ValueError):
        require_role()
