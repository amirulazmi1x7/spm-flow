"""Fixture JSON for routes that are not built yet. Deleted route by route.

A stub route returns `fixture("paper_detail")`. FastAPI validates the result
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


def placeholder_page_svg(title: str, subtitle: str) -> str:
    """A page-shaped placeholder image, until real page images are on the data volume."""
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="595" height="842" viewBox="0 0 595 842">
<rect width="595" height="842" fill="#ffffff" stroke="#c8c8c8" stroke-width="2"/>
<g font-family="sans-serif" text-anchor="middle">
<text x="297" y="400" font-size="28" fill="#555">{title}</text>
<text x="297" y="440" font-size="18" fill="#888">{subtitle}</text>
</g>
</svg>"""
