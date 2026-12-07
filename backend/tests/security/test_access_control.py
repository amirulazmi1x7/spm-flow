"""Access control over HTTP: every route the app serves, called with each kind of session.

Spec (Roles and access control; schedule Dec 5, "Security tests pass in CI"):
- every route except sign-in, register and health needs a signed-in user (401 otherwise);
- every admin and teacher endpoint returns 403 for a student session;
- a pending teacher gets 403 on teacher and admin endpoints;
- student A gets 404 for student B's attempt, answers and verdicts.

Routes come from the OpenAPI document, which lists every path the app serves, so a router included
through another router is not missed. Unlike tests/test_route_auth.py (which reads the dependency
graph), these tests send requests and look at the status codes the app returns.
"""

import re

import pytest
from sqlalchemy import select

from app.core.db import get_db
from app.jobs.worker import run_once
from app.main import create_app
from app.marking.handler import mark_answer_handler
from app.models import Paper, PointVerdict, SubQuestion

METHODS = ("get", "post", "put", "patch", "delete")
PUBLIC = {("get", "/api/health"), ("post", "/api/auth/login"), ("post", "/api/auth/register")}
PARAM = re.compile(r"\{(\w+)\}")
OWNED = ("attempt_id", "answer_id", "verdict_id")  # routes whose data belongs to one student


def operations() -> list[tuple[str, str]]:
    """(method, path) for every /api operation in the OpenAPI document."""
    paths = create_app().openapi()["paths"]
    return [
        (method, path)
        for path, item in paths.items()
        if path.startswith("/api/")
        for method in item
        if method in METHODS
    ]


def fill(path: str, ids: dict[str, object]) -> str:
    """The path with each {param} replaced by its value; unknown params become 1."""
    return PARAM.sub(lambda m: str(ids.get(m.group(1), 1)), path)


@pytest.fixture
def anonymous(seeded):
    """A client with no session, against the same seeded database as the sign-in clients."""
    from fastapi.testclient import TestClient

    app = create_app()

    def get_test_db():
        with seeded() as session:
            yield session

    app.dependency_overrides[get_db] = get_test_db
    return TestClient(app)


@pytest.fixture
def owned(sign_in, seeded):
    """Student A's marked answer, with its ids. The worker runs the marking job, as in production."""
    with seeded() as db:
        paper_id = db.scalar(select(Paper.id))
        sub_id = db.scalar(select(SubQuestion.id).where(SubQuestion.ref == "demo26-1b"))
    client = sign_in()
    attempt_id = client.post("/api/attempts", json={"paper_id": paper_id}).json()["id"]
    client.put(f"/api/attempts/{attempt_id}/answers/{sub_id}", json={"body": "Oxygen debt"})
    answer_id = client.post(f"/api/attempts/{attempt_id}/sub-questions/{sub_id}/mark").json()["answer_id"]
    assert run_once(seeded, "w", {"mark_answer": mark_answer_handler()}) is not None
    with seeded() as db:
        verdict_id = db.scalar(select(PointVerdict.id).where(PointVerdict.answer_id == answer_id))
    assert verdict_id is not None, "the marking job should have stored a verdict"
    return {
        "attempt_id": attempt_id,
        "sub_question_id": sub_id,
        "answer_id": answer_id,
        "verdict_id": verdict_id,
    }


def test_every_route_but_sign_in_needs_a_signed_in_user(anonymous):
    ops = operations()
    assert len(ops) >= 40, f"only {len(ops)} operations found"
    unguarded = []
    for method, path in ops:
        if (method, path) in PUBLIC:
            continue
        status = anonymous.request(method.upper(), fill(path, {})).status_code
        if status != 401:
            unguarded.append(f"{method.upper()} {path} -> {status}")
    assert unguarded == [], f"routes that answered without a session: {unguarded}"


def test_only_sign_in_register_and_health_are_public(anonymous):
    """The public list above matches the app: each public route answers without a session."""
    for method, path in PUBLIC:
        status = anonymous.request(method.upper(), path, json={}).status_code
        assert status != 401, f"{method.upper()} {path} should not need a session"


def test_student_gets_403_on_every_admin_and_teacher_route(sign_in):
    student = sign_in()
    checked = 0
    for method, path in operations():
        if path.startswith(("/api/admin/", "/api/teacher/")):
            response = student.request(method.upper(), fill(path, {}), json={})
            assert response.status_code == 403, f"{method.upper()} {path} -> {response.status_code}"
            checked += 1
    assert checked >= 20, f"only {checked} admin and teacher routes checked"


def test_approved_teacher_gets_403_on_admin_routes(sign_in):
    teacher = sign_in("teacher@demo.test")
    checked = 0
    for method, path in operations():
        if path.startswith("/api/admin/"):
            response = teacher.request(method.upper(), fill(path, {}), json={})
            assert response.status_code == 403, f"{method.upper()} {path} -> {response.status_code}"
            checked += 1
    assert checked >= 15, f"only {checked} admin routes checked"


def test_pending_teacher_gets_403_on_teacher_and_admin_routes(sign_in):
    pending = sign_in("pending.teacher@demo.test")
    checked = 0
    for method, path in operations():
        if path.startswith(("/api/admin/", "/api/teacher/")):
            response = pending.request(method.upper(), fill(path, {}), json={})
            assert response.status_code == 403, f"{method.upper()} {path} -> {response.status_code}"
            checked += 1
    assert checked >= 20, f"only {checked} admin and teacher routes checked"


def test_student_b_gets_404_for_student_a_attempt_answer_and_verdict_routes(owned, sign_in):
    other = sign_in("other.student@example.test")
    checked = []
    for method, path in operations():
        if not any("{" + name + "}" in path for name in OWNED):
            continue
        url = fill(path, owned)
        # The request body each write route takes (its schema forbids other keys).
        body = {"body": "intruder"} if path.endswith("/answers/{sub_question_id}") else None
        body = {"reason": "intruder"} if path.endswith("/review-requests") else body
        response = other.request(method.upper(), url, json=body)
        assert response.status_code == 404, f"{method.upper()} {url} -> {response.status_code}"
        checked.append(f"{method.upper()} {path}")
    assert len(checked) >= 10, f"only {len(checked)} ownership routes checked: {checked}"


def test_student_b_cannot_change_student_a_answer(owned, sign_in):
    other = sign_in("other.student@example.test")
    other.put(
        f"/api/attempts/{owned['attempt_id']}/answers/{owned['sub_question_id']}", json={"body": "intruder"}
    )
    owner = sign_in()
    attempt = owner.get(f"/api/attempts/{owned['attempt_id']}").json()
    bodies = [a["body"] for a in attempt["answers"]]
    assert bodies == ["Oxygen debt"], "student B's write reached student A's answer"


def test_student_a_sees_the_owned_ids_as_a_control(owned, sign_in):
    """Control for the 404 test: the same ids work for the owner, so the 404s are about ownership."""
    owner = sign_in()
    assert owner.get(f"/api/attempts/{owned['attempt_id']}").status_code == 200
    assert owner.get(f"/api/answers/{owned['answer_id']}/result").status_code == 200
    assert owner.get(f"/api/verdicts/{owned['verdict_id']}/explanation").status_code == 200
