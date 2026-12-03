"""Extract Section A of the built-in trial papers from the hand-filled page map.

    python backend/scripts/extract_section_a.py --mock [--paper "Pahang 2026"]
    python backend/scripts/extract_section_a.py --live [--location global] --paper "Pahang 2026"
    python backend/scripts/extract_section_a.py --reassemble [--mock] [--paper "Pahang 2026"]

Reads content/section-a-page-map.json and the PDFs in papers/trials/. Each
mode keeps its own folder, content/section-a/{mock,live}/:
  extraction.db   papers, page images, saved results, drafts and llm_calls (SQLite, migrated)
  files/          the rendered page images (PNG, 150 dpi)
  review/         one <ref prefix>.json per paper: the draft, what blocks publishing,
                  review warnings, repair candidates, and each extraction result with
                  the printed wording; a changed file's earlier version goes to previous/
  report.json     this run: status, progress, failures and model usage per paper
                  (reassemble-report.json for --reassemble, so the usage is kept)
Running it again is the job's next attempt: saved pages and results are reused,
and only missing, failed or changed requests are made.

--mock uses the gateway's fake model with canned answers (marked "[mock]"), so
the whole path runs without Vertex. A live run calls Vertex AI (one request at a
time, 16 per paper) in GOOGLE_CLOUD_PROJECT or your gcloud default project, never typed
into the command (the session log records commands; see scripts/gcp_project.py).
--reassemble rebuilds the drafts from the saved results (live folder, or the mock
folder with --mock) after a change to the assembly rules: no model requests, and
corrections to the draft are replaced.
Design: docs/plans/section-a-extraction.md.
"""

import argparse
import json
import os
import sys
from dataclasses import asdict
from pathlib import Path

from gcp_project import live_project

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))


def mock_reply(kind: str, number: int) -> dict:
    """A canned answer of the right shape; obviously not a real extraction."""
    if kind == "question":
        return {"found": True, "stem": f"[mock] Question {number}", "diagrams": [], "warnings": [],
                "sub_questions": [{"label": "a", "prompt": "[mock] part a", "marks": 2, "task": "state",
                                   "answer_type": "text"}]}
    points = [{"id": f"P{n}", "printed_text": f"[mock] point {n}", "text": f"[mock] point {n}",
               "alternatives": [], "mandatory_terms": [], "pair": None} for n in (1, 2)]
    return {"found": True, "warnings": [], "sub_questions": [
        {"label": "a", "marks": 2, "scheme_kind": "sample", "rule": {"type": "any_n", "n": 2},
         "points": points, "notes": []}]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--mock", action="store_true", help="fake model, canned answers; no Vertex calls")
    mode.add_argument("--live", action="store_true",
                      help="call Vertex AI in GOOGLE_CLOUD_PROJECT or the gcloud default project")
    parser.add_argument("--location", default="global", help="Vertex AI location for a live run")
    parser.add_argument("--model", help="override LLM_EXTRACTION_PAPER_MODEL")
    parser.add_argument("--paper", help='only this paper, e.g. "Pahang 2026"')
    parser.add_argument("--map", type=Path, default=ROOT / "content" / "section-a-page-map.json")
    parser.add_argument("--trials", type=Path, default=ROOT / "papers" / "trials")
    parser.add_argument("--out", type=Path, help="default: content/section-a/mock or content/section-a/live")
    parser.add_argument("--pause", type=float, default=2.0, help="seconds between model requests")
    parser.add_argument("--reassemble", action="store_true",
                        help="rebuild the drafts from saved results; no model requests")
    args = parser.parse_args(argv)
    if not (args.mock or args.live or args.reassemble):
        parser.error("one of --mock, --live or --reassemble is required")

    out = args.out or ROOT / "content" / "section-a" / ("mock" if args.mock else "live")
    out.mkdir(parents=True, exist_ok=True)
    os.environ["FILES_DIR"] = str(out / "files")
    db_url = f"sqlite:///{out / 'extraction.db'}"

    from alembic import command
    from alembic.config import Config
    from sqlalchemy.orm import sessionmaker

    from app.core.config import Settings, get_settings
    from app.core.db import make_engine
    from app.ingestion.extract_job import make_extract
    from app.ingestion.section_a_batch import MapFile, run_batch
    from app.llm import LlmGateway

    get_settings.cache_clear()
    alembic_cfg = Config(str(ROOT / "backend" / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(ROOT / "backend" / "migrations"))
    alembic_cfg.attributes["url"] = db_url
    command.upgrade(alembic_cfg, "head")
    sessions = sessionmaker(bind=make_engine(db_url), expire_on_commit=False)

    if args.reassemble:
        def extract_for(db, paper_id):
            raise RuntimeError("--reassemble makes no model requests")
    else:
        if args.mock:
            llm = LlmGateway(Settings(model_provider="mock"), sessions)
        else:
            llm = LlmGateway(Settings(model_provider="vertex", google_cloud_project=live_project(),
                                      google_cloud_location=args.location), sessions)

        def extract_for(db, paper_id):
            return make_extract(llm, db, paper_id, model=args.model,
                                mock_reply=mock_reply if args.mock else None)

    map_file = MapFile.model_validate_json(args.map.read_text(encoding="utf-8"))
    missing = [name for p in map_file.papers if not args.paper or f"{p.source} {p.year}" == args.paper
               for name in (p.question_pdf, p.scheme_pdf) if not (args.trials / name).is_file()]
    if missing:
        parser.error(f"PDFs not found in {args.trials}: {', '.join(missing)}")

    reports = run_batch(sessions, map_file, args.trials, out / "review", extract_for=extract_for,
                        pause_seconds=0 if args.mock else args.pause, only=args.paper,
                        reassemble=args.reassemble)
    if args.paper and not reports:
        parser.error(f"no paper {args.paper!r} in {args.map}")
    for r in reports:
        print(f"{r.paper} ({r.prefix}): {r.status}. {r.message or r.progress}")
        for line in r.failed + [f"not found on its pages: Q{n}" for n in r.not_found] + r.warnings:
            print(f"  - {line}")
        if r.problems:
            print(f"  - {len(r.problems)} problem(s) block publishing; see review/{r.prefix}.json")
        if r.repair_candidates:
            print(f"  - {len(r.repair_candidates)} repair candidate(s):")
            for line in r.repair_candidates:
                print(f"      {line}")
        if r.usage:
            print(f"  - model calls: {r.usage}")
    report_path = out / ("reassemble-report.json" if args.reassemble else "report.json")
    report_path.write_text(json.dumps([asdict(r) for r in reports], indent=2) + "\n",
                                     encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
