"""Application settings, read from environment variables (and `.env` locally).

Every setting has a safe default for local development and tests, so a fresh
clone runs without any configuration. Production values are set on the VM.
"""

from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Gemini 3.x thinking levels (docs/plans/marking-evaluation.md). Thinking can't be turned fully off
# on these models; `minimal` is the lowest level. `thinking_budget` is deprecated there: never sent.
ThinkingLevel = Literal["minimal", "low", "medium", "high"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: Literal["dev", "test", "production"] = "dev"

    # SQLAlchemy URL. docker-compose sets a MySQL URL; the default lets the
    # app start without MySQL (e.g. `uvicorn` on a laptop).
    database_url: str = "sqlite:///./spm_flow_dev.db"

    # "mock" = the fake model (CI and machines without credentials);
    # "vertex" = Gemini on Vertex AI.
    model_provider: Literal["mock", "vertex"] = "mock"
    google_cloud_project: str = ""
    google_cloud_location: str = "global"
    llm_marking_model: str = "gemini-3.5-flash-lite"
    llm_ask_model: str = "gemini-3.5-flash-lite"
    llm_explanation_model: str = "gemini-3.5-flash-lite"
    llm_extraction_paper_model: str = "gemini-3.5-flash"
    llm_extraction_textbook_model: str = "gemini-3.5-flash"
    # Marking prompt (marking/prompts/vN.md) and thinking level. The worker and the evaluation both
    # read them through marking/config.marking_config; both are part of the marking cache key.
    # Defaults: the configuration chosen on the dev set (eval/runs/dev/README.md). An explicitly
    # empty thinking value sends no thinking setting (the model's own default).
    llm_marking_prompt_version: str = Field(default="marking-v2", pattern=r"^marking-v[1-9][0-9]*$")
    llm_marking_thinking: ThinkingLevel | None = "minimal"

    # Spending limits (docs/plans/marking-limits.md); "day" = the last 24 hours.
    # Mark requests (new marking jobs) per student; failed jobs don't count.
    marking_daily_per_student: int = Field(default=60, ge=0)
    # Total model spend on the site (llm_calls.cost_usd, every purpose) that pauses marking.
    site_daily_cost_usd: Decimal = Field(default=Decimal("3.00"), ge=0)

    # Page images, uploaded PDFs and the content pack. A Docker volume in
    # docker-compose (/data), which deploys never delete.
    files_dir: Path = Path("data")

    session_cookie_name: str = "spm_session"
    session_ttl_hours: int = 24 * 7
    cookie_secure: bool = False  # True in production (HTTPS)

    # Dev-only: the stub sign-in accepts any demo-seed account without a
    # password, so the frontend can be built before real sign-in exists.
    # Never enabled in production (checked at startup).
    stub_auth: bool = False

    # Load the demo seed (backend/seed/) when the backend starts. Safe to leave
    # on: it skips what is already loaded, and an admin can unpublish the demo paper.
    load_demo_seed: bool = True
    # Password for the demo accounts. Unset: they get no usable password, so a
    # password from git can never sign anyone in. On the VM: long and random.
    demo_password: SecretStr | None = None

    @field_validator("llm_marking_thinking", mode="before")
    @classmethod
    def _empty_thinking_is_unset(cls, value: object) -> object:
        return None if value == "" else value  # "" means: send no thinking setting


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    if settings.environment == "production" and settings.stub_auth:
        raise RuntimeError("STUB_AUTH must not be enabled in production")
    if settings.environment == "production" and settings.demo_password is not None \
            and 0 < len(settings.demo_password) < 16:
        raise RuntimeError("DEMO_PASSWORD must be at least 16 characters in production")
    return settings
