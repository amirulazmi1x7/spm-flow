"""Step 02: label each kept page's blocks with Gemini, one call per page; resumable.

    scripts/textbook/.venv/Scripts/python scripts/textbook/02_extract.py --book 4 --pages 78,84 \
        --variant both --dry-run
    ... --live --max-cost 2

Nothing is sent without --live; --dry-run prints each request's cache key and size and the
run's worst-case cost. Reads content/textbook-work/form<n>/{png,blocks}/ (step 01) and writes
  extract/{pdf:03d}.{key}.raw.json   the raw response and token counts, written first
  extract/{pdf:03d}.{key}.json       the parsed, checked result
  failed/{pdf:03d}.{key}.json        an error code, no page text
  ../llm_calls.jsonl                 one line per attempt (cost log), no page text
A page whose result exists is skipped; a raw response without a result is parsed again with
no call; a failed page is skipped unless --retry-failed. Invalid output is never retried
automatically. Rules: docs/plans/textbook-ingestion.md, "Extraction request" and "Cache key and
resumability". Exit code 1 if any page failed or the run stopped early.
"""

import argparse
import json
import sys
import threading
import time
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import extraction as ex
from bookmap import kept_pages, load
from labels import load_labels
from paths import HERE, WORK, not_ignored_message, write_atomic

RETRY_WAITS = (2, 8, 30)  # seconds, for 429 / 5xx / network errors (not billed)
TIMEOUT_RETRIES = 1


@dataclass(frozen=True)
class Job:
    request: ex.Request
    result: Path
    raw: Path
    failed: Path

    @property
    def name(self) -> str:
        return f"F{self.request.form} PDF {self.request.pdf_page} {self.request.variant}"


