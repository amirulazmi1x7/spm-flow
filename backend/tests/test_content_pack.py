"""Exporting the reviewed papers into the content pack (app/ingestion/content_pack.py and
scripts/export_content_pack.py). Synthetic data only: the demo seed stands in for the reviewed
extraction database, and its own draft is the "approved" snapshot."""

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

import app.models  # noqa: F401
from app.core.config import get_settings
from app.core.db import Base, make_engine
from app.ingestion.content_pack import SnapshotMismatch, export_papers
from app.ingestion.draft import draft_document
from app.ingestion.load_content import SEED_DIR, load_content
from app.models import Paper, SchemePoint

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "export_content_pack.py"


@pytest.fixture
def reviewed(tmp_path, monkeypatch):
    """(extraction database file, its files folder, the approved folder holding its draft)."""
    files = tmp_path / "files"
    monkeypatch.setenv("FILES_DIR", str(files))
    get_settings.cache_clear()
    db_file = tmp_path / "extraction.db"
    engine = make_engine(f"sqlite:///{db_file}")
    Base.metadata.create_all(engine)
    approved = tmp_path / "approved"
    approved.mkdir()
    with Session(engine) as db:
        load_content(db, SEED_DIR)
        draft, _ = draft_document(db, db.scalar(select(Paper)))
    (approved / f"{draft['paper']['ref_prefix']}.json").write_text(json.dumps(draft, indent=2))
    (approved / "README.md").write_text("not a paper")
    yield db_file, files, approved, draft["paper"]["ref_prefix"]
    engine.dispose()
    get_settings.cache_clear()


def session(db_file: Path) -> Session:
    return Session(make_engine(f"sqlite:///{db_file}"))


def test_a_matching_snapshot_is_copied_with_its_page_images(reviewed, tmp_path):
    db_file, files, approved, prefix = reviewed
    out = tmp_path / "pack"
    (out / "textbook").mkdir(parents=True)
    (out / "textbook/chunks.json").write_text("[]")  # Hazim's part: left alone
    with session(db_file) as db:
        exported = export_papers(db, files, approved, out)
    assert [(e.prefix, e.sub_questions, e.points, e.images) for e in exported] == [(prefix, 4, 10, 2)]
    assert (out / "papers" / f"{prefix}.json").read_bytes() == (approved / f"{prefix}.json").read_bytes()
    images = sorted(p.name for p in (out / "papers" / prefix).iterdir())
    assert images == ["question-001.svg", "scheme-001.svg"]
    assert (out / "textbook/chunks.json").read_text() == "[]"


def test_a_difference_stops_the_export_and_writes_nothing(reviewed, tmp_path):
    db_file, files, approved, prefix = reviewed
    with session(db_file) as db:  # the database drifted from what was reviewed
        point = db.scalar(select(SchemePoint).order_by(SchemePoint.id))
        point.text = "regenerated wording"
        db.commit()
    (approved / "zz99.json").write_text((approved / f"{prefix}.json").read_text())
    out = tmp_path / "pack"
    with session(db_file) as db, pytest.raises(SnapshotMismatch) as stopped:
        export_papers(db, files, approved, out)
    assert stopped.value.problems == [
        f"{prefix}: questions[0].sub_questions[0].points[0].text: differs",
        "zz99: approved export has no paper in the database",
    ]
    assert not out.exists()


def test_a_paper_without_an_approved_snapshot_or_image_is_refused(reviewed, tmp_path):
    db_file, files, approved, prefix = reviewed
    (approved / f"{prefix}.json").unlink()
    with session(db_file) as db, pytest.raises(SnapshotMismatch, match="1 problem"):
        export_papers(db, files, approved, tmp_path / "pack")

    (approved / f"{prefix}.json").write_text("{not json")
    with session(db_file) as db, pytest.raises(SnapshotMismatch) as stopped:
        export_papers(db, files, approved, tmp_path / "pack")
    assert stopped.value.problems == [f"{prefix}: {prefix}.json is not a valid trial paper (JSONDecodeError)"]


def test_the_script_reads_the_database_read_only(reviewed, tmp_path, capsys):
    db_file, files, approved, prefix = reviewed
    spec = importlib.util.spec_from_file_location("export_content_pack", SCRIPT)
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    before = hashlib.sha256(db_file.read_bytes()).hexdigest()
    args = ["--db", str(db_file), "--files", str(files), "--approved", str(approved),
            "--out", str(tmp_path / "pack")]

    assert script.main(args) == 0
    assert f"{prefix}: 4 sub-questions, 10 points, 2 images" in capsys.readouterr().out
    assert hashlib.sha256(db_file.read_bytes()).hexdigest() == before

    snapshot = json.loads((approved / f"{prefix}.json").read_text())
    snapshot["questions"][0]["stem"] += " (reviewed)"
    (approved / f"{prefix}.json").write_text(json.dumps(snapshot))
    assert script.main(args) == 1
    assert f"{prefix}: questions[0].stem: differs" in capsys.readouterr().err


def test_files_left_in_the_pack_by_an_earlier_export_stop_it(reviewed, tmp_path):
    db_file, files, approved, prefix = reviewed
    out = tmp_path / "pack"
    with session(db_file) as db:
        export_papers(db, files, approved, out)
    (out / "papers/old99.json").write_text("{}")  # a paper no longer approved
    (out / "papers" / prefix / "question-099.svg").write_text("<svg/>")  # a page no longer in the paper
    with session(db_file) as db, pytest.raises(SnapshotMismatch) as stopped:
        export_papers(db, files, approved, out)
    assert stopped.value.problems == [
        "papers/old99.json: already in the pack but not in this export; remove it first",
        f"papers/{prefix}/question-099.svg: already in the pack but not in this export; remove it first",
    ]
    assert (out / "papers/old99.json").exists()  # reported, never deleted


def test_an_empty_extraction_database_is_refused(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'empty.db'}")
    Base.metadata.create_all(engine)
    (tmp_path / "approved").mkdir()
    with Session(engine) as db, pytest.raises(SnapshotMismatch) as stopped:
        export_papers(db, tmp_path / "files", tmp_path / "approved", tmp_path / "pack")
    assert stopped.value.problems == ["no papers in the extraction database"]
    engine.dispose()
