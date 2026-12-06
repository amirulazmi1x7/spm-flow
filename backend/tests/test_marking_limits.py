"""Marking limits (docs/plans/marking-limits.md): the per-student daily allowance and the site's
daily spending ceiling, at Mark time and in the worker.

Demo paper: 1a, 1b and 1c are written answers. Limits are lowered through the environment.
"""

from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.jobs.worker import run_once
from app.marking.handler import mark_answer_handler
from app.marking.service import mark_sub_question
from app.models import Answer, Job, LlmCall, Paper, SubQuestion
from app.models.base import utcnow

LIMIT = "You've reached today's marking limit (2 answers). Your answer is saved; try again tomorrow."
PAUSED = "Marking is paused for today. Your answer is saved; try again tomorrow."


@pytest.fixture
def limits(seeded, monkeypatch):
    """Two Mark requests per student per day; the site ceiling at $3.00 (the default)."""
    monkeypatch.setenv("MARKING_DAILY_PER_STUDENT", "2")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def ids(seeded) -> dict[str, int]:
    with seeded() as db:
        found = {"paper": db.scalar(select(Paper.id))}
        for sub in db.scalars(select(SubQuestion)):
            found[sub.ref.removeprefix("demo26-")] = sub.id
    return found


@pytest.fixture
def practise(sign_in, ids, limits):
    """practise(email) → (client, attempt) with 1a, 1b and 1c answered."""

    def start(email: str = "student@demo.test"):
        client = sign_in(email)
        attempt = client.post("/api/attempts", json={"paper_id": ids["paper"]}).json()["id"]
        for sub, body in (("1a", "Lactic acid fermentation"), ("1b", "Oxygen debt"), ("1c", "Warm up")):
            client.put(f"/api/attempts/{attempt}/answers/{ids[sub]}", json={"body": body})
        return client, attempt

    return start


def mark(client, attempt, ids, sub):
    return client.post(f"/api/attempts/{attempt}/sub-questions/{ids[sub]}/mark")


def spend(seeded, usd: str, *, hours_ago: float = 0) -> None:
    with seeded() as db:
        db.add(LlmCall(purpose="extraction_paper", model="gemini-3.5-flash", cost_usd=Decimal(usd),
                       status="ok", created_at=utcnow() - timedelta(hours=hours_ago)))
        db.commit()


def refused(response, message: str) -> bool:
    expected = {"error": {"code": "daily_limit_reached", "message": message}}
    return (response.status_code, response.json()) == (429, expected)


# --- the student's allowance -----------------------------------------------------------------------

def test_the_allowance_refuses_the_request_after_the_limit(practise, ids):
    client, attempt = practise()
    first = mark(client, attempt, ids, "1a")
    assert mark(client, attempt, ids, "1b").status_code == 202
    assert refused(mark(client, attempt, ids, "1c"), LIMIT)
    again = mark(client, attempt, ids, "1a")  # still queued: the same job, no slot used
    assert (again.status_code, again.json()["job_id"]) == (202, first.json()["job_id"])
    other_client, other_attempt = practise("other.student@example.test")
    assert mark(other_client, other_attempt, ids, "1c").status_code == 202  # their own allowance


def test_failed_and_day_old_requests_dont_count(practise, ids, seeded):
    client, attempt = practise()
    failed, old = (mark(client, attempt, ids, s).json()["job_id"] for s in ("1a", "1b"))
    with seeded() as db:
        db.get_one(Job, failed).status = "failed"  # e.g. the model was unavailable
        db.get_one(Job, old).created_at = utcnow() - timedelta(hours=25)
        db.commit()
    assert mark(client, attempt, ids, "1c").status_code == 202


def test_mark_written_stops_at_the_allowance(practise, ids):
    client, attempt = practise()
    first = client.post(f"/api/attempts/{attempt}/mark-written")
    assert (first.status_code, [q["sub_question_id"] for q in first.json()["queued"]]) == (
        202, [ids["1a"], ids["1b"]])
    assert refused(client.post(f"/api/attempts/{attempt}/mark-written"), LIMIT)  # 1c is left


def test_mark_written_with_nothing_to_queue_is_not_refused(sign_in, ids, limits, monkeypatch):
    monkeypatch.setenv("MARKING_DAILY_PER_STUDENT", "0")
    get_settings.cache_clear()
    client = sign_in()
    attempt = client.post("/api/attempts", json={"paper_id": ids["paper"]}).json()["id"]
    response = client.post(f"/api/attempts/{attempt}/mark-written")
    assert (response.status_code, response.json()) == (202, {"queued": []})


# --- the site's ceiling ----------------------------------------------------------------------------

def test_site_spend_at_the_ceiling_pauses_new_marking(practise, ids, seeded):
    client, attempt = practise()
    queued = mark(client, attempt, ids, "1a").json()
    spend(seeded, "1.00", hours_ago=30)  # yesterday's spend doesn't count
    spend(seeded, "2.99")
    assert mark(client, attempt, ids, "1b").status_code == 202
    spend(seeded, "0.01")  # every purpose counts: now at $3.00
    assert refused(mark(client, attempt, ids, "1c"), PAUSED)
    assert refused(client.post(f"/api/attempts/{attempt}/mark-written"), PAUSED)
    assert mark(client, attempt, ids, "1a").json()["job_id"] == queued["job_id"]  # open job: unchanged


def test_the_worker_checks_the_ceiling_again_before_a_model_call(practise, ids, seeded):
    client, attempt = practise()
    job_id = mark(client, attempt, ids, "1a").json()["job_id"]
    spend(seeded, "3.00")  # spend rose while the job waited
    calls = []

    def marker(db, sub_question_id, answer_text, **kw):
        calls.append(sub_question_id)
        return mark_sub_question(db, sub_question_id, answer_text, **kw)

    run_once(seeded, "w", {"mark_answer": mark_answer_handler(marker=marker)})
    with seeded() as db:
        job = db.get_one(Job, job_id)
        answer = db.get_one(Answer, job.payload["answer_id"])
        assert (job.status, job.error, answer.marking_status) == ("failed", "GiveUp: daily_cap", "failed")
    assert calls == []


def test_a_cache_hit_is_still_served_at_the_ceiling(practise, ids, seeded):
    client, attempt = practise()
    mark(client, attempt, ids, "1b")
    run_once(seeded, "w", {"mark_answer": mark_answer_handler()})
    other_client, other_attempt = practise("other.student@example.test")
    answer_id = mark(other_client, other_attempt, ids, "1b").json()["answer_id"]  # same text: a hit
    spend(seeded, "3.00")
    run_once(seeded, "w", {"mark_answer": mark_answer_handler()})
    with seeded() as db:
        assert db.get_one(Answer, answer_id).marking_status == "marked"
