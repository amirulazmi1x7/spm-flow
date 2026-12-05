"""Marking decisions made by code, not the model. Pure functions.

Dec 2: mark counting only. The quote check, spelling policy and F + P pairing come with
the real marker (Dec 3).
"""

from collections.abc import Sequence


def count_marks(awarded: Sequence[bool], *, rule_type: str, rule_n: int | None, marks: int | None) -> int:
    """One mark per awarded point, capped at n for "any n" and at the sub-question's marks."""
    total = sum(1 for a in awarded if a)
    if rule_type == "any_n" and rule_n is not None:
        total = min(total, rule_n)
    if marks is not None:
        total = min(total, marks)
    return total
