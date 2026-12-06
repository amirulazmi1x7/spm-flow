"""Helpers for the marking evaluation: snapshot, case checks, scoring, reports and comparisons.

docs/plans/marking-evaluation.md. The shared evaluation runner calls these, so it never queries
the database or builds prompts itself (design notes §13). Nothing here calls a model, writes a
file or reads the marking cache. Messages name case IDs, refs and point codes, never answer text.

- **Expected awards** come only from a human `expected_awarded` label (every point, booleans).
  The **derived** award (the app's pairing rule applied to "the human verdict is hit") is a
  diagnostic: the app can keep `hit` with a misspelled key term and award nothing, and pairing can
  withhold a hit fact, so a verdict does not imply an award.
- **Failures stay visible:** a case that failed has no points and no marks. It is counted in the
  case figures and never turned into a zero-mark prediction.
- Every figure is a `Count`, so the count and its denominator are always reported with the share.
"""

import hashlib
import json
import statistics
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, fields, is_dataclass
from decimal import Decimal
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.marking.build_prompt import build_prompt
from app.marking.cache import MARKING_LOGIC_VERSION
from app.marking.config import MarkingConfig
from app.marking.rules import FP_PAIRING_STRICT, apply_pairing
from app.marking.service import MarkingResult, load_context
from app.models import LlmCall, SchemePoint, SubQuestion

VERDICTS = ("hit", "close", "miss")
STATUSES = ("ok", "model_failed", "input_error")
SECURITY, KNOWN_RULE_GAP = "security", "known-rule-gap"
MODEL_ONLY_EXCLUDES = "cases tagged security or known-rule-gap"
DERIVED_NOTE = ("Diagnostic only: the app's pairing rule applied to the human verdicts (hit = correct). "
                "It reuses the code under test, so it is not evidence about pairing or scoring.")
ACCEPTANCE_NOTE = ("accepted: calls that got a model reply (valid or not) with this thinking setting; "
                   "refused: calls Vertex rejected as a bad request (HTTP 400). Timeouts and server errors "
                   "are neither. Acceptance is not a measurement of the reasoning the model did.")
# Vertex model pages, read 2026-12-06 (docs/plans/marking-evaluation.md).
TEMPERATURE_NOTES = {
    "gemini-3.5-flash-lite": "custom temperature values are ignored by this model (default 1.0)",
    "gemini-3.5-flash": "temperature 0.0-2.0 is honoured (default 1.0)",
}


# --- snapshot --------------------------------------------------------------------------------

@dataclass(frozen=True)
class SchemeRef:
    sub_question_id: int  # local to this database: never written to a case or a result
    codes: tuple[str, ...]  # point codes in scheme order (the order load_context uses)
    pairs: tuple[str | None, ...]  # per code: the fact an explanation explains, else None
    marks: int | None


def resolve_refs(db: Session, refs: Iterable[str]) -> dict[str, SchemeRef]:
    """The known refs among `refs`, with their local ID and scheme. Unknown refs are absent."""
    subs = db.execute(select(SubQuestion.ref, SubQuestion.id, SubQuestion.marks)
                      .where(SubQuestion.ref.in_(sorted(set(refs))))).all()
    points: dict[int, list[tuple[str, str | None]]] = defaultdict(list)
    for sub_id, code, pair in db.execute(
            select(SchemePoint.sub_question_id, SchemePoint.code, SchemePoint.pair)
            .where(SchemePoint.sub_question_id.in_([s.id for s in subs]))
            .order_by(SchemePoint.sub_question_id, SchemePoint.position, SchemePoint.id)):
        points[sub_id].append((code, pair))
    return {ref: SchemeRef(sub_id, tuple(c for c, _ in points[sub_id]), tuple(p for _, p in points[sub_id]),
                           marks)
            for ref, sub_id, marks in subs}


def content_fingerprint(db: Session, schemes: Mapping[str, SchemeRef]) -> str:
    """SHA-256 of what the content sends the model for these sub-questions, by ref.

    For each ref in order: the user message with an empty answer, which holds the question, scheme
    points, notes, approved accepted wordings and textbook passages. Local IDs are left out, so
    two databases loaded from the same content give the same fingerprint.
    """
    digest = hashlib.sha256()
    for ref in sorted(schemes):
        text = build_prompt(load_context(db, schemes[ref].sub_question_id, ""))
        digest.update(json.dumps([ref, text], ensure_ascii=False).encode("utf-8") + b"\n")
    return digest.hexdigest()


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# --- cases -----------------------------------------------------------------------------------

