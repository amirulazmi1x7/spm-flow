"""Stub routes: they answer, their fixtures match the response models, and auth is real.

FastAPI validates every stub's fixture against the route's response model
(unknown fields are an error), so a fixture that drifts from the contract
fails here. Delete a route's cases when the route becomes real.
Sign-in itself is tested in test_auth.py.
"""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.auth.passwords import hash_password
from app.core.config import get_settings
from app.core.db import get_db
from app.models import User

PASSWORD = "stub test password"  # noqa: S105
ROLES = {"student@demo.test": "student", "teacher@demo.test": "teacher", "admin@demo.test": "admin"}


@pytest.fixture
def make_client(db_session) -> Iterator:
    get_settings.cache_clear()
    from app.main import create_app

    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session

    def make() -> TestClient:
        return TestClient(app)

    make.db = db_session
    yield make
    get_settings.cache_clear()


def signed_in(make_client, email: str = "student@demo.test") -> TestClient:
    db = make_client.db
    if db.scalar(select(User.id).where(User.email == email)) is None:
        db.add(User(email=email, password_hash=hash_password(PASSWORD), role=ROLES[email], approved=True))
        db.commit()
    client = make_client()
    assert client.post("/api/auth/login", json={"email": email, "password": PASSWORD}).status_code == 200
    return client

# --- student stubs --------------------------------------------------------------------

STUDENT_GETS = [
    "/api/papers",
    "/api/papers/1",
    "/api/verdicts/5001/scheme-point",
    "/api/verdicts/5004/explanation",
    "/api/sub-questions/23/study-pages",
    "/api/attempts/101/summary",
    "/api/me/summary",
    "/api/me/review-requests",
]


@pytest.mark.parametrize("path", STUDENT_GETS)
def test_student_get_stubs_answer(make_client, path):
    assert signed_in(make_client).get(path).status_code == 200


@pytest.mark.parametrize("method,path,body,status", [
    ("POST", "/api/verdicts/5004/review-requests", {"reason": "Same idea."}, 201),
    ("POST", "/api/sub-questions/23/ask", {"question": "Why is it called oxygen debt?"}, 200),
])
def test_student_write_stubs_answer(make_client, method, path, body, status):
    assert signed_in(make_client).request(method, path, json=body).status_code == status


def test_requested_ids_are_used(make_client):
    client = signed_in(make_client)
    assert client.get("/api/papers/4").json()["id"] == 4


def test_page_images_are_images(make_client):
    client = signed_in(make_client)
    assert client.get("/api/papers/1/pages/3").headers["content-type"].startswith("image/")
    assert client.get("/api/textbook/4/pages/142").headers["content-type"].startswith("image/")
    assert client.get("/api/textbook/3/pages/142").status_code == 422


def test_too_long_answer_is_rejected(make_client):
    response = signed_in(make_client).put("/api/attempts/101/answers/23", json={"body": "x" * 3001})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"


def test_unknown_request_field_is_rejected(make_client):
    response = signed_in(make_client).post("/api/attempts", json={"paper_id": 1, "fresh": True})
    assert response.status_code == 422


def test_student_routes_need_sign_in_and_the_student_role(make_client):
    assert make_client().get("/api/attempts").status_code == 401
    assert signed_in(make_client, "teacher@demo.test").get("/api/attempts").status_code == 403
    assert signed_in(make_client, "admin@demo.test").get("/api/me/summary").status_code == 403