def job_for(work: Path, request: ex.Request) -> Job:
    book = work / f"form{request.form}"
    stem = f"{request.pdf_page:03d}.{request.key}"
    return Job(request, book / "extract" / f"{stem}.json", book / "extract" / f"{stem}.raw.json",
               book / "failed" / f"{stem}.json")


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _dump(path: Path, data: dict[str, Any]) -> None:
    write_atomic(path, json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8"))


class Run:
    def __init__(self, work: Path, budget: ex.Budget, client: Any = None,
                 sleep: Any = time.sleep, retry_failed: bool = False) -> None:
        self.work = work
        self.budget = budget
        self.client = client
        self.sleep = sleep
        self.retry_failed = retry_failed
        self.run_id = str(uuid.uuid4())
        self.stop = threading.Event()
        self.outcomes: Counter[str] = Counter()
        self.problems: list[str] = []
        self.tokens: Counter[str] = Counter()
        self._lock = threading.Lock()

    # --- bookkeeping

    def _outcome(self, job: Job, outcome: str, detail: str = "") -> None:
        with self._lock:
            self.outcomes[outcome] += 1
            if outcome not in ("done", "skipped"):
                self.problems.append(f"{job.name}: {outcome}{' ' + detail if detail else ''}")

    def _log(self, job: Job, *, status: str, error: str = "", reply: Any = None,
             latency_ms: int = 0, cost: float = 0.0) -> None:
        request = job.request
        line = {
            "run_id": self.run_id, "time": _now(), "book": request.form,
            "pdf_page": request.pdf_page, "variant": request.variant, "key": request.key,
            "model": ex.MODEL,
            "input_tokens": reply.input_tokens if reply else 0,
            "output_tokens": reply.output_tokens if reply else 0,
            "thinking_tokens": reply.thinking_tokens if reply else 0,
            "cached_tokens": reply.cached_tokens if reply else 0,
            "cost_usd": round(cost, 6), "latency_ms": latency_ms, "status": status, "error": error,
        }
        with self._lock:
            path = self.work / "llm_calls.jsonl"
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(line) + "\n")
            if reply:
                for name in ("input_tokens", "output_tokens", "thinking_tokens"):
                    self.tokens[name] += line[name]

    def _fail(self, job: Job, code: str, detail: str = "") -> None:
        _dump(job.failed, {"pdf_page": job.request.pdf_page, "variant": job.request.variant,
                           "key": job.request.key, "code": code, "detail": detail, "time": _now()})
        self._outcome(job, f"failed:{code}", detail)

    # --- one page

    def state(self, job: Job) -> str:
        if job.result.exists():
            return "done"
        if job.raw.exists():
            return "reparse"
        if job.failed.exists() and not self.retry_failed:
            return "failed"
        return "call"

    def parse_raw(self, job: Job) -> str:
        """Parse a saved raw response; never calls the model. Returns the check status."""
        raw = json.loads(job.raw.read_text(encoding="utf-8"))
        try:
            data, warnings = ex.parse(job.request, raw["text"], raw["finish_reason"])
        except ex.CheckFailed as error:
            self._fail(job, error.code, error.detail)
            return f"invalid:{error.code}"
        _dump(job.result, {
            "form": job.request.form, "pdf_page": job.request.pdf_page,
            "printed_page": job.request.printed_page, "variant": job.request.variant,
            "key": job.request.key, "model": ex.MODEL, "model_version": raw.get("model_version"),
            "warnings": warnings, "result": data,
        })
        job.failed.unlink(missing_ok=True)
        self._outcome(job, "done")
        return "ok"

    def call(self, job: Job, worst: float) -> None:
        """Call the model with retries, save the raw response, then parse it."""
        spent = 0.0
        try:
            retries = timeouts = 0
            while True:
                if self.stop.is_set():
                    self._outcome(job, "not_started", "run stopped")
                    return
                start = time.monotonic()
                try:
                    reply = self._generate(job.request)
                except Exception as error:  # noqa: BLE001 - every attempt is logged
                    kind, code = self._classify(error)
                    latency = round((time.monotonic() - start) * 1000)
                    self._log(job, status=kind, error=code, latency_ms=latency)
                    if kind == "retry" and retries < len(RETRY_WAITS):
                        self.sleep(RETRY_WAITS[retries])
                        retries += 1
                        continue
                    if kind == "timeout" and timeouts < TIMEOUT_RETRIES:
                        timeouts += 1
                        continue
                    if kind == "stop":
                        self.stop.set()
                        self._outcome(job, "stopped", code)
                        return
                    self._fail(job, code)
                    return
                latency = round((time.monotonic() - start) * 1000)
                spent = ex.cost(reply.input_tokens, reply.output_tokens, reply.thinking_tokens,
                                reply.cached_tokens)
                _dump(job.raw, {
                    "key": job.request.key, "variant": job.request.variant, "model": ex.MODEL,
                    "model_version": reply.model_version, "finish_reason": reply.finish_reason,
                    "text": reply.text, "latency_ms": latency, "run_id": self.run_id,
                    "time": _now(), "usage": {
                        "input": reply.input_tokens, "output": reply.output_tokens,
                        "thinking": reply.thinking_tokens, "cached": reply.cached_tokens},
                })
                status = self.parse_raw(job)
                self._log(job, status=status, reply=reply, latency_ms=latency, cost=spent)
                return
        finally:
            self.budget.settle(worst, spent)

    def _generate(self, request: ex.Request) -> Any:
        import vertex  # noqa: PLC0415 - only live runs need the SDK

        return vertex.generate(self.client, request)

    def _classify(self, error: BaseException) -> tuple[str, str]:
        import vertex  # noqa: PLC0415

        return vertex.classify(error)

    # --- all pages

    def run(self, jobs: list[Job], concurrency: int) -> None:
        slots = threading.Semaphore(concurrency)
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            for job in jobs:
                state = self.state(job)
                if state == "done":
                    self._outcome(job, "skipped")
                elif state == "reparse":
                    self.parse_raw(job)
                elif state == "failed":
                    self._outcome(job, "skipped_failed")
                else:
                    slots.acquire()
                    worst = ex.worst_case(job.request.estimated_input_tokens())
                    if self.stop.is_set() or not self.budget.reserve(worst):
                        slots.release()
                        if not self.stop.is_set():
                            self.problems.append(
                                f"--max-cost reached (spent ${self.budget.spent:.4f}); "
                                f"stopped before {job.name}")
                        self.stop.set()
                        break
                    future = pool.submit(self.call, job, worst)
                    future.add_done_callback(lambda f, job=job: self._finished(f, job, slots))

    def _finished(self, future: Any, job: Job, slots: threading.Semaphore) -> None:
        slots.release()
        if future.exception() is not None:  # a bug in this script, not a model error
            self._outcome(job, "crashed", type(future.exception()).__name__)
            self.stop.set()


