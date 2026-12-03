"""backend/openapi.json (the frontend's API contract) matches the code."""

import json
from pathlib import Path

from app.main import create_app

SNAPSHOT = Path(__file__).resolve().parents[1] / "openapi.json"


def test_openapi_snapshot_is_up_to_date():
    current = json.dumps(create_app().openapi(), indent=2, ensure_ascii=False) + "\n"
    assert SNAPSHOT.read_text(encoding="utf-8") == current, (
        "The API changed: run `python scripts/export_openapi.py` in backend/ and commit openapi.json"
    )
