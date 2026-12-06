"""Fixture JSON for routes that are not built yet. Deleted route by route.

A stub route returns `fixture("summary")`. FastAPI validates the result
against the route's response model, and API models forbid unknown fields, so
a fixture that drifts from the contract makes `tests/test_stub_routes.py`
fail. When a route becomes real, delete its fixture and its stub test.
"""

import json
from pathlib import Path
from typing import Any

FIXTURES = Path(__file__).parent / "fixtures"


def fixture(name: str, **overrides: Any) -> Any:
    """A fresh copy of `fixtures/{name}.json`, with top-level keys replaced (e.g. the requested id)."""
    data = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
    if overrides:
        data.update(overrides)
    return data

