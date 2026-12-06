"""jobs/queue.py: claiming, finishing, failing and reclaiming jobs.

Each test runs on SQLite and, when TEST_MYSQL_URL is set, on MySQL. The tests that need two
connections at once (SKIP LOCKED) run on MySQL only. The MySQL database is left empty.
"""

import os
import threading
from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker

import app.models  # noqa: F401
from app.core.db import Base, make_engine
from app.jobs import queue
from app.models import Job

LEASES = {"mark_answer": 120}
EXPIRED = {"mark_answer": -1}  # a lease that has already run out


@pytest.fixture(params=["sqlite", pytest.param("mysql", marks=pytest.mark.mysql)])
def engine(request) -> Iterator[Engine]:
    url = "sqlite://" if request.param == "sqlite" else os.environ["TEST_MYSQL_URL"]
    engine = make_engine(url)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield engine
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture
def sessions(engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def add_jobs(sessions, *payloads: dict, priority: int = 0, type: str = "mark_answer") -> list[int]:
    with sessions() as db:
        jobs = [queue.enqueue(db, type, p, priority=priority) for p in payloads]
        db.commit()
        return [j.id for j in jobs]


def job(sessions, job_id: int) -> Job:
    with sessions() as db:
        return db.get_one(Job, job_id)


@pytest.fixture
def mysql_sessions(sessions, engine) -> sessionmaker[Session]:
    """`sessions`, but only on MySQL: these tests need two connections and row locks."""
    if engine.dialect.name != "mysql":
        pytest.skip("needs two connections and row locks: MySQL only")
    return sessions


def never_called(db, payload):
    raise AssertionError(f"on_failed called for {payload}")


# --- claiming ---------------------------------------------------------------------------------

def test_claim_takes_the_highest_priority_then_the_oldest(sessions):
    low, older = add_jobs(sessions, {"n": 1}, {"n": 2})
    (high,) = add_jobs(sessions, {"n": 3}, priority=10)
    add_jobs(sessions, {"n": 4}, type="extract_paper")  # a type this worker doesn't run

    with sessions() as db:
        claims = [queue.claim(db, "w1", LEASES) for _ in range(4)]
    assert [c.job_id for c in claims[:3]] == [high, low, older]
    assert claims[3] is None
    first = job(sessions, high)
    assert (first.status, first.attempts, first.locked_by) == ("running", 1, claims[0].token)
    assert claims[0].payload == {"n": 3}
    assert len({c.token for c in claims[:3]}) == 3  # a new token for every claim


def test_finish_needs_the_claims_token(sessions):
    add_jobs(sessions, {"n": 1})
    with sessions() as db:
        claim = queue.claim(db, "w1", LEASES)
        assert queue.finish(db, claim)
        db.commit()
        assert not queue.finish(db, claim)  # already done
    assert job(sessions, claim.job_id).status == "done"


# --- leases -----------------------------------------------------------------------------------

def test_an_expired_claim_cannot_finish_after_another_worker_reclaims_it(sessions):
    add_jobs(sessions, {"n": 1})
    with sessions() as db:
        late = queue.claim(db, "w1", EXPIRED)
        assert queue.reclaim_expired(db, {"mark_answer": never_called}) == 1
        assert job(sessions, late.job_id).status == "queued"

        current = queue.claim(db, "w2", LEASES)
        assert current.job_id == late.job_id
        assert current.attempt == 2

        assert not queue.finish(db, late)  # the first worker's late result is refused
        db.rollback()
        assert queue.finish(db, current)
        db.commit()
    assert job(sessions, late.job_id).status == "done"


def test_an_expired_claim_cannot_finish_or_fail_even_before_it_is_reclaimed(sessions):
    (job_id,) = add_jobs(sessions, {"n": 1})
    with sessions() as db:
        late = queue.claim(db, "w1", EXPIRED)
        assert not queue.finish(db, late)
        assert queue.fail(db, late, "TimeoutError", never_called) is None
        assert queue.fail(db, late, "GiveUp: timeout", never_called, final=True) is None
        db.commit()
    assert job(sessions, job_id).status == "running"  # left for reclaim_expired


def test_a_final_failure_fails_the_job_on_its_first_attempt(sessions):
    (job_id,) = add_jobs(sessions, {"answer_id": 7})
    failed: list[dict] = []
    with sessions() as db:
        claim = queue.claim(db, "w1", LEASES)
        assert queue.fail(db, claim, "GiveUp: timeout", lambda db, payload: failed.append(payload),
                          final=True) == "failed"
        db.commit()
    done = job(sessions, job_id)
    assert (done.status, done.attempts, done.error) == ("failed", 1, "GiveUp: timeout")
    assert failed == [{"answer_id": 7}]


def test_a_live_lease_is_not_reclaimed(sessions):
    add_jobs(sessions, {"n": 1})
    with sessions() as db:
        queue.claim(db, "w1", LEASES)
        assert queue.reclaim_expired(db, {"mark_answer": never_called}) == 0


def test_expiry_on_the_final_attempt_fails_the_job_and_calls_on_failed(sessions):
    (job_id,) = add_jobs(sessions, {"answer_id": 7})
    failed: list[dict] = []
    with sessions() as db:
        for attempt in (1, 2, 3):
            claim = queue.claim(db, "w1", EXPIRED)
            assert claim.attempt == attempt
            queue.reclaim_expired(db, {"mark_answer": lambda db, payload: failed.append(payload)})
    final = job(sessions, job_id)
    assert (final.status, final.attempts) == ("failed", 3)
    assert "lease expired" in final.error
    assert failed == [{"answer_id": 7}]


# --- failing ----------------------------------------------------------------------------------

def test_fail_requeues_until_the_last_attempt(sessions):
    (job_id,) = add_jobs(sessions, {"answer_id": 7})
    failed: list[dict] = []
    statuses = []
    with sessions() as db:
        for _ in range(3):
            claim = queue.claim(db, "w1", LEASES)
            statuses.append(queue.fail(db, claim, "TimeoutError: no reply",
                                       lambda db, payload: failed.append(payload)))
            db.commit()
        assert queue.claim(db, "w1", LEASES) is None
    assert statuses == ["queued", "queued", "failed"]
    assert job(sessions, job_id).error == "TimeoutError: no reply"
    assert failed == [{"answer_id": 7}]


def test_an_expired_claim_cannot_fail_the_job_either(sessions):
    add_jobs(sessions, {"n": 1})
    with sessions() as db:
        late = queue.claim(db, "w1", EXPIRED)
        queue.reclaim_expired(db, {"mark_answer": never_called})
        assert queue.fail(db, late, "boom", never_called) is None


def test_open_job_finds_the_queued_or_running_job_for_a_payload_value(sessions):
    first, second = add_jobs(sessions, {"answer_id": 5}, {"answer_id": 6})
    with sessions() as db:
        assert queue.open_job(db, "mark_answer", "answer_id", 6).id == second
        claim = queue.claim(db, "w1", LEASES)
        assert queue.open_job(db, "mark_answer", "answer_id", 5).id == first  # running
        queue.finish(db, claim)
        db.commit()
        assert queue.open_job(db, "mark_answer", "answer_id", 5) is None  # done


# --- two workers at once (MySQL) ----------------------------------------------------------------

def test_a_claim_skips_a_job_another_worker_holds(mysql_sessions):
    sessions = mysql_sessions
    first, second = add_jobs(sessions, {"n": 1}, {"n": 2})
    with sessions() as holder:  # worker A, mid-claim: holds the first job's row lock
        held = holder.execute(select(Job.id).where(Job.status == "queued").order_by(Job.id).limit(1)
                              .with_for_update(skip_locked=True)).scalar_one()
        assert held == first
        with sessions() as db:
            claim = queue.claim(db, "w2", LEASES)  # doesn't wait for A
        assert claim.job_id == second
        holder.rollback()


def test_concurrent_workers_never_claim_the_same_job(mysql_sessions):
    sessions = mysql_sessions
    job_ids = add_jobs(sessions, *({"n": n} for n in range(6)))
    start = threading.Barrier(8)
    claimed: list[int] = []
    lock = threading.Lock()

    def worker(name: str) -> None:
        start.wait()
        with sessions() as db:
            while (claim := queue.claim(db, name, LEASES)) is not None:
                with lock:
                    claimed.append(claim.job_id)

    threads = [threading.Thread(target=worker, args=(f"w{i}",)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(claimed) == sorted(job_ids)  # every job once, none twice


# --- lease renewal (long jobs) -------------------------------------------------------------------

def test_renew_extends_the_lease_and_sets_progress(sessions):
    (job_id,) = add_jobs(sessions, {"n": 1})
    with sessions() as db:
        claim = queue.claim(db, "w1", {"mark_answer": 5})
        before = job(sessions, job_id).locked_until
        assert queue.renew(db, claim, 600, progress="3 of 8 questions extracted")
        db.commit()
    after = job(sessions, job_id)
    assert after.locked_until > before
    assert after.progress == "3 of 8 questions extracted"


def test_an_expired_claim_cannot_renew_even_before_it_is_reclaimed(sessions):
    (job_id,) = add_jobs(sessions, {"n": 1})
    with sessions() as db:
        late = queue.claim(db, "w1", EXPIRED)
        lease = queue.Lease(late, 600)
        with pytest.raises(queue.LeaseLost):
            lease.renew(db, "stale progress")
        db.rollback()
    assert job(sessions, job_id).progress is None


def test_a_reclaimed_job_cannot_be_renewed_by_its_old_claim(sessions):
    add_jobs(sessions, {"n": 1})
    with sessions() as db:
        late = queue.claim(db, "w1", EXPIRED)
        queue.reclaim_expired(db, {"mark_answer": never_called})
        fresh = queue.claim(db, "w2", LEASES)
        assert not queue.renew(db, late, 600)
        assert queue.renew(db, fresh, 600)


def test_the_worker_gives_a_lease_to_long_jobs_and_requeues_on_retry(sessions):
    from app.jobs.handlers import Handler, Retry
    from app.jobs.worker import run_once

    (job_id,) = add_jobs(sessions, {"paper_id": 3}, type="extract_paper")
    seen = []

    def run(db, payload, lease):
        lease.renew(db, "1 of 8 questions extracted")
        db.commit()
        seen.append((payload, lease.seconds))
        raise Retry("2 requests failed")

    handler = Handler(run=run, on_failed=never_called, lease_seconds=360, needs_lease=True)
    assert run_once(sessions, "w1", {"extract_paper": handler}) == job_id
    assert seen == [({"paper_id": 3}, 360)]
    row = job(sessions, job_id)
    assert (row.status, row.error, row.progress) == ("queued", "Retry: 2 requests failed",
                                                     "1 of 8 questions extracted")
