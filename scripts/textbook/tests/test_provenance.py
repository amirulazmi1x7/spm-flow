"""Step 09's run header (made-up files; no textbook text)."""

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from provenance import (
    PACK_CHUNKS,
    command_line,
    git_state,
    input_hashes,
    pack_fingerprint,
    same_chunks,
    sha256_file,
    shown_path,
)

ROWS = [{"key": "f4-1.1-01", "content": "Cells are made of parts.", "page_start": 3},
        {"key": "f4-1.1-02", "content": "Parts do jobs.", "page_start": 4}]


def write_pack(root: Path, rows: list[dict], *, snapshot_sha: str | None) -> tuple[Path, Path]:
    pack = root / "pack"
    (pack / "textbook").mkdir(parents=True)
    (pack / PACK_CHUNKS).write_text(json.dumps(rows), encoding="utf-8")
    files = [] if snapshot_sha is None else [{"path": PACK_CHUNKS, "sha256": snapshot_sha}]
    snapshot = root / "docs" / "snapshot.json"
    snapshot.parent.mkdir()
    snapshot.write_text(json.dumps({"pack_sha256": "abc123", "files": files}), encoding="utf-8")
    return snapshot, pack


def test_sha256_file(tmp_path: Path) -> None:
    f = tmp_path / "a.txt"
    f.write_bytes(b"hello")
    assert sha256_file(f) == hashlib.sha256(b"hello").hexdigest()


def test_shown_path_relative_inside_root_and_name_only_outside(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    (root / "scripts").mkdir(parents=True)
    assert shown_path(root / "scripts" / "x.py", root) == "scripts/x.py"
    assert shown_path(tmp_path / "elsewhere" / "python.exe", root) == "python.exe"
    assert shown_path("scripts/x.py", root) == "scripts/x.py"


def test_command_line_as_typed_from_root(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    exe = root / ".venv" / "Scripts" / "python.exe"
    cmd = command_line(str(exe), ["scripts/09.py", "--k", "5", "--out", "a b.json"], root)
    assert cmd == ".venv/Scripts/python.exe scripts/09.py --k 5 --out 'a b.json'"


def test_same_chunks_ignores_order_but_not_content() -> None:
    assert same_chunks(ROWS, list(reversed(ROWS)))
    changed = [dict(ROWS[0], content="Cells are made of other parts."), ROWS[1]]
    assert not same_chunks(ROWS, changed)
    assert not same_chunks(ROWS, ROWS[:1])


def test_pack_fingerprint_matches(tmp_path: Path) -> None:
    snapshot, pack = write_pack(tmp_path, ROWS, snapshot_sha=None)
    sha = sha256_file(pack / PACK_CHUNKS)
    snapshot.write_text(json.dumps({"pack_sha256": "abc123",
                                    "files": [{"path": PACK_CHUNKS, "sha256": sha}]}),
                        encoding="utf-8")
    out = pack_fingerprint(snapshot, pack, list(reversed(ROWS)), tmp_path)
    assert out == {"snapshot": "docs/snapshot.json", "pack_sha256": "abc123",
                   "chunks_json_sha256": sha, "chunks_json_matches_snapshot": True,
                   "ranked_chunks_equal_pack": True}


def test_pack_fingerprint_reports_mismatches(tmp_path: Path) -> None:
    snapshot, pack = write_pack(tmp_path, ROWS, snapshot_sha="0" * 64)
    out = pack_fingerprint(snapshot, pack, ROWS[:1], tmp_path)
    assert out["chunks_json_matches_snapshot"] is False
    assert out["ranked_chunks_equal_pack"] is False


def test_pack_fingerprint_missing_files_are_none(tmp_path: Path) -> None:
    out = pack_fingerprint(tmp_path / "no.json", tmp_path / "no-pack", ROWS, tmp_path)
    assert out["pack_sha256"] is None
    assert out["chunks_json_sha256"] is None
    assert out["chunks_json_matches_snapshot"] is None
    assert out["ranked_chunks_equal_pack"] is None


def test_input_hashes_keys_are_repo_paths(tmp_path: Path) -> None:
    f = tmp_path / "data" / "x.jsonl"
    f.parent.mkdir()
    f.write_bytes(b"{}\n")
    assert input_hashes([f], tmp_path) == {"data/x.jsonl": hashlib.sha256(b"{}\n").hexdigest()}


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_git_state_sees_changes_only_under_watched_paths(tmp_path: Path) -> None:
    def git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)  # noqa: S603,S607

    git("init", "-q")
    git("config", "user.email", "t@example.com")
    git("config", "user.name", "t")
    (tmp_path / "code").mkdir()
    (tmp_path / "code" / "a.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "other.txt").write_text("a\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-q", "-m", "init")

    (tmp_path / "other.txt").write_text("b\n", encoding="utf-8")
    state = git_state(tmp_path, ["code"])
    assert len(state["commit"]) == 40
    assert state["uncommitted_changes"] is False

    (tmp_path / "code" / "a.py").write_text("x = 2\n", encoding="utf-8")
    assert git_state(tmp_path, ["code"])["uncommitted_changes"] is True
