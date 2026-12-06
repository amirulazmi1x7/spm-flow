import pytest

from app.core.config import get_settings
from app.main import create_app


@pytest.fixture
def fresh_settings(monkeypatch):
    get_settings.cache_clear()
    yield monkeypatch
    get_settings.cache_clear()


def test_app_refuses_to_start_with_stub_auth_in_production(fresh_settings):
    fresh_settings.setenv("ENVIRONMENT", "production")
    fresh_settings.setenv("STUB_AUTH", "true")
    with pytest.raises(RuntimeError, match="STUB_AUTH"):
        create_app()


def test_app_starts_in_production_without_stub_auth(fresh_settings):
    fresh_settings.setenv("ENVIRONMENT", "production")
    fresh_settings.setenv("STUB_AUTH", "false")
    create_app()


def test_production_refuses_a_short_demo_password(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("DEMO_PASSWORD", "short")
    get_settings.cache_clear()
    try:
        with pytest.raises(RuntimeError, match="DEMO_PASSWORD"):
            get_settings()
    finally:
        get_settings.cache_clear()


# Settings with a fixed value everywhere: not passed through docker-compose on purpose.
NOT_IN_COMPOSE = {"SESSION_COOKIE_NAME", "SESSION_TTL_HOURS"}


def test_every_setting_reaches_the_containers_through_docker_compose():
    # docker-compose passes an explicit list (x-backend-env) to the backend and both workers, so a
    # setting missing there is silently ignored on the VM even when its .env sets it.
    from pathlib import Path

    from app.core.config import Settings

    compose = (Path(__file__).resolve().parents[2] / "docker-compose.yml").read_text(encoding="utf-8")
    block = compose.split("x-backend-env: &backend-env\n", 1)[1].split("\n\n", 1)[0]
    passed = {line.strip().split(":", 1)[0] for line in block.splitlines() if line.strip()}
    expected = {name.upper() for name in Settings.model_fields} - NOT_IN_COMPOSE
    assert expected - passed == set()
