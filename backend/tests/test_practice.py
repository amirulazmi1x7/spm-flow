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


# --- marking requests ---------------------------------------------------------------------------

def mark(client, attempt: int, sub_id: int):
    return client.post(f"/api/attempts/{attempt}/sub-questions/{sub_id}/mark")


def latest(client, attempt: int, sub_id: int) -> dict:
    answers = client.get(f"/api/attempts/{attempt}").json()["answers"]
    return next(a for a in answers if a["sub_question_id"] == sub_id)


def test_mark_queues_one_job_and_a_repeated_click_returns_the_same_job(sign_in, ids):
    client = sign_in()
    attempt = start(client, ids)
    client.put(f"/api/attempts/{attempt}/answers/{ids['1b']}", json={"body": "Glucose releases energy"})

    first = mark(client, attempt, ids["1b"])
    assert first.status_code == 202
    queued = first.json()
    assert (queued["sub_question_id"], queued["marking_status"]) == (ids["1b"], "queued")
    again = mark(client, attempt, ids["1b"])
    assert (again.status_code, again.json()) == (202, queued)
    assert latest(client, attempt, ids["1b"])["marking_status"] == "queued"


def test_a_repeated_click_after_the_worker_finishes_reports_the_answer_as_it_is_now(
        sign_in, ids, seeded, monkeypatch):
    from app.jobs import queue
    from app.practice import service

    client = sign_in()
    attempt = start(client, ids)
    client.put(f"/api/attempts/{attempt}/answers/{ids['1a']}", json={"body": "Lactic acid fermentation"})
    assert mark(client, attempt, ids["1a"]).status_code == 202
    real_open_job = queue.open_job

    def worker_finishes_first(db, *args):
        # The second click has read the answer as "queued"; the worker marks it before the
        # click looks up the job.
        run_worker(seeded)
        return real_open_job(db, *args)

    monkeypatch.setattr(service.queue, "open_job", worker_finishes_first)
    again = mark(client, attempt, ids["1a"])
    assert (again.status_code, again.json()["error"]["code"]) == (409, "already_marked")

def test_saving_while_queued_is_refused(sign_in, ids):
    client = sign_in()
    attempt = start(client, ids)
    url = f"/api/attempts/{attempt}/answers/{ids['1b']}"
    client.put(url, json={"body": "Glucose releases energy"})
    mark(client, attempt, ids["1b"])

    response = client.put(url, json={"body": "Changed my mind"})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "being_marked"
    assert latest(client, attempt, ids["1b"])["body"] == "Glucose releases energy"
    assert client.put(url, json={"body": "Glucose releases energy"}).status_code == 200  # same text


@pytest.mark.parametrize("ref,body,code", [
    ("1a", None, "empty_answer"),
    ("1a", "   ", "empty_answer"),
    ("1d", "I drew the graph on paper", "not_markable"),
])
def test_blank_and_non_text_answers_cannot_be_marked(sign_in, ids, ref, body, code):
    client = sign_in()
    attempt = start(client, ids)
    if body is not None:
        client.put(f"/api/attempts/{attempt}/answers/{ids[ref]}", json={"body": body})
    response = mark(client, attempt, ids[ref])
    assert response.status_code == 422
    assert response.json()["error"]["code"] == code


def test_marking_needs_the_students_open_attempt(sign_in, ids):
    client = sign_in()
    attempt = start(client, ids)
    client.put(f"/api/attempts/{attempt}/answers/{ids['1a']}", json={"body": "Mitochondrion"})
    other = sign_in("other.student@example.test")
    assert mark(other, attempt, ids["1a"]).status_code == 404
    assert other.post(f"/api/attempts/{attempt}/mark-written").status_code == 404

    client.post("/api/attempts", json={"paper_id": ids["paper"], "start_fresh": True})
    assert mark(client, attempt, ids["1a"]).json()["error"]["code"] == "attempt_closed"


def test_mark_written_queues_answered_unmarked_text_answers_only(sign_in, ids):
    client = sign_in()
    attempt = start(client, ids)
    for ref, body in [("1a", "Mitochondrion"), ("1b", "  "), ("1c", "Lactic acid builds up"),
                      ("1d", "graph drawn")]:
        client.put(f"/api/attempts/{attempt}/answers/{ids[ref]}", json={"body": body})
    already = mark(client, attempt, ids["1c"]).json()

    response = client.post(f"/api/attempts/{attempt}/mark-written")
    assert response.status_code == 202
    queued = response.json()["queued"]
    assert [q["sub_question_id"] for q in queued] == [ids["1a"]]  # not blank 1b, queued 1c, graph 1d
    assert queued[0]["job_id"] != already["job_id"]
    assert client.post(f"/api/attempts/{attempt}/mark-written").json() == {"queued": []}


