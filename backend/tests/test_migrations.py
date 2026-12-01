"""The migrations create exactly the tables in app/models/, on SQLite and on MySQL."""

import os

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.db import Base, make_engine
from app.models import Attempt, Paper, User


def alembic_config(url: str) -> Config:
    cfg = Config(os.path.join(os.path.dirname(__file__), "..", "alembic.ini"))
    cfg.attributes["url"] = url
    return cfg


def check_upgrade_matches_models(url: str) -> None:
    command.upgrade(alembic_config(url), "head")
    engine = make_engine(url)
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}),
                                Base.metadata)
    assert diff == [], f"models and migrations differ; add a migration: {diff}"
    assert len(inspect(engine).get_table_names()) == 20 + 1  # + alembic_version
    engine.dispose()


def check_one_active_attempt_per_paper(url: str) -> None:
    engine = make_engine(url)
    with Session(engine) as db:
        student = User(email="s@example.test", password_hash="x", role="student", approved=True)
        paper = Paper(source="Demo", year=2026, paper_code="4551/2", section="A",
                      question_pdf="q.pdf", scheme_pdf="s.pdf", status="published")
        db.add_all([student, paper])
        db.flush()
        db.add(Attempt(student_id=student.id, paper_id=paper.id, status="closed"))
        db.add(Attempt(student_id=student.id, paper_id=paper.id, status="closed"))  # many closed: fine
        db.add(Attempt(student_id=student.id, paper_id=paper.id, status="active"))
        db.flush()
        db.add(Attempt(student_id=student.id, paper_id=paper.id, status="active"))
        with pytest.raises(IntegrityError):
            db.flush()
    engine.dispose()


def test_sqlite_migrations_match_models(tmp_path):
    check_upgrade_matches_models(f"sqlite:///{tmp_path / 'm.db'}")


def test_sqlite_allows_only_one_active_attempt(tmp_path):
    url = f"sqlite:///{tmp_path / 'm.db'}"
    command.upgrade(alembic_config(url), "head")
    check_one_active_attempt_per_paper(url)


def test_sqlite_downgrade_removes_everything(tmp_path):
    url = f"sqlite:///{tmp_path / 'm.db'}"
    command.upgrade(alembic_config(url), "head")
    command.downgrade(alembic_config(url), "base")
    assert inspect(make_engine(url)).get_table_names() == ["alembic_version"]


@pytest.mark.mysql
def test_mysql_migrations_match_models_and_enforce_one_active_attempt():
    url = os.environ["TEST_MYSQL_URL"]  # an empty database; the test leaves it at base
    try:
        check_upgrade_matches_models(url)
        check_one_active_attempt_per_paper(url)
    finally:
        command.downgrade(alembic_config(url), "base")
