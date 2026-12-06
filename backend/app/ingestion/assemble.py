"""Join one Section A question's extracted text and scheme, and flag what could change a mark.

Pure code, no model calls (docs/plans/section-a-extraction.md, "Assembly").
Input: the question request's result, the scheme request's result, and the
question's row of the page map. Output: one question in the trial-paper
format, with `extraction_warnings` on its sub-questions for the reviewer.

The checks target errors that change a student's mark:
- a scheme part that matches no sub-question (including a label that names
  another question, e.g. from a shared scheme page), or a sub-question with
  no scheme;
- marks that differ between the question paper and the scheme, or that are
  missing (left blank: publishing requires them);
- a cap ("any n") that doesn't fit the marks or the number of points;
- gaps in point numbers (a point may be missing);
- alternatives or mandatory terms that are not in the point's printed text
  (removed, with a warning: an invented alternative could award a mark);
- every mandatory term, because a wrong one takes marks away (kept, to be
  confirmed on the scan).
Warnings about the question as a whole go on its first sub-question.
"""

import re

from app.ingestion.extraction import QuestionExtract, SchemeExtract, SchemePagePoint, SchemePart
from app.ingestion.trial_paper import POINT_CODE

LABEL = re.compile(r"^\(?([a-h])\)?\s*(?:\(?([ivx]+)\)?)?$")
ROMAN_ONLY = re.compile(r"^\(?[ivx]+\)?$")
WORD = re.compile(r"[a-z0-9]+")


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
                       "mandatory_terms": mandatory, "pair": p.pair,
                       "printed_text": p.printed_text})  # shown in review; not stored in the tables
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


def duplicate_point_ids(scheme: SchemeExtract) -> str | None:
    """'duplicate point ids in a: P1' when a part repeats a printed id; None when there are none.

    Ids that are not P1, F1, … are renamed in order, so only printed codes can clash.
    """
    for part in scheme.sub_questions:
        codes = [p.id for p in part.points if re.match(POINT_CODE, p.id)]
        repeated = sorted({c for c in codes if codes.count(c) > 1})
        if repeated:
            return f"duplicate point ids in {part.label}: {', '.join(repeated)}"
    return None


# --- assembly -------------------------------------------------------------------------------------

def _checks(entry: dict, scheme_marks: int | None, rule_type: str, n: int | None, kind: str) -> list[str]:
    own = []
    marks, points = entry["marks"], entry["points"]
    if marks is None:
        marks = entry["marks"] = scheme_marks
    elif scheme_marks is not None and scheme_marks != marks:
        own.append(f"marks differ: question paper {marks}, scheme {scheme_marks}")
    if marks is None:
        own.append("marks not found on the question paper or the scheme")
    if rule_type == "any_n":
        if n is None:
            own.append("'any n' without n")
        elif n > len(points):
            own.append(f"any {n} of only {len(points)} points: a point may be missing")
        elif marks is not None and n != marks:
            own.append(f"cap is any {n}, but the part is worth {marks} marks")
    elif marks is not None and len(points) > marks and kind != "f_plus_p":
        own.append(f"{len(points)} points for {marks} marks with no cap: is it 'any {marks}'?")
    if kind == "f_plus_p" and not any(p["pair"] for p in points):
        own.append("F + P scheme, but no explanation is paired with a fact")
    return own


def _scheme_parts(number: int, scheme: SchemeExtract, question_labels: list[str]
                  ) -> tuple[dict[str, SchemePart], dict[str, str], list[str]]:
    """The scheme's parts by normalized label, with warnings for the question and for labels placed by rule.

    A label printed without a letter ("(ii)" under "(b)(i)") takes the letter of
    the part printed before it, only if that gives a question part that no
    scheme part names with its letter. Otherwise it stays unmatched.
    Returns (parts, warning per placed label, general warnings).
    """
    labelled = [(part, *normalize_label(part.label, number)) for part in scheme.sub_questions]
    explicit = {label for _, label, problem in labelled if problem is None}
    parts: dict[str, SchemePart] = {}
    placed: dict[str, str] = {}
    general: list[str] = []
    before = None  # the label of the part printed before, once it has a letter
    for part, label, problem in labelled:
        if problem and ROMAN_ONLY.match(label):
            guess = f"{before[0]}({re.sub(r'[()]', '', label).lower()})" if before else None
            if guess in question_labels and guess not in explicit and guess not in parts:
                parts[guess] = part
                placed[guess] = (f"scheme label {part.label!r} has no letter; matched to {guess}, "
                                 f"the part after {before}: check the scan")
                before = guess
                continue
        if problem:
            general.append(f"scheme {part.label}: {problem}")
        if problem and "names question" in problem:
            general.append(f"scheme {part.label}: matches no sub-question of question {number}")
            continue
        if label in parts:
            general.append(f"scheme {label}: appears twice; the first was kept")
            continue
        parts[label] = part
        if LABEL.match(label):
            before = label
    return parts, placed, general


