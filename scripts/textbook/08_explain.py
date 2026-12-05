"""Step 08: one short explanation per scheme point, grounded in its linked chunks; resumable.

    scripts/textbook/.venv/Scripts/python scripts/textbook/08_explain.py --dry-run
    ... --live --limit 10            # a sample first
    ... --live --max-cost 3          # the rest

Nothing is sent without --live; --dry-run prints the number of calls and the expected and
worst-case cost (--show-prompt also prints one full request). Reads trials/*.json (the papers),
step 06's links.jsonl and step 04's chunks.jsonl; writes content/textbook-work/:
  explanations/{ref}.{point}.{key}.raw.json   the raw response and token counts, written first
  explanations/{ref}.{point}.{key}.json       the checked result
  explanations/failed/{ref}.{point}.{key}.json  an error code, no text
  explain_calls.jsonl                         one line per attempt (cost log), no text
  explanations.jsonl                          every point's current result, for 07_pack.py
A point whose result exists is skipped; a failed point is skipped unless --retry-failed, which
calls again; a raw response without a result is parsed again with no call. Invalid output is never retried
automatically. Then rerun 07_pack.py. Spec: docs/plans/textbook-ingestion.md, "Explanations
(`08_explain.py`)". Exit code 1 if any point failed or the run stopped early.
"""

import argparse
import json
import sys
import threading
import time
import uuid
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import explain as xp
from extraction import Budget, CheckFailed
from paths import HERE, ROOT, WORK, not_ignored_message, write_atomic

sys.path.insert(0, str(ROOT / "backend"))
from app.ingestion.trial_paper import TrialPaper, sub_question_ref  # noqa: E402 - needs the path

TRIALS = ROOT / "trials"
RETRY_WAITS = (2, 8, 30)  # seconds, for 429 / 5xx / network errors (not billed)
TIMEOUT_RETRIES = 1


@dataclass(frozen=True)
class Job:
    request: xp.Request
    result: Path
    raw: Path
    failed: Path

    @property
    def name(self) -> str:
        return self.request.name


