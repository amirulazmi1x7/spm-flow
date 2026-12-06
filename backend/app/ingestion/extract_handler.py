"""The `extract_paper` job in the ingestion worker (docs/plans/admin-ingestion.md, "Worker").

`run_extraction` saves each request's result as soon as it finishes, so a restart never pays
for a finished request again. Here every one of those commits is fenced by the job's claim:
the guard renews the lease inside the same transaction (`Lease.renew`), and a worker whose lease
ran out raises `LeaseLost` instead of writing. The lease is also renewed before rendering pages
and before each model request, and the site's spending ceiling is checked before each request.
`apply` is empty: the results are already committed, and the worker's `finish` marks the job done.

Outcomes: all 16 results done or a question not found → the job is done (paper `needs_check` /
`needs_pages`); some requests failed → `Retry`, and the next attempt makes only those; the
ceiling, a configuration error or bad input → `GiveUp` (no retry). When the job fails for good,
`on_failed` sets the paper to `failed`; its saved results stay for a later Start.
"""

from collections.abc import Callable

from pydantic import ValidationError
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import NotFound
from app.ingestion import pdf
from app.ingestion.draft import Refused
from app.ingestion.extract_job import Extract, Guard, make_extract, run_extraction
from app.ingestion.extraction import mock_reply
from app.jobs.handlers import Apply, GiveUp, Handler, Retry
from app.jobs.queue import Lease
from app.llm import LlmError, LlmGateway, get_llm_gateway
from app.llm.usage import site_spend_reached
from app.models import Paper

# Longest time between two renewals: one request (2 × 120 s gateway attempts + 1 s pause, after
# the 2 s pause between requests), or one batch of page renders (RENDER_SECONDS). Plus margin.
LEASE_SECONDS = 360
RENDER_SECONDS = 120
PAUSE_SECONDS = 2.0

MakeExtract = Callable[[Session, int], Extract]
Renderer = Callable[[int, str, list[int]], dict[int, str]]


def _gateway_extract(llm: LlmGateway | None) -> MakeExtract:
    def make(db: Session, paper_id: int) -> Extract:
        mock = get_settings().model_provider == "mock"
        return make_extract(llm or get_llm_gateway(), db, paper_id, mock_reply=mock_reply if mock else None)
    return make


def _render(paper_id: int, kind: str, pages: list[int]) -> dict[int, str]:
    return pdf.render_full_pages(paper_id, kind, pages, seconds=RENDER_SECONDS)


def extract_paper_handler(*, llm: LlmGateway | None = None, make: MakeExtract | None = None,
                          render: Renderer = _render, pause_seconds: float = PAUSE_SECONDS,
                          lease_seconds: int = LEASE_SECONDS) -> Handler:
    """`make(db, paper_id)` builds the per-request extract function (tests pass a fake)."""
    make = make or _gateway_extract(llm)

    def run(db: Session, payload: dict, lease: Lease) -> Apply:
        paper_id = payload["paper_id"]
        ceiling = get_settings().site_daily_cost_usd

        def before_request(db: Session) -> None:
            if site_spend_reached(db, ceiling):
                raise GiveUp("daily_cap")  # results so far are kept; the admin resumes later

        guard = Guard(fence=lease.renew, before_request=before_request, render=render)
        try:
            outcome = run_extraction(db, paper_id, make(db, paper_id), pause_seconds=pause_seconds,
                                     last_attempt=False, guard=guard)
        except LlmError as exc:  # a configuration error (FATAL_ERRORS): retrying can't help
            raise GiveUp(exc.code) from None
        except Refused as exc:
            raise GiveUp(exc.code) from None
        except ValidationError:  # the stored page map no longer fits the pages
            raise GiveUp("page_map_invalid") from None
        except NotFound:  # a page image is missing from the volume
            raise GiveUp("page_file_missing") from None
        except pdf.PdfProblem as exc:
            if exc.code in ("pdf_missing", "poppler_missing"):
                raise GiveUp(exc.code) from None
            raise Retry(exc.code) from None
        if outcome.failed:
            raise Retry(f"{len(outcome.failed)} requests failed")
        return lambda db: None

    def on_failed(db: Session, payload: dict) -> None:
        """No attempts left (or GiveUp): the paper shows as failed; saved results stay."""
        db.execute(update(Paper).where(Paper.id == payload["paper_id"], Paper.status == "extracting")
                   .values(status="failed").execution_options(synchronize_session=False))

    return Handler(run=run, on_failed=on_failed, lease_seconds=lease_seconds, needs_lease=True)