def _lone_match(label: str, question_labels: list[str], scheme_labels: set[str],
                parts: dict[str, SchemePart]) -> str | None:
    """The scheme label for question part `label` when, after exact matches, its letter has one
    unmatched part on each side, one of them the bare letter.

    E.g. question "a" (answer lines i and ii) and scheme "a(i)"; or question
    a(i)–a(iii) and scheme "a", a(ii), a(iii) (a(i) printed as "(a)"). Two or
    more unmatched parts with the letter on either side means no match.
    """
    letter = label[:1]
    left_q = [q for q in question_labels if q[:1] == letter and q not in scheme_labels]
    left_s = [s for s in parts if s[:1] == letter and LABEL.match(s) and s not in question_labels]
    if not LABEL.match(label) or left_q != [label] or len(left_s) != 1:
        return None
    return left_s[0] if ("(" in left_s[0]) != ("(" in label) else None


def assemble_question(number: int, question: QuestionExtract, scheme: SchemeExtract, pages: dict) -> dict:
    """One question in the trial-paper format; `pages` is its page-map row."""
    question_labels = [normalize_label(sub.label, number)[0] for sub in question.sub_questions]
    parts, placed, general = _scheme_parts(number, scheme, question_labels)
    scheme_labels = set(parts)

    sub_questions = []
    for sub in question.sub_questions:
        label, problem = normalize_label(sub.label, number)
        if problem:
            general.append(f"question {sub.label}: {problem}")
        if any(s["label"] == label for s in sub_questions):
            general.append(f"question {label}: appears twice; the first was kept")
            continue
        entry = {"label": label, "prompt": sub.prompt, "marks": sub.marks, "task": sub.task,
                 "answer_type": sub.answer_type, "topic": None, "scheme_kind": "exact",
                 "rule": {"type": "all"}, "points": [], "notes": [], "extraction_warnings": []}
        sub_questions.append(entry)
        part = parts.pop(label, None)
        if part is not None and label in placed:
            entry["extraction_warnings"].append(placed[label])
        if part is None and (lone := _lone_match(label, question_labels, scheme_labels, parts)):
            part = parts.pop(lone)
            entry["extraction_warnings"].append(
                f"scheme part {lone} matched to {label}, the only unmatched part ({label[0]}) "
                "on either side: check the scan")
        if part is None:
            entry["extraction_warnings"].append("no scheme found for this part")
            if entry["marks"] is None:
                entry["extraction_warnings"].append("marks not found on the question paper or the scheme")
            continue
        points, renamed, point_warnings = _points(part.points, label)
        entry.update(points=points, scheme_kind=part.scheme_kind,
                     rule={"type": part.rule.type,
                           **({"n": part.rule.n} if part.rule.type == "any_n" else {})},
                     notes=[{"kind": n.kind, "text": n.text, "point_id": renamed.get(n.point_id, n.point_id)}
                            for n in part.notes])
        entry["extraction_warnings"] += point_warnings + _gaps(points, label)
        entry["extraction_warnings"] += _checks(entry, part.marks, part.rule.type, part.rule.n,
                                                part.scheme_kind)

    for label in parts:
        general.append(f"scheme {label}: matches no sub-question of question {number}")
    general += [f"question paper: {w}" for w in question.warnings] + [f"scheme: {w}" for w in scheme.warnings]
    if sub_questions:
        sub_questions[0]["extraction_warnings"][:0] = general
    return {"number": number, "pages": {"question": pages["question_pages"], "scheme": pages["scheme_pages"]},
            "stem": question.stem, "diagram_description": "\n".join(question.diagrams) or None,
            "sub_questions": sub_questions}


# --- repair candidates (reported only; see docs/plans/section-a-extraction.md) ----------------------

def _same(text: str) -> str:
    """Words and symbols in order, case kept: "TB" and "tb" are different genotypes."""
    return " ".join(re.findall(r"[A-Za-z0-9]+", text))


def repair_candidates(question: dict) -> list[str]:
    """Parts whose fix would mean re-reading the scan and retyping points, e.g. "7a(iii): ...".

    Counted to decide whether a targeted repair request is worth building:
    - identical answers with identical alternatives in one sub-question (shared
      printed wording alone is fine: one printed list can give one point per answer);
    - rule 'all' with more points than marks, and no pairs to group them;
    - rule 'any n' with fewer than n points.
    A part with no scheme is not one: the reviewer checks the page selection first.
    `question` is in the trial-paper format (assembled, or read back from the draft).
    """
    found = []
    for sub in question["sub_questions"]:
        where = f"{question['number']}{sub['label']}"
        points, rule, marks = sub["points"], sub["rule"], sub["marks"]
        if not points:
            continue
        seen: dict[tuple, list[str]] = {}
        for p in points:
            key = (_same(p["text"]), tuple(sorted(_same(a) for a in p["alternatives"])))
            seen.setdefault(key, []).append(p["id"])
        for ids in seen.values():
            if len(ids) > 1:
                found.append(f"{where}: identical answers in {', '.join(ids)} (same text and alternatives)")
        grouped = any(p["pair"] for p in points)
        if rule["type"] == "all" and marks is not None and len(points) > marks and not grouped:
            found.append(f"{where}: rule 'all' with {len(points)} points for {marks} marks, "
                         "and no pairs to group them")
        if rule["type"] == "any_n" and rule.get("n") and rule["n"] > len(points):
            found.append(f"{where}: rule 'any {rule['n']}' with only {len(points)} points")
    return found
