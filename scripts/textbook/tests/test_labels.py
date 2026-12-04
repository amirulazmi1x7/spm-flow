"""Label lists and keep/drop rules (made-up labels, plus a check of the committed files)."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from labels import LabelList, Rules, check_rules, load_labels, load_rules

HERE = Path(__file__).resolve().parents[1]


def _book(form: int, *ids: str) -> LabelList:
    return LabelList.model_validate(
        {"form": form, "labels": [{"id": i, "description": "x"} for i in ids]}
    )


def test_rules_covering_every_label_pass():
    rules = Rules(keep=["main_text"], drop=["feature:a", "feature:b"])
    assert check_rules(rules, _book(4, "main_text", "feature:a"), _book(5, "main_text", "feature:b")) == []


def test_label_missing_from_rules_is_reported():
    problems = check_rules(Rules(keep=["main_text"], drop=[]), _book(4, "main_text", "feature:a"))
    assert problems == ["form 4: feature:a is in neither keep nor drop"]


def test_label_in_both_lists_is_reported():
    problems = check_rules(Rules(keep=["a"], drop=["a"]), _book(4, "a"))
    assert problems == ["a: in both keep and drop"]


def test_unknown_rule_label_is_reported():
    problems = check_rules(Rules(keep=["a", "feature:typo"], drop=[]), _book(4, "a"))
    assert problems == ["feature:typo: not a label of any book"]


def test_duplicate_label_ids_are_rejected():
    with pytest.raises(ValidationError, match="duplicate"):
        _book(4, "a", "a")


def test_committed_labels_and_rules_agree():
    books = [load_labels(HERE / "labels" / f"form{n}.yaml") for n in (4, 5)]
    assert [b.form for b in books] == [4, 5]
    assert check_rules(load_rules(HERE / "rules.yaml"), *books) == []
