"""Step 09's run header: what produced a results file, as ids and hashes only (no text).

The header names the exact command, the commit of the code, the embedding model, the content
pack the chunks belong to, and a sha256 of every input file, so a reader can tell whether two
results files came from the same code and data. File contents are hashed, never copied.
"""

import hashlib
import json
import shlex
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

PACK_CHUNKS = "textbook/chunks.json"  # path of the chunk file inside the pack and its snapshot


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def shown_path(path: str | Path, root: Path) -> str:
    """`path` relative to `root` with forward slashes; only its name when it lies outside."""
    p = Path(path)
    if not p.is_absolute():
        return p.as_posix()
    try:
        return p.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return p.name


def command_line(executable: str, argv: Sequence[str], root: Path) -> str:
    """The command as typed from the repo root; paths outside the repo shrink to their names."""
    args = [shown_path(executable, root), shown_path(argv[0], root), *argv[1:]]
    return shlex.join(args)


def git_state(root: Path, watched: Sequence[str]) -> dict[str, Any]:
    """HEAD's commit, and whether the `watched` paths differ from it (staged, unstaged or new)."""
    def git(*args: str) -> str:
        return subprocess.run(  # noqa: S603 - fixed argv, no shell
            ["git", *args], cwd=root, check=True, capture_output=True, text=True,  # noqa: S607
        ).stdout.strip()

    commit = git("rev-parse", "HEAD")
    dirty = bool(git("status", "--porcelain", "--", *watched))
    return {"commit": commit, "uncommitted_changes": dirty, "watched": list(watched)}


def same_chunks(ranked: Sequence[dict[str, Any]], packed: Sequence[dict[str, Any]]) -> bool:
    """True when both lists hold the same chunk records, in any order."""
    def canon(rows: Sequence[dict[str, Any]]) -> list[str]:
        return sorted(json.dumps(r, sort_keys=True, ensure_ascii=False) for r in rows)

    return canon(ranked) == canon(packed)


def pack_fingerprint(snapshot: Path, pack_dir: Path, ranked: Sequence[dict[str, Any]],
                     root: Path) -> dict[str, Any]:
    """Tie the ranked chunks to a content pack.

    `pack_sha256` is quoted from the snapshot (it covers the whole pack, which may not be on this
    machine). What is checked here: the local pack's chunk file against the snapshot's entry, and
    the ranked chunks against the local pack's chunk file. A missing file gives None, not False.
    """
    out: dict[str, Any] = {"snapshot": shown_path(snapshot, root), "pack_sha256": None,
                           "chunks_json_sha256": None, "chunks_json_matches_snapshot": None,
                           "ranked_chunks_equal_pack": None}
    expected = None
    if snapshot.exists():
        data = json.loads(snapshot.read_text(encoding="utf-8"))
        out["pack_sha256"] = data.get("pack_sha256")
        expected = next((f.get("sha256") for f in data.get("files", [])
                         if f.get("path") == PACK_CHUNKS), None)
    local = pack_dir / PACK_CHUNKS
    if local.exists():
        out["chunks_json_sha256"] = sha256_file(local)
        if expected is not None:
            out["chunks_json_matches_snapshot"] = out["chunks_json_sha256"] == expected
        out["ranked_chunks_equal_pack"] = same_chunks(
            ranked, json.loads(local.read_text(encoding="utf-8")))
    return out


def input_hashes(paths: Sequence[Path], root: Path) -> dict[str, str]:
    return {shown_path(p, root): sha256_file(p) for p in paths}
