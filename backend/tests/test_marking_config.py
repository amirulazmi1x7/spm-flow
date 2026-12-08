"""Selecting the marking prompt version and thinking level (docs/plans/marking-evaluation.md)."""

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.marking import config
from app.marking.config import load_system_instruction, marking_config


def test_the_default_is_prompt_v2_with_minimal_thinking(monkeypatch):
    monkeypatch.delenv("LLM_MARKING_PROMPT_VERSION", raising=False)
    monkeypatch.delenv("LLM_MARKING_THINKING", raising=False)
    c = marking_config(Settings(_env_file=None))
    assert (c.prompt_version, c.thinking) == ("marking-v2", "minimal")
    assert c.system_instruction == (config.PROMPTS / "v2.md").read_text(encoding="utf-8")
    assert len(c.prompt_sha256) == 64


def test_an_empty_thinking_value_means_unset_and_a_level_is_kept(monkeypatch):
    monkeypatch.setenv("LLM_MARKING_THINKING", "")  # explicitly empty: send no thinking setting
    assert Settings(_env_file=None).llm_marking_thinking is None
    monkeypatch.setenv("LLM_MARKING_THINKING", "low")
    assert marking_config(Settings(_env_file=None)).thinking == "low"


@pytest.mark.parametrize("value", ["off", "none", "0", "LOW", "xhigh"])
def test_an_unknown_thinking_value_is_refused_at_start_up(value):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, llm_marking_thinking=value)


@pytest.mark.parametrize("version", ["v1", "marking-v0", "marking-1", "marking-v1.md", "../marking-v1"])
def test_a_malformed_prompt_version_is_refused_at_start_up(version):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, llm_marking_prompt_version=version)


def test_a_prompt_version_without_its_file_is_refused():
    with pytest.raises(ValueError, match="marking-v99"):
        marking_config(Settings(_env_file=None, llm_marking_prompt_version="marking-v99"))
    with pytest.raises(ValueError):
        load_system_instruction("not-a-version")


def test_a_selected_version_loads_its_own_file(tmp_path, monkeypatch):
    (tmp_path / "v2.md").write_text("Synthetic test prompt v2.", encoding="utf-8")
    monkeypatch.setattr(config, "PROMPTS", tmp_path)
    load_system_instruction.cache_clear()
    try:
        c = marking_config(Settings(_env_file=None, llm_marking_prompt_version="marking-v2"))
    finally:
        load_system_instruction.cache_clear()
    assert (c.prompt_version, c.system_instruction) == ("marking-v2", "Synthetic test prompt v2.")


def test_a_marking_worker_refuses_to_start_with_a_missing_prompt_file():
    from app.jobs.worker import check_startup

    bad = Settings(_env_file=None, llm_marking_prompt_version="marking-v99")
    with pytest.raises(ValueError, match="marking-v99"):
        check_startup({"mark_answer"}, bad)
    check_startup({"extract_paper", "embed_textbook"}, bad)  # an ingestion worker doesn't mark
    check_startup({"mark_answer"}, Settings(_env_file=None))
