"""Every job type and the code that runs it.

A handler's `run(db, payload)` does the slow work (a model call) and returns `apply(db)`,
which holds the writes. The worker runs `apply` in the transaction that also marks the job
done, so the result and the job's completion commit together or not at all. `run` may
commit small status changes of its own (e.g. answer → `marking`) before the slow work.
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


@dataclass(frozen=True)
class Handler:
    run: Callable[[Session, dict], Apply]
    on_failed: Callable[[Session, dict], None]  # the job failed for good (no attempts left)
    lease_seconds: int


def default_handlers() -> dict[str, Handler]:
    """The handlers the worker process uses. Not yet: extract_paper (needs a heartbeat), embed_textbook."""
    from app.marking.handler import mark_answer_handler

    return {"mark_answer": mark_answer_handler()}
