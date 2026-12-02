"""Extraction pilot: send ~10 varied scanned pages through the llm/ gateway and measure usage.

Run from the repository root, with Application Default Credentials:

    backend/.venv/bin/python backend/scripts/extraction_pilot.py --project <id> --location global
    backend/.venv/bin/python backend/scripts/extraction_pilot.py --dry-run   # render only

Pages are rendered locally with poppler's `pdftoppm`. Outputs go to
content/pilot/ (gitignored: the page text is copyrighted): one PNG and one
JSON per page and a summary.json in content/pilot/<run>/, and llm_calls.db
(a migrated SQLite database the gateway logs to, one row per attempt).
The prompt and schemas are the real ones, from app/ingestion/extraction.py. The project ID is a required
argument, never read from the environment, so it is not committed and
cannot be picked up by accident.

This is a pilot of page-level extraction, not the real `extract_paper` job.
"""

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.ingestion.extraction import extract_page  # noqa: E402

TRIALS = ROOT / "papers" / "trials"
OUT = ROOT / "content" / "pilot"

# (file, PDF page, kind, why it was picked)
PAGES = [
    ("2025 Kedah Biologi K2.pdf", 4, "question", "table plus diagram"),
    ("2025 MRSM Biologi K2.pdf", 11, "question", "line graph"),
    ("2026 Kuala Lumpur Biologi K2.pdf", 10, "question", "table plus step graph"),
    ("2026 Negeri Sembilan Biologi K2.pdf", 5, "question", "skewed grey scan, curve"),
    ("2026 Pahang Biologi K2.pdf", 7, "question", "table to complete"),
    ("2025 Kedah Biologi K2 Skema.pdf", 9, "scheme", "dense text, red correction marks"),
    ("2025 MRSM Biologi K2 Skema.pdf", 4, "scheme", "tabular scheme"),
    ("2026 Kuala Lumpur Biologi K2 Skema.pdf", 3, "scheme", "yellow highlights, table"),
    ("2026 Negeri Sembilan Biologi K2 Skema.pdf", 9, "scheme", "drawings in the scheme"),
    ("2026 Pahang Biologi K2 Skema.pdf", 6, "scheme", "table scheme"),
]




def render(pdf: Path, page: int, dpi: int, target: Path) -> bytes:
    if not target.exists():
        prefix = target.with_suffix("")
        # Fixed tool and arguments; the PDF paths come from PAGES above.
        subprocess.run(["pdftoppm", "-png", "-r", str(dpi), "-f", str(page), "-l", str(page),  # noqa: S603, S607
                        "-singlefile", str(pdf), str(prefix)], check=True)
    return target.read_bytes()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project", help="GCP project ID (required unless --dry-run)")
    parser.add_argument("--location", help="Vertex AI location, e.g. global (required unless --dry-run)")
    parser.add_argument("--model", help="override LLM_EXTRACTION_PAPER_MODEL")
    parser.add_argument("--dpi", type=int, default=150)
    parser.add_argument("--run", default="v2", help="output subfolder, so runs can be compared")
    parser.add_argument("--dry-run", action="store_true", help="render the pages; make no model calls")
    args = parser.parse_args()
    if not args.dry_run and not (args.project and args.location):
        parser.error("--project and --location are required for live calls")

    OUT.mkdir(parents=True, exist_ok=True)
    images = {}
    for file, page, _kind, _why in PAGES:
        tag = f"{file.removesuffix('.pdf').replace(' ', '_')}-p{page:02d}"
        images[tag] = render(TRIALS / file, page, args.dpi, OUT / f"{tag}.png")
        print(f"rendered {tag}: {len(images[tag]) // 1024} KiB")
    if args.dry_run:
        return 0

    from alembic import command
    from alembic.config import Config
    from sqlalchemy import select
    from sqlalchemy.orm import sessionmaker

    from app.core.config import Settings
    from app.core.db import make_engine
    from app.llm import LlmError, LlmGateway
    from app.models import LlmCall

    run_dir = OUT / args.run
    run_dir.mkdir(exist_ok=True)
    db_url = f"sqlite:///{OUT / 'llm_calls.db'}"
    alembic_cfg = Config(str(ROOT / "backend" / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(ROOT / "backend" / "migrations"))
    alembic_cfg.attributes["url"] = db_url
    command.upgrade(alembic_cfg, "head")
    calls = sessionmaker(bind=make_engine(db_url))
    with calls() as db:
        first_new_id = (db.scalar(select(LlmCall.id).order_by(LlmCall.id.desc()).limit(1)) or 0) + 1

    settings = Settings(model_provider="vertex", google_cloud_project=args.project,
                        google_cloud_location=args.location)
    llm = LlmGateway(settings, calls)
    results = []
    for (_file, _page, kind, why), (tag, png) in zip(PAGES, images.items(), strict=True):
        started = time.monotonic()
        try:
            result = extract_page(llm, kind, png, model=args.model)
            (run_dir / f"{tag}.json").write_text(result.data.model_dump_json(indent=2), encoding="utf-8")
            outcome = "ok"
        except LlmError as exc:
            outcome = exc.code
        seconds = round(time.monotonic() - started, 1)
        print(f"{tag} [{kind}, {why}]: {outcome} in {seconds} s")
        results.append({"page": tag, "kind": kind, "why": why, "outcome": outcome, "seconds": seconds})

    with calls() as db:
        rows = db.scalars(select(LlmCall).where(LlmCall.id >= first_new_id).order_by(LlmCall.id)).all()
        attempts = [{"model": r.model, "status": r.status, "error": r.error, "input_tokens": r.input_tokens,
                     "output_tokens": r.output_tokens, "latency_ms": r.latency_ms,
                     "cost_usd": str(r.cost_usd)} for r in rows]
    summary = {"pages": results, "attempts": attempts,
               "totals": {"attempts": len(attempts),
                          "input_tokens": sum(a["input_tokens"] for a in attempts),
                          "output_tokens": sum(a["output_tokens"] for a in attempts),
                          "cost_usd_estimate": str(sum(r.cost_usd for r in rows))}}
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary["totals"], indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
