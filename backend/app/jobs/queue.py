"""The job queue in MySQL: enqueue, claim, finish, fail, and reclaim expired leases.

    queued ──claim──▶ running ──finish──▶ done
      ▲                  │
      └── fail / lease ──┤   (after max_attempts: failed, and the type's on_failed runs)

- **Claim:** `SELECT … FOR UPDATE SKIP LOCKED` picks the next queued job (highest priority,
  then oldest) without waiting for jobs other workers are claiming. The claim sets a lease
  (`locked_until`) and a new token in `locked_by`.
- **Fencing:** `finish` and `fail` change the job only while it is still `running` under the
  claim's token and its lease hasn't run out (by the database clock). A worker whose lease ran
  out changes nothing, whether or not the job was reclaimed yet, and because `finish` runs in
  the same transaction as the job's result, its late result is rolled back with it. The
  expired job stays `running` until `reclaim_expired` requeues or fails it.
- **Clock:** leases use the database clock, so workers in different containers agree.

- **Long jobs** (extraction) renew their lease with `Lease.renew` as they go, in the same
  transaction as each result they save, so every incremental write is fenced like `finish`.

Enqueueing, renewing and finishing join the caller's transaction (the caller commits).
`claim` and `reclaim_expired` commit themselves.
"""

import secrets
from collections.abc import Callable, Mapping
from dataclasses import dataclass

import sqlalchemy as sa
from sqlalchemy import select, update
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session
from sqlalchemy.sql.functions import FunctionElement

from app.models import Job
from app.models.base import utcnow

OPEN = ("queued", "running")
OnFailed = Callable[[Session, dict], None]  # (db, payload): runs in the transaction that fails the job


@dataclass(frozen=True)
class Claim:
    job_id: int
    type: str
    payload: dict
    attempt: int  # 1 for the first run
    max_attempts: int
    token: str  # this claim's `locked_by`


class seconds_from_now(FunctionElement):  # noqa: N801 (SQL function style)
    """The database's current UTC time plus n seconds (n may be negative)."""

    type = sa.DateTime()
    inherit_cache = True


@compiles(seconds_from_now, "mysql")
def _mysql_seconds_from_now(element, compiler, **kw) -> str:
    return f"UTC_TIMESTAMP() + INTERVAL {compiler.process(element.clauses, **kw)} SECOND"


@compiles(seconds_from_now, "sqlite")
def _sqlite_seconds_from_now(element, compiler, **kw) -> str:
    return f"datetime('now', {compiler.process(element.clauses, **kw)} || ' seconds')"


def enqueue(db: Session, type: str, payload: dict, *, priority: int = 0) -> Job:
    job = Job(type=type, payload=payload, priority=priority)
    db.add(job)
    db.flush()
    return job


def open_job(db: Session, type: str, key: str, value: int) -> Job | None:
    """The newest queued or running job of `type` whose payload has `key` = `value`."""
    return db.scalar(select(Job).where(Job.type == type, Job.status.in_(OPEN),
                                       Job.payload[key].as_integer() == value)
                     .order_by(Job.id.desc()).limit(1))


def claim(db: Session, worker_id: str, leases: Mapping[str, int]) -> Claim | None:
    """Claim the next queued job of one of `leases`' types, with that type's lease in seconds."""
    row = db.execute(select(Job.id, Job.type)
                     .where(Job.status == "queued", Job.type.in_(list(leases)))
                     .order_by(Job.priority.desc(), Job.created_at, Job.id).limit(1)
                     .with_for_update(skip_locked=True)).first()
    if row is None:
        db.commit()
        return None
    token = f"{worker_id[:80]}:{secrets.token_hex(6)}"
    db.execute(update(Job).where(Job.id == row.id)
               .values(status="running", attempts=Job.attempts + 1, locked_by=token,
                       locked_until=seconds_from_now(leases[row.type]), started_at=utcnow())
               .execution_options(synchronize_session=False))
    payload, attempts, max_attempts = db.execute(
        select(Job.payload, Job.attempts, Job.max_attempts).where(Job.id == row.id)).one()
    db.commit()
    return Claim(job_id=row.id, type=row.type, payload=payload, attempt=attempts,
                 max_attempts=max_attempts, token=token)


