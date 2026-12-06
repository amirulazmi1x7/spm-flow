"""The marking cache on MySQL: the migrated `answers.marking_key` lookup, a hit through the worker,
and a hit whose lease ran out (database clock) commits nothing."""

import os

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.core.config import get_settings
from app.core.db import Base, make_engine
from app.ingestion.load_content import SEED_DIR, load_content
from app.jobs.worker import run_once
from app.marking.handler import mark_answer_handler
from app.models import Answer, LlmCall, Paper, PointVerdict, SubQuestion

pytestmark = pytest.mark.mysql


@pytest.fixture
def seeded(tmp_path, monkeypatch, demo_test_password):
    """The demo seed on MySQL (overrides conftest's SQLite `seeded`, so `sign_in` uses MySQL)."""
    monkeypatch.setenv("FILES_DIR", str(tmp_path / "data"))
    get_settings.cache_clear()
    engine = make_engine(os.environ["TEST_MYSQL_URL"])
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with sessions() as db:
        load_content(db, SEED_DIR, demo_password=demo_test_password)
    yield sessions
    Base.metadata.drop_all(engine)
    engine.dispose()
    get_settings.cache_clear()


@pytest.fixture
def submit(seeded, sign_in):
    with seeded() as db:
        paper = db.scalar(select(Paper.id))
        sub = db.scalar(select(SubQuestion.id).where(SubQuestion.ref == "demo26-1b"))

    def run(email: str, body: str, *, lease_seconds: int = 120) -> int:
        client = sign_in(email)
        attempt = client.post("/api/attempts", json={"paper_id": paper}).json()["id"]
        client.put(f"/api/attempts/{attempt}/answers/{sub}", json={"body": body})
        answer_id = client.post(f"/api/attempts/{attempt}/sub-questions/{sub}/mark").json()["answer_id"]
        handler = mark_answer_handler(lease_seconds=lease_seconds)
        assert run_once(seeded, "w", {"mark_answer": handler}) is not None
        return answer_id

    return run


def summary(seeded, answer_id: int) -> tuple:
    with seeded() as db:
        answer = db.get_one(Answer, answer_id)
        verdicts = db.scalar(select(func.count()).select_from(PointVerdict)
                             .where(PointVerdict.answer_id == answer_id))
        return answer.marking_status, answer.marks_awarded, answer.marking_key, verdicts


def llm_calls(seeded) -> int:
    with seeded() as db:
        return db.scalar(select(func.count()).select_from(LlmCall))


def test_a_cache_hit_through_the_worker_on_mysql(seeded, submit):
    first = submit("student@demo.test", "Oxygen debt")
    calls = llm_calls(seeded)
    second = submit("b.student@example.test", "Oxygen debt")
    assert llm_calls(seeded) == calls
    assert summary(seeded, second) == summary(seeded, first)
    assert summary(seeded, second)[2] is not None and summary(seeded, second)[3] == 4


def test_a_hit_after_a_lost_lease_commits_nothing_on_mysql(seeded, submit):
    submit("student@demo.test", "Oxygen debt")
    late = submit("b.student@example.test", "Oxygen debt", lease_seconds=-1)
    assert summary(seeded, late) == ("marking", None, None, 0)
