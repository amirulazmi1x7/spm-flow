"""Run the marking cases in eval/cases.jsonl and write eval/results.json.

docs/spec.md (Evaluation), docs/schedule.md (Dec 3), docs/plans/marking-evaluation.md (CLI runner).

What it does:
- Calls `mark_sub_question` only: never prompts or database writes of its own. The marking cache is
  never read (mark_sub_question does not use it), so every case measures the model.
- Runs against an **isolated evaluation database** (`--db-url`) that holds the content pack. Never
  point it at the application's database: its LLM call log is read to count calls and cost.
- Runs the **dev** split by default. The held-out `test` split runs only with `--include-held-out`
  (the final run, docs/schedule.md Dec 6).
- Checks every case before any model call; a bad case stops the run with its ID and a reason.
- Makes real model calls only when `MODEL_PROVIDER=vertex` **and** `--live` is given. Otherwise it
  refuses (or, with `MODEL_PROVIDER=mock`, marks with the fake model).
- `--dry-run` lists what would run, with no model call.

Ask cases (`input.question`) are listed in the results as `status: "not_run"` and `passed: false`;
this runner does not run the Ask feature, and they are not counted in the marking figures.

Usage (from the repository root, with the backend's dependencies installed):

    MODEL_PROVIDER=vertex python eval/run_eval.py --db-url sqlite:///eval/eval.db \
        --live --model gemini-2.5-flash
    MODEL_PROVIDER=mock   python eval/run_eval.py --db-url sqlite:///eval/eval.db --dry-run

Settings (prompt version, thinking level, Vertex project) come from the environment, as in the app.
"""

import argparse
import json
import shutil
import subprocess
import sys
import uuid
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.core.config import Settings  # noqa: E402
from app.core.db import make_engine  # noqa: E402
from app.llm import LlmError, LlmGateway  # noqa: E402
from app.marking.config import marking_config  # noqa: E402
from app.marking.evaluation import (  # noqa: E402
    case_result,
    check_cases,
    content_fingerprint,
    file_sha256,
    is_marking_case,
    last_call_id,
    parse_jsonl,
    report,
    resolve_refs,
    run_provenance,
    score_case,
    to_jsonable,
    usage_since,
)
from app.marking.service import mark_sub_question  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

DEFAULT_CASES = ROOT / "eval" / "cases.jsonl"
DEFAULT_OUT = ROOT / "eval" / "results.json"


