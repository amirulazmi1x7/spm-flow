"""Merge extracted pages into one trial-paper document, and flag what could change a mark.

Pure code, no model calls. Input: the paper's details and the extracted
question and scheme pages (in page order). Output: a draft in the
trial-paper format plus warnings for the admin, who reviews the draft page
by page before publishing.

The checks target errors that change a student's mark:
- a scheme that matches no sub-question, or a sub-question with no scheme;
- marks that differ between the question paper and the scheme;
- a cap ("any n") that doesn't fit the marks or the number of points;
- gaps in point numbers (a point may be missing);
- alternatives or mandatory terms that are not in the point's printed text
  (removed, with a warning: an invented alternative could award a mark);
- every mandatory term, because a wrong one takes marks away (kept, to be
  confirmed on the scan).
Captions, corrections and wording problems are left to the reviewer.
"""

import re
from dataclasses import dataclass, field

from pydantic import ValidationError

from app.ingestion.extraction import QuestionPage, SchemePage, SchemePagePoint, SchemePageSubQuestion
from app.ingestion.trial_paper import POINT_CODE, TrialPaper

LABEL = re.compile(r"^\(?([a-h])\)?\s*(?:\(?([ivx]+)\)?)?$")
ROMAN_ONLY = re.compile(r"^\(?[ivx]+\)?$")
WORD = re.compile(r"[a-z0-9]+")


@dataclass
class Draft:
    doc: dict  # the trial-paper format; may still fail validation (see `errors`)
    warnings: list[str] = field(default_factory=list)  # paper-level, for the review screen
    errors: list[str] = field(default_factory=list)  # trial-paper validation errors still to fix


# --- small helpers ------------------------------------------------------------------------------

def normalize_label(raw: str, question_number: int) -> tuple[str, str | None]:
    """'3(a)(i)', '(a)(i)', 'a (i)' → 'a(i)'. Returns (label, warning or None).

    A label with no letter (e.g. '(ii)' at the top of a page) cannot be placed
    safely; it is kept as printed, with a warning.
    """
    text = raw.strip().lower().replace(" ", "")
    number = re.match(r"^(\d+)", text)
    warning = None
    if number:
        text = text[number.end():]
        if int(number.group(1)) != question_number:
            warning = f"label {raw!r} names question {number.group(1)}, not {question_number}"
    if ROMAN_ONLY.match(text):
        return raw.strip(), f"label {raw!r} has no letter; check which part it belongs to"
    match = LABEL.match(text)
    if match is None:
        return raw.strip(), f"label {raw!r} is not in the a / a(i) form"
    letter, roman = match.groups()
    return (f"{letter}({roman})" if roman else letter), warning


def _words(text: str) -> set[str]:
    return set(WORD.findall(text.lower()))


def _printed(term: str, printed_words: set[str]) -> bool:
    """Every word of 3+ letters in `term` is in the point's printed text.

    Short words ("of", "a") are ignored, unless the term has nothing longer
    (symbols such as "Fe", "O2", "pH"), when all of its words must be printed.
    """
    words = _words(term)
    long_words = {w for w in words if len(w) >= 3}
    return bool(words) and (long_words or words) <= printed_words


def _points(raw_points: list[SchemePagePoint], where: str) -> tuple[list[dict], dict[str, str], list[str]]:
    """Normalize ids; keep only printed alternatives and mandatory terms.

    Returns (points, id map, warnings).
    """
    warnings: list[str] = []
    taken = {p.id for p in raw_points if re.match(POINT_CODE, p.id)}
    renamed: dict[str, str] = {}
    next_number = 1
    points = []
    for p in raw_points:
        code, text = p.id, p.text
        if not re.match(POINT_CODE, code):
            while f"P{next_number}" in taken:
                next_number += 1
            code = f"P{next_number}"
            taken.add(code)
            renamed[p.id] = code
            text = f"{p.id}: {p.text}"
            warnings.append(f"{where}: point {p.id!r} renamed {code}")
        printed_words = _words(p.printed_text)
        alternatives = []
        for alt in p.alternatives:
            if _printed(alt, printed_words):
                alternatives.append(alt)
            else:
                warnings.append(f"{where} {code}: removed alternative {alt!r} (not in the printed text)")
        mandatory = []
        for term in p.mandatory_terms:
            if _printed(term, printed_words):
                mandatory.append(term)
                warnings.append(f"{where} {code}: mandatory term {term!r}: confirm it is marked on the scan")
            else:
                warnings.append(f"{where} {code}: removed mandatory term {term!r} (not in the printed text)")
        points.append({"id": code, "text": text, "alternatives": alternatives,
                       "mandatory_terms": mandatory, "pair": p.pair})
    for point in points:
        if point["pair"] in renamed:
            point["pair"] = renamed[point["pair"]]
    return points, renamed, warnings


def _gaps(points: list[dict], where: str) -> list[str]:
    numbers: dict[str, list[int]] = {}
    for p in points:
        match = re.match(r"^([A-Z]+)(\d+)$", p["id"])
        if match:
            numbers.setdefault(match.group(1), []).append(int(match.group(2)))
    warnings = []
    for prefix, found in numbers.items():
        missing = sorted(set(range(1, max(found) + 1)) - set(found))
        if missing:
            warnings.append(f"{where}: {', '.join(f'{prefix}{n}' for n in missing)} missing; "
                            "check the scan for a skipped point")
    return warnings


# --- assembly -------------------------------------------------------------------------------------

