"""Review requests: students ask for a review of one point; approved teachers keep or award it.

Fixtures are local to this file on purpose (the shared conftest.py is edited on other branches).
The sub-question is "any 3 of 4 points, 3 marks"; the student's answer has P1 and P2 awarded
by the AI (2 marks) and P3, P4 not awarded.
"""

from collections.abc import Iterator
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.auth.passwords import hash_password
from app.core.db import get_db
from app.models import (
    AcceptedWording,
    Answer,
    Attempt,
    Paper,
    PointVerdict,
    Question,
    ReviewRequest,
    SchemePoint,
    SchemePointPage,
    SubQuestion,
    TextbookChunk,
    Topic,
    User,
)
from app.models.base import utcnow


@pytest.fixture
def make_client(db_session) -> Iterator:
    """Create a test account for its role, then sign in through the real endpoint."""
    from app.main import create_app

    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    password = "review-test-password"
    password_hash = hash_password(password)

    def make(email: str) -> TestClient:
        if db_session.scalar(select(User.id).where(User.email == email)) is None:
            pending = email == "pending.teacher@demo.test"
            role = "teacher" if pending or email == "teacher@demo.test" else "student"
            db_session.add(User(email=email, password_hash=password_hash, role=role, approved=not pending))
            db_session.commit()
        client = TestClient(app)
        response = client.post("/api/auth/login", json={"email": email, "password": password})
        assert response.status_code == 200, response.text
        return client

    yield make


def user_id(db, email: str) -> int:
    return db.scalar(select(User.id).where(User.email == email))


def marked_answer(db, student_email: str, *, ref: str = "demo26-1b") -> dict:
    """A paper with one sub-question and a marked answer by the given (already signed-in) student."""
    topic = db.scalar(select(Topic).where(Topic.form == 4, Topic.section_code == "7.3")) or Topic(
        form=4, chapter=7, chapter_title="Cellular Respiration", section_code="7.3", title="Fermentation")
    # One paper per call (papers are unique by source, year, code and section).
    source = "Selangor" if ref == "demo26-1b" else f"Selangor {ref}"
    paper = Paper(source=source, year=2025, paper_code="4551/2", section="A", total_marks=60,
                  question_pdf="q.pdf", scheme_pdf="s.pdf", status="published")
    db.add_all([topic, paper])
    db.flush()
    question = Question(paper_id=paper.id, number=2, stem="Diagram 2 shows a runner.", question_pages=[3],
                        scheme_pages=[2])
    db.add(question)
    db.flush()
    sub = SubQuestion(question_id=question.id, ref=ref, label="a(iii)", position=1,
                      prompt="Explain why the muscles experience fatigue.", marks=3, task="explain",
                      answer_type="text", scheme_kind="sample", rule_type="any_n", rule_n=3,
                      topic_id=topic.id)
    db.add(sub)
    db.flush()
    points = [SchemePoint(sub_question_id=sub.id, code=f"P{i}", position=i, text=text)
              for i, text in enumerate(["Rate of oxygen consumption higher than supply",
                                        "Oxygen debt", "Lactic acid fermentation",
                                        "High concentration of lactic acid causes muscle fatigue"], start=1)]
    db.add_all(points)
    attempt = Attempt(student_id=user_id(db, student_email), paper_id=paper.id)
    db.add(attempt)
    db.flush()
    answer = Answer(attempt_id=attempt.id, sub_question_id=sub.id, version=1, marking_status="marked",
                    body="The muscles do not get enough oxygen, so they carry out fermentation. "
                         "The lactic acid builds up and makes the muscles tired.",
                    marks_awarded=2, marked_at=utcnow())
    db.add(answer)
    db.flush()
    verdicts = [
        PointVerdict(answer_id=answer.id, scheme_point_id=p.id, awarded=awarded,
                     verdict="hit" if awarded else ("close" if p.code == "P4" else "miss"),
                     issue="none" if awarded else ("loose_wording" if p.code == "P4" else "absent"),
                     quote="builds up and makes the muscles tired" if p.code == "P4" else None,
                     quote_found=p.code == "P4", reason="Fake reason.", model="fake", prompt_version="v1")
        for p, awarded in zip(points, [True, True, False, False], strict=True)
    ]
    db.add_all(verdicts)
    chunk = TextbookChunk(form=4, chapter=7, section_code="7.3", type="text", page_start=142, page_end=142,
                          content="Form 4 › Ch 7 › 7.3\n\nA high concentration of lactic acid causes "
                                  "muscle fatigue.")
    db.add(chunk)
    db.flush()
    db.add(SchemePointPage(scheme_point_id=points[3].id, chunk_id=chunk.id, printed_page=142, rank=1))
    db.commit()
    return {"answer": answer, "verdicts": {v.scheme_point_id: v for v in verdicts},
            "p": {p.code: p for p in points}, "paper": paper}


