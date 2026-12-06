"""Marking (mock model) and the worker: a queued answer is marked through the queue, and failures and
expired leases end in a state the student sees.

Uses the demo seed (demo26-1a: "Lactic acid fermentation", alternative "anaerobic respiration",
1 mark). Failures and crashes are injected through `mark_answer_handler(marker=…)`.
"""

from functools import partial

import pytest
from sqlalchemy import func, select

from app.jobs import queue
from app.jobs.worker import run_once
from app.llm import LlmError
from app.marking.handler import mark_answer_handler
from app.marking.service import MarkingResult, PointMark, mark_sub_question
from app.models import Attempt, Job, LlmCall, Paper, SubQuestion


@pytest.fixture
def ids(seeded) -> dict[str, int]:
    with seeded() as db:
        found = {"paper": db.scalar(select(Paper.id))}
        for sub in db.scalars(select(SubQuestion)):
            found[sub.ref.removeprefix("demo26-")] = sub.id
    return found


@pytest.fixture
def queued(sign_in, ids):
    """Answer 1a saved and Mark clicked: returns (client, attempt id, the Mark response)."""
    client = sign_in()
    attempt = client.post("/api/attempts", json={"paper_id": ids["paper"]}).json()["id"]
    client.put(f"/api/attempts/{attempt}/answers/{ids['1a']}", json={"body": "Lactic acid fermentation"})
    marked = client.post(f"/api/attempts/{attempt}/sub-questions/{ids['1a']}/mark").json()
    return client, attempt, marked


def answer_1a(client, attempt: int, ids) -> dict:
    answers = client.get(f"/api/attempts/{attempt}").json()["answers"]
    return next(a for a in answers if a["sub_question_id"] == ids["1a"])


def job_status(seeded, job_id: int) -> str:
    with seeded() as db:
        return db.get_one(Job, job_id).status


def broken_marker(db, sub_question_id, answer_text, **_):
    raise TimeoutError(f"no reply for: {answer_text}")  # a message that carries student text


class Crash(BaseException):
    """A worker dying mid-job: not an Exception, so the worker can't catch and record it."""


def crashing_marker(db, sub_question_id, answer_text, **_):
    raise Crash


# --- mock marking ---------------------------------------------------------------------------------

def test_mock_marking_hits_a_point_whose_key_word_is_in_the_answer(seeded, ids):
    with seeded() as db:
        hit = mark_sub_question(db, ids["1a"], "It is LACTIC acid fermentation.")
        miss = mark_sub_question(db, ids["1a"], "Photosynthesis")
        alternative = mark_sub_question(db, ids["1a"], "anaerobic respiration")
    assert (hit.marks_awarded, hit.model, hit.prompt_version) == (1, "mock", "marking-v1")
    (point,) = hit.points
    assert (point.code, point.verdict, point.issue, point.quote, point.quote_found, point.awarded) == (
        "P1", "hit", "none", "LACTIC", True, True)
    (point,) = miss.points
    assert (point.verdict, point.issue, point.quote, point.awarded, miss.marks_awarded) == (
        "miss", "absent", None, False, 0)
    assert alternative.marks_awarded == 1


def test_mock_marking_is_capped_by_the_rule_and_the_marks(seeded, ids):
    answer = ("During the race the muscles use oxygen faster than it is supplied. Lactic acid accumulates "
              "and the athlete has an oxygen debt. Extra oxygen is needed to oxidise the lactic acid.")
    with seeded() as db:
        result = mark_sub_question(db, ids["1b"], answer)  # any 3 of 4 points, 3 marks
    assert [p.awarded for p in result.points] == [True, True, True, True]
    assert result.marks_awarded == 3


# --- the worker -----------------------------------------------------------------------------------

def test_worker_marks_a_queued_answer(seeded, ids, queued):
    client, attempt, marked = queued
    assert run_once(seeded, "w1", {"mark_answer": mark_answer_handler()}) == marked["job_id"]

    answer = answer_1a(client, attempt, ids)
    assert (answer["marking_status"], answer["marks_awarded"]) == ("marked", 1)
    assert answer["marked_at"] is not None
    assert job_status(seeded, marked["job_id"]) == "done"
    assert run_once(seeded, "w1", {"mark_answer": mark_answer_handler()}) is None  # queue empty


