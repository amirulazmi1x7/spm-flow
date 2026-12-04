"""Review requests: students ask for a review of one point.

Fixtures are local to this file on purpose (the shared conftest.py is edited on other branches).
The sub-question is "any 3 of 4 points, 3 marks"; the student's answer has P1 and P2 awarded
by the AI (2 marks) and P3, P4 not awarded.
"""

from collections.abc import Iterator
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import get_db
from app.models import (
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
def make_client(db_session, monkeypatch) -> Iterator:
    """`make_client("student@demo.test")` → a client signed in with stub sign-in."""
    monkeypatch.setenv("STUB_AUTH", "true")
    get_settings.cache_clear()
    from app.main import create_app

    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session

    def make(email: str) -> TestClient:
        client = TestClient(app)
        response = client.post("/api/auth/login", json={"email": email, "password": "x"})
        if response.status_code == 401:  # not a demo account: register a new student
            response = client.post("/api/auth/register", json={"email": email, "password": "long enough"})
        assert response.status_code in (200, 201), response.text
        return client

    yield make
    get_settings.cache_clear()


def user_id(db, email: str) -> int:
    return db.scalar(select(User.id).where(User.email == email))


def marked_answer(db, student_email: str, *, ref: str = "demo26-1b") -> dict:
    """A paper with one sub-question and a marked answer by the given (already signed-in) student."""
    topic = db.scalar(select(Topic).where(Topic.form == 4, Topic.section_code == "7.3")) or Topic(
        form=4, chapter=7, chapter_title="Cellular Respiration", section_code="7.3", title="Fermentation")
    paper = Paper(source="Selangor", year=2025, paper_code="4551/2", section="A", total_marks=60,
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


def test_empty_reason_is_refused(world):
    response = world["student"].post(f"/api/verdicts/{verdict_id(world, 'P4')}/review-requests",
                                     json={"reason": ""})
    assert response.status_code == 422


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