def verdict_id(data: dict, code: str) -> int:
    return data["verdicts"][data["p"][code].id].id


@pytest.fixture
def world(db_session, make_client):
    student = make_client("student@demo.test")
    data = marked_answer(db_session, "student@demo.test")
    return {"db": db_session, "student": student, "make": make_client, **data}


def request(world, code: str = "P4", reason: str = "Builds up means accumulates.") -> dict:
    response = world["student"].post(f"/api/verdicts/{verdict_id(world, code)}/review-requests",
                                     json={"reason": reason})
    assert response.status_code == 201, response.text
    return response.json()


# --- student -----------------------------------------------------------------------


def test_student_requests_a_review_of_one_point(world):
    body = request(world)
    assert body["status"] == "waiting"
    assert body["verdict_id"] == verdict_id(world, "P4")
    assert body["reason"] == "Builds up means accumulates."
    assert body["point"] == {
        "answer_id": world["answer"].id,
        "paper": {"id": world["paper"].id, "source": "Selangor", "year": 2025, "paper_code": "4551/2",
                  "section": "A"},
        "question_number": 2, "sub_question_label": "a(iii)", "code": "P4"}
    assert (body["teacher_comment"], body["decided_at"]) == (None, None)


def test_another_students_point_is_not_found(world):
    other = world["make"]("someone.else@example.test")
    response = other.post(f"/api/verdicts/{verdict_id(world, 'P4')}/review-requests", json={"reason": "x"})
    assert response.status_code == 404
    assert world["db"].scalar(select(ReviewRequest)) is None


def test_unknown_point_is_not_found(world):
    response = world["student"].post("/api/verdicts/99999/review-requests", json={"reason": "x"})
    assert response.status_code == 404


def test_a_point_can_be_requested_once(world):
    request(world)
    response = world["student"].post(f"/api/verdicts/{verdict_id(world, 'P4')}/review-requests",
                                     json={"reason": "Again."})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "already_requested"


def test_an_awarded_point_cannot_be_requested(world):
    response = world["student"].post(f"/api/verdicts/{verdict_id(world, 'P1')}/review-requests",
                                     json={"reason": "x"})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "already_awarded"


@pytest.mark.parametrize("reason", ["", "   ", " \t\n "])
def test_empty_or_blank_reason_is_refused(world, reason):
    response = world["student"].post(f"/api/verdicts/{verdict_id(world, 'P4')}/review-requests",
                                     json={"reason": reason})
    assert response.status_code == 422
    assert world["db"].scalar(select(ReviewRequest)) is None


def test_reason_is_stored_trimmed(world):
    body = request(world, reason="  Builds up means accumulates.\n")
    assert body["reason"] == "Builds up means accumulates."


def test_my_requests_are_mine_newest_first(world):
    first = request(world, "P3")
    second = request(world, "P4")
    db = world["db"]
    db.get(ReviewRequest, first["id"]).created_at = utcnow() - timedelta(hours=1)
    db.commit()

    other = world["make"]("someone.else@example.test")
    marked_answer(db, "someone.else@example.test", ref="other-1a")
    assert other.get("/api/me/review-requests").json() == []

    ids = [r["id"] for r in world["student"].get("/api/me/review-requests").json()]
    assert ids == [second["id"], first["id"]]


def test_teachers_cannot_use_student_review_routes(world):
    teacher = world["make"]("teacher@demo.test")
    assert teacher.get("/api/me/review-requests").status_code == 403
    response = teacher.post(f"/api/verdicts/{verdict_id(world, 'P4')}/review-requests", json={"reason": "x"})
    assert response.status_code == 403


