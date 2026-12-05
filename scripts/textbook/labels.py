"""The closed label list of one book, and the keep/drop rules over both books.

See docs/plans/textbook-ingestion.md, "Labels". `check_rules` makes sure every label of every
book is either kept or dropped, so a typo in rules.yaml cannot silently lose a label.
"""

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, model_validator


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Label(_Strict):
    id: str
    description: str
    printed_name: str | None = None
    look: str | None = None


class LabelList(_Strict):
    form: Literal[4, 5]
    labels: list[Label]

    @model_validator(mode="after")
    def _unique(self) -> "LabelList":
        ids = [label.id for label in self.labels]
        if len(set(ids)) != len(ids):
            raise ValueError(f"form {self.form}: duplicate label ids")
        return self

    @property
    def ids(self) -> list[str]:
        return [label.id for label in self.labels]


class Rules(_Strict):
    keep: list[str]
    drop: list[str]


def load_labels(path: Path) -> LabelList:
    with path.open(encoding="utf-8") as handle:
        return LabelList.model_validate(yaml.safe_load(handle))


def load_rules(path: Path) -> Rules:
    with path.open(encoding="utf-8") as handle:
        return Rules.model_validate(yaml.safe_load(handle))


def check_rules(rules: Rules, *books: LabelList) -> list[str]:
    """Problems with `rules` against the books' labels; empty when every label is in exactly
    one list and every rule names a known label."""
    problems = []
    keep, drop = set(rules.keep), set(rules.drop)
    for name, items in (("keep", rules.keep), ("drop", rules.drop)):
        if len(set(items)) != len(items):
            problems.append(f"{name}: duplicate entries")
    for label in sorted(keep & drop):
        problems.append(f"{label}: in both keep and drop")
    known: set[str] = set()
    for book in books:
        known.update(book.ids)
        for label in book.ids:
            if label not in keep | drop:
                problems.append(f"form {book.form}: {label} is in neither keep nor drop")
    for label in sorted((keep | drop) - known):
        problems.append(f"{label}: not a label of any book")
    return problems
