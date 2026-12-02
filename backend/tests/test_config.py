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
