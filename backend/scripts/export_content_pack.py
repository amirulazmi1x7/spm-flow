"""Export the five reviewed Section A papers into the content pack (papers/ only).

    python backend/scripts/export_content_pack.py [--out content/pack]

Reads content/section-a/live/extraction.db READ-ONLY (never migrated, reassembled or re-extracted)
and compares every paper with the approved snapshot in content/section-a/export/<prefix>.json.
Any difference is listed by field path and nothing is written (exit code 1). Otherwise each
approved JSON is copied byte for byte to <out>/papers/<prefix>.json with its page images in
<out>/papers/<prefix>/. Hazim's textbook part of the pack (topics.json, textbook/) is not touched.
Then: python -m app.ingestion.load_content <out>. Design: docs/plans/feedback-and-cache.md.
"""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
LIVE = ROOT / "content" / "section-a" / "live"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", type=Path, default=LIVE / "extraction.db", help="the reviewed drafts")
    parser.add_argument("--files", type=Path, default=LIVE / "files", help="their page images")
    parser.add_argument("--approved", type=Path, default=ROOT / "content" / "section-a" / "export",
                        help="the approved snapshot (<prefix>.json per paper)")
    parser.add_argument("--out", type=Path, default=ROOT / "content" / "pack", help="the content pack folder")
    args = parser.parse_args(argv)
    if not args.db.is_file():
        parser.error(f"no extraction database at {args.db}")

    import sqlite3

    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.ingestion.content_pack import SnapshotMismatch, export_papers

    read_only = f"{args.db.resolve().as_uri()}?mode=ro"  # percent-encoded, any platform
    engine = create_engine("sqlite://", creator=lambda: sqlite3.connect(read_only, uri=True))
    try:
        with Session(engine) as db:
            exported = export_papers(db, args.files, args.approved, args.out)
    except SnapshotMismatch as exc:
        print(f"Stopped: {exc}.", file=sys.stderr)
        for line in exc.problems:
            print(f"  - {line}", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    for paper in exported:
        print(f"{paper.prefix}: {paper.sub_questions} sub-questions, {paper.points} points, "
              f"{paper.images} images")
    print(f"{len(exported)} papers written to {args.out / 'papers'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
