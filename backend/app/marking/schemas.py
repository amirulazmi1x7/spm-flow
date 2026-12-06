"""The marking model's reply: one judgement per scheme point, validated before code acts on it.

`response_model(codes, answer)` builds the schema for one call. `point_id` is an enum of the
requested codes (Vertex's constrained decoding then can't invent one); the reply validator rejects
a missing or repeated point, a verdict / issue / quote / intended-term combination that doesn't fit,
and a hit or close whose quote is not in the answer. The gateway runs this validation, so any of
these failures is `invalid_output` and gets the gateway's single retry (docs/plans/real-marking.md).

Error messages name codes and fields only, never the student's words. A validation change that can
change a stored verdict needs marking/cache.MARKING_LOGIC_VERSION bumped.
"""

from collections import Counter
from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, create_model, model_validator

from app.marking.rules import quote_found
from app.models.practice import ISSUES, VERDICTS

ISSUES_FOR: dict[str, frozenset[str]] = {
    "hit": frozenset({"none", "misspelled_key_term"}),
    "close": frozenset({"loose_wording", "missing_qualifier", "misspelled_key_term"}),
    "miss": frozenset({"absent", "wrong_term", "incorrect", "contradiction", "rejected_wording"}),
}


class PointJudgement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    point_id: str
    verdict: Literal[VERDICTS]  # type: ignore[valid-type]
    issue: Literal[ISSUES]  # type: ignore[valid-type]
    quote: str | None  # the student's exact words, for hit and close (must be found in the answer)
    intended_term: str | None = Field(max_length=100)  # the correct spelling, for misspelled_key_term
    # One short sentence (the prompt asks for at most 25 words). Not length-checked: a wordy but
    # correct reply must not cost a retry; the handler cuts it to the column when storing.
    reason: str


class MarkingReply(BaseModel):
    model_config = ConfigDict(extra="forbid")

    points: list[PointJudgement]


def response_model(codes: Sequence[str], answer: str) -> type[MarkingReply]:
    """The reply schema for one sub-question with these point codes, checked against `answer`."""
    point = create_model("PointJudgement", __base__=PointJudgement,
                         point_id=(Literal[tuple(codes)], ...))  # type: ignore[valid-type]

    class Reply(MarkingReply):
        points: list[point]  # type: ignore[valid-type]

        @model_validator(mode="after")
        def _check(self) -> "Reply":
            check_reply(self.points, codes, answer)
            return self

    Reply.__name__ = "MarkingReply"
    return Reply


def check_reply(points: Sequence[PointJudgement], codes: Sequence[str], answer: str) -> None:
    """Raise ValueError unless every code is judged exactly once, consistently, with real quotes."""
    counts = Counter(p.point_id for p in points)
    missing = [c for c in codes if counts[c] == 0]
    repeated = sorted(c for c, n in counts.items() if n > 1)
    if missing or repeated:
        raise ValueError(f"points missing {missing} or repeated {repeated}")
    for p in points:
        has_quote = bool((p.quote or "").strip())
        if p.issue not in ISSUES_FOR[p.verdict]:
            raise ValueError(f"{p.point_id}: issue {p.issue} does not fit verdict {p.verdict}")
        if p.verdict == "miss" and has_quote:
            raise ValueError(f"{p.point_id}: a miss has no quote")
        if p.verdict != "miss" and not has_quote:
            raise ValueError(f"{p.point_id}: a {p.verdict} needs a quote")
        if (p.issue == "misspelled_key_term") != bool((p.intended_term or "").strip()):
            raise ValueError(f"{p.point_id}: intended_term goes with misspelled_key_term only")
        if has_quote and not quote_found(p.quote, answer):
            raise ValueError(f"{p.point_id}: quote not found in the answer")