def job_for(work: Path, request: xp.Request) -> Job:
    folder = work / "explanations"
    stem = f"{request.ref}.{request.point}.{request.key}"
    return Job(request, folder / f"{stem}.json", folder / f"{stem}.raw.json",
               folder / "failed" / f"{stem}.json")


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _dump(path: Path, data: dict[str, Any]) -> None:
    write_atomic(path, json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8"))


class Run:
    """The same retry, budget and resume rules as step 02's Run, for text requests."""

    def __init__(self, work: Path, budget: Budget, client: Any = None,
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

    def _outcome(self, job: Job, outcome: str, detail: str = "") -> None:
        with self._lock:
            self.outcomes[outcome] += 1
            if outcome not in ("done", "skipped"):
                self.problems.append(f"{job.name}: {outcome}{' ' + detail if detail else ''}")

    def _log(self, job: Job, *, status: str, error: str = "", reply: Any = None,
             latency_ms: int = 0, cost: float = 0.0) -> None:
        line = {
            "run_id": self.run_id, "time": _now(), "step": "explain", "ref": job.request.ref,
            "point": job.request.point, "key": job.request.key, "model": xp.MODEL,
            "prompt_version": xp.PROMPT_VERSION,
            "input_tokens": reply.input_tokens if reply else 0,
            "output_tokens": reply.output_tokens if reply else 0,
            "thinking_tokens": reply.thinking_tokens if reply else 0,
            "cached_tokens": reply.cached_tokens if reply else 0,
            "cost_usd": round(cost, 6), "latency_ms": latency_ms, "status": status, "error": error,
        }
        with self._lock:
            path = self.work / "explain_calls.jsonl"
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(line) + "\n")
            if reply:
                for name in ("input_tokens", "output_tokens", "thinking_tokens"):
                    self.tokens[name] += line[name]

    def _fail(self, job: Job, code: str, detail: str = "") -> None:
        _dump(job.failed, {"ref": job.request.ref, "point": job.request.point,
                           "key": job.request.key, "code": code, "detail": detail, "time": _now()})
        self._outcome(job, f"failed:{code}", detail)

    def state(self, job: Job) -> str:
        """Unlike step 02, --retry-failed calls again even when a raw response exists (parsing
        the same raw response again would fail the same way)."""
        if job.result.exists():
            return "done"
        if job.failed.exists():
            return "call" if self.retry_failed else "failed"
        if job.raw.exists():
            return "reparse"
        return "call"

    def parse_raw(self, job: Job) -> str:
        """Parse a saved raw response; never calls the model. Returns the check status."""
        raw = json.loads(job.raw.read_text(encoding="utf-8"))
        try:
            data, warnings = xp.parse(job.request, raw["text"], raw["finish_reason"])
        except CheckFailed as error:
            self._fail(job, error.code, error.detail)
            return f"invalid:{error.code}"
        _dump(job.result, {
            "ref": job.request.ref, "point": job.request.point, "key": job.request.key,
            "model": xp.MODEL, "model_version": raw.get("model_version"),
            "prompt_version": xp.PROMPT_VERSION, "warnings": warnings, "result": data,
        })
        job.failed.unlink(missing_ok=True)
        self._outcome(job, "done")
        return "ok"

    def call(self, job: Job, worst: float) -> None:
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
                spent = xp.cost(reply.input_tokens, reply.output_tokens, reply.thinking_tokens,
                                reply.cached_tokens)
                _dump(job.raw, {
                    "key": job.request.key, "model": xp.MODEL, "model_version": reply.model_version,
                    "finish_reason": reply.finish_reason, "text": reply.text,
                    "latency_ms": latency, "run_id": self.run_id, "time": _now(), "usage": {
                        "input": reply.input_tokens, "output": reply.output_tokens,
                        "thinking": reply.thinking_tokens, "cached": reply.cached_tokens},
                })
                status = self.parse_raw(job)
                self._log(job, status=status, reply=reply, latency_ms=latency, cost=spent)
                return
        finally:
            self.budget.settle(worst, spent)

    def _generate(self, request: xp.Request) -> Any:
        import vertex  # noqa: PLC0415 - only live runs need the SDK

        return vertex.generate_text(
            self.client, model=xp.MODEL, system=request.system, user=request.user,
            schema=request.schema, thinking=xp.THINKING_LEVEL,
            max_output_tokens=xp.MAX_OUTPUT_TOKENS, temperature=xp.TEMPERATURE)

    def _classify(self, error: BaseException) -> tuple[str, str]:
        import vertex  # noqa: PLC0415

        return vertex.classify(error)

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
                    worst = xp.worst_case(job.request.estimated_input_tokens())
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


# --- Inputs -------------------------------------------------------------------------------

def _jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def build_jobs(work: Path, papers: list[dict[str, Any]], system: str) -> list[Job]:
    """One job per scheme point of `papers`, in file order, with its linked chunks by rank."""
    points = xp.contexts(papers, sub_question_ref)
    chunks = {row["key"]: row["content"] for row in _jsonl(work / "chunks.jsonl")}
    links: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in _jsonl(work / "links.jsonl"):
        links[(row["ref"], row["point"])].append(row)
    unknown = sorted(set(links) - {(p.ref, p.point) for p in points})
    if unknown:
        raise SystemExit(f"links.jsonl has points that no trial paper has: {unknown[:5]}; rerun 06")
    jobs = []
    for ctx in points:
        ranked = sorted(links.get((ctx.ref, ctx.point), []), key=lambda r: r["rank"])
        passages = [xp.Passage(n, r["chunk_key"], chunks[r["chunk_key"]])
                    for n, r in enumerate(ranked, start=1)]
        jobs.append(job_for(work, xp.build_request(system, ctx, passages)))
    return jobs


def select(jobs: list[Job], refs: str | None, limit: int | None) -> list[Job]:
    if refs:
        wanted = {r.strip() for r in refs.split(",")}
        unknown = wanted - {j.request.ref for j in jobs}
        if unknown:
            raise SystemExit(f"unknown sub-question refs: {sorted(unknown)}")
        jobs = [j for j in jobs if j.request.ref in wanted]
    return jobs[:limit] if limit else jobs


def collect(jobs: list[Job]) -> tuple[list[dict[str, Any]], list[str]]:
    """(explanations.jsonl rows for every job with a current result, warning lines)."""
    rows, warnings = [], []
    for job in jobs:
        if not job.result.exists():
            continue
        saved = json.loads(job.result.read_text(encoding="utf-8"))
        rows.append({"ref": job.request.ref, "point": job.request.point,
                     "explanation": saved["result"]["explanation"],
                     "grounded": saved["result"]["grounded"]})
        warnings += [f"{job.name}: {w}" for w in saved["warnings"]]
    return rows, warnings


def dry_run(jobs: list[Job], run: Run, show_prompt: bool) -> None:
    to_call = [j for j in jobs if run.state(j) == "call"]
    estimates = [j.request.estimated_input_tokens() for j in to_call]
    print(f"{len(jobs)} points; states {dict(Counter(run.state(j) for j in jobs))}")
    print(f"{len(to_call)} calls would be sent to {xp.MODEL} (prompt {xp.PROMPT_VERSION}).")
    if to_call:
        print(f"Estimated input tokens: mean {sum(estimates) // len(estimates)}, "
              f"max {max(estimates)}; passages per point "
              f"{dict(Counter(len(j.request.passages) for j in to_call))}")
        print(f"Expected cost ${sum(xp.expected(e) for e in estimates):.2f} "
              f"(~{xp.EXPECTED_OUTPUT_TOKENS} output tokens each); worst case "
              f"${sum(xp.worst_case(e) for e in estimates):.2f} (2 billed attempts, full output).")
        if show_prompt:
            request = to_call[0].request
            print(f"\n--- {request.name} (key {request.key}) system ---\n{request.system}")
            print(f"--- user ---\n{request.user}\n--- end ---")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--live", action="store_true", help="send requests (billed)")
    parser.add_argument("--dry-run", action="store_true", help="print the cost; send nothing")
    parser.add_argument("--show-prompt", action="store_true", help="dry run: print one request")
    parser.add_argument("--refs", help="sub-question refs, e.g. kl26-8b,ns26-2a-i")
    parser.add_argument("--limit", type=int, help="only the first N selected points")
    parser.add_argument("--max-cost", type=float, default=3.0, help="USD limit for this run")
    parser.add_argument("--retry-failed", action="store_true")
    parser.add_argument("--concurrency", type=int, default=3)
    args = parser.parse_args()
    if args.live == args.dry_run:
        parser.error("one of --live or --dry-run is required")

    if message := not_ignored_message():
        print(message)
        return 1
    papers = [TrialPaper.model_validate_json(p.read_text(encoding="utf-8")).model_dump()
              for p in sorted(TRIALS.glob("*.json"))]
    system = (HERE / "explain_prompt.md").read_text(encoding="utf-8")
    jobs = build_jobs(WORK, papers, system)
    chosen = select(jobs, args.refs, args.limit)

    if args.dry_run:
        dry_run(chosen, Run(WORK, Budget(args.max_cost), retry_failed=args.retry_failed),
                args.show_prompt)
        return 0

    import vertex  # noqa: PLC0415 - only live runs need the SDK

    client = vertex.make_client(vertex.live_project())
    run = Run(WORK, Budget(args.max_cost), client=client, retry_failed=args.retry_failed)
    print(f"run_id {run.run_id}: {len(chosen)} points, max ${args.max_cost:.2f}")
    run.run(chosen, args.concurrency)

    rows, warnings = collect(jobs)
    write_atomic(WORK / "explanations.jsonl", "".join(
        json.dumps(r, ensure_ascii=False) + "\n" for r in rows).encode("utf-8"))
    ungrounded = [f"{r['ref']} {r['point']}" for r in rows if not r["grounded"]]
    print(f"\nOutcomes: {dict(run.outcomes)}")
    print(f"Spent ${run.budget.spent:.4f}; tokens {dict(run.tokens)}")
    print(f"explanations.jsonl: {len(rows)} of {len(jobs)} points; {len(ungrounded)} ungrounded; "
          f"{len(warnings)} warnings (in the result files)")
    if ungrounded:
        print("  ungrounded: " + ", ".join(ungrounded))
    if run.problems:
        print(f"\nProblems ({len(run.problems)}):")
        for line in run.problems:
            print(f"  - {line}")
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