def test_marking_twice_replaces_the_verdicts(seeded, ids, queued):
    from app.models import PointVerdict

    _, _, marked = queued
    handler = mark_answer_handler()
    with seeded() as db:  # a job that runs twice (e.g. after a lost lease) must not add verdicts
        apply = handler.run(db, {"answer_id": marked["answer_id"]})
        apply(db)
        apply(db)
        db.commit()
        verdicts = db.scalars(select(PointVerdict).where(PointVerdict.answer_id == marked["answer_id"])).all()
    assert [(v.verdict, v.awarded) for v in verdicts] == [("hit", True)]


def test_a_failing_marker_is_retried_then_the_answer_cannot_be_marked(seeded, ids, queued):
    client, attempt, marked = queued
    handlers = {"mark_answer": mark_answer_handler(marker=broken_marker)}

    run_once(seeded, "w1", handlers)
    assert answer_1a(client, attempt, ids)["marking_status"] in ("queued", "marking")  # retried
    assert job_status(seeded, marked["job_id"]) == "queued"
    run_once(seeded, "w1", handlers)
    run_once(seeded, "w1", handlers)

    assert answer_1a(client, attempt, ids)["marking_status"] == "failed"
    assert job_status(seeded, marked["job_id"]) == "failed"
    with seeded() as db:
        assert db.get_one(Job, marked["job_id"]).error == "TimeoutError"  # never the message

    # "Try again": Mark re-queues the same version with a new job, and it can now succeed.
    again = client.post(f"/api/attempts/{attempt}/sub-questions/{ids['1a']}/mark").json()
    assert (again["answer_id"], again["job_id"] != marked["job_id"]) == (marked["answer_id"], True)
    run_once(seeded, "w1", {"mark_answer": mark_answer_handler()})
    assert answer_1a(client, attempt, ids)["marking_status"] == "marked"


def test_an_expired_claim_cannot_commit_a_late_result(seeded, ids, queued):
    client, attempt, marked = queued
    taken_over = {}

    def slow_marker(db, sub_question_id, answer_text, **kw):
        # While this worker is still marking, its lease runs out and worker w2 claims the job
        # (and is still running it when w1 tries to finish).
        with seeded() as other:
            queue.reclaim_expired(other, {"mark_answer": lambda db, payload: None})
            taken_over["claim"] = queue.claim(other, "w2", {"mark_answer": -1})
        return MarkingResult(marks_awarded=0, model="late", prompt_version="late", points=[
            PointMark(code="P1", verdict="miss", issue="absent", quote=None, quote_found=False,
                      intended_term=None, awarded=False, note=None, reason="late result")])

    run_once(seeded, "w1", {"mark_answer": mark_answer_handler(marker=slow_marker, lease_seconds=-1)})

    assert taken_over["claim"].job_id == marked["job_id"]
    answer = answer_1a(client, attempt, ids)
    assert (answer["marking_status"], answer["marks_awarded"]) == ("marking", None)  # w1's result dropped
    assert job_status(seeded, marked["job_id"]) == "running"  # still w2's

    # w2's lease runs out too; a healthy worker takes the job over and marks it.
    assert run_once(seeded, "w3", {"mark_answer": mark_answer_handler()}) == marked["job_id"]
    answer = answer_1a(client, attempt, ids)
    assert (answer["marking_status"], answer["marks_awarded"]) == ("marked", 1)
    with seeded() as db:
        job = db.get_one(Job, marked["job_id"])
        assert (job.status, job.attempts) == ("done", 3)


def test_expiry_on_the_final_attempt_marks_the_answer_failed(seeded, ids, queued):
    client, attempt, marked = queued
    crashing = {"mark_answer": mark_answer_handler(marker=crashing_marker, lease_seconds=-1)}
    for _ in range(3):  # each run reclaims the previous crash, claims again and crashes
        with pytest.raises(Crash):
            run_once(seeded, "w1", crashing)
        assert answer_1a(client, attempt, ids)["marking_status"] == "marking"

    # The next round reclaims the last crash: no attempts left, so the job and the answer fail.
    assert run_once(seeded, "w2", {"mark_answer": mark_answer_handler()}) is None
    assert answer_1a(client, attempt, ids)["marking_status"] == "failed"
    assert job_status(seeded, marked["job_id"]) == "failed"
    with seeded() as db:
        assert queue.open_job(db, "mark_answer", "answer_id", marked["answer_id"]) is None


# --- model failures: GiveUp ------------------------------------------------------------------

