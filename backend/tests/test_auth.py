"""Real sign-in: register, login (argon2 check, rate limit), logout, me. STUB_AUTH plays no part.

Demo accounts come from the seed with DEMO_TEST_PASSWORD (conftest); every password here is fake.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.auth.passwords import NO_PASSWORD
from app.auth.rate_limit import MAX_FAILURES, WINDOW_SECONDS, login_limiter
from app.core.config import get_settings
from app.core.db import get_db
from app.models import User

DEMO_TEST_PASSWORD = "demo password for tests"  # noqa: S105  (same as conftest)

NEW_PASSWORD = "a new long password"  # noqa: S105


@pytest.fixture
def app(seeded, monkeypatch):
    monkeypatch.delenv("STUB_AUTH", raising=False)
    get_settings.cache_clear()
    from app.main import create_app

    def get_test_db():
        with seeded() as session:
            yield session

    application = create_app()
    application.dependency_overrides[get_db] = get_test_db
    yield application
    get_settings.cache_clear()


@pytest.fixture
def client(app) -> TestClient:
    return TestClient(app)


def login(client: TestClient, email: str, password: str = DEMO_TEST_PASSWORD):
    return client.post("/api/auth/login", json={"email": email, "password": password})


def error_code(response) -> str:
    return response.json()["error"]["code"]


# --- register -------------------------------------------------------------------------

def test_register_makes_an_approved_student_and_signs_in(client, seeded):
    response = client.post("/api/auth/register",
                           json={"email": "New.Student@Example.test", "password": NEW_PASSWORD})
    assert response.status_code == 201
    assert response.json() | {"id": 0} == {"id": 0, "email": "new.student@example.test",
                                           "role": "student", "approved": True}
    assert "httponly" in response.headers["set-cookie"].lower()
    assert client.get("/api/auth/me").json()["email"] == "new.student@example.test"

    with seeded() as db:
        stored = db.scalar(select(User.password_hash).where(User.email == "new.student@example.test"))
    assert stored.startswith("$argon2id$")
    assert NEW_PASSWORD not in stored


def test_registered_password_signs_in_again(app):
    TestClient(app).post("/api/auth/register", json={"email": "s@example.test", "password": NEW_PASSWORD})
    assert login(TestClient(app), "S@example.test", NEW_PASSWORD).status_code == 200
    assert login(TestClient(app), "s@example.test", "not the password").status_code == 401


def test_register_teacher_waits_for_approval(client):
    response = client.post("/api/auth/register",
                           json={"email": "t@example.test", "password": NEW_PASSWORD, "is_teacher": True})
    assert response.status_code == 201
    assert (response.json()["role"], response.json()["approved"]) == ("teacher", False)
    assert client.get("/api/auth/me").json()["approved"] is False


def test_register_refuses_a_taken_email(client):
    response = client.post("/api/auth/register",
                           json={"email": "Student@Demo.test", "password": NEW_PASSWORD})
    assert response.status_code == 409
    assert error_code(response) == "email_taken"


def test_register_refuses_a_short_password(client):
    response = client.post("/api/auth/register", json={"email": "s@example.test", "password": "short"})
    assert response.status_code == 422
    assert error_code(response) == "invalid_request"


# --- login ----------------------------------------------------------------------------

def test_login_with_the_right_password_sets_an_http_only_cookie(client):
    response = login(client, "Teacher@Demo.test")
    assert response.status_code == 200
    assert response.json()["role"] == "teacher"
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
    assert len(client.cookies.get(get_settings().session_cookie_name)) >= 40
    assert client.get("/api/auth/me").json()["email"] == "teacher@demo.test"


def test_wrong_password_and_unknown_email_get_the_same_answer(client):
    wrong = login(client, "student@demo.test", "wrong password")
    unknown = login(client, "nobody@demo.test")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
    assert error_code(wrong) == "invalid_credentials"
    assert "set-cookie" not in wrong.headers
    assert client.get("/api/auth/me").status_code == 401


def test_account_without_a_password_cannot_sign_in(client, seeded):
    with seeded() as db:
        db.add(User(email="nopass@example.test", password_hash=NO_PASSWORD, role="student", approved=True))
        db.commit()
    assert login(client, "nopass@example.test", NO_PASSWORD).status_code == 401
    assert login(client, "nopass@example.test", "").status_code == 401


def test_pending_teacher_signs_in_but_is_refused_teacher_pages(client):
    response = login(client, "pending.teacher@demo.test")
    assert response.status_code == 200
    assert response.json()["approved"] is False
    refused = client.get("/api/answers/1023/result")
    assert refused.status_code == 403
    assert error_code(refused) == "teacher_not_approved"


# --- rate limit -----------------------------------------------------------------------

def test_too_many_wrong_passwords_lock_the_email(client):
    for _ in range(MAX_FAILURES):
        assert login(client, "student@demo.test", "wrong password").status_code == 401
    locked = login(client, "student@demo.test")  # even the right password
    assert locked.status_code == 429
    assert error_code(locked) == "rate_limited"
    assert "set-cookie" not in locked.headers
    assert login(client, "teacher@demo.test").status_code == 200  # other accounts unaffected


def test_lock_counts_the_email_case_insensitively(client):
    for i in range(MAX_FAILURES):
        login(client, "STUDENT@demo.test" if i % 2 else "student@demo.test", "wrong password")
    assert login(client, "Student@Demo.Test").status_code == 429


def test_lock_ends_after_the_window(client, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(login_limiter, "clock", lambda: now[0])
    for _ in range(MAX_FAILURES):
        login(client, "student@demo.test", "wrong password")
    assert login(client, "student@demo.test").status_code == 429
    now[0] += WINDOW_SECONDS
    assert login(client, "student@demo.test").status_code == 200


def test_successful_login_clears_earlier_failures(client):
    for _ in range(MAX_FAILURES - 1):
        login(client, "student@demo.test", "wrong password")
    assert login(client, "student@demo.test").status_code == 200
    for _ in range(MAX_FAILURES - 1):
        login(client, "student@demo.test", "wrong password")
    assert login(client, "student@demo.test").status_code == 200


# --- logout and me --------------------------------------------------------------------

def test_logout_ends_the_session(client):
    login(client, "admin@demo.test")
    assert client.get("/api/auth/me").json()["role"] == "admin"
    cookie = client.cookies.get(get_settings().session_cookie_name)

    assert client.post("/api/auth/logout").status_code == 204
    assert client.get("/api/auth/me").status_code == 401
    client.cookies.set(get_settings().session_cookie_name, cookie)  # the old token no longer works
    assert client.get("/api/auth/me").status_code == 401


def test_me_and_logout_need_a_session(client):
    assert client.get("/api/auth/me").status_code == 401
    assert client.post("/api/auth/logout").status_code == 401
