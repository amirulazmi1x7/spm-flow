"""`mark_sub_question`: mark one answer against one sub-question's scheme.

The interface the worker and the evaluation runner (`eval/run_eval.py`) call. The runner
resolves a stable ref (e.g. `demo26-1b`) to its `sub_question_id` first.

FAKE until Dec 3: a point is a `hit` when a word of 5+ letters from its text or alternatives
appears in the answer (case ignored), quoting the student's own word; otherwise a `miss`.
Deterministic, no model call, and labelled `model="fake"` so it can't pass for real marking.
The real version keeps this signature and result.
"""

import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.marking.rules import count_marks
from app.models import SchemePoint, SubQuestion

FAKE_MODEL = "fake"
FAKE_PROMPT_VERSION = "fake-0"
KEY_WORD = re.compile(r"[A-Za-z]{5,}")


@dataclass(frozen=True)
class PointMark:
    code: str  # the scheme point's code: P1, F1, …
    verdict: str  # hit | close | miss
    issue: str  # none | absent | loose_wording | … (models/practice.py ISSUES)
    quote: str | None  # the student's words the verdict rests on (hit and close only)
    quote_found: bool
    intended_term: str | None  # the correct spelling, for misspelled_key_term
    awarded: bool  # decided by code
    note: str | None
    reason: str


@dataclass(frozen=True)
class MarkingResult:
    marks_awarded: int
    model: str
    prompt_version: str
    points: list[PointMark]  # one per scheme point, in scheme order


def mark_sub_question(db: Session, sub_question_id: int, answer_text: str, *,
                      model: str | None = None) -> MarkingResult:
    """Mark `answer_text` against the sub-question's scheme. `model` is ignored by the fake."""
    sub = db.get_one(SubQuestion, sub_question_id)
    scheme = db.scalars(select(SchemePoint).where(SchemePoint.sub_question_id == sub_question_id)
                        .order_by(SchemePoint.position)).all()
    words = {}
    for word in KEY_WORD.findall(answer_text):
        words.setdefault(word.lower(), word)
    points = [_fake_point(p, words) for p in scheme]
    return MarkingResult(
        marks_awarded=count_marks([p.awarded for p in points], rule_type=sub.rule_type, rule_n=sub.rule_n,
                                  marks=sub.marks),
        model=FAKE_MODEL, prompt_version=FAKE_PROMPT_VERSION, points=points,
    )


def _fake_point(point: SchemePoint, answer_words: dict[str, str]) -> PointMark:
    key_words = KEY_WORD.findall(" ".join([point.text, *point.alternatives]))
    quote = next((answer_words[w.lower()] for w in key_words if w.lower() in answer_words), None)
    if quote is None:
        return PointMark(code=point.code, verdict="miss", issue="absent", quote=None, quote_found=False,
                         intended_term=None, awarded=False, note=None,
                         reason="Fake marking: no key word of this point is in the answer.")
    return PointMark(code=point.code, verdict="hit", issue="none", quote=quote, quote_found=True,
                     intended_term=None, awarded=True, note=None,
                     reason="Fake marking: a key word of this point is in the answer.")
