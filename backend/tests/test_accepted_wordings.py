"""Accepted wordings: a teacher suggests one on a review decision; an admin approves or rejects it.

Only approved wordings reach marking (`reviews.service.approved_wordings`). All text is made up.
"""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.auth.passwords import hash_password
from app.core.db import get_db
from app.models import AcceptedWording, User
from app.reviews.service import approved_wordings
from tests.test_reviews import marked_answer, verdict_id

PASSWORD = "wording-test-password"
ROLES = {"student@demo.test": "student", "teacher@demo.test": "teacher", "admin@demo.test": "admin"}


@pytest.fixture
def make_client(db_session) -> Iterator:
    from app.main import create_app

    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    password_hash = hash_password(PASSWORD)

    def make(email: str) -> TestClient:
        if db_session.scalar(select(User.id).where(User.email == email)) is None:
            db_session.add(User(email=email, password_hash=password_hash, role=ROLES[email], approved=True))
            db_session.commit()
        client = TestClient(app)
        response = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
        assert response.status_code == 200, response.text
        return client

    yield make


@pytest.fixture
def world(db_session, make_client):
    student = make_client("student@demo.test")
    data = marked_answer(db_session, "student@demo.test")
    return {"db": db_session, "student": student, "teacher": make_client("teacher@demo.test"),
            "admin": make_client("admin@demo.test"), **data}


def suggest(world, code: str, wording: str) -> int:
    """The student asks for a review of `code`; the teacher awards it and suggests `wording`."""
    review = world["student"].post(f"/api/verdicts/{verdict_id(world, code)}/review-requests",
                                   json={"reason": "I meant the same thing."})
    assert review.status_code == 201, review.text
    body = {"decision": "award", "comment": "Fine.", "suggested_wording": wording}
    decided = world["teacher"].post(f"/api/teacher/review-requests/{review.json()['id']}/decision", json=body)
    assert decided.status_code == 200, decided.text
    return world["db"].scalar(select(AcceptedWording.id).where(AcceptedWording.wording == wording.strip()))


def decide(world, wording_id: int, decision: str):
    return world["admin"].post(f"/api/admin/accepted-wordings/{wording_id}/decision",
                               json={"decision": decision})


def test_admin_sees_a_pending_wording_with_its_point_and_exact_text(world):
    wording_id = suggest(world, "P4", "the sour acid piles up in the leg <b>muscles</b>")

    response = world["admin"].get("/api/admin/accepted-wordings")

    assert response.status_code == 200
    [item] = response.json()
    assert item["id"] == wording_id
    assert item["wording"] == "the sour acid piles up in the leg <b>muscles</b>"  # unchanged, not escaped
    assert item["status"] == "pending"
    assert item["suggested_by_email"] == "teacher@demo.test"
    assert item["decided_at"] is None
    assert item["point"]["code"] == "P4"
    assert item["point"]["text"] == world["p"]["P4"].text
    assert item["point"]["sub_question_label"] == "a(iii)"
    assert item["point"]["question_number"] == 2
    assert item["point"]["paper"]["id"] == world["paper"].id
    assert "answer_body" not in item  # admins do not see student answers


def test_pending_wordings_are_listed_oldest_first(world):
    first = suggest(world, "P3", "made-up wording one")
    second = suggest(world, "P4", "made-up wording two")

    ids = [w["id"] for w in world["admin"].get("/api/admin/accepted-wordings").json()]

    assert ids == [first, second]


def test_approving_moves_the_wording_out_of_pending_and_into_marking(world):
    wording_id = suggest(world, "P4", "made-up approved wording")
    point_id = world["p"]["P4"].id

    assert approved_wordings(world["db"], [point_id]) == {}  # pending is not used
    response = decide(world, wording_id, "approve")

    assert response.status_code == 200
    assert response.json()["status"] == "approved"
    assert response.json()["decided_at"] is not None
    assert world["admin"].get("/api/admin/accepted-wordings").json() == []
    approved = world["admin"].get("/api/admin/accepted-wordings", params={"status": "approved"}).json()
    assert [w["id"] for w in approved] == [wording_id]
    assert approved_wordings(world["db"], [point_id]) == {point_id: ["made-up approved wording"]}
    row = world["db"].get(AcceptedWording, wording_id)
    assert row.decided_by == world["db"].scalar(select(User.id).where(User.email == "admin@demo.test"))


def test_a_rejected_wording_never_reaches_marking(world):
    wording_id = suggest(world, "P4", "made-up rejected wording")

    response = decide(world, wording_id, "reject")

    assert response.status_code == 200
    assert response.json()["status"] == "rejected"
    assert approved_wordings(world["db"], [world["p"]["P4"].id]) == {}
    rejected = world["admin"].get("/api/admin/accepted-wordings", params={"status": "rejected"}).json()
    assert [w["id"] for w in rejected] == [wording_id]


def test_a_wording_is_decided_once(world):
    wording_id = suggest(world, "P4", "made-up wording")
    assert decide(world, wording_id, "approve").status_code == 200

    response = decide(world, wording_id, "reject")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "already_decided"
    assert world["db"].get(AcceptedWording, wording_id).status == "approved"


def test_unknown_wording_is_not_found(world):
    assert decide(world, 9999, "approve").status_code == 404


def test_bad_decision_is_refused(world):
    wording_id = suggest(world, "P4", "made-up wording")
    assert decide(world, wording_id, "maybe").status_code == 422


def test_same_wording_approved_twice_is_used_once(world):
    db, point_id = world["db"], world["p"]["P4"].id
    db.add_all([AcceptedWording(scheme_point_id=point_id, wording="made-up twin", status="approved"),
                AcceptedWording(scheme_point_id=point_id, wording="made-up twin", status="approved"),
                AcceptedWording(scheme_point_id=point_id, wording="made-up other", status="approved"),
                AcceptedWording(scheme_point_id=world["p"]["P3"].id, wording="made-up p3", status="pending")])
    db.commit()

    found = approved_wordings(db, [point_id, world["p"]["P3"].id])

    assert found == {point_id: ["made-up twin", "made-up other"]}
    assert approved_wordings(db, []) == {}


@pytest.mark.parametrize("who", ["student", "teacher"])
def test_only_admins_see_or_decide_wordings(world, who):
    wording_id = suggest(world, "P4", "made-up wording")
    client = world[who]

    assert client.get("/api/admin/accepted-wordings").status_code == 403
    assert client.post(f"/api/admin/accepted-wordings/{wording_id}/decision",
                       json={"decision": "approve"}).status_code == 403
    assert world["db"].get(AcceptedWording, wording_id).status == "pending"


@pytest.mark.parametrize("decision, status", [("approve", "approved"), ("reject", "rejected")])
def test_review_detail_follows_the_admin_decision(world, decision, status):
    wording_id = suggest(world, "P4", "lactic acid piles up")
    assert decide(world, wording_id, decision).status_code == 200
    request_id = world["db"].get(AcceptedWording, wording_id).review_request_id
    detail = world["teacher"].get(f"/api/teacher/review-requests/{request_id}").json()
    assert detail["suggested_wording"] == {"wording": "lactic acid piles up", "status": status}
