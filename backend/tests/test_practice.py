"""Practice routes on the demo seed: attempts, autosave and answer versions, marking requests.

The demo paper (demo26) has four sub-questions: 1a, 1b and 1c are text answers; 1d is a graph.
"""

import pytest
from sqlalchemy import select

from app.models import Paper, SubQuestion


@pytest.fixture
def ids(seeded) -> dict[str, int]:
    """The seeded database's real IDs: `paper` and each sub-question by its ref suffix (`1a`…)."""
    with seeded() as db:
        found = {"paper": db.scalar(select(Paper.id))}
        for sub in db.scalars(select(SubQuestion)):
            found[sub.ref.removeprefix("demo26-")] = sub.id
    return found


# --- attempts ---------------------------------------------------------------------------------

def test_continue_returns_the_active_attempt(sign_in, ids):
    client = sign_in()
    first = client.post("/api/attempts", json={"paper_id": ids["paper"]})
    assert first.status_code == 201
    again = client.post("/api/attempts", json={"paper_id": ids["paper"]}).json()
    assert again["id"] == first.json()["id"]
    assert again["status"] == "active"
    assert again["paper"]["source"] == "SPM Flow demo"
    assert again["answers"] == []
    assert again["progress"] == {"answered": 0, "marked": 0, "markable": 3,
                                 "marks_awarded": 0, "marks_marked": 0, "marks_markable": 6}


def test_start_fresh_closes_the_active_attempt_and_lists_newest_first(sign_in, ids):
    client = sign_in()
    old = client.post("/api/attempts", json={"paper_id": ids["paper"]}).json()
    new = client.post("/api/attempts", json={"paper_id": ids["paper"], "start_fresh": True})
    assert new.status_code == 201
    assert new.json()["id"] != old["id"]

    listed = client.get("/api/attempts").json()
    assert [(a["id"], a["status"]) for a in listed] == [(new.json()["id"], "active"), (old["id"], "closed")]
    assert listed[1]["closed_at"] is not None
    assert client.post("/api/attempts", json={"paper_id": ids["paper"]}).json()["id"] == new.json()["id"]


def test_unknown_paper_is_not_found(sign_in):
    response = sign_in().post("/api/attempts", json={"paper_id": 999})
    assert response.status_code == 404


def test_another_students_attempt_is_not_found(sign_in, ids):
    attempt = sign_in().post("/api/attempts", json={"paper_id": ids["paper"]}).json()
    other = sign_in("other.student@example.test")
    assert other.get(f"/api/attempts/{attempt['id']}").status_code == 404
    assert other.get("/api/attempts").json() == []


# --- autosave -----------------------------------------------------------------------------------

def start(client, ids) -> int:
    return client.post("/api/attempts", json={"paper_id": ids["paper"]}).json()["id"]


def test_autosave_keeps_one_draft_and_survives_a_reload(sign_in, ids):
    client = sign_in()
    attempt = start(client, ids)
    url = f"/api/attempts/{attempt}/answers/{ids['1b']}"
    first = client.put(url, json={"body": "Glucose is broken down"}).json()
    assert (first["version"], first["marking_status"], first["earlier_versions"]) == (1, "draft", [])
    second = client.put(url, json={"body": "Glucose is broken down to release energy"}).json()
    assert (second["answer_id"], second["version"]) == (first["answer_id"], 1)

    reloaded = sign_in().post("/api/attempts", json={"paper_id": ids["paper"]}).json()  # "Continue"
    assert reloaded["id"] == attempt
    assert [(a["sub_question_id"], a["body"]) for a in reloaded["answers"]] == [
        (ids["1b"], "Glucose is broken down to release energy")]
    assert reloaded["progress"]["answered"] == 1


def test_saving_the_same_text_changes_nothing(sign_in, ids):
    client = sign_in()
    url = f"/api/attempts/{start(client, ids)}/answers/{ids['1a']}"
    first = client.put(url, json={"body": "Mitochondrion"}).json()
    again = client.put(url, json={"body": "Mitochondrion"}).json()
    assert again == first


def test_sub_question_must_be_on_the_attempts_paper(sign_in, ids, seeded):
    from app.models import Paper, Question, SubQuestion

    with seeded() as db:  # a second published paper
        paper = Paper(source="Other", year=2026, paper_code="4551/2", section="A", question_pdf="o.pdf",
                      scheme_pdf="os.pdf", status="published")
        db.add(paper)
        db.flush()
        question = Question(paper_id=paper.id, number=1, stem="", question_pages=[1], scheme_pages=[1])
        db.add(question)
        db.flush()
        other = SubQuestion(question_id=question.id, ref="oth26-1a", label="a", position=1, prompt="?",
                            marks=1, task="state", answer_type="text", scheme_kind="exact", rule_type="all")
        db.add(other)
        db.commit()
        other_id = other.id

    client = sign_in()
    attempt = start(client, ids)
    assert client.put(f"/api/attempts/{attempt}/answers/{other_id}", json={"body": "x"}).status_code == 404
    assert client.put(f"/api/attempts/{attempt}/answers/99999", json={"body": "x"}).status_code == 404


def test_another_students_attempt_cannot_be_saved_to(sign_in, ids):
    attempt = start(sign_in(), ids)
    response = sign_in("other.student@example.test").put(f"/api/attempts/{attempt}/answers/{ids['1a']}",
                                                         json={"body": "x"})
    assert response.status_code == 404


def test_a_closed_attempt_is_read_only(sign_in, ids):
    client = sign_in()
    old = start(client, ids)
    client.post("/api/attempts", json={"paper_id": ids["paper"], "start_fresh": True})
    response = client.put(f"/api/attempts/{old}/answers/{ids['1a']}", json={"body": "x"})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "attempt_closed"
    assert client.get(f"/api/attempts/{old}").status_code == 200
