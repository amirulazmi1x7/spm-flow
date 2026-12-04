"""Where the steps write, and the guard that keeps it out of git.

Everything under content/ is copyrighted (rendered pages, extracted text). Every step that
writes there first checks that git ignores it (docs/plans/textbook-ingestion.md, D3).
"""

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
WORK = ROOT / "content" / "textbook-work"


def ignored_by_git(path: Path) -> bool:
    result = subprocess.run(  # noqa: S603 - fixed argv, no shell
        ["git", "check-ignore", "-q", str(path)],  # noqa: S607 - git from PATH
        cwd=ROOT, check=False,
    )
    return result.returncode == 0


def not_ignored_message(path: Path = WORK) -> str | None:
    """An error message when `path` is not ignored by git, else None."""
    if ignored_by_git(path):
        return None
    return f"Refusing to run: {path.relative_to(ROOT)} is not ignored by git (spec D3)."


def write_atomic(path: Path, data: bytes) -> None:
    """Write to a temporary name, then rename, so a crash never leaves a half file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)
