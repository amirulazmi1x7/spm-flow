"""Stub routes: they answer, their fixtures match the response models, and auth is real.

FastAPI validates every stub's fixture against the route's response model
(unknown fields are an error), so a fixture that drifts from the contract
fails here. Delete a route's cases when the route becomes real.
"""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.db import get_db


@pytest.fixture
def make_client(db_session, monkeypatch) -> Iterator:
    clients: list[TestClient] = []

    def make(*, stub_auth: bool = True) -> TestClient:
        monkeypatch.setenv("STUB_AUTH", "true" if stub_auth else "false")
        get_settings.cache_clear()
        from app.main import create_app

        app = create_app()
        app.dependency_overrides[get_db] = lambda: db_session
        client = TestClient(app)
        clients.append(client)
        return client

    yield make
    get_settings.cache_clear()


def signed_in(make_client, email: str = "student@demo.test") -> TestClient:
    client = make_client()
    assert client.post("/api/auth/login", json={"email": email, "password": "anything"}).status_code == 200
    return client


# --- stub sign-in -----------------------------------------------------------------

def test_stub_sign_in_is_off_by_default(make_client):
    response = make_client(stub_auth=False).post("/api/auth/login",
                                                 json={"email": "student@demo.test", "password": "x"})
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "sign_in_not_built"


def test_demo_account_signs_in_and_out(make_client):
    client = signed_in(make_client, "teacher@demo.test")
    assert client.get("/api/auth/me").json()["role"] == "teacher"
    cookie = client.cookies.get(get_settings().session_cookie_name)
    assert cookie and len(cookie) >= 40

    assert client.post("/api/auth/logout").status_code == 204
    client.cookies.set(get_settings().session_cookie_name, cookie)  # the old token no longer works
    assert client.get("/api/auth/me").status_code == 401


def test_session_cookie_is_http_only(make_client):
    response = make_client().post("/api/auth/login", json={"email": "admin@demo.test", "password": "x"})
    assert "httponly" in response.headers["set-cookie"].lower()


def test_unknown_email_cannot_sign_in(make_client):
    response = make_client().post("/api/auth/login", json={"email": "nobody@demo.test", "password": "x"})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_credentials"


def test_register_makes_a_student_or_a_pending_teacher(make_client):
    client = make_client()
    body = {"email": "New.Student@Example.test", "password": "long enough"}
    response = client.post("/api/auth/register", json=body)
    assert response.status_code == 201
    assert response.json() | {"id": 0} == {"id": 0, "email": "new.student@example.test",
                                           "role": "student", "approved": True}
    assert client.post("/api/auth/register", json=body).json()["error"]["code"] == "email_taken"

    teacher = make_client().post("/api/auth/register",
                                 json={"email": "t@example.test", "password": "long enough",
                                       "is_teacher": True}).json()
    assert (teacher["role"], teacher["approved"]) == ("teacher", False)


def test_pending_teacher_is_refused_with_its_own_code(make_client):
    client = signed_in(make_client, "pending.teacher@demo.test")
    response = client.get("/api/answers/1023/result")
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "teacher_not_approved"


# --- student stubs --------------------------------------------------------------------

STUDENT_GETS = [
    "/api/papers",
    "/api/papers/1",
    "/api/attempts",
    "/api/attempts/101",
    "/api/attempts/101/status",
    "/api/answers/1023/result",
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
    ("POST", "/api/attempts", {"paper_id": 1}, 201),
    ("POST", "/api/attempts", {"paper_id": 1, "start_fresh": True}, 201),
    ("PUT", "/api/attempts/101/answers/23", {"body": "Lactic acid accumulates."}, 200),
    ("POST", "/api/attempts/101/sub-questions/23/mark", None, 202),
    ("POST", "/api/attempts/101/mark-written", None, 202),
    ("POST", "/api/verdicts/5004/review-requests", {"reason": "Same idea."}, 201),
    ("POST", "/api/sub-questions/23/ask", {"question": "Why is it called oxygen debt?"}, 200),
])
def test_student_write_stubs_answer(make_client, method, path, body, status):
    assert signed_in(make_client).request(method, path, json=body).status_code == status


def test_saved_answer_is_echoed_back(make_client):
    answer = signed_in(make_client).put("/api/attempts/101/answers/23", json={"body": "abc"}).json()
    assert (answer["sub_question_id"], answer["body"], answer["marking_status"]) == (23, "abc", "draft")


def test_requested_ids_are_used(make_client):
    client = signed_in(make_client)
    assert client.get("/api/papers/4").json()["id"] == 4
    assert client.get("/api/attempts/77/status").json()["attempt_id"] == 77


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
