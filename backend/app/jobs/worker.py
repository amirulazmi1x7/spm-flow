"""Worker process: `python -m app.jobs.worker --types mark_answer`.

docker-compose runs two of these from the backend image:
  worker-marking    --types mark_answer
  worker-ingestion  --types extract_paper,embed_textbook

Each round reclaims expired leases, claims one job (jobs/queue.py) and runs its handler
(jobs/handlers.py); when the queue is empty it sleeps about a second. Types without a
handler yet (embed_textbook) are left in the queue.
"""

import argparse
import logging
import signal
import socket
import time
from collections.abc import Callable, Mapping

from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.jobs import queue
from app.jobs.handlers import GiveUp, Handler, Retry, default_handlers

log = logging.getLogger("worker")

JOB_TYPES = {"mark_answer", "extract_paper", "embed_textbook"}
POLL_SECONDS = 1.0


def run_once(sessions: Callable[[], Session], worker_id: str, handlers: Mapping[str, Handler]) -> int | None:
    """Reclaim expired leases, then claim and run one job. Returns its id, or None if none was queued.

    The handler's result commits only together with the job's completion (`queue.finish`);
    if this claim's lease was lost meanwhile, the result is rolled back. An exception from the
    handler requeues the job, or fails it after its last attempt (the handler's `on_failed`);
    `GiveUp` fails it at once; `Retry` requeues it with a safe code. A long job (`needs_lease`)
    gets a `Lease` and commits its own fenced results; its `apply` is usually empty. A crash
    (lease expiry) is still retried by `reclaim_expired`.
    """
    with sessions() as db:
        queue.reclaim_expired(db, {t: h.on_failed for t, h in handlers.items()})
        claim = queue.claim(db, worker_id, {t: h.lease_seconds for t, h in handlers.items()})
        if claim is None:
            return None
        handler = handlers[claim.type]
        try:
            if handler.needs_lease:
                apply = handler.run(db, claim.payload, queue.Lease(claim, handler.lease_seconds))
            else:
                apply = handler.run(db, claim.payload)
            db.rollback()  # end any read transaction; the result is written fresh below
            if not queue.finish(db, claim):
                db.rollback()
                log.warning("job %s: lease lost before finishing; result discarded", claim.job_id)
                return claim.job_id
            apply(db)
            db.commit()
            log.info("job %s (%s) done", claim.job_id, claim.type)
        except Exception as exc:
            db.rollback()
            # Only the exception class (or GiveUp's safe code): a message (from the marker or the
            # database) can quote the student's answer.
            give_up = exc if isinstance(exc, GiveUp) else None
            if isinstance(exc, (GiveUp, Retry)):
                error = f"{type(exc).__name__}: {exc.code}"
            else:
                error = type(exc).__name__
            status = queue.fail(db, claim, error, handler.on_failed, final=give_up is not None)
            db.commit()
            log.warning("job %s (%s) attempt %s failed (%s): %s", claim.job_id, claim.type,
                        claim.attempt, status or "lease lost", error)
        return claim.job_id


def parse_types(raw: str) -> set[str]:
    types = {t.strip() for t in raw.split(",") if t.strip()}
    unknown = types - JOB_TYPES
    if not types or unknown:
        raise argparse.ArgumentTypeError(
            f"unknown job type(s): {', '.join(sorted(unknown)) or '(none)'}; "
            f"expected some of {', '.join(sorted(JOB_TYPES))}"
        )
    return types


def check_startup(types: set[str], settings: Settings) -> None:
    """Fail at start-up, not on every job, on a configuration a job type can't run with."""
    if "mark_answer" in types:
        from app.marking.config import marking_config

        marking_config(settings)  # ValueError: LLM_MARKING_PROMPT_VERSION names no prompt file


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--types", type=parse_types, required=True,
                        help="comma-separated job types this worker runs")
    args = parser.parse_args(argv)
    check_startup(args.types, get_settings())  # fail at startup on a bad config, like the API

    from app.core.db import get_sessionmaker

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    worker_id = f"{socket.gethostname()}:{'+'.join(sorted(args.types))}"
    handlers = {t: h for t, h in default_handlers().items() if t in args.types}
    for missing in sorted(args.types - handlers.keys()):
        log.warning("no handler for %s jobs yet; they stay queued", missing)
    stopping = False

    def stop(*_: object) -> None:
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    log.info("worker %s started", worker_id)
    sessions = get_sessionmaker()
    while not stopping:
        try:
            if not handlers or run_once(sessions, worker_id, handlers) is None:
                time.sleep(POLL_SECONDS)
        except Exception:  # e.g. the database restarting: log, wait, carry on
            log.exception("worker round failed")
            time.sleep(POLL_SECONDS * 5)
    log.info("worker %s stopped", worker_id)


if __name__ == "__main__":
    main()