# --- status and results ----------------------------------------------------------------------------

def run_worker(seeded, marker=None) -> None:
    from app.jobs.worker import run_once
    from app.marking.handler import mark_answer_handler

    handler = mark_answer_handler() if marker is None else mark_answer_handler(marker=marker)
    while run_once(seeded, "test-worker", {"mark_answer": handler}) is not None:
        pass


def test_status_lists_every_sub_question_and_stops_when_marking_ends(sign_in, ids, seeded):
    client = sign_in()
    attempt = start(client, ids)
    client.put(f"/api/attempts/{attempt}/answers/{ids['1a']}", json={"body": "Lactic acid fermentation"})
    client.put(f"/api/attempts/{attempt}/answers/{ids['1b']}", json={"body": "Oxygen debt"})
    queued = client.post(f"/api/attempts/{attempt}/mark-written").json()["queued"]

    status = client.get(f"/api/attempts/{attempt}/status").json()
    assert status["attempt_id"] == attempt and status["still_marking"] is True
    assert [(s["sub_question_id"], s["marking_status"]) for s in status["sub_questions"]] == [
        (ids["1a"], "queued"), (ids["1b"], "queued"), (ids["1c"], None), (ids["1d"], None)]

    run_worker(seeded)
    status = client.get(f"/api/attempts/{attempt}/status").json()
    assert status["still_marking"] is False
    first = status["sub_questions"][0]
    assert first == {"sub_question_id": ids["1a"], "answer_id": queued[0]["answer_id"], "version": 1,
                     "marking_status": "marked", "marks_awarded": 1, "failure_message": None}
    assert status["sub_questions"][2] == {"sub_question_id": ids["1c"], "answer_id": None, "version": None,
                                          "marking_status": None, "marks_awarded": None,
                                          "failure_message": None}
    progress = client.get(f"/api/attempts/{attempt}").json()["progress"]
    assert progress == {"answered": 2, "marked": 2, "markable": 3,
                        "marks_awarded": 4, "marks_marked": 4, "marks_markable": 6}


def test_status_explains_an_answer_that_could_not_be_marked(sign_in, ids, seeded):
    client = sign_in()
    attempt = start(client, ids)
    client.put(f"/api/attempts/{attempt}/answers/{ids['1a']}", json={"body": "Lactic acid"})
    mark(client, attempt, ids["1a"])

    def broken(db, sub_question_id, answer_text, **_):
        raise TimeoutError("no reply")

    run_worker(seeded, broken)
    status = client.get(f"/api/attempts/{attempt}/status").json()
    assert status["still_marking"] is False
    failed = status["sub_questions"][0]
    assert failed["marking_status"] == "failed"
    assert failed["failure_message"] == ("Marking is unavailable right now. Your answer is saved; "
                                         "try again in a few minutes.")


def test_result_shows_each_point_with_the_quote_and_a_hint_for_a_miss(sign_in, ids, seeded):
    client = sign_in()
    attempt = start(client, ids)
    client.put(f"/api/attempts/{attempt}/answers/{ids['1b']}", json={"body": "Oxygen debt"})
    answer_id = mark(client, attempt, ids["1b"]).json()["answer_id"]
    run_worker(seeded)

    result = client.get(f"/api/answers/{answer_id}/result").json()
    assert {k: result[k] for k in ("answer_id", "attempt_id", "sub_question_id", "version", "body",
                                   "marking_status", "marks", "marks_awarded", "scheme_kind",
                                   "rule_type", "rule_n")} == {
        "answer_id": answer_id, "attempt_id": attempt, "sub_question_id": ids["1b"], "version": 1,
        "body": "Oxygen debt", "marking_status": "marked", "marks": 3, "marks_awarded": 3,
        "scheme_kind": "sample", "rule_type": "any_n", "rule_n": 3}
    points = {p["code"]: p for p in result["points"]}
    assert list(points) == ["P1", "P2", "P3", "P4"]
    hit, miss = points["P1"], points["P2"]
    assert (hit["verdict"], hit["quote"], hit["awarded"], hit["counted"], hit["hint"]) == (
        "hit", "Oxygen", True, True, None)
    assert hit["expected"] == "During the race the muscles use oxygen faster than it is supplied"
    assert (miss["verdict"], miss["expected"], miss["awarded"], miss["counted"]) == (
        "miss", None, False, False)
    assert miss["hint"].startswith("What builds up in the muscles")
    assert (hit["textbook_pages"], hit["review"]) == ([{"form": 4, "printed_page": 902}], None)


