"""Admin: list accounts and approve pending teachers. Made-up accounts only."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.auth.passwords import hash_password
from app.core.db import get_db
from app.models import User

PASSWORD = "admin-users-test-password"


@pytest.fixture
def accounts(db_session) -> Iterator[dict]:
    """A student, an approved teacher, a pending teacher and an admin, each signed in."""
    from app.main import create_app

    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    password_hash = hash_password(PASSWORD)
    people = {"student": ("student", True), "teacher": ("teacher", True),
              "pending": ("teacher", False), "admin": ("admin", True)}
    for name, (role, approved) in people.items():
        db_session.add(User(email=f"{name}@demo.test", password_hash=password_hash, role=role,
                            approved=approved))
    db_session.commit()

    found = {"db": db_session}
    for name in people:
        client = TestClient(app)
        response = client.post("/api/auth/login", json={"email": f"{name}@demo.test", "password": PASSWORD})
        assert response.status_code == 200, response.text
        found[name] = client
        found[f"{name}_id"] = response.json()["id"]
    yield found


def test_admin_lists_every_account_oldest_first(accounts):
    response = accounts["admin"].get("/api/admin/users")

    assert response.status_code == 200
    assert [u["email"] for u in response.json()] == [
        "student@demo.test", "teacher@demo.test", "pending@demo.test", "admin@demo.test"]
    assert set(response.json()[0]) == {"id", "email", "role", "approved", "created_at"}


def test_admin_filters_pending_teachers_and_roles(accounts):
    pending = accounts["admin"].get("/api/admin/users", params={"pending": "true"}).json()
    teachers = accounts["admin"].get("/api/admin/users", params={"role": "teacher"}).json()

    assert [(u["email"], u["approved"]) for u in pending] == [("pending@demo.test", False)]
    assert [u["email"] for u in teachers] == ["teacher@demo.test", "pending@demo.test"]


def test_an_approved_teacher_can_use_teacher_endpoints_in_the_same_session(accounts):
    assert accounts["pending"].get("/api/teacher/review-requests").status_code == 403

    response = accounts["admin"].post(f"/api/admin/users/{accounts['pending_id']}/approve")

    assert response.status_code == 200
    assert response.json()["approved"] is True
    assert accounts["pending"].get("/api/teacher/review-requests").status_code == 200
    assert accounts["admin"].get("/api/admin/users", params={"pending": "true"}).json() == []


def test_approving_an_approved_teacher_changes_nothing(accounts):
    response = accounts["admin"].post(f"/api/admin/users/{accounts['teacher_id']}/approve")

    assert response.status_code == 200
    assert response.json()["approved"] is True


@pytest.mark.parametrize("who", ["student", "admin"])
def test_only_teachers_can_be_approved(accounts, who):
    response = accounts["admin"].post(f"/api/admin/users/{accounts[f'{who}_id']}/approve")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "not_a_teacher"


def test_unknown_account_is_not_found(accounts):
    assert accounts["admin"].post("/api/admin/users/9999/approve").status_code == 404


@pytest.mark.parametrize("who", ["student", "teacher", "pending"])
def test_only_admins_list_or_approve_accounts(accounts, who):
    client = accounts[who]

    assert client.get("/api/admin/users").status_code == 403
    assert client.post(f"/api/admin/users/{accounts['pending_id']}/approve").status_code == 403
    db = accounts["db"]
    db.expire_all()
    assert db.scalar(select(User.approved).where(User.email == "pending@demo.test")) is False
