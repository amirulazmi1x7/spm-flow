"""Marking decisions made by code, not the model. Pure functions.

The quote check runs inside the reply validation (`marking/schemas.py`); mark counting is shared
with teacher reviews (`reviews/service.recount_marks`).
"""

from collections.abc import Sequence

from app.llm.text import normalise_spacing


def quote_found(quote: str | None, answer: str) -> bool:
    """The quote appears in the answer exactly, apart from spacing and typographic quotes and dashes.

    Case and symbols count (`TB` is not `tb`), and the match must not start or end inside a word
    (`TB` is not found in `TTBb`). No fuzzy matching: the quote is evidence, never repaired.
    """
    wanted = normalise_spacing(quote or "")
    text = normalise_spacing(answer)
    if not wanted:
        return False
    start = text.find(wanted)
    while start != -1:
        end = start + len(wanted)
        before_ok = start == 0 or not (wanted[0].isalnum() and text[start - 1].isalnum())
        after_ok = end == len(text) or not (wanted[-1].isalnum() and text[end].isalnum())
        if before_ok and after_ok:
            return True
        start = text.find(wanted, start + 1)
    return False


def count_marks(awarded: Sequence[bool], *, rule_type: str, rule_n: int | None, marks: int | None) -> int:
    """One mark per awarded point, capped at n for "any n" and at the sub-question's marks."""
    total = sum(1 for a in awarded if a)
    if rule_type == "any_n" and rule_n is not None:
        total = min(total, rule_n)
    if marks is not None:
        total = min(total, marks)
    return total
