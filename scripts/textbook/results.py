"""Reading step 02's saved results (shared by steps 03 and 05)."""

import json
from pathlib import Path
from typing import Any


def find_result(form_dir: Path, pdf: int) -> dict[str, Any] | None:
    """The page's parsed `blocks`-variant result; None if there is none. More than one (an old
    cache key) is an error: the run cannot know which is current."""
    found = []
    for path in sorted((form_dir / "extract").glob(f"{pdf:03d}.*.json")):
        if path.name.endswith(".raw.json"):
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["variant"] == "blocks":
            found.append(data)
    if len(found) > 1:
        raise SystemExit(f"PDF page {pdf}: {len(found)} blocks results; move the stale one aside")
    return found[0] if found else None