def test_a_model_timeout_fails_the_job_and_the_answer_after_one_attempt(seeded, ids, queued):
    client, attempt, marked = queued

    def timing_out(db, sub_question_id, answer_text, **_):
        raise LlmError("timeout")  # the gateway already retried once

    run_once(seeded, "w1", {"mark_answer": mark_answer_handler(marker=timing_out)})

    assert answer_1a(client, attempt, ids)["marking_status"] == "failed"  # polling stops
    status = client.get(f"/api/attempts/{attempt}/status").json()
    assert status["still_marking"] is False
    assert status["sub_questions"][0]["failure_message"].startswith("Marking is unavailable")
    with seeded() as db:
        job = db.get_one(Job, marked["job_id"])
        assert (job.status, job.attempts, job.error) == ("failed", 1, "GiveUp: timeout")


def test_a_persistently_invalid_reply_costs_two_calls_then_fails(seeded, ids, queued):
    client, attempt, marked = queued
    bad = {"points": [{"point_id": "P1", "verdict": "hit", "issue": "none", "quote": "not what they wrote",
                       "intended_term": None, "reason": "Invented quote."}]}
    marker = partial(mark_sub_question, mock_reply=lambda _: bad)

    run_once(seeded, "w1", {"mark_answer": mark_answer_handler(marker=marker)})

    assert answer_1a(client, attempt, ids)["marking_status"] == "failed"
    with seeded() as db:
        job = db.get_one(Job, marked["job_id"])
        assert (job.status, job.attempts, job.error) == ("failed", 1, "GiveUp: invalid_output")
        assert db.scalar(select(func.count()).select_from(LlmCall)) == 2
        assert run_once(seeded, "w1", {"mark_answer": mark_answer_handler(marker=marker)}) is None


def test_the_usage_log_records_the_student_but_the_job_holds_no_answer_text(seeded, ids, queued):
    client, attempt, marked = queued
    run_once(seeded, "w1", {"mark_answer": mark_answer_handler()})
    with seeded() as db:
        (user_id,) = db.execute(select(LlmCall.user_id)).one()
        assert user_id == db.get_one(Attempt, attempt).student_id
        assert db.get_one(Job, marked["job_id"]).payload == {"answer_id": marked["answer_id"]}


def test_a_note_longer_than_its_column_is_cut_not_fatal(seeded, ids, sign_in):
    # MySQL refuses a value longer than point_verdicts.note (255): the result must still be stored.
    from app.models import PointVerdict, SchemePoint

    with seeded() as db:
        p2 = db.scalar(select(SchemePoint).where(SchemePoint.sub_question_id == ids["1b"],
                                                 SchemePoint.code == "P2"))
        p2.mandatory_terms = ["very long mandatory term " * 12]
        db.commit()
    client = sign_in()
    attempt = client.post("/api/attempts", json={"paper_id": ids["paper"]}).json()["id"]
    body = {"body": "The muscles carry out fermentation."}
    client.put(f"/api/attempts/{attempt}/answers/{ids['1b']}", json=body)
    marked = client.post(f"/api/attempts/{attempt}/sub-questions/{ids['1b']}/mark").json()

    run_once(seeded, "w1", {"mark_answer": mark_answer_handler()})
    with seeded() as db:
        verdicts = db.scalars(select(PointVerdict).where(PointVerdict.answer_id == marked["answer_id"]))
        notes = [v.note for v in verdicts]
    assert any(n and len(n) == 255 and n.endswith("…") for n in notes)


def test_the_prompt_carries_no_student_identity(seeded, ids, queued):
    from decimal import Decimal

    from app.core.config import Settings
    from app.llm import LlmGateway, LlmResult

    prompts = []

    class Recording(LlmGateway):
        def generate(self, purpose, prompt, response_schema, **kw):
            prompts.append(prompt + kw["system_instruction"])
            data = response_schema.model_validate(kw["mock_response"])
            return LlmResult(data, "mock", 0, 0, Decimal(0))

    marker = partial(mark_sub_question, gateway=Recording(Settings(model_provider="mock"), seeded))
    run_once(seeded, "w1", {"mark_answer": mark_answer_handler(marker=marker)})
    (prompt,) = prompts
    with seeded() as db:
        from app.models import User
        student = db.scalar(select(User).where(User.email == "student@demo.test"))
        identity = [student.email, f"student {student.id}", f"user_id {student.id}"]
    assert "Lactic acid fermentation" in prompt
    assert not any(value in prompt for value in identity)