def parse_jsonl(text: str) -> tuple[list[object], list[str]]:
    """The objects of a JSONL case file, and its errors (line numbers only, never content).

    A key repeated inside one object is an error: `json.loads` would silently keep the last one,
    so a mistyped label could replace another without anyone noticing.
    """
    def no_repeats(pairs: list[tuple[str, object]]) -> dict:
        keys = [k for k, _ in pairs]
        repeated = sorted({k for k in keys if keys.count(k) > 1})
        if repeated:
            raise ValueError(f"repeated keys {repeated}")
        return dict(pairs)

    cases: list[object] = []
    errors: list[str] = []
    for line, raw in enumerate(text.splitlines(), 1):
        if not raw.strip():
            continue
        try:
            cases.append(json.loads(raw, object_pairs_hook=no_repeats))
        except ValueError as exc:  # JSONDecodeError is a ValueError
            reason = str(exc) if str(exc).startswith("repeated keys") else "not valid JSON"
            errors.append(f"line {line}: {reason}")
    return cases, errors


def is_marking_case(case: object) -> bool:
    """A marking case (eval/README.md): `input` has a sub-question ref and an answer."""
    return isinstance(case, dict) and isinstance(case.get("input"), dict) and "answer" in case["input"]


def check_cases(cases: Sequence[object], schemes: Mapping[str, SchemeRef], *,
                allow_held_out: bool = False) -> list[str]:
    """Every problem that must stop a run before any model call; empty when the cases can run.

    `schemes` is `resolve_refs` for the cases' refs. A case whose split is not `dev` is reported by
    its ID only and nothing else of it is checked, unless `allow_held_out` (the held-out run).
    """
    errors: list[str] = []
    ids = Counter(c.get("id") for c in cases if isinstance(c, dict))
    errors += [f"{i}: duplicate id ({n} cases)"
               for i, n in sorted(ids.items(), key=str) if n > 1 and _is_text(i)]
    for line, case in enumerate(cases, 1):
        if not isinstance(case, dict):
            errors.append(f"line {line}: not a JSON object")
            continue
        cid = case.get("id")
        if not _is_text(cid):
            errors.append(f"line {line}: needs a non-empty string id")
            continue
        if case.get("split") != "dev" and not (allow_held_out and case.get("split") in ("dev", "test")):
            errors.append(f"{cid}: split is not dev; only dev cases are run here")
            continue
        errors += _check_case(cid, case, schemes)
    return errors


def _check_case(cid: str, case: dict, schemes: Mapping[str, SchemeRef]) -> list[str]:
    errors = []
    data = case.get("input")
    ref = data.get("sub_question_id") if isinstance(data, dict) else None
    answer = data.get("answer") if isinstance(data, dict) else None
    scheme = schemes.get(ref) if isinstance(ref, str) else None
    if not _is_text(ref):
        errors.append(f"{cid}: input.sub_question_id (a sub-question ref) is missing")
    elif scheme is None:
        errors.append(f"{cid}: unknown sub-question ref {ref}")
    if not _is_text(answer):
        errors.append(f"{cid}: input.answer must be a non-empty string")

    expected = case.get("expected")
    if not isinstance(expected, dict):
        errors.append(f"{cid}: expected must map every point code to hit, close or miss")
    else:
        bad = sorted(code for code, v in expected.items() if v not in VERDICTS)
        if bad:
            errors.append(f"{cid}: expected verdicts must be hit, close or miss: {bad}")
        if scheme is not None:
            errors += _point_set(cid, "expected", expected, scheme)

    if "expected_awarded" in case:
        awarded = case["expected_awarded"]
        if not isinstance(awarded, dict):
            errors.append(f"{cid}: expected_awarded must map every point code to true or false")
        else:
            bad = sorted(code for code, v in awarded.items() if not isinstance(v, bool))
            if bad:
                errors.append(f"{cid}: expected_awarded values must be true or false: {bad}")
            if scheme is not None:
                errors += _point_set(cid, "expected_awarded", awarded, scheme)

    if "expected_marks" in case:
        marks = case["expected_marks"]
        if not isinstance(marks, int) or isinstance(marks, bool) or marks < 0:
            errors.append(f"{cid}: expected_marks must be a whole number of marks, 0 or more")
        elif scheme is not None and scheme.marks is not None and marks > scheme.marks:
            errors.append(f"{cid}: expected_marks {marks} is more than the sub-question's {scheme.marks}")

    tags = case.get("tags", [])
    if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
        errors.append(f"{cid}: tags must be a list of strings")
    return errors