def test_result_before_marking_has_no_points(sign_in, ids):
    client = sign_in()
    attempt = start(client, ids)
    saved = client.put(f"/api/attempts/{attempt}/answers/{ids['1a']}", json={"body": "x"}).json()
    answer_id = saved["answer_id"]
    result = client.get(f"/api/answers/{answer_id}/result").json()
    assert (result["marking_status"], result["marks_awarded"], result["points"]) == ("draft", None, [])


def test_result_is_for_its_student_or_a_teacher_reviewing_it(sign_in, ids, seeded):
    from app.models import PointVerdict, ReviewRequest, User

    client = sign_in()
    attempt = start(client, ids)
    client.put(f"/api/attempts/{attempt}/answers/{ids['1a']}", json={"body": "Lactic acid fermentation"})
    answer_id = mark(client, attempt, ids["1a"]).json()["answer_id"]
    run_worker(seeded)
    url = f"/api/answers/{answer_id}/result"

    assert sign_in("other.student@example.test").get(url).status_code == 404
    teacher = sign_in("teacher@demo.test")
    assert teacher.get(url).status_code == 404  # no review requested

    with seeded() as db:  # the student asks for a review of P1; the teacher awards it
        verdict = db.scalar(select(PointVerdict).where(PointVerdict.answer_id == answer_id))
        student_id = db.scalar(select(User.id).where(User.email == "student@demo.test"))
        db.add(ReviewRequest(point_verdict_id=verdict.id, student_id=student_id, reason="Same idea",
                             status="awarded", teacher_comment="Fine"))
        db.commit()
    reviewed = teacher.get(url)
    assert reviewed.status_code == 200
    badge = reviewed.json()["points"][0]["review"]
    assert (badge["status"], badge["teacher_comment"]) == ("awarded", "Fine")
    assert client.get(url).json()["points"][0]["counted"] is True


# --- rewrites ------------------------------------------------------------------------------------

def test_rewriting_a_marked_answer_starts_version_2_and_keeps_version_1(sign_in, ids, seeded):
    client = sign_in()
    attempt = start(client, ids)
    url = f"/api/attempts/{attempt}/answers/{ids['1a']}"
    client.put(url, json={"body": "Photosynthesis"})
    v1 = mark(client, attempt, ids["1a"]).json()["answer_id"]
    run_worker(seeded)
    assert mark(client, attempt, ids["1a"]).json()["error"]["code"] == "already_marked"

    v2 = client.put(url, json={"body": "Lactic acid fermentation"}).json()
    assert (v2["version"], v2["marking_status"], v2["answer_id"] != v1) == (2, "draft", True)
    assert v2["earlier_versions"] == [{"answer_id": v1, "version": 1, "marks_awarded": 0,
                                       "marked_at": v2["earlier_versions"][0]["marked_at"]}]
    assert client.put(url, json={"body": "Lactic acid fermentation!"}).json()["version"] == 2  # still a draft

    assert mark(client, attempt, ids["1a"]).json()["answer_id"] == v2["answer_id"]
    run_worker(seeded)
    assert client.get(f"/api/answers/{v1}/result").json()["points"][0]["verdict"] == "miss"  # kept
    assert client.get(f"/api/answers/{v2['answer_id']}/result").json()["marks_awarded"] == 1


def test_editing_an_answer_that_could_not_be_marked_starts_a_new_version(sign_in, ids, seeded):
    client = sign_in()
    attempt = start(client, ids)
    url = f"/api/attempts/{attempt}/answers/{ids['1a']}"
    client.put(url, json={"body": "Lactic acid"})
    mark(client, attempt, ids["1a"])

    def broken(db, sub_question_id, answer_text, **_):
        raise TimeoutError("no reply")

    run_worker(seeded, broken)
    assert client.put(url, json={"body": "Lactic acid fermentation"}).json()["version"] == 2
