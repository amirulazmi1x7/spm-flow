"""Marking decisions made by code, not the model. Pure functions.

The model judges each scheme point (verdict, issue, quote); code decides what scores
(docs/plans/real-marking.md, "Scoring rules"):

1. `judge_point`, each point on its own: a misspelled key term never scores (a known confusable
   real term becomes `wrong_term`), and a hit needs every reviewed mandatory term in the answer.
2. `apply_pairing`, F + P through the stored `pair` links only: a fact scores only with an awarded
   explanation; an explanation needs its fact only when `FP_PAIRING_STRICT`. Strict mode reads
   the fact's pass-1 result, so there is no cycle.
3. `count_marks`, shared with teacher reviews (`reviews/service.recount_marks`).

The quote check (`quote_found`) runs inside the reply validation (`marking/schemas.py`).
"""

import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from app.llm.text import normalise_spacing

FP_PAIRING_STRICT = False  # True: an explanation (P) scores only with its matching fact (F)

# Real terms that differ by a letter or two. A "misspelling" that is another member of the group
# is a wrong term (❌), not a spelling slip (⚠️). The mark is the same; only the feedback differs.
CONFUSABLE_TERMS: tuple[frozenset[str], ...] = (
    frozenset({"glucagon", "glycogen"}),
    frozenset({"mitosis", "meiosis"}),
    frozenset({"ileum", "ilium"}),
    frozenset({"ureter", "urethra"}),
    frozenset({"afferent", "efferent"}),
    frozenset({"absorption", "adsorption"}),
)

MISSPELLED_NOTE = ("Right idea, but a key term is misspelled: write “{term}”. "
                   "Misspelled key terms do not score.")
WRONG_TERM_NOTE = "“{written}” is a different term from “{term}”."
MANDATORY_NOTE = "This point needs the term “{term}”."
LENIENT_PAIR_NOTE = "In SPM, this explanation usually needs its matching fact ({fact}) to score."
FACT_ALONE_NOTE = "This point scores only together with its explanation."


@dataclass(frozen=True)
class PointDecision:
    verdict: str  # as returned, or changed by a rule (wrong term, missing mandatory term)
    issue: str
    intended_term: str | None
    correct: bool  # pass 1: this point alone deserves its mark
    note: str | None


def judge_point(*, verdict: str, issue: str, quote: str | None, intended_term: str | None,
                mandatory_terms: Sequence[str], answer: str) -> PointDecision:
    """Pass 1: whether one point deserves its mark on its own, from the model's validated judgement."""
    if issue == "misspelled_key_term" and intended_term:
        written = confusable_in(quote or "", intended_term)
        if written is not None:
            return PointDecision("miss", "wrong_term", None, False,
                                 WRONG_TERM_NOTE.format(written=written, term=intended_term))
        return PointDecision(verdict, issue, intended_term, False, MISSPELLED_NOTE.format(term=intended_term))
    if verdict == "hit" and issue == "none":
        missing = next((t for t in mandatory_terms if not term_present(t, answer)), None)
        if missing is not None:
            return PointDecision("close", "loose_wording", None, False, MANDATORY_NOTE.format(term=missing))
        return PointDecision(verdict, issue, None, True, None)
    return PointDecision(verdict, issue, intended_term, False, None)


def confusable_in(quote: str, intended_term: str) -> str | None:
    """The word in `quote` that is a different real term confusable with `intended_term`, if any."""
    term = intended_term.strip().lower()
    words = set(re.findall(r"[a-z]+", quote.lower()))
    for group in CONFUSABLE_TERMS:
        if term in group:
            other = (group - {term}) & words
            if other:
                return min(other)
    return None


def term_present(term: str, answer: str) -> bool:
    """A mandatory term appears in the answer as a whole word (a plural -s / -es is allowed).

    A term written with capitals (ATP, TB) must match exactly; an all-lowercase term matches in
    any case, so "Lactic acid" at the start of a sentence counts.
    """
    wanted = normalise_spacing(term)
    if not wanted:
        return True
    flags = 0 if any(c.isupper() for c in wanted) else re.IGNORECASE
    pattern = rf"(?<![^\W_]){re.escape(wanted)}(?:e?s)?(?![^\W_])"
    return re.search(pattern, normalise_spacing(answer), flags) is not None


def apply_pairing(points: Sequence[tuple[str, str | None]], correct: Sequence[bool], *,
                  strict: bool = FP_PAIRING_STRICT) -> list[tuple[bool, str | None]]:
    """Pass 2: (awarded, note) per point. `points` is (code, pair) in scheme order, where `pair` is
    set only on an explanation and names its fact's code."""
    index = {code: i for i, (code, _) in enumerate(points)}
    awarded = list(correct)
    notes: list[str | None] = [None] * len(points)
    explanations: dict[int, list[int]] = defaultdict(list)
    for i, (_, pair) in enumerate(points):
        if pair is None:
            continue
        fact = index.get(pair)
        fact_correct = fact is not None and correct[fact]
        if fact is not None:
            explanations[fact].append(i)
        if strict:
            awarded[i] = correct[i] and fact_correct
        elif correct[i] and not fact_correct:
            notes[i] = LENIENT_PAIR_NOTE.format(fact=pair)
    for fact, its_explanations in explanations.items():
        awarded[fact] = correct[fact] and any(awarded[e] for e in its_explanations)
        if correct[fact] and not awarded[fact]:
            notes[fact] = FACT_ALONE_NOTE
    return list(zip(awarded, notes, strict=True))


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
