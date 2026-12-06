"""The extraction draft in the paper tables: written after a complete run, checked before publishing.

docs/plans/section-a-extraction.md ("Writing the draft", "Review and publishing").
"""

import re

from pydantic import ValidationError
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.ingestion.trial_paper import TrialPaper, sub_question_ref
from app.models import Paper, Question, SchemePoint, SubQuestion


def ref_prefix(source: str, year: int) -> str:
    """Stable start of every sub-question ref: "Kuala Lumpur" 2026 → "kl26", "Kedah" 2025 → "keda25"."""
    words = re.findall(r"[a-z]+", source.lower())
    letters = "".join(w[0] for w in words) if len(words) > 1 else "".join(words)[:4]
    return f"{letters[:6]}{year % 100:02d}"


SECTION_A_TOTAL = 60


class Refused(ValueError):
    """Extraction can't run on this paper as it is; `code` is short and safe for a job record."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def check_ref_prefix(db: Session, paper: Paper) -> None:
    """Refuse a paper whose derived ref prefix another paper already uses (e.g. two "kl26")."""
    prefix = ref_prefix(paper.source, paper.year)
    for other in db.scalars(select(Paper).where(Paper.id != paper.id)):
        if ref_prefix(other.source, other.year) == prefix:
            raise Refused("ref_prefix_clash",
                          f"ref prefix {prefix!r} is also derived for paper {other.id} "
                          f"({other.source} {other.year}); rename one source before extracting")
    clash = db.scalar(select(SubQuestion.ref).join(Question, Question.id == SubQuestion.question_id)
                      .where(Question.paper_id != paper.id, SubQuestion.ref.startswith(f"{prefix}-"))
                      .limit(1))
    if clash:
        raise Refused("ref_prefix_clash", f"ref prefix {prefix!r} is already used by another paper ({clash})")


def paper_warnings(db: Session, paper_id: int) -> list[str]:
    """Review warnings about the paper as a whole; they don't block publishing."""
    paper = db.get_one(Paper, paper_id)
    expected = paper.total_marks or SECTION_A_TOTAL
    total = db.scalar(select(func.sum(SubQuestion.marks))
                      .join(Question, Question.id == SubQuestion.question_id)
                      .where(Question.paper_id == paper_id)) or 0
    if total != expected:
        return [f"Section A marks add up to {total}, not {expected}: check for missing or extra parts"]
    return []


def delete_draft(db: Session, paper_id: int, numbers: list[int]) -> None:
    """Remove these questions' draft rows (questions, sub-questions, points)."""
    old = select(Question.id).where(Question.paper_id == paper_id, Question.number.in_(numbers))
    old_subs = select(SubQuestion.id).where(SubQuestion.question_id.in_(old))
    db.execute(delete(SchemePoint).where(SchemePoint.sub_question_id.in_(old_subs)))
    db.execute(delete(SubQuestion).where(SubQuestion.question_id.in_(old)))
    db.execute(delete(Question).where(Question.paper_id == paper_id, Question.number.in_(numbers)))


def write_draft(db: Session, paper: Paper, questions: list[dict]) -> None:
    """Write the assembled questions, replacing any draft rows they already have."""
    prefix = ref_prefix(paper.source, paper.year)
    delete_draft(db, paper.id, [q["number"] for q in questions])
    for q in questions:
        question = Question(paper_id=paper.id, number=q["number"], stem=q["stem"],
                            diagram_description=q["diagram_description"],
                            question_pages=q["pages"]["question"], scheme_pages=q["pages"]["scheme"])
        db.add(question)
        db.flush()
        for position, sub in enumerate(q["sub_questions"], start=1):
            row = SubQuestion(question_id=question.id,
                              ref=sub_question_ref(prefix, q["number"], sub["label"]),
                              label=sub["label"], position=position, prompt=sub["prompt"], marks=sub["marks"],
                              task=sub["task"], answer_type=sub["answer_type"],
                              scheme_kind=sub["scheme_kind"],
                              rule_type=sub["rule"]["type"], rule_n=sub["rule"].get("n"), notes=sub["notes"],
                              extraction_warnings=sub["extraction_warnings"])
            db.add(row)
            db.flush()
            db.add_all(SchemePoint(sub_question_id=row.id, code=p["id"], position=n, text=p["text"],
                                   alternatives=p["alternatives"], mandatory_terms=p["mandatory_terms"],
                                   pair=p["pair"])
                       for n, p in enumerate(sub["points"], start=1))
    db.flush()