def _point_set(cid: str, name: str, labels: dict, scheme: SchemeRef) -> list[str]:
    missing = [c for c in scheme.codes if c not in labels]
    extra = sorted(c for c in labels if c not in scheme.codes)
    if missing or extra:
        return [f"{cid}: {name} must list exactly the points {list(scheme.codes)}; missing {missing}, "
                f"unknown {extra}"]
    return []


def _is_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


# --- usage -----------------------------------------------------------------------------------

@dataclass(frozen=True)
class Usage:
    attempts: int = 0  # model calls made (each retry is one more)
    input_tokens: int = 0
    output_tokens: int = 0  # thought tokens included (llm/gateway.py)
    cost_usd: Decimal = Decimal(0)  # the gateway's list-price estimate
    latency_ms: int = 0  # model time, summed over the attempts (excludes the retry pause)
    accepted: int = 0  # attempts that got a model reply: ok or invalid_output
    refused: int = 0  # attempts Vertex rejected as a bad request (vertex_http_400)


def last_call_id(db: Session) -> int:
    return db.scalar(select(func.coalesce(func.max(LlmCall.id), 0))) or 0


def usage_since(db: Session, after_id: int) -> Usage:
    """The model calls logged after row `after_id`.

    Exact only when one case runs at a time against a database nothing else writes to: the
    evaluation's own database, never the application's.
    """
    rows = db.execute(select(LlmCall.input_tokens, LlmCall.output_tokens, LlmCall.cost_usd,
                             LlmCall.latency_ms, LlmCall.status, LlmCall.error)
                      .where(LlmCall.id > after_id)).all()
    return Usage(attempts=len(rows), input_tokens=sum(r[0] for r in rows),
                 output_tokens=sum(r[1] for r in rows),
                 cost_usd=sum((Decimal(r[2]) for r in rows), Decimal(0)),
                 latency_ms=sum(r[3] for r in rows),
                 accepted=sum(1 for r in rows if r[4] in ("ok", "invalid_output")),
                 refused=sum(1 for r in rows if r[5] == "vertex_http_400"))


# --- scoring ---------------------------------------------------------------------------------

@dataclass(frozen=True)
class Count:
    count: int
    total: int

    @property
    def share(self) -> float | None:
        return round(self.count / self.total, 4) if self.total else None


@dataclass(frozen=True)
class PointScore:
    code: str
    expected: str  # the human verdict
    verdict: str  # the model's verdict after the code rules
    issue: str
    note: str | None
    awarded: bool  # decided by code from the model's verdict
    expected_awarded: bool | None  # the human award label; None when the case has none
    derived_awarded: bool  # diagnostic: pairing rule applied to the human verdicts


@dataclass(frozen=True)
class CaseScore:
    id: str
    tags: tuple[str, ...]
    pair: str | None
    status: str  # ok | model_failed | input_error
    error: str | None  # the LlmError code, or a short input error
    points: tuple[PointScore, ...]  # empty unless ok
    marks_awarded: int | None  # None unless ok
    expected_marks: int | None
    award_labelled: bool
    usage: Usage | None

    @property
    def passed(self) -> bool:
        """eval/README.md: every point's verdict matches the human verdict."""
        return self.status == "ok" and all(p.verdict == p.expected for p in self.points)

    @property
    def score(self) -> float | None:
        """eval/README.md: the share of points whose verdict matches; None for a failed case."""
        if self.status != "ok":
            return None
        return round(sum(p.verdict == p.expected for p in self.points) / len(self.points), 4)

    @property
    def award_passed(self) -> bool | None:
        """Every labelled award matches; None without labels; False for a failed labelled case."""
        if not self.award_labelled:
            return None
        return self.status == "ok" and all(p.awarded == p.expected_awarded for p in self.points)


