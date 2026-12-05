"""Shared fixtures. Tests use in-memory SQLite and the fake model by default.

Tests marked `@pytest.mark.mysql` run only when TEST_MYSQL_URL is set
(the MySQL CI job, or locally in backend/.env.test); everywhere else they are skipped.
"""

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


def load_env_test(path: Path = Path(__file__).resolve().parents[1] / ".env.test") -> None:
    """Read KEY=value lines from backend/.env.test (gitignored) without overriding the environment.

    Local test settings such as TEST_MYSQL_URL live there rather than on the command line,
    because the session log records commands (and their passwords) in ai_log/.
    """
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip() and not key.lstrip().startswith("#"):
            os.environ.setdefault(key.strip(), value.strip().strip("'\""))


load_env_test()
os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("DATABASE_URL", "sqlite://")
os.environ.setdefault("MODEL_PROVIDER", "mock")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if os.environ.get("TEST_MYSQL_URL"):
        return
    skip = pytest.mark.skip(reason="needs MySQL: set TEST_MYSQL_URL")
    for item in items:
        if "mysql" in item.keywords:
            item.add_marker(skip)


# Fake password for the seeded demo accounts in tests (not used anywhere else).
DEMO_TEST_PASSWORD = "demo password for tests"  # noqa: S105


@pytest.fixture
def demo_test_password() -> str:
    return DEMO_TEST_PASSWORD


@pytest.fixture(autouse=True)
def _fast_passwords_and_fresh_rate_limit(monkeypatch):
    """Cheap argon2 settings (production defaults take ~50 ms a hash) and no login counters
    carried over from another test."""
    from argon2 import PasswordHasher

    from app.auth import passwords
    from app.auth.rate_limit import login_limiter

    monkeypatch.setattr(passwords, "_hasher", PasswordHasher(time_cost=1, memory_cost=8, parallelism=1))
    login_limiter.reset()
    yield
    login_limiter.reset()


@pytest.fixture
def db_session():
    """A fresh in-memory SQLite database with every table, rolled back after the test."""
    from sqlalchemy.orm import Session

    import app.models  # noqa: F401
    from app.core.db import Base, make_engine

    engine = make_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


@pytest.fixture
def client() -> Iterator[TestClient]:
    from app.main import create_app

    with TestClient(create_app()) as c:
        yield c


@pytest.fixture
def seeded(tmp_path, monkeypatch):
    """The demo seed in a fresh in-memory SQLite database; demo accounts use DEMO_TEST_PASSWORD.

    Returns the sessionmaker, so the app (one session per request), the worker and the test
    each use their own session, as in production.
    """
    from sqlalchemy.orm import sessionmaker

    import app.models  # noqa: F401
    from app.core.config import get_settings
    from app.core.db import Base, make_engine
    from app.ingestion.load_content import SEED_DIR, load_content

    monkeypatch.setenv("FILES_DIR", str(tmp_path / "data"))
    get_settings.cache_clear()
    engine = make_engine("sqlite://")
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with sessions() as db:
        load_content(db, SEED_DIR, demo_password=DEMO_TEST_PASSWORD)
    yield sessions
    engine.dispose()
    get_settings.cache_clear()


@pytest.fixture
def sign_in(seeded):
    """`sign_in("student@demo.test")` → a TestClient with that user's session cookie.

    An email that isn't a demo account is registered as a new student first.
    """
    from app.core.db import get_db
    from app.main import create_app

    def get_test_db():
        with seeded() as session:
            yield session

    app = create_app()
    app.dependency_overrides[get_db] = get_test_db

    def make(email: str = "student@demo.test") -> TestClient:
        client = TestClient(app)
        response = client.post("/api/auth/login", json={"email": email, "password": DEMO_TEST_PASSWORD})
        if response.status_code == 401:
            response = client.post("/api/auth/register", json={"email": email, "password": "long enough"})
        assert response.status_code in (200, 201), response.text
        return client

    return make


@pytest.fixture
def sessions(tmp_path):
    """A session factory on a file database: each job attempt can use a fresh session, and
    another connection (the model gateway's usage log) can write to it, as in production."""
    from sqlalchemy.orm import sessionmaker

    import app.models  # noqa: F401
    from app.core.db import Base, make_engine

    engine = make_engine(f"sqlite:///{tmp_path / 'jobs.db'}")
    Base.metadata.create_all(engine)
    yield sessionmaker(bind=engine, expire_on_commit=False)
    engine.dispose()
