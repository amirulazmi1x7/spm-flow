"""Shared fixtures. Tests use in-memory SQLite and the fake model by default.

Tests marked `@pytest.mark.mysql` run only when TEST_MYSQL_URL is set
(the MySQL CI job); everywhere else they are skipped.
"""

import os
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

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
