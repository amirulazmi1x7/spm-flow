"""Run eval/validate_cases.py. Skips when the local case files are absent (as in CI)."""

import json
import os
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


@pytest.mark.skipif(not (ROOT / "eval" / "dev.jsonl").exists(),
                    reason="eval/dev.jsonl is local only (excluded from git)")
def test_dev_and_test_records_carry_their_own_split():
    for name, want in (("dev.jsonl", "dev"), ("test.jsonl", "test")):
        path = ROOT / "eval" / name
        if not path.exists():
            continue
        lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        splits = {json.loads(line).get("split") for line in lines}
        assert splits == {want}, f"{name} has split values {splits}"


def test_run_eval_fails_when_no_case_matches_the_split(tmp_path):
    # A case file whose only record is held out: a dev run must select nothing and exit non-zero.
    cases = tmp_path / "cases.jsonl"
    cases.write_text(
        '{"id": "x1", "input": {"sub_question_id": "none", "answer": "a"}, '
        '"expected": {"P1": "hit"}, "split": "test"}\n',
        encoding="utf-8",
    )
    db_url = "sqlite:///" + str(tmp_path / "e.db")
    argv = [sys.executable, str(ROOT / "eval" / "run_eval.py"), "--db-url", db_url,
            "--cases", str(cases), "--dry-run"]
    result = subprocess.run(  # noqa: S603
        argv, capture_output=True, text=True, cwd=ROOT, env={**os.environ, "MODEL_PROVIDER": "mock"},
    )
    assert result.returncode != 0
    assert "has split ['dev']" in result.stderr
