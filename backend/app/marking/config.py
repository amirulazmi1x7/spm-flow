"""The marking configuration: which prompt version and thinking level mark an answer.

docs/plans/marking-evaluation.md. Built only by `marking_config(settings)`, so the worker (global
settings) and the evaluation runner (its own `Settings`) select the prompt and the thinking level
the same way, and the marking cache key (marking/cache.py) describes exactly what was sent. The
model is chosen separately (`LLM_MARKING_MODEL`, or `mark_sub_question(model=…)`).
"""

import hashlib
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from app.core.config import Settings, ThinkingLevel

PROMPTS = Path(__file__).parent / "prompts"
VERSION = re.compile(r"marking-v([1-9][0-9]*)")


@dataclass(frozen=True)
class MarkingConfig:
    prompt_version: str  # marking-vN
    system_instruction: str  # the text of prompts/vN.md, as sent
    thinking: ThinkingLevel | None  # requested level; None sends no thinking setting (model default)

    @property
    def prompt_sha256(self) -> str:
        return hashlib.sha256(self.system_instruction.encode("utf-8")).hexdigest()


def marking_config(settings: Settings) -> MarkingConfig:
    """The prompt and thinking level these settings select. ValueError for a missing prompt file."""
    version = settings.llm_marking_prompt_version
    return MarkingConfig(version, load_system_instruction(version), settings.llm_marking_thinking)


@lru_cache
def load_system_instruction(version: str) -> str:
    """The system instruction of `marking-vN` (prompts/vN.md)."""
    match = VERSION.fullmatch(version)
    path = PROMPTS / f"v{match.group(1)}.md" if match else None
    if path is None or not path.is_file():
        raise ValueError(f"unknown marking prompt version {version!r}")
    return path.read_text(encoding="utf-8")