def build_jobs(work: Path, book_number: int, pages: str | None, variant: str) -> list[Job]:
    book = load(HERE / "book_map" / f"form{book_number}.yaml")
    labels = load_labels(HERE / "labels" / f"form{book_number}.yaml")
    template = (HERE / "prompt.md").read_text(encoding="utf-8")
    kept = [book.pdf_page(p) for p in kept_pages(book)]
    if pages:
        wanted = [int(p) for p in pages.split(",")]
        unknown = sorted(set(wanted) - set(kept))
        if unknown:
            raise SystemExit(f"Not kept pages of form {book_number}: PDF {unknown}")
        kept = [p for p in kept if p in wanted]
    variants = ex.VARIANTS if variant == "both" else (variant,)
    jobs = []
    folder = work / f"form{book_number}"
    for pdf in kept:
        blocks, png = folder / "blocks" / f"{pdf:03d}.json", folder / "png" / f"{pdf:03d}.png"
        if not (blocks.exists() and png.exists()):
            raise SystemExit(f"PDF {pdf} is not rendered; run 01_render.py --book {book_number}")
        page = json.loads(blocks.read_text(encoding="utf-8"))
        png_bytes = png.read_bytes()
        for v in variants:
            jobs.append(job_for(work, ex.build_request(template, labels, page, png_bytes, v)))
    return jobs


def dry_run(jobs: list[Job], run: Run) -> None:
    worst_total = 0.0
    print(f"{'page':<24} {'key':<12} {'state':<8} {'png KB':>7} {'user ch':>8} {'est in':>7}")
    for job in jobs:
        request, state = job.request, run.state(job)
        estimate = request.estimated_input_tokens()
        if state == "call":
            worst_total += ex.worst_case(estimate)
        print(f"{job.name:<24} {request.key:<12} {state:<8} {len(request.png) // 1024:>7} "
              f"{len(request.user):>8} {estimate:>7}")
    calls = sum(run.state(j) == "call" for j in jobs)
    print(f"\n{len(jobs)} requests, {calls} would be sent. Worst case ${worst_total:.2f} "
          f"(2 billed attempts, full output each); expected far less.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--book", type=int, choices=(4, 5), required=True)
    parser.add_argument("--pages", help="PDF pages, e.g. 78,84 (must be kept pages)")
    parser.add_argument("--variant", choices=("blocks", "image", "both"), default="blocks")
    parser.add_argument("--live", action="store_true", help="send requests (billed)")
    parser.add_argument("--dry-run", action="store_true", help="print requests; send nothing")
    parser.add_argument("--max-cost", type=float, default=15.0, help="USD limit for this run")
    parser.add_argument("--retry-failed", action="store_true")
    parser.add_argument("--concurrency", type=int, default=3)
    args = parser.parse_args()
    if args.live == args.dry_run:
        parser.error("one of --live or --dry-run is required")

    if message := not_ignored_message():
        print(message)
        return 1
    jobs = build_jobs(WORK, args.book, args.pages, args.variant)

    if args.dry_run:
        dry_run(jobs, Run(WORK, ex.Budget(args.max_cost), retry_failed=args.retry_failed))
        return 0

    import vertex  # noqa: PLC0415 - only live runs need the SDK

    client = vertex.make_client(vertex.live_project())
    run = Run(WORK, ex.Budget(args.max_cost), client=client, retry_failed=args.retry_failed)
    print(f"run_id {run.run_id}: {len(jobs)} requests, max ${args.max_cost:.2f}")
    run.run(jobs, args.concurrency)

    print(f"\nOutcomes: {dict(run.outcomes)}")
    print(f"Spent ${run.budget.spent:.4f}; tokens {dict(run.tokens)}")
    if run.problems:
        print(f"\nProblems ({len(run.problems)}):")
        for line in run.problems:
            print(f"  - {line}")
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