def draft_document(db: Session, paper: Paper) -> tuple[dict, dict[tuple[int, int], str]]:
    """The paper's draft rows in the trial-paper format, and where each sub-question is ("2a")."""
    questions = list(db.scalars(select(Question).where(Question.paper_id == paper.id)
                                .order_by(Question.number)))
    doc_questions, where = [], {}
    for qi, question in enumerate(questions):
        subs = list(db.scalars(select(SubQuestion).where(SubQuestion.question_id == question.id)
                               .order_by(SubQuestion.position)))
        doc_subs = []
        for si, sub in enumerate(subs):
            where[(qi, si)] = f"{question.number}{sub.label}"
            points = db.scalars(select(SchemePoint).where(SchemePoint.sub_question_id == sub.id)
                                .order_by(SchemePoint.position))
            doc_subs.append({
                "label": sub.label, "prompt": sub.prompt, "marks": sub.marks, "task": sub.task,
                "answer_type": sub.answer_type, "topic": None, "scheme_kind": sub.scheme_kind,
                "rule": {"type": sub.rule_type, **({"n": sub.rule_n} if sub.rule_type == "any_n" else {})},
                "points": [{"id": p.code, "text": p.text, "alternatives": p.alternatives,
                            "mandatory_terms": p.mandatory_terms, "pair": p.pair} for p in points],
                "notes": sub.notes, "extraction_warnings": sub.extraction_warnings})
        doc_questions.append({"number": question.number, "stem": question.stem,
                              "diagram_description": question.diagram_description,
                              "pages": {"question": question.question_pages, "scheme": question.scheme_pages},
                              "sub_questions": doc_subs})
    doc = {"paper": {"source": paper.source, "year": paper.year, "paper_code": paper.paper_code,
                     "section": paper.section, "total_marks": paper.total_marks,
                     "question_pdf": paper.question_pdf, "scheme_pdf": paper.scheme_pdf,
                     "ref_prefix": ref_prefix(paper.source, paper.year)},
           "questions": doc_questions}
    return doc, where


def publish_problems(db: Session, paper_id: int) -> list[str]:
    """What still stops the draft from being published, e.g. "2a: marks: ..."; empty when it can be.

    The paper's rows are checked against the trial-paper format, which needs
    every mark filled in, at least one point per sub-question, valid point ids
    and caps that fit, plus all eight Section A questions.
    """
    paper = db.get_one(Paper, paper_id)
    doc, where = draft_document(db, paper)
    numbers = [q["number"] for q in doc["questions"]]
    problems = [f"question {n}: not extracted" for n in range(1, 9) if n not in numbers]
    try:
        TrialPaper.model_validate(doc)
    except ValidationError as exc:
        for error in exc.errors():
            loc = error["loc"]
            if loc[:1] == ("questions",) and len(loc) >= 4 and loc[2] == "sub_questions":
                place, field = where.get((loc[1], loc[3]), "?"), ".".join(str(x) for x in loc[4:]) or "scheme"
            elif loc[:1] == ("questions",) and len(loc) >= 2:
                place, field = f"question {numbers[loc[1]]}", ".".join(str(x) for x in loc[2:])
            else:
                place, field = "paper", ".".join(str(x) for x in loc)
            problems.append(f"{place}: {field}: {error['msg']}")
    return problems
