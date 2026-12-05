"""The marking prompt: system instruction (prompts/v1.md) and the user message for one sub-question.

Instructions live only in the system instruction and in the last line of the message. The student
answer, accepted wordings and textbook passages are untrusted: each is cut to its limit first and
then wrapped (`llm/text.wrap_untrusted`), so a finished wrapper is never cut. The question,
diagram description, scheme points and examiner notes were checked by an admin and are not wrapped.
No student name, ID or school is ever part of the context.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from app.llm.text import wrap_untrusted

PROMPT_VERSION = "marking-v1"
SYSTEM_INSTRUCTION = (Path(__file__).parent / "prompts" / "v1.md").read_text(encoding="utf-8")

ANSWER_LIMIT = 3000  # the API's limit on an answer (practice/schemas.ANSWER_MAX_LENGTH)
WORDING_LIMIT = 500  # models/reviews.WORDING_MAX_LENGTH
WORDINGS_PER_POINT = 10
PASSAGE_LIMIT = 1500
PASSAGES_TOTAL = 6000
PASSAGE_RANKS = 2  # scheme_point_pages ranks 1–2 per point
NO_PASSAGES = "No textbook passages are linked to these points; judge from the scheme."


@dataclass(frozen=True)
class Passage:
    chunk_id: int
    text: str  # the chunk, starting with its context header
    points: tuple[str, ...]  # codes of the points it is linked to


@dataclass(frozen=True)
class PointContext:
    code: str
    text: str
    alternatives: tuple[str, ...] = ()
    mandatory_terms: tuple[str, ...] = ()
    pair: str | None = None  # an explanation: the code of the fact it explains
    notes: tuple[tuple[str, str], ...] = ()  # examiner notes for this point: (accept|reject, text)
    accepted_wordings: tuple[str, ...] = ()  # approved by an admin


@dataclass(frozen=True)
class MarkingContext:
    question_number: int
    stem: str
    diagram: str | None
    label: str
    prompt: str
    marks: int | None
    task: str
    scheme_kind: str
    rule_type: str
    rule_n: int | None
    points: tuple[PointContext, ...]
    answer: str  # already cut to ANSWER_LIMIT; the quote check uses the same text
    general_notes: tuple[tuple[str, str], ...] = ()  # examiner notes for the whole sub-question
    passages: tuple[Passage, ...] = field(default=())  # empty for exact schemes


def build_prompt(context: MarkingContext) -> str:
    """The user message: tagged data first, the one instruction last."""
    parts = [_question(context)]
    if context.diagram:
        parts.append(f"<diagram>\n{context.diagram}\n</diagram>")
    parts.append(_scheme(context))
    wordings = _accepted_wordings(context.points)
    if wordings:
        parts.append(wordings)
    if context.scheme_kind != "exact":
        parts.append(_textbook(context.passages))
    parts.append(wrap_untrusted("student_answer", context.answer[:ANSWER_LIMIT]))
    codes = ", ".join(p.code for p in context.points)
    parts.append(f"Judge every scheme point: {codes}. Follow the rules.")
    return "\n\n".join(parts)


def _question(c: MarkingContext) -> str:
    marks = "marks not given" if c.marks is None else f"{c.marks} mark{'s' if c.marks != 1 else ''}"
    return (f"<question>\nQuestion {c.question_number}: {c.stem}\n"
            f"Sub-question {c.question_number}({c.label}) [{c.task}, {marks}]: {c.prompt}\n</question>")


def _scheme(c: MarkingContext) -> str:
    rule = f"any {c.rule_n}" if c.rule_type == "any_n" and c.rule_n is not None else "all"
    lines = [f'<scheme kind="{c.scheme_kind}" rule="{rule}">']
    for p in c.points:
        lines.append(f"{p.code}: {p.text}")
        if p.alternatives:
            lines.append(f"  Alternatives: {'; '.join(p.alternatives)}")
        if p.mandatory_terms:
            lines.append(f"  Mandatory terms: {'; '.join(p.mandatory_terms)}")
        if p.pair:
            lines.append(f"  Explains: {p.pair}")
        lines.extend(f"  Examiner note ({kind}): {text}" for kind, text in p.notes)
    if c.general_notes:
        lines.append("Examiner notes for the whole sub-question:")
        lines.extend(f"  ({kind}): {text}" for kind, text in c.general_notes)
    lines.append("</scheme>")
    return "\n".join(lines)


def _accepted_wordings(points: Sequence[PointContext]) -> str:
    blocks = [wrap_untrusted("wording", wording[:WORDING_LIMIT], f'point="{p.code}"')
              for p in points for wording in p.accepted_wordings[:WORDINGS_PER_POINT]]
    return "<accepted_wordings>\n" + "\n".join(blocks) + "\n</accepted_wordings>" if blocks else ""


def _textbook(passages: Sequence[Passage]) -> str:
    blocks, used = [], 0
    for passage in passages:
        text = passage.text[:PASSAGE_LIMIT]
        if used + len(text) > PASSAGES_TOTAL:
            break
        used += len(text)
        attrs = f'id="{passage.chunk_id}" points="{",".join(passage.points)}"'
        blocks.append(wrap_untrusted("passage", text, attrs))
    return "<textbook>\n" + ("\n".join(blocks) or NO_PASSAGES) + "\n</textbook>"