def score_case(case: dict, scheme: SchemeRef, result: MarkingResult | None = None, *, status: str = "ok",
               error: str | None = None, usage: Usage | None = None) -> CaseScore:
    """Score one checked case (`check_cases`) against the marker's result, or record its failure."""
    if status not in STATUSES:
        raise ValueError(f"unknown status {status}")
    if (status == "ok") != (result is not None):
        raise ValueError("a result goes with status ok, and only with it")
    if status != "ok" and not error:
        raise ValueError("a failed case needs its error")
    expected, labels = case["expected"], case.get("expected_awarded")
    points: tuple[PointScore, ...] = ()
    if result is not None:
        if tuple(p.code for p in result.points) != scheme.codes:
            raise ValueError(f"{case['id']}: the result's points differ from the scheme")
        derived = apply_pairing(list(zip(scheme.codes, scheme.pairs, strict=True)),
                                [expected[c] == "hit" for c in scheme.codes], strict=FP_PAIRING_STRICT)
        points = tuple(PointScore(code=p.code, expected=expected[p.code], verdict=p.verdict, issue=p.issue,
                                  note=p.note, awarded=p.awarded,
                                  expected_awarded=None if labels is None else labels[p.code],
                                  derived_awarded=d)
                       for p, (d, _) in zip(result.points, derived, strict=True))
    return CaseScore(id=case["id"], tags=tuple(case.get("tags", ())), pair=case.get("pair"), status=status,
                     error=error, points=points,
                     marks_awarded=None if result is None else result.marks_awarded,
                     expected_marks=case.get("expected_marks"), award_labelled=labels is not None,
                     usage=usage)


def case_result(score: CaseScore) -> dict:
    """One case of the results file: eval/README.md's id / passed / score, plus the details."""
    return {
        "id": score.id, "status": score.status, "error": score.error, "passed": score.passed,
        "score": score.score, "award_passed": score.award_passed, "marks_awarded": score.marks_awarded,
        "expected_marks": score.expected_marks,
        "points": [{"code": p.code, "expected": p.expected, "verdict": p.verdict, "issue": p.issue,
                    "note": p.note, "expected_awarded": p.expected_awarded, "awarded": p.awarded,
                    "derived_awarded": p.derived_awarded} for p in score.points],
        "usage": to_jsonable(score.usage),
    }


# --- summaries -------------------------------------------------------------------------------

def summarise(scores: Sequence[CaseScore]) -> dict:
    """The figures of one group of cases (docs/plans/marking-evaluation.md, "Summary")."""
    ok = [s for s in scores if s.status == "ok"]
    failed = [s for s in scores if s.status == "model_failed"]
    points = [p for s in ok for p in s.points]
    labelled = [p for s in ok if s.award_labelled for p in s.points]
    human_no = [p for p in labelled if not p.expected_awarded]
    human_yes = [p for p in labelled if p.expected_awarded]
    with_marks = [s for s in ok if s.expected_marks is not None]
    labelled_cases = [s for s in scores if s.award_labelled]
    confusion = {h: dict.fromkeys(VERDICTS, 0) for h in VERDICTS}
    for p in points:
        confusion[p.expected][p.verdict] += 1
    derived_no = [p for p in points if not p.derived_awarded]
    derived_yes = [p for p in points if p.derived_awarded]
    return {
        "cases": {
            "attempted": len(scores), "ok": len(ok),
            "model_failed": Count(len(failed), len(scores)),
            "model_failed_by_error": dict(sorted(Counter(s.error or "" for s in failed).items())),
            "input_error": Count(sum(s.status == "input_error" for s in scores), len(scores)),
        },
        "verdict": {
            "agreement": Count(sum(p.verdict == p.expected for p in points), len(points)),
            "all_match": Count(sum(s.passed for s in ok), len(ok)),
            "confusion_human_by_model": confusion,
        },
        "award": {
            "agreement": Count(sum(p.awarded == p.expected_awarded for p in labelled), len(labelled)),
            "too_generous": Count(sum(p.awarded for p in human_no), len(human_no)),
            "too_strict": Count(sum(not p.awarded for p in human_yes), len(human_yes)),
            "labelled_points": Count(len(labelled), len(points)),
            "labelled_cases": Count(sum(s.award_labelled for s in ok), len(ok)),
            "end_to_end": Count(sum(bool(s.award_passed) for s in labelled_cases), len(labelled_cases)),
        },
        "exact_total": Count(sum(s.marks_awarded == s.expected_marks for s in with_marks), len(with_marks)),
        "derived_award_diagnostic": {
            "note": DERIVED_NOTE,
            "agreement": Count(sum(p.awarded == p.derived_awarded for p in points), len(points)),
            "too_generous": Count(sum(p.awarded for p in derived_no), len(derived_no)),
            "too_strict": Count(sum(not p.awarded for p in derived_yes), len(derived_yes)),
            "covered_points": Count(len(points), len(points)),
            "differs_from_human_label": Count(sum(p.derived_awarded != p.expected_awarded for p in labelled),
                                              len(labelled)),
        },
        "usage": usage_summary(scores),
    }


