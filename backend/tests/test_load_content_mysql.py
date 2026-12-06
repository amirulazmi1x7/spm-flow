"""load_content on MySQL: a pack with papers, textbook links and explanations loads once; loading it
again changes nothing and keeps the explanations already there. Synthetic content only."""

import json
import os
import shutil

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.core import files
from app.core.config import get_settings
from app.core.db import Base, make_engine
from app.ingestion.load_content import SEED_DIR, load_content
from app.models import (
    PaperPage,
    SchemePoint,
    SchemePointPage,
    SubQuestion,
    TextbookChunk,
    TextbookPage,
)

pytestmark = pytest.mark.mysql


@pytest.fixture
def sessions(tmp_path, monkeypatch):
    monkeypatch.setenv("FILES_DIR", str(tmp_path / "data"))
    get_settings.cache_clear()
    engine = make_engine(os.environ["TEST_MYSQL_URL"])
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    Base.metadata.drop_all(engine)
    engine.dispose()
    get_settings.cache_clear()


def snapshot(db) -> dict:
    """Row counts of every table, and every point's explanation."""
    tables: dict = {table.name: db.scalar(select(func.count()).select_from(table))
                    for table in Base.metadata.sorted_tables}
    tables["explanations"] = dict(db.execute(select(SubQuestion.ref + "/" + SchemePoint.code,
                                                    SchemePoint.explanation).join(SubQuestion)).all())
    return tables


def test_a_pack_loads_once_and_a_second_run_changes_nothing(sessions, tmp_path):
    pack = tmp_path / "pack"
    shutil.copytree(SEED_DIR, pack)
    (pack / "textbook/scheme_point_explanations.json").write_text(json.dumps([
        {"ref": "demo26-1d", "point": "P1", "explanation": "Made-up explanation for an empty point."},
        {"ref": "demo26-1a", "point": "P1", "explanation": "Made-up text that must not replace the paper's."},
    ]))

    with sessions() as db:
        first = load_content(db, pack)
        after_first = snapshot(db)
    assert first.loaded["papers"] == 1 and first.loaded["explanations"] == 1
    assert after_first["explanations"]["demo26-1d/P1"] == "Made-up explanation for an empty point."
    assert after_first["explanations"]["demo26-1a/P1"] != "Made-up text that must not replace the paper's."

    with sessions() as db:
        second = load_content(db, pack)
        assert snapshot(db) == after_first
    assert second.loaded == {}

    with sessions() as db:  # images resolve on the volume; links point at a chunk on that page
        for path in db.scalars(select(PaperPage.image_path)):
            assert files.resolve(path).is_file()
        for path in db.scalars(select(TextbookPage.image_path)):
            assert files.resolve(path).is_file()
        for page, start, end in db.execute(select(SchemePointPage.printed_page, TextbookChunk.page_start,
                                                  TextbookChunk.page_end).join(TextbookChunk)):
            assert start <= page <= end