def _still_mine(claim: Claim):
    """The job is still running under this claim's token, and its lease hasn't run out."""
    return ((Job.id == claim.job_id) & (Job.locked_by == claim.token) & (Job.status == "running")
            & (Job.locked_until > seconds_from_now(0)))


def finish(db: Session, claim: Claim) -> bool:
    """Mark the job done, in the caller's transaction. False: the lease was lost; roll back."""
    result = db.execute(update(Job).where(_still_mine(claim))
                        .values(status="done", finished_at=utcnow(), locked_until=None, error=None)
                        .execution_options(synchronize_session=False))
    return result.rowcount == 1


def renew(db: Session, claim: Claim, seconds: int, *, progress: str | None = None) -> bool:
    """Extend the lease to `seconds` from now (and set `progress`), in the caller's transaction.

    Like `finish` and `fail`, it changes only a job this claim still holds with its lease not yet
    run out, so False means the lease was lost: roll back. On MySQL the update also locks the job
    row until the caller commits, so `reclaim_expired` can't requeue the job in between.
    """
    values: dict = {"locked_until": seconds_from_now(seconds)}
    if progress is not None:
        values["progress"] = progress[:100]
    result = db.execute(update(Job).where(_still_mine(claim)).values(**values)
                        .execution_options(synchronize_session=False))
    return result.rowcount == 1


class LeaseLost(Exception):  # noqa: N818 - a state, like GiveUp
    """This claim's lease ran out or the job was reclaimed: the caller must write nothing more."""


@dataclass(frozen=True)
class Lease:
    """A long job's hold on its claim. Call `renew` inside every transaction that writes the job's
    results (it fences them) and before each slow step (it extends the lease)."""

    claim: Claim
    seconds: int

    def renew(self, db: Session, progress: str | None = None) -> None:
        if not renew(db, self.claim, self.seconds, progress=progress):
            raise LeaseLost(f"job {self.claim.job_id}")


def fail(db: Session, claim: Claim, error: str, on_failed: OnFailed, *, final: bool = False) -> str | None:
    """Requeue the job, or fail it after its last attempt or when `final` (calling `on_failed`).

    Joins the caller's transaction. Returns the new status, or None if the lease was lost: like
    `finish`, it only changes a job this claim still holds, with its lease not yet run out.
    """
    final = final or claim.attempt >= claim.max_attempts
    values: dict = {"status": "failed" if final else "queued", "error": error[:2000],
                    "locked_by": None, "locked_until": None}
    if final:
        values["finished_at"] = utcnow()
    result = db.execute(update(Job).where(_still_mine(claim)).values(**values)
                        .execution_options(synchronize_session=False))
    if result.rowcount != 1:
        return None
    if final:
        on_failed(db, claim.payload)
    return values["status"]


def reclaim_expired(db: Session, on_failed: Mapping[str, OnFailed]) -> int:
    """Return running jobs of `on_failed`'s types whose lease ran out to the queue, or fail them
    after their last attempt. Commits. Returns how many jobs it changed."""
    expired = db.scalars(select(Job).where(Job.status == "running", Job.type.in_(list(on_failed)),
                                           Job.locked_until < seconds_from_now(0))
                         .with_for_update(skip_locked=True)).all()
    for job in expired:
        job.error = f"lease expired (attempt {job.attempts} of {job.max_attempts})"
        job.locked_by = None
        job.locked_until = None
        if job.attempts >= job.max_attempts:
            job.status = "failed"
            job.finished_at = utcnow()
            on_failed[job.type](db, job.payload)
        else:
            job.status = "queued"
    db.commit()
    return len(expired)
