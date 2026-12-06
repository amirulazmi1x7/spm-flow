"""Concurrent practice requests on MySQL: two Mark clicks, and autosave racing Mark.

To make the requests really overlap, the test holds the attempt's row lock, starts both
requests (each waits for that lock), then releases it. Under READ COMMITTED the request that
goes second must see what the first committed.
"""

import os
import threading
import time
from collections.abc import Callable

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.core.config import get_settings
from app.core.db import Base, make_engine
from app.ingestion.load_content import SEED_DIR, load_content
from app.models import Answer, Attempt, Job, Paper, SubQuestion

pytestmark = pytest.mark.mysql


@pytest.fixture
def seeded(tmp_path, monkeypatch, demo_test_password):
    """The demo seed on MySQL (overrides conftest's SQLite `seeded`, so `sign_in` uses MySQL)."""
    monkeypatch.setenv("FILES_DIR", str(tmp_path / "data"))
    get_settings.cache_clear()
    engine = make_engine(os.environ["TEST_MYSQL_URL"])
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with sessions() as db:
        load_content(db, SEED_DIR, demo_password=demo_test_password)
    yield sessions
    Base.metadata.drop_all(engine)
    engine.dispose()
    get_settings.cache_clear()


@pytest.fixture
def setup(seeded, sign_in):
    """A signed-in student with an attempt and a draft answer to 1b."""
    with seeded() as db:
        sub_id = db.scalar(select(SubQuestion.id).where(SubQuestion.ref == "demo26-1b"))
        paper_id = db.scalar(select(Paper.id))
    client = sign_in()
    attempt = client.post("/api/attempts", json={"paper_id": paper_id}).json()["id"]
    url = f"/api/attempts/{attempt}/answers/{sub_id}"
    assert client.put(url, json={"body": "Glucose releases energy"}).status_code == 200
    return {"attempt": attempt, "sub": sub_id, "answer_url": url,
            "mark_url": f"/api/attempts/{attempt}/sub-questions/{sub_id}/mark", "sign_in": sign_in}


def released_together(seeded, attempt_id: int, *requests: Callable[[], object]) -> list:
    """Run the requests while the attempt row is locked, then release it; return their results."""
    results: list = [None] * len(requests)

    def run(i: int) -> None:
        results[i] = requests[i]()

    with seeded() as holder:
        holder.execute(select(Attempt).where(Attempt.id == attempt_id).with_for_update()).one()
        threads = [threading.Thread(target=run, args=(i,)) for i in range(len(requests))]
        for t in threads:
            t.start()
        time.sleep(1.0)  # both requests are now waiting for the attempt's lock
        holder.rollback()
    for t in threads:
        t.join(timeout=30)
    return results


def mark_jobs(seeded) -> int:
    with seeded() as db:
        return db.scalar(select(func.count()).select_from(Job).where(Job.type == "mark_answer"))


def test_two_concurrent_mark_requests_create_one_job_and_both_return_it(seeded, setup):
    clients = [setup["sign_in"](), setup["sign_in"]()]  # two tabs of the same student
    first, second = released_together(seeded, setup["attempt"],
                                      *(lambda c=c: c.post(setup["mark_url"]) for c in clients))
    assert (first.status_code, second.status_code) == (202, 202)
    assert first.json()["job_id"] == second.json()["job_id"]
    assert mark_jobs(seeded) == 1


@pytest.mark.parametrize("run", range(3))
def test_autosave_racing_mark_ends_in_one_valid_order(seeded, setup, run):
    saver, marker = setup["sign_in"](), setup["sign_in"]()
    save, queued = released_together(
        seeded, setup["attempt"],
        lambda: saver.put(setup["answer_url"], json={"body": "Glucose is oxidised to release energy"}),
        lambda: marker.post(setup["mark_url"]))
    assert queued.status_code == 202
    assert mark_jobs(seeded) == 1
    with seeded() as db:
        answer = db.get_one(Answer, queued.json()["answer_id"])
    assert answer.marking_status == "queued"
    if save.status_code == 200:  # the save went first: Mark queued the new text
        assert answer.body == "Glucose is oxidised to release energy"
    else:  # Mark went first: the save was refused and the queued text is unchanged
        assert save.status_code == 409 and save.json()["error"]["code"] == "being_marked"
        assert answer.body == "Glucose releases energy"


def test_a_repeated_click_sees_the_worker_finish_between_its_two_reads(seeded, setup, monkeypatch):
    from app.jobs import queue
    from app.jobs.worker import run_once
    from app.marking.handler import mark_answer_handler
    from app.practice import service

    client = setup["sign_in"]()
    assert client.post(setup["mark_url"]).status_code == 202
    real_open_job = queue.open_job

    def worker_finishes_first(db, *args):
        # The click has read the answer as "queued"; a worker on another connection marks it.
        assert run_once(seeded, "w1", {"mark_answer": mark_answer_handler()}) is not None
        return real_open_job(db, *args)

    monkeypatch.setattr(service.queue, "open_job", worker_finishes_first)
    again = client.post(setup["mark_url"])
    assert (again.status_code, again.json()["error"]["code"]) == (409, "already_marked")


def test_the_daily_allowance_counts_the_students_jobs_on_mysql(seeded, setup, monkeypatch):
    # The count joins jobs.payload->answer_id (JSON) to answers: checked on MySQL, not only SQLite.
    monkeypatch.setenv("MARKING_DAILY_PER_STUDENT", "1")
    get_settings.cache_clear()
    client = setup["sign_in"]()
    assert client.post(setup["mark_url"]).status_code == 202
    with seeded() as db:
        other_sub = db.scalar(select(SubQuestion.id).where(SubQuestion.ref == "demo26-1a"))
    url = f"/api/attempts/{setup['attempt']}/answers/{other_sub}"
    assert client.put(url, json={"body": "Lactic acid fermentation"}).status_code == 200
    refused = client.post(f"/api/attempts/{setup['attempt']}/sub-questions/{other_sub}/mark")
    assert (refused.status_code, refused.json()["error"]["code"]) == (429, "daily_limit_reached")