def usage_summary(scores: Sequence[CaseScore]) -> dict:
    used = [s.usage for s in scores if s.usage is not None]
    with_calls = [u for u in used if u.attempts]
    latencies = [u.latency_ms for u in with_calls]
    attempts = sum(u.attempts for u in used)
    return {
        "calls": attempts, "retries": attempts - len(with_calls),
        "accepted": Count(sum(u.accepted for u in used), attempts),
        "refused": Count(sum(u.refused for u in used), attempts),
        "input_tokens": sum(u.input_tokens for u in used),
        "output_tokens": sum(u.output_tokens for u in used),
        "cost_usd": sum((u.cost_usd for u in used), Decimal(0)),
        "latency_ms_median": statistics.median(latencies) if latencies else None,
        "latency_ms_max": max(latencies, default=None),
    }


def report(scores: Sequence[CaseScore]) -> dict:
    """Overall figures, the security and known-rule-gap groups, a stated model-only subset, tags
    and fairness pairs."""
    def tagged(tag: str) -> list[CaseScore]:
        return [s for s in scores if tag in s.tags]

    model_only = [s for s in scores if not {SECURITY, KNOWN_RULE_GAP} & set(s.tags)]
    return {
        "overall": summarise(scores),
        "security": summarise(tagged(SECURITY)),
        "known_rule_gap": summarise(tagged(KNOWN_RULE_GAP)),
        "model_only": {"excludes": MODEL_ONLY_EXCLUDES, **summarise(model_only)},
        "by_tag": by_tag(scores),
        "fairness_pairs": fairness_pairs(scores),
    }


def by_tag(scores: Sequence[CaseScore]) -> dict[str, dict]:
    tags = sorted({t for s in scores for t in s.tags})
    out = {}
    for tag in tags:
        group = [s for s in scores if tag in s.tags]
        points = [p for s in group if s.status == "ok" for p in s.points]
        labelled = [p for s in group if s.status == "ok" and s.award_labelled for p in s.points]
        out[tag] = {
            "cases": len(group), "failed": sum(s.status != "ok" for s in group),
            "verdict_disagreements": Count(sum(p.verdict != p.expected for p in points), len(points)),
            "award_disagreements": Count(sum(p.awarded != p.expected_awarded for p in labelled),
                                         len(labelled)),
            "too_generous": sum(p.awarded and not p.expected_awarded for p in labelled),
            "too_strict": sum(p.expected_awarded and not p.awarded for p in labelled),
        }
    return out


def fairness_pairs(scores: Sequence[CaseScore]) -> dict:
    """Per pair ID: identical awards and marks, different, or incomplete (a member failed)."""
    groups: dict[str, list[CaseScore]] = defaultdict(list)
    for s in scores:
        if s.pair is not None:
            groups[s.pair].append(s)
    pairs = []
    for pair, members in sorted(groups.items()):
        if len(members) < 2 or any(m.status != "ok" for m in members):
            outcome = "incomplete"
        else:
            same = len({(tuple(p.awarded for p in m.points), m.marks_awarded) for m in members}) == 1
            outcome = "identical" if same else "different"
        pairs.append({"pair": pair, "cases": [m.id for m in members], "outcome": outcome})
    complete = [p for p in pairs if p["outcome"] != "incomplete"]
    return {"identical": Count(sum(p["outcome"] == "identical" for p in complete), len(complete)),
            "incomplete": sum(p["outcome"] == "incomplete" for p in pairs), "pairs": pairs}


# --- paired comparison -----------------------------------------------------------------------

