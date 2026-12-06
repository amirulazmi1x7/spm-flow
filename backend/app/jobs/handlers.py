"""Every job type and the code that runs it.

A handler's `run(db, payload)` does the slow work (a model call) and returns `apply(db)`,
which holds the writes. The worker runs `apply` in the transaction that also marks the job
done, so the result and the job's completion commit together or not at all. `run` may
commit small status changes of its own (e.g. answer → `marking`) before the slow work.

A long job (`needs_lease`) commits its results as it goes instead; each of those
transactions renews the claim's lease (`Lease.renew`), which fences it the same way.
"""

from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy.orm import Session

Apply = Callable[[Session], None]


class GiveUp(Exception):  # noqa: N818 - an instruction to the worker, not an error type name
    """Running the job again can't help (e.g. the model gateway already used its retry): the worker
    fails the job now instead of requeueing it. `code` is short and safe for `jobs.error`."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class Retry(Exception):  # noqa: N818 - an instruction to the worker, not an error type name
    """This attempt didn't finish the work but another may (e.g. some extraction requests failed):
    the worker requeues the job, or fails it after its last attempt. `code` is safe for `jobs.error`."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Handler:
    # run(db, payload) → apply; with `needs_lease`, run(db, payload, lease) (jobs.queue.Lease).
    run: Callable[..., Apply]
    on_failed: Callable[[Session, dict], None]  # the job failed for good (no attempts left)
    lease_seconds: int
    # Long jobs that save results as they go and renew their lease (extract_paper).
    needs_lease: bool = False


def default_handlers() -> dict[str, Handler]:
    """The handlers the worker process uses. Not yet: embed_textbook."""
    from app.ingestion.extract_handler import extract_paper_handler
    from app.marking.handler import mark_answer_handler

    return {"mark_answer": mark_answer_handler(), "extract_paper": extract_paper_handler()}
