"""Run eval/validate_cases.py. Skips when the local case files are absent (as in CI)."""

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
VALIDATOR = ROOT / "eval" / "validate_cases.py"


@pytest.mark.skipif(not (ROOT / "eval" / "cases.jsonl").exists(),
                    reason="eval/cases.jsonl is local only (excluded from git)")
def test_eval_cases_validate():
    # Fixed argv (this interpreter and this repo's validator), not untrusted input.
    result = subprocess.run(  # noqa: S603
        [sys.executable, str(VALIDATOR)], capture_output=True, text=True, cwd=ROOT
    )
    assert result.returncode == 0, result.stdout + result.stderr