def _merge_schemes(scheme_pages: list[tuple[int, SchemePage]], warnings: list[str]) -> tuple[dict, dict]:
    """Scheme parts keyed by (question, label); a part continued on the next page is joined up."""
    parts: dict[tuple[int, str], dict] = {}
    pages_by_question: dict[int, list[int]] = {}
    for page_no, page in scheme_pages:
        for part in page.sub_questions:
            label, problem = normalize_label(part.label, part.question_number)
            where = f"scheme p{page_no} {part.question_number}{label}"
            if problem:
                warnings.append(f"{where}: {problem}")
            pages_by_question.setdefault(part.question_number, [])
            if page_no not in pages_by_question[part.question_number]:
                pages_by_question[part.question_number].append(page_no)
            key = (part.question_number, label)
            if key in parts:
                if not part.continues_from_previous_page:
                    warnings.append(f"{where}: appears twice in the scheme; parts were joined")
                _join(parts[key], part)
            else:
                parts[key] = {"raw": part, "points": list(part.points), "notes": list(part.notes),
                              "marks": part.marks, "where": where}
    return parts, pages_by_question


def _join(existing: dict, more: SchemePageSubQuestion) -> None:
    existing["points"].extend(more.points)
    existing["notes"].extend(more.notes)
    if existing["marks"] is None:
        existing["marks"] = more.marks


def assemble(paper: dict, question_pages: list[tuple[int, QuestionPage]],
             scheme_pages: list[tuple[int, SchemePage]]) -> Draft:
    """Build the draft. `paper` holds the trial-paper `paper` fields (source, year, ref_prefix, …)."""
    warnings: list[str] = []
    questions: dict[int, dict] = {}
    for page_no, page in question_pages:
        for q in page.questions:
            question = questions.get(q.number)
            if question is None:
                if q.continues_from_previous_page:
                    warnings.append(f"question p{page_no}: question {q.number} continues a page that "
                                    "was not extracted")
                question = questions[q.number] = {"number": q.number, "pages": {"question": [], "scheme": []},
                                                  "stem": "", "diagrams": [], "parts": {}}
            if page_no not in question["pages"]["question"]:
                question["pages"]["question"].append(page_no)
            if q.stem and q.stem not in question["stem"]:
                question["stem"] = f"{question['stem']}\n\n{q.stem}".strip()
            question["diagrams"].extend(q.diagrams)
            for sub in q.sub_questions:
                label, problem = normalize_label(sub.label, q.number)
                if problem:
                    warnings.append(f"question p{page_no} {q.number}{label}: {problem}")
                if label in question["parts"]:
                    warnings.append(f"question p{page_no} {q.number}{label}: appears twice; "
                                    "the first was kept")
                    continue
                question["parts"][label] = sub

    schemes, scheme_page_numbers = _merge_schemes(scheme_pages, warnings)
    matched: set[tuple[int, str]] = set()
    out_questions = []
    for number in sorted(questions):
        question = questions[number]
        question["pages"]["scheme"] = scheme_page_numbers.get(number, [])
        sub_questions = []
        for label, sub in question["parts"].items():
            where = f"{number}{label}"
            scheme = schemes.get((number, label))
            entry = {"label": label, "prompt": sub.prompt, "marks": sub.marks, "task": sub.task,
                     "answer_type": sub.answer_type, "topic": None, "scheme_kind": "exact",
                     "rule": {"type": "all"}, "points": [], "notes": [], "extraction_warnings": []}
            own = entry["extraction_warnings"]
            if scheme is None:
                own.append("no scheme found for this part")
                warnings.append(f"{where}: no scheme found")
                sub_questions.append(entry)
                continue
            matched.add((number, label))
            raw = scheme["raw"]
            points, renamed, point_warnings = _points(scheme["points"], where)
            own.extend(point_warnings)
            own.extend(_gaps(points, where))
            marks = sub.marks
            if marks is None:
                marks = scheme["marks"]
            elif scheme["marks"] is not None and scheme["marks"] != sub.marks:
                own.append(f"marks differ: question paper {sub.marks}, scheme {scheme['marks']}")
            if marks is None:
                own.append("marks not found on the question paper or the scheme")
            rule = {"type": raw.rule.type}
            if raw.rule.type == "any_n":
                rule["n"] = raw.rule.n
                if raw.rule.n is None:
                    own.append("'any n' without n")
                elif raw.rule.n > len(points):
                    own.append(f"any {raw.rule.n} of only {len(points)} points: a point may be missing")
                elif marks is not None and raw.rule.n != marks:
                    own.append(f"cap is any {raw.rule.n}, but the part is worth {marks} marks")
            elif marks is not None and len(points) > marks and raw.scheme_kind != "f_plus_p":
                own.append(f"{len(points)} points for {marks} marks with no cap: is it 'any {marks}'?")
            if raw.scheme_kind == "f_plus_p" and not any(p["pair"] for p in points):
                own.append("F + P scheme, but no explanation is paired with a fact")
            entry.update(marks=marks, scheme_kind=raw.scheme_kind, rule=rule, points=points,
                         notes=[{"kind": n.kind, "text": n.text,
                                 "point_id": renamed.get(n.point_id, n.point_id)} for n in scheme["notes"]])
            sub_questions.append(entry)
        out_questions.append({"number": number, "pages": question["pages"], "stem": question["stem"],
                              "diagram_description": "\n".join(question["diagrams"]) or None,
                              "sub_questions": sub_questions})

    for key in schemes.keys() - matched:
        warnings.append(f"{schemes[key]['where']}: matches no sub-question on the question paper")

    doc = {"paper": paper, "questions": out_questions}
    errors = []
    try:
        TrialPaper.model_validate(doc)
    except ValidationError as exc:
        errors = [f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()]
    return Draft(doc=doc, warnings=warnings, errors=errors)