# --- teacher -----------------------------------------------------------------------


def test_students_and_pending_teachers_cannot_see_the_queue(world):
    assert world["student"].get("/api/teacher/review-requests").status_code == 403
    pending = world["make"]("pending.teacher@demo.test").get("/api/teacher/review-requests")
    assert pending.status_code == 403
    assert pending.json()["error"]["code"] == "teacher_not_approved"


def test_queue_filters_by_status_and_orders_waiting_oldest_first(world):
    old = request(world, "P3")
    new = request(world, "P4")
    db = world["db"]
    db.get(ReviewRequest, old["id"]).created_at = utcnow() - timedelta(hours=1)
    db.commit()
    teacher = world["make"]("teacher@demo.test")

    waiting = teacher.get("/api/teacher/review-requests?status=waiting").json()
    assert [r["id"] for r in waiting] == [old["id"], new["id"]]
    assert waiting[1]["ai_verdict"] == "close" and waiting[1]["ai_awarded"] is False
    assert waiting[1]["topic"]["title"] == "Fermentation"

    teacher.post(f"/api/teacher/review-requests/{old['id']}/decision",
                 json={"decision": "keep", "comment": "No."})
    assert [r["id"] for r in teacher.get("/api/teacher/review-requests?status=kept").json()] == [old["id"]]
    assert len(teacher.get("/api/teacher/review-requests").json()) == 2
    assert teacher.get("/api/teacher/review-requests?status=nonsense").status_code == 422


def test_detail_shows_every_point_the_answer_and_the_passages(world):
    review = request(world)
    detail = world["make"]("teacher@demo.test").get(f"/api/teacher/review-requests/{review['id']}").json()

    assert detail["reason"] == "Builds up means accumulates."
    assert detail["answer_body"].startswith("The muscles do not get enough oxygen")
    assert detail["answer_marks_awarded"] == 2
    assert detail["sub_question"] == {"prompt": "Explain why the muscles experience fatigue.", "marks": 3,
                                      "rule_type": "any_n", "rule_n": 3}
    assert [(p["code"], p["awarded"], p["is_reviewed_point"]) for p in detail["points"]] == [
        ("P1", True, False), ("P2", True, False), ("P3", False, False), ("P4", False, True)]
    assert detail["points"][3]["quote"] == "builds up and makes the muscles tired"
    assert [(p["form"], p["page_start"]) for p in detail["passages"]] == [(4, 142)]


def test_unknown_request_is_not_found(world):
    teacher = world["make"]("teacher@demo.test")
    assert teacher.get("/api/teacher/review-requests/99999").status_code == 404
    response = teacher.post("/api/teacher/review-requests/99999/decision",
                            json={"decision": "keep", "comment": "x"})
    assert response.status_code == 404


def test_keep_leaves_the_mark_and_the_ai_verdict(world):
    review = request(world)
    teacher = world["make"]("teacher@demo.test")
    detail = teacher.post(f"/api/teacher/review-requests/{review['id']}/decision",
                          json={"decision": "keep", "comment": "Write muscle fatigue."}).json()

    assert (detail["status"], detail["teacher_comment"]) == ("kept", "Write muscle fatigue.")
    assert detail["decided_at"] is not None
    assert detail["answer_marks_awarded"] == 2
    db = world["db"]
    db.expire_all()
    assert db.get(Answer, world["answer"].id).marks_awarded == 2
    assert db.get(PointVerdict, verdict_id(world, "P4")).awarded is False
    stored = db.get(ReviewRequest, review["id"])
    assert stored.teacher_id == user_id(db, "teacher@demo.test")

    mine = world["student"].get("/api/me/review-requests").json()[0]
    assert (mine["status"], mine["teacher_comment"]) == ("kept", "Write muscle fatigue.")


def test_award_recounts_the_mark_but_keeps_the_ai_verdict(world):
    review = request(world)
    detail = world["make"]("teacher@demo.test").post(
        f"/api/teacher/review-requests/{review['id']}/decision",
        json={"decision": "award", "comment": "Same idea."}).json()

    assert detail["status"] == "awarded"
    assert detail["answer_marks_awarded"] == 3
    p4 = detail["points"][3]
    assert (p4["awarded"], p4["counted"]) == (False, True)
    db = world["db"]
    db.expire_all()
    assert db.get(Answer, world["answer"].id).marks_awarded == 3
    assert db.get(PointVerdict, verdict_id(world, "P4")).awarded is False  # the AI verdict is kept


