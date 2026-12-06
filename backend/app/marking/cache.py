"""The marking cache: reuse a completed result for exactly the same marking inputs.

docs/plans/feedback-and-cache.md ("Marking cache"). Used by the worker only (`marking/handler.py`);
`mark_sub_question` itself never reads the cache, so the evaluation runner always measures the
model.

The key is a SHA-256 of everything that can change a stored verdict: the prompt the model saw
(question, scheme, notes, approved accepted wordings, textbook passages: `build_prompt(context)`),
the marking configuration (prompt version, system instruction, thinking level: marking/config.py),
the provider and model, the scoring settings, the
marking logic version, the sub-question and the exact answer text (case and symbols kept). The
cached result is the source answer's `point_verdicts`; only those AI decisions are copied.
"""

import hashlib
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.marking.build_prompt import MarkingContext, build_prompt
from app.marking.config import MarkingConfig
from app.marking.rules import FP_PAIRING_STRICT, count_marks
from app.marking.service import MarkingResult, PointMark
from app.models import Answer, PointVerdict, SchemePoint

# Bump with any change that can change a stored verdict for the same inputs: marking/rules.py
# (judging, mandatory terms, confusables, pairing, count_marks), marking/schemas.py (validation,
# the quote check), llm/text.normalise_spacing, or how a result becomes verdict rows
# (marking/service.py, marking/handler.py). Prompt changes are covered by the prompt itself.
MARKING_LOGIC_VERSION = "marking-logic-1"


def scoring_settings() -> dict:
    """The scoring settings in force (part of the key)."""
    return {"fp_pairing_strict": FP_PAIRING_STRICT}


def selected_model(settings: Settings) -> str:
    """The model the gateway will use for marking (llm/gateway.py): "mock" in mock mode."""
    return "mock" if settings.model_provider == "mock" else settings.llm_marking_model


def marking_key(context: MarkingContext, config: MarkingConfig, *, sub_question_id: int, answer_text: str,
                provider: str, model: str) -> str:
    """The cache key of marking `answer_text` with exactly this context, configuration, provider and model."""
    fields = {
        "logic": MARKING_LOGIC_VERSION,
        "scoring": scoring_settings(),
        "provider": provider,
        "model": model,
        "prompt_version": config.prompt_version,
        "system": config.system_instruction,
        "thinking": config.thinking,
        "prompt": build_prompt(context),
        "sub_question_id": sub_question_id,
        "answer": answer_text,
    }
    canonical = json.dumps(fields, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def cached_result(db: Session, key: str, context: MarkingContext, *,
                  exclude_answer_id: int) -> tuple[MarkingResult, int] | None:
    """A copy of the newest completed result with this key, and its source answer's ID; or None.

    The copy carries the source's AI decisions and their model and prompt version (provenance).
    Its marks are counted again from the copied awards with the context's rule. Teacher awards
    live on review requests and are never read here.
    """
    source_id = db.scalar(select(Answer.id)
                          .where(Answer.marking_key == key, Answer.marking_status == "marked",
                                 Answer.id != exclude_answer_id)
                          .order_by(Answer.id.desc()).limit(1))
    if source_id is None:
        return None
    rows = db.execute(select(SchemePoint.code, PointVerdict)
                      .join(SchemePoint, SchemePoint.id == PointVerdict.scheme_point_id)
                      .where(PointVerdict.answer_id == source_id)
                      .order_by(SchemePoint.position, SchemePoint.id)).all()
    if not rows or [code for code, _ in rows] != [p.code for p in context.points]:
        return None  # not a complete result for these points: mark afresh
    points = [PointMark(code=code, verdict=v.verdict, issue=v.issue, quote=v.quote, quote_found=v.quote_found,
                        intended_term=v.intended_term, awarded=v.awarded, note=v.note, reason=v.reason)
              for code, v in rows]
    first = rows[0][1]
    marks = count_marks([p.awarded for p in points], rule_type=context.rule_type, rule_n=context.rule_n,
                        marks=context.marks)
    return MarkingResult(marks_awarded=marks, model=first.model, prompt_version=first.prompt_version,
                         points=points), source_id