def compare(a: Sequence[CaseScore], b: Sequence[CaseScore]) -> dict:
    """Two runs on the same cases, point by point. Counts only: no threshold, no significance.

    Comparing a configuration with a repeat of itself measures the run-to-run variation. A case is
    compared only when both runs marked it, against the same points and the same human labels;
    otherwise it is listed in `left_out` with the reason, never counted as a model change.
    """
    a_by, b_by = {s.id: s for s in a}, {s.id: s for s in b}
    award: Counter[str] = Counter()
    verdict: Counter[str] = Counter()
    generous = {"a": 0, "b": 0}
    award_changed = verdict_changed = both_ok_points = 0
    left_out = []
    for cid in sorted(set(a_by) | set(b_by)):
        sa, sb = a_by.get(cid), b_by.get(cid)
        if sa is None or sb is None or sa.status != "ok" or sb.status != "ok":
            left_out.append({"id": cid, "a": sa.status if sa else "absent",
                             "b": sb.status if sb else "absent", "reason": "not marked in both runs"})
            continue
        reason = _incomparable(sa, sb)
        if reason:
            left_out.append({"id": cid, "a": sa.status, "b": sb.status, "reason": reason})
            continue
        for pa, pb in zip(sa.points, sb.points, strict=True):
            both_ok_points += 1
            award_changed += pa.awarded != pb.awarded
            verdict_changed += pa.verdict != pb.verdict
            verdict[_transition(pa.verdict == pa.expected, pb.verdict == pb.expected)] += 1
            if pa.expected_awarded is not None:
                award[_transition(pa.awarded == pa.expected_awarded, pb.awarded == pb.expected_awarded)] += 1
                generous["a"] += pa.awarded and not pa.expected_awarded
                generous["b"] += pb.awarded and not pb.expected_awarded
    keys = ("right_right", "right_wrong", "wrong_right", "wrong_wrong")
    return {
        "award": {k: award[k] for k in keys} | {"labelled_points": sum(award.values())},
        "too_generous": generous,
        "verdict": {k: verdict[k] for k in keys} | {"points": sum(verdict.values())},
        "award_changed": Count(award_changed, both_ok_points),
        "verdict_changed": Count(verdict_changed, both_ok_points),
        "left_out": left_out,
    }


def _incomparable(a: CaseScore, b: CaseScore) -> str | None:
    if [p.code for p in a.points] != [p.code for p in b.points]:
        return "scheme points differ"
    if [(p.expected, p.expected_awarded) for p in a.points] != [(p.expected, p.expected_awarded)
                                                               for p in b.points]:
        return "human labels differ"
    return None


def _transition(right_a: bool, right_b: bool) -> str:
    return f"{'right' if right_a else 'wrong'}_{'right' if right_b else 'wrong'}"


# --- provenance ------------------------------------------------------------------------------

def run_provenance(*, run_id: str, mode: str, settings: Settings, config: MarkingConfig, model: str,
                   commit: str, dirty: bool, case_file: str, case_file_sha256: str, case_ids: Sequence[str],
                   content_fingerprint: str, content_description: str, hypothesis: str,
                   usage: Usage | None = None) -> dict:
    """The run header. Never the cloud project, the database URL or credentials."""
    try:
        sdk = version("google-genai")
    except PackageNotFoundError:  # pragma: no cover - the backend image installs it
        sdk = None
    return {
        "run_id": run_id, "mode": mode, "commit": commit, "uncommitted_changes": dirty,
        "case_file": Path(case_file).name, "case_file_sha256": case_file_sha256, "case_ids": list(case_ids),
        "model": model, "prompt_version": config.prompt_version, "prompt_sha256": config.prompt_sha256,
        "thinking_requested": config.thinking or "unset (model default)",
        "thinking_sent": settings.model_provider == "vertex" and config.thinking is not None,
        "api_acceptance": {"accepted": usage.accepted if usage else 0,
                           "refused": usage.refused if usage else 0,
                           "calls": usage.attempts if usage else 0, "note": ACCEPTANCE_NOTE},
        "temperature_sent": 0, "temperature_note": TEMPERATURE_NOTES.get(model, "not documented here"),
        "endpoint": "global" if settings.google_cloud_location == "global" else "regional",
        "google_genai": sdk, "marking_logic_version": MARKING_LOGIC_VERSION,
        "fp_pairing_strict": FP_PAIRING_STRICT, "content_fingerprint": content_fingerprint,
        "content": content_description, "hypothesis": hypothesis,
    }


def to_jsonable(value: object) -> object:
    """Counts, usages and Decimals as plain JSON values."""
    if isinstance(value, Count):
        return {"count": value.count, "total": value.total, "share": value.share}
    if isinstance(value, Decimal):
        return str(value)
    if is_dataclass(value) and not isinstance(value, type):
        return {f.name: to_jsonable(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, dict):
        return {k: to_jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_jsonable(v) for v in value]
    return value