def test_award_is_capped_by_the_any_n_rule(world):
    teacher = world["make"]("teacher@demo.test")
    for code in ("P3", "P4"):  # 2 by the AI + 2 by teachers = 4 points, but "any 3"
        review = request(world, code)
        teacher.post(f"/api/teacher/review-requests/{review['id']}/decision",
                     json={"decision": "award", "comment": "Fine."})
    world["db"].expire_all()
    assert world["db"].get(Answer, world["answer"].id).marks_awarded == 3


def test_a_request_is_decided_once(world):
    review = request(world)
    teacher = world["make"]("teacher@demo.test")
    url = f"/api/teacher/review-requests/{review['id']}/decision"
    assert teacher.post(url, json={"decision": "keep", "comment": "No."}).status_code == 200
    response = teacher.post(url, json={"decision": "award", "comment": "Changed my mind."})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "already_decided"


@pytest.mark.parametrize("comment", ["", "   ", "\n\t"])
def test_a_decision_needs_a_comment(world, comment):
    review = request(world)
    response = world["make"]("teacher@demo.test").post(
        f"/api/teacher/review-requests/{review['id']}/decision",
        json={"decision": "award", "comment": comment})
    assert response.status_code == 422
    world["db"].expire_all()
    assert world["db"].get(ReviewRequest, review["id"]).status == "waiting"


def test_blank_suggested_wording_is_refused(world):
    review = request(world)
    response = world["make"]("teacher@demo.test").post(
        f"/api/teacher/review-requests/{review['id']}/decision",
        json={"decision": "award", "comment": "Fine.", "suggested_wording": "   "})
    assert response.status_code == 422
    assert world["db"].scalar(select(AcceptedWording)) is None


def test_comment_and_wording_are_stored_trimmed(world):
    review = request(world)
    detail = world["make"]("teacher@demo.test").post(
        f"/api/teacher/review-requests/{review['id']}/decision",
        json={"decision": "award", "comment": "  Same idea. ",
              "suggested_wording": " lactic acid builds up\n"}).json()
    assert detail["teacher_comment"] == "Same idea."
    assert world["db"].scalar(select(AcceptedWording.wording)) == "lactic acid builds up"


def test_suggested_wording_goes_to_admins_as_pending(world):
    review = request(world)
    world["make"]("teacher@demo.test").post(
        f"/api/teacher/review-requests/{review['id']}/decision",
        json={"decision": "award", "comment": "Fine.", "suggested_wording": "lactic acid builds up"})

    wordings = world["db"].scalars(select(AcceptedWording)).all()
    assert [(w.wording, w.status, w.scheme_point_id, w.review_request_id) for w in wordings] == [
        ("lactic acid builds up", "pending", world["p"]["P4"].id, review["id"])]


def test_detail_has_no_wording_before_or_without_one(world):
    review = request(world)
    teacher = world["make"]("teacher@demo.test")
    url = f"/api/teacher/review-requests/{review['id']}"
    assert teacher.get(url).json()["suggested_wording"] is None
    decided = teacher.post(f"{url}/decision", json={"decision": "keep", "comment": "No."}).json()
    assert decided["suggested_wording"] is None
    assert teacher.get(url).json()["suggested_wording"] is None


def test_detail_shows_the_suggested_wording_after_the_decision(world):
    review = request(world)
    teacher = world["make"]("teacher@demo.test")
    url = f"/api/teacher/review-requests/{review['id']}"
    decided = teacher.post(f"{url}/decision", json={"decision": "award", "comment": "Fine.",
                                                    "suggested_wording": "lactic acid builds up"}).json()
    expected = {"wording": "lactic acid builds up", "status": "pending"}
    assert decided["suggested_wording"] == expected
    assert teacher.get(url).json()["suggested_wording"] == expected
    # The student's view never carries the wording.
    assert "suggested_wording" not in world["student"].get("/api/me/review-requests").json()[0]
