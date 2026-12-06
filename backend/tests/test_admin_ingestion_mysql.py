"""Admin ingestion on MySQL, where row locks and the database clock are real.

Two Starts at the same moment create one job; a worker whose lease ran out (MySQL's clock)
commits nothing more. Runs only with TEST_MYSQL_URL.
"""

import os
import threading

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.core.db import Base, make_engine
from app.core.errors import Conflict
from app.ingestion import admin
from app.jobs import queue
from app.jobs.worker import run_once
from app.models import ExtractionRun, Job
from tests.test_extract_handler import handlers
from tests.test_extraction_job import FakeExtract, add_paper, full_map

pytestmark = pytest.mark.mysql


@pytest.fixture
def sessions():
    engine = make_engine(os.environ["TEST_MYSQL_URL"])
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    Base.metadata.drop_all(engine)
    engine.dispose()


def test_two_starts_at_the_same_moment_create_one_job(sessions):
    paper_id = add_paper(sessions, full_map())
    barrier = threading.Barrier(2)
    outcomes: list[str] = []

    def start() -> None:
        with sessions() as db:
            barrier.wait()
            try:
                admin.start_extraction(db, paper_id, questions=None, confirm_replace=False)
                outcomes.append("started")
            except Conflict as exc:
                outcomes.append(exc.code)

    threads = [threading.Thread(target=start) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert sorted(outcomes) == ["extraction_running", "started"]
    with sessions() as db:
        assert db.scalar(select(func.count()).select_from(Job).where(Job.type == "extract_paper")) == 1


def test_a_worker_whose_lease_ran_out_on_the_database_clock_commits_nothing_more(sessions):
    paper_id = add_paper(sessions, full_map())
    with sessions() as db:
        job = admin.start_extraction(db, paper_id, questions=None, confirm_replace=False)["job_id"]
    extract = FakeExtract()

    def expiring(kind, number, pages):
        if len(extract.calls) == 4:
            with sessions() as db:  # by MySQL's clock, the lease ran out a minute ago
                db.execute(update(Job).where(Job.id == job)
                           .values(locked_until=func.utc_timestamp() - func.sec_to_time(60)))
                db.commit()
        return extract(kind, number, pages)

    run_once(sessions, "w1", handlers(expiring))
    assert len(extract.calls) == 5
    with sessions() as db:
        assert db.scalar(select(func.count()).select_from(ExtractionRun)) == 4
        assert db.get_one(Job, job).status == "running"  # untouched until reclaimed
        assert queue.reclaim_expired(db, {"extract_paper": lambda db, payload: None}) == 1