def git(*args: str) -> str:
    """Output of a fixed git command in the repository; empty when git is unavailable."""
    executable = shutil.which("git")
    if executable is None:
        return ""
    try:
        # Fixed argv: the resolved git binary and literal arguments from this file, never user input.
        return subprocess.run(  # noqa: S603
            [executable, *args],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument(
        "--db-url",
        required=True,
        help="the isolated evaluation database (content pack loaded), e.g. sqlite:///eval/eval.db",
    )
    p.add_argument("--cases", type=Path, default=DEFAULT_CASES, help="case file (default eval/cases.jsonl)")
    p.add_argument("--out", type=Path, default=DEFAULT_OUT, help="results file (default eval/results.json)")
    p.add_argument("--model", help="marking model for this run (default LLM_MARKING_MODEL)")
    p.add_argument("--live", action="store_true", help="allow real model calls (needs MODEL_PROVIDER=vertex)")
    p.add_argument(
        "--include-held-out",
        action="store_true",
        help="also run the held-out test split (the final run only)",
    )
    p.add_argument("--limit", type=int, help="run only the first N selected cases (pilot)")
    p.add_argument("--dry-run", action="store_true", help="list the planned cases; no model call")
    p.add_argument("--hypothesis", default="", help="what this run tests, stored in the run header")
    p.add_argument(
        "--content",
        default="unspecified",
        help="description of the content pack in --db-url, stored in the run header",
    )
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    settings = Settings(database_url=args.db_url)
    live = settings.model_provider == "vertex"
    if args.live and not live:
        print("--live needs MODEL_PROVIDER=vertex; refusing to run.", file=sys.stderr)
        return 2
    if live and not args.live and not args.dry_run:
        print("MODEL_PROVIDER=vertex: real model calls need --live (or use --dry-run).", file=sys.stderr)
        return 2

    text = args.cases.read_text(encoding="utf-8")
    cases, parse_errors = parse_jsonl(text)
    if parse_errors:
        print("Case file has errors:\n " + "\n ".join(parse_errors), file=sys.stderr)
        return 1

    allowed = {"dev", "test"} if args.include_held_out else {"dev"}
    selected = [c for c in cases if isinstance(c, dict) and c.get("split") in allowed]
    skipped = len(cases) - len(selected)
    if skipped:
        print(f"{skipped} record(s) skipped: their \"split\" is not one of {sorted(allowed)}.")
    if not selected:
        print(
            f"No case in {args.cases} has split {sorted(allowed)}; nothing to run. "
            f"Check the \"split\" field of each record.",
            file=sys.stderr,
        )
        return 1
    if args.limit is not None:
        selected = selected[: args.limit]
    marking = [c for c in selected if is_marking_case(c)]
    not_run = [c for c in selected if not is_marking_case(c)]
    if not marking:
        print(f"No marking case among the {len(selected)} selected; nothing to mark.", file=sys.stderr)
        return 1

    engine = make_engine(args.db_url)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    gateway = LlmGateway(settings, sessions)
    config = marking_config(settings)
    model = args.model or settings.llm_marking_model
    mode = "live" if live else "mock"

    with sessions() as db:
        refs = {
            c["input"]["sub_question_id"]
            for c in marking
            if isinstance(c["input"].get("sub_question_id"), str)
        }
        schemes = resolve_refs(db, refs)
        errors = check_cases(marking, schemes, allow_held_out=args.include_held_out)
        if errors:
            print("Case checks failed; no model call was made:\n " + "\n ".join(errors), file=sys.stderr)
            return 1

        print(
            f"{len(marking)} marking case(s) selected ({mode}, model {model}, "
            f"prompt {config.prompt_version}, thinking {config.thinking or 'unset'}); "
            f"{len(not_run)} Ask case(s) listed as not_run."
        )
        if args.dry_run:
            for case in marking:
                print(
                    f"  would mark {case['id']} ({case['input']['sub_question_id']}, "
                    f"{len(schemes[case['input']['sub_question_id']].codes)} points)"
                )
            print("Dry run: no model call made.")
            return 0

        scores, results = [], []
        run_start = last_call_id(db)
        for case in marking:
            ref = case["input"]["sub_question_id"]
            scheme = schemes[ref]
            before = last_call_id(db)
            result, status, error = None, "ok", None
            try:
                result = mark_sub_question(
                    db,
                    scheme.sub_question_id,
                    case["input"]["answer"],
                    model=args.model,
                    gateway=gateway,
                    config=config,
                )
            except LlmError as exc:
                status, error = "model_failed", exc.code
            except ValueError as exc:
                status, error = "input_error", str(exc)
            usage = usage_since(db, before)
            score = score_case(case, scheme, result, status=status, error=error, usage=usage)
            scores.append(score)
            results.append(case_result(score))
            print(f"  {case['id']}: {'pass' if score.passed else 'FAIL'} ({status})")

        for case in not_run:
            results.append(
                {
                    "id": case["id"],
                    "status": "not_run",
                    "error": "Ask cases are not run by this runner",
                    "passed": False,
                    "score": None,
                }
            )

        fingerprint = content_fingerprint(db, schemes) if schemes else ""
        total_usage = usage_since(db, run_start)

    case_path = args.cases.resolve()
    provenance = run_provenance(
        run_id=uuid.uuid4().hex,
        mode=mode,
        settings=settings,
        config=config,
        model=model,
        commit=git("rev-parse", "HEAD"),
        dirty=bool(git("status", "--porcelain")),
        case_file=str(case_path),
        case_file_sha256=file_sha256(case_path),
        case_ids=[c["id"] for c in selected],
        content_fingerprint=fingerprint,
        content_description=args.content,
        hypothesis=args.hypothesis,
        usage=total_usage,
    )
    document = {
        "model": model,
        "run_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "run": provenance,
        "results": results,
        "report": report(scores),
    }
    args.out.write_text(
        json.dumps(to_jsonable(document), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    print(
        f"Wrote {args.out}: {sum(s.passed for s in scores)}/{len(scores)} marking cases passed; "
        f"{len(not_run)} Ask case(s) not run."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
