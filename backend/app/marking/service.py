"""`mark_sub_question`: mark one answer against one sub-question's scheme (docs/plans/real-marking.md).

The interface the worker (`marking/handler.py`) and the evaluation runner call. The runner resolves
a stable ref (e.g. `demo26-1b`) to its `sub_question_id` first, and calls this directly: it is
never cached (the marking cache belongs in the worker path), so evaluations measure the model.

One model call through the gateway (purpose `marking`, temperature 0, which Gemini 3.5 Flash-Lite
ignores): the prompt version and thinking level come from `marking/config.py`, the context is loaded from
the database, the reply is validated by `marking/schemas.py` inside the gateway (so a bad reply
gets the gateway's single retry), and `marking/rules.py` decides what scores. In mock mode
(`MODEL_PROVIDER=mock`) `default_mock_reply` stands in for the model; everything else is the same.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.llm import LlmGateway
from app.marking.build_prompt import (
    ANSWER_LIMIT,
    PASSAGE_RANKS,
    MarkingContext,
    Passage,
    PointContext,
    build_prompt,
)
from app.marking.config import MarkingConfig, marking_config
from app.marking.rules import apply_pairing, count_marks, judge_point
from app.marking.schemas import response_model
from app.models import AcceptedWording, Question, SchemePoint, SchemePointPage, SubQuestion, TextbookChunk

MockReply = Callable[[MarkingContext], dict | str]
KEY_WORD = re.compile(r"(?<![^\W_])[A-Za-z]{5,}(?![^\W_])")


@dataclass(frozen=True)
class PointMark:
    code: str  # the scheme point's code: P1, F1, …
    verdict: str  # hit | close | miss (after the code rules)
    issue: str  # none | absent | loose_wording | … (models/practice.py ISSUES)
    quote: str | None  # the student's words, exactly as the model returned them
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


def mark_sub_question(db: Session, sub_question_id: int, answer_text: str, *, model: str | None = None,
                      gateway: LlmGateway | None = None, mock_reply: MockReply | None = None,
                      user_id: int | None = None, context: MarkingContext | None = None,
                      config: MarkingConfig | None = None) -> MarkingResult:
    """Mark `answer_text` against the sub-question's scheme.

    `model` overrides the configured marking model; `user_id` goes to the usage log only. Nothing
    may be pending in `db`: the gateway logs each call in its own transaction. Raises `LlmError`
    when the gateway gives up (timeout, server error, invalid reply twice).

    `context`: the already loaded `load_context(db, sub_question_id, answer_text)`. The worker
    passes the one it computed the cache key from, so the key describes exactly what was marked.
    Without it (the evaluation runner, everyone else) the context is loaded here.

    `config`: the prompt version and thinking level (marking/config.py). The worker passes the one
    it computed the cache key from. Without it, it comes from the gateway's settings, so a runner
    that builds its own `Settings` selects them exactly as the worker does.
    """
    if context is None:
        context = load_context(db, sub_question_id, answer_text)
    elif context.answer != answer_text[:ANSWER_LIMIT]:
        raise ValueError("the marking context was loaded for a different answer")
    if not context.points:
        raise ValueError(f"sub-question {sub_question_id} has no scheme points")
    gateway = gateway or _gateway_for(db.get_bind())
    config = config or marking_config(gateway.settings)
    mock = (mock_reply or default_mock_reply)(context) if gateway.settings.model_provider == "mock" else None
    reply = gateway.generate("marking", build_prompt(context),
                             response_model([p.code for p in context.points], context.answer),
                             system_instruction=config.system_instruction, user_id=user_id, model=model,
                             mock_response=mock, thinking_level=config.thinking)

    judged = {p.point_id: p for p in reply.data.points}
    decisions = []
    for point in context.points:
        j = judged[point.code]
        decisions.append(judge_point(verdict=j.verdict, issue=j.issue, quote=j.quote,
                                     intended_term=j.intended_term, mandatory_terms=point.mandatory_terms,
                                     alternatives=point.alternatives, answer=context.answer))
    pairing = apply_pairing([(p.code, p.pair) for p in context.points], [d.correct for d in decisions])

    points = []
    for point, decision, (awarded, pair_note) in zip(context.points, decisions, pairing, strict=True):
        j = judged[point.code]
        quote = j.quote if (j.quote or "").strip() else None  # validated: found in the answer
        points.append(PointMark(code=point.code, verdict=decision.verdict, issue=decision.issue, quote=quote,
                                quote_found=quote is not None, intended_term=decision.intended_term,
                                awarded=awarded, note=pair_note or decision.note, reason=j.reason))
    return MarkingResult(
        marks_awarded=count_marks([p.awarded for p in points], rule_type=context.rule_type,
                                  rule_n=context.rule_n, marks=context.marks),
        model=reply.model, prompt_version=config.prompt_version, points=points,
    )


def load_context(db: Session, sub_question_id: int, answer_text: str) -> MarkingContext:
    """Everything the prompt needs, from the database. Textbook passages only for non-exact schemes."""
    sub = db.get_one(SubQuestion, sub_question_id)
    question = db.get_one(Question, sub.question_id)
    scheme = db.scalars(select(SchemePoint).where(SchemePoint.sub_question_id == sub_question_id)
                        .order_by(SchemePoint.position, SchemePoint.id)).all()
    codes = {p.code for p in scheme}
    notes = [(n.get("kind", "note"), n.get("text", ""), n.get("point_id")) for n in sub.notes or []]
    wordings: dict[int, list[str]] = {}
    for point_id, wording in db.execute(
            select(AcceptedWording.scheme_point_id, AcceptedWording.wording)
            .where(AcceptedWording.scheme_point_id.in_([p.id for p in scheme]),
                   AcceptedWording.status == "approved")
            .order_by(AcceptedWording.id)):
        wordings.setdefault(point_id, []).append(wording)

    points = tuple(PointContext(
        code=p.code, text=p.text, alternatives=tuple(p.alternatives or ()),
        mandatory_terms=tuple(p.mandatory_terms or ()), pair=p.pair,
        notes=tuple((kind, text) for kind, text, code in notes if code == p.code),
        accepted_wordings=tuple(wordings.get(p.id, ())),
    ) for p in scheme)
    return MarkingContext(
        question_number=question.number, stem=question.stem, diagram=question.diagram_description,
        label=sub.label, prompt=sub.prompt, marks=sub.marks, task=sub.task, scheme_kind=sub.scheme_kind,
        rule_type=sub.rule_type, rule_n=sub.rule_n, points=points, answer=answer_text[:ANSWER_LIMIT],
        general_notes=tuple((kind, text) for kind, text, code in notes if code not in codes),
        passages=() if sub.scheme_kind == "exact" else _passages(db, scheme),
    )


def _passages(db: Session, scheme: list[SchemePoint]) -> tuple[Passage, ...]:
    """Each linked chunk once (ranks 1–2), in scheme order, with the points it supports."""
    position = {p.id: i for i, p in enumerate(scheme)}
    code = {p.id: p.code for p in scheme}
    rows = db.execute(
        select(SchemePointPage.scheme_point_id, SchemePointPage.rank, TextbookChunk.id, TextbookChunk.content)
        .join(TextbookChunk, TextbookChunk.id == SchemePointPage.chunk_id)
        .where(SchemePointPage.scheme_point_id.in_(list(position)), SchemePointPage.rank <= PASSAGE_RANKS)
    ).all()
    found: dict[int, tuple[str, list[str]]] = {}
    for point_id, _rank, chunk_id, content in sorted(rows, key=lambda r: (position[r[0]], r[1], r[2])):
        found.setdefault(chunk_id, (content, []))[1].append(code[point_id])
    return tuple(Passage(chunk_id, content, tuple(dict.fromkeys(points)))
                 for chunk_id, (content, points) in found.items())


def default_mock_reply(context: MarkingContext) -> dict:
    """The fake model's reply: a point is a hit, quoting the student's own word, when a word of 5+
    letters from its text or alternatives is in the answer (case ignored); otherwise a miss."""
    words: dict[str, str] = {}
    for word in KEY_WORD.findall(context.answer):
        words.setdefault(word.lower(), word)
    points = []
    for p in context.points:
        keys = KEY_WORD.findall(" ".join([p.text, *p.alternatives]))
        quote = next((words[k.lower()] for k in keys if k.lower() in words), None)
        found = quote is not None
        points.append({"point_id": p.code, "verdict": "hit" if found else "miss",
                       "issue": "none" if found else "absent", "quote": quote, "intended_term": None,
                       "reason": f"Mock marking: {'a' if found else 'no'} key word of this point is in the "
                                 "answer."})
    return {"points": points}


@lru_cache(maxsize=8)
def _gateway_for(engine: Engine) -> LlmGateway:
    """A gateway that logs usage to the same database as the caller's session."""
    return LlmGateway(get_settings(), sessionmaker(bind=engine, expire_on_commit=False))
