"""run_extraction and publish_problems: Section A extraction jobs and the draft they leave for review.

The model is replaced by a fake `extract(kind, number, pages)`, so these tests
check which requests are made and what is reused, not prompt wording. Design:
docs/plans/section-a-extraction.md.
"""

from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.core.db import Base, make_engine
from app.ingestion.draft import paper_warnings, publish_problems
from app.ingestion.extract_job import request_reextract, run_extraction
from app.ingestion.extraction import QuestionExtract, SchemeExtract
from app.llm import LlmError, LlmResult
from app.models import ExtractionRun, Paper, PaperPage, Question, SchemePoint, SubQuestion


def question_reply(number: int, *subs: dict, found: bool = True) -> dict:
    subs = subs or (sub("a", 2),)
    return {"found": found, "stem": f"Diagram {number} shows something.", "diagrams": [],
            "sub_questions": list(subs), "warnings": []}


def sub(label: str, marks: int | None) -> dict:
    return {"label": label, "prompt": f"Question part {label}.", "marks": marks, "task": "state",
            "answer_type": "text"}


def scheme_reply(*parts: dict, found: bool = True) -> dict:
    return {"found": found, "sub_questions": list(parts or (part("a", 2),)), "warnings": []}


def part(label: str, marks: int | None, n_points: int = 2) -> dict:
    points = [{"id": f"P{i}", "printed_text": f"Point {i}", "text": f"Point {i}", "alternatives": [],
               "mandatory_terms": [], "pair": None} for i in range(1, n_points + 1)]
    return {"label": label, "marks": marks, "scheme_kind": "sample",
            "rule": {"type": "any_n", "n": marks}, "points": points, "notes": []}


class FakeExtract:
    """Canned replies per (kind, question); an LlmError instance in `replies` is raised instead."""

    def __init__(self, replies: dict | None = None):
        self.replies = replies or {}
        self.calls: list[tuple[str, int, list[int]]] = []

    def __call__(self, kind: str, number: int, pages: list[int]) -> LlmResult:
        self.calls.append((kind, number, list(pages)))
        reply = self.replies.get((kind, number))
        if isinstance(reply, Exception):
            raise reply
        if reply is None:
            reply = question_reply(number) if kind == "question" else scheme_reply()
        schema = QuestionExtract if kind == "question" else SchemeExtract
        return LlmResult(data=schema.model_validate(reply), model="fake", input_tokens=0, output_tokens=0,
                         cost_usd=Decimal(0))


def full_map(**rows: dict) -> dict:
    """Question n on question page n + 1 and scheme page n, unless overridden ("q1": {...})."""
    page_map = {str(n): {"question_pages": [n + 1], "scheme_pages": [n]} for n in range(1, 9)}
    for key, row in rows.items():
        page_map[key.removeprefix("q")] = row
    return page_map


@pytest.fixture
def sessions(tmp_path):
    """A file database, so a retry can run in a fresh session like a real second job attempt."""
    engine = make_engine(f"sqlite:///{tmp_path / 'jobs.db'}")
    Base.metadata.create_all(engine)
    yield sessionmaker(bind=engine, expire_on_commit=False)
    engine.dispose()


def add_paper(sessions, page_map: dict, *, source: str = "Test", total_marks: int = 60) -> int:
    with sessions() as db:
        paper = Paper(source=source, year=2026, paper_code="4551/2", section="A", total_marks=total_marks,
                      question_pdf="q.pdf", scheme_pdf="s.pdf", status="needs_pages", page_map=page_map)
        db.add(paper)
        db.flush()
        for kind, count in (("question", 20), ("scheme", 12)):
            db.add_all(PaperPage(paper_id=paper.id, kind=kind, page_no=n, image_path=f"{kind}-{n}.png")
                       for n in range(1, count + 1))
        db.commit()
        return paper.id


def run(sessions, paper_id: int, extract: FakeExtract, **kwargs):
    with sessions() as db:
        return run_extraction(db, paper_id, extract, pause_seconds=0, **kwargs)


def test_a_two_page_question_is_sent_as_one_request_in_page_order(sessions):
    paper_id = add_paper(sessions, full_map(q1={"question_pages": [2, 3], "scheme_pages": [2]}))
    extract = FakeExtract()

    run(sessions, paper_id, extract)

    assert [c for c in extract.calls if c[:2] == ("question", 1)] == [("question", 1, [2, 3])]
    assert [c[:2] for c in extract.calls[:4]] == [("question", 1), ("scheme", 1),
                                                  ("question", 2), ("scheme", 2)]
    assert len(extract.calls) == 16


def test_a_failed_request_is_saved_and_only_it_runs_again_in_a_fresh_session(sessions):
    paper_id = add_paper(sessions, full_map())

    first = FakeExtract({("scheme", 6): LlmError("timeout")})
    outcome = run(sessions, paper_id, first)
    assert len(first.calls) == 16  # Q7 and Q8 still run after Q6's scheme fails
    assert outcome.failed == ["Q6 scheme: timeout"]
    assert outcome.progress == "7 of 8 questions extracted"
    assert paper_status(sessions, paper_id) == "failed"  # each run here is the job's last attempt

    retry = FakeExtract()
    outcome = run(sessions, paper_id, retry)  # a new session, like the job's next attempt
    assert retry.calls == [("scheme", 6, [6])]
    assert outcome.failed == []
    assert outcome.progress == "8 of 8 questions extracted"
    assert paper_status(sessions, paper_id) == "needs_check"


def paper_status(sessions, paper_id: int) -> str:
    with sessions() as db:
        return db.get_one(Paper, paper_id).status


def test_a_question_not_found_is_saved_not_counted_and_not_retried(sessions):
    paper_id = add_paper(sessions, full_map())

    outcome = run(sessions, paper_id, FakeExtract({("scheme", 3): scheme_reply(found=False)}))
    assert outcome.not_found == [3]
    assert outcome.progress == "7 of 8 questions extracted"
    assert paper_status(sessions, paper_id) == "needs_pages"  # the admin checks Q3's page selection

    again = FakeExtract()
    run(sessions, paper_id, again)
    assert again.calls == []  # the same pages would give the same answer
    assert paper_status(sessions, paper_id) == "needs_pages"


def set_row(sessions, paper_id: int, number: int, **row: list[int]) -> None:
    with sessions() as db:
        paper = db.get_one(Paper, paper_id)
        paper.page_map = {**paper.page_map, str(number): {**paper.page_map[str(number)], **row}}
        db.commit()


def test_a_changed_selection_re_extracts_only_that_request_even_on_a_shared_page(sessions):
    paper_id = add_paper(sessions, full_map(q1={"question_pages": [2], "scheme_pages": [2]},
                                            q2={"question_pages": [3], "scheme_pages": [2, 3]}))
    run(sessions, paper_id, FakeExtract())

    set_row(sessions, paper_id, 2, scheme_pages=[2, 3, 4])  # Q2's scheme continues on page 4
    again = FakeExtract()
    outcome = run(sessions, paper_id, again)
    assert again.calls == [("scheme", 2, [2, 3, 4])]  # Q2's question and Q1 (also on page 2) are reused
    assert outcome.progress == "8 of 8 questions extracted"


def draft(sessions, paper_id: int) -> list[tuple]:
    """(number, question pages, label, ref, marks, number of points) for every sub-question."""
    with sessions() as db:
        rows = db.execute(
            select(Question.number, Question.question_pages, SubQuestion.label, SubQuestion.ref,
                   SubQuestion.marks, func.count(SchemePoint.id))
            .join(SubQuestion, SubQuestion.question_id == Question.id)
            .outerjoin(SchemePoint, SchemePoint.sub_question_id == SubQuestion.id)
            .where(Question.paper_id == paper_id)
            .group_by(SubQuestion.id).order_by(Question.number, SubQuestion.position))
        return [tuple(r) for r in rows]


def test_a_complete_run_writes_the_draft_for_review(sessions):
    paper_id = add_paper(sessions, full_map(q1={"question_pages": [2, 3], "scheme_pages": [2]}))
    extract = FakeExtract({("question", 1): question_reply(1, sub("a", 2), sub("b", 1)),
                           ("scheme", 1): scheme_reply(part("(a)", 2), part("1(b)", 1, n_points=1))})

    run(sessions, paper_id, extract)

    assert paper_status(sessions, paper_id) == "needs_check"
    rows = draft(sessions, paper_id)
    assert rows[:3] == [(1, [2, 3], "a", "test26-1a", 2, 2), (1, [2, 3], "b", "test26-1b", 1, 1),
                        (2, [3], "a", "test26-2a", 2, 2)]
    assert [r[0] for r in rows] == [1, 1, 2, 3, 4, 5, 6, 7, 8]


def test_a_run_that_is_not_the_last_attempt_leaves_the_paper_extracting(sessions):
    paper_id = add_paper(sessions, full_map())
    run(sessions, paper_id, FakeExtract({("question", 4): LlmError("vertex_http_503")}), last_attempt=False)
    assert paper_status(sessions, paper_id) == "extracting"
    assert draft(sessions, paper_id) == []


def correct_marks(sessions, ref: str, marks: int) -> None:
    """What the admin's PATCH of a sub-question does to the draft."""
    with sessions() as db:
        db.scalars(select(SubQuestion).where(SubQuestion.ref == ref)).one().marks = marks
        db.commit()


def test_a_forced_re_extract_rewrites_only_that_question_and_resumes_like_any_other_run(sessions):
    paper_id = add_paper(sessions, full_map())
    run(sessions, paper_id, FakeExtract())
    correct_marks(sessions, "test26-1a", 5)
    correct_marks(sessions, "test26-2a", 7)

    with sessions() as db:  # the extract endpoint, when the admin confirms "re-extract Question 2"
        request_reextract(db, paper_id, [2])
        db.commit()
    first = FakeExtract({("scheme", 2): LlmError("timeout")})
    run(sessions, paper_id, first, last_attempt=False)
    assert first.calls == [("question", 2, [3]), ("scheme", 2, [2])]

    retry = FakeExtract()
    run(sessions, paper_id, retry)  # the job's next attempt
    assert retry.calls == [("scheme", 2, [2])]  # Q2's question result from the first attempt is reused
    marks = {r[3]: r[4] for r in draft(sessions, paper_id)}
    assert (marks["test26-1a"], marks["test26-2a"]) == (5, 2)  # Q1's correction kept; Q2 rebuilt


def test_a_question_re_extracted_in_an_earlier_attempt_is_still_rebuilt(sessions):
    paper_id = add_paper(sessions, full_map())
    run(sessions, paper_id, FakeExtract())
    correct_marks(sessions, "test26-3a", 9)

    set_row(sessions, paper_id, 3, question_pages=[4, 5])
    set_row(sessions, paper_id, 6, scheme_pages=[6, 7])
    run(sessions, paper_id, FakeExtract({("scheme", 6): LlmError("timeout")}), last_attempt=False)
    retry = FakeExtract()
    run(sessions, paper_id, retry)
    assert retry.calls == [("scheme", 6, [6, 7])]  # Q3 was re-extracted in the attempt before

    rows = {r[3]: r for r in draft(sessions, paper_id)}
    assert rows["test26-3a"][1] == [4, 5] and rows["test26-3a"][4] == 2


def test_an_incomplete_page_map_is_refused_before_any_request(sessions):
    paper_id = add_paper(sessions, full_map(q5={"question_pages": [6], "scheme_pages": []}))
    extract = FakeExtract()
    with pytest.raises(ValueError, match="questions 5"):
        run(sessions, paper_id, extract)
    assert extract.calls == []


def test_the_real_gateway_can_log_usage_to_the_same_sqlite_file_during_a_run(sessions):
    """Regression: the job must not hold a write transaction while the gateway logs its call."""
    from app.core.config import Settings
    from app.ingestion.extraction import extract_question
    from app.llm import LlmGateway
    from app.models import LlmCall

    paper_id = add_paper(sessions, full_map())
    run(sessions, paper_id, FakeExtract())  # a draft exists, so the next run deletes rows first
    with sessions() as db:
        request_reextract(db, paper_id, [1, 2])
        db.commit()
    gateway = LlmGateway(Settings(model_provider="mock"), sessions)

    def extract(kind, number, pages):
        reply = question_reply(number) if kind == "question" else scheme_reply()
        return extract_question(gateway, kind, number, [b"png"] * len(pages), mock_response=reply)

    outcome = run(sessions, paper_id, extract)
    assert outcome.failed == [] and outcome.progress == "8 of 8 questions extracted"
    with sessions() as db:
        assert db.scalar(select(func.count()).select_from(LlmCall)) == 4


def test_a_scheme_with_repeated_point_ids_fails_alone_and_is_asked_again(sessions):
    paper_id = add_paper(sessions, full_map())
    twice = {**part("a", 2), "points": [part("a", 2)["points"][0]] * 2}  # two P1s

    outcome = run(sessions, paper_id, FakeExtract({("scheme", 4): scheme_reply(twice)}))
    assert outcome.failed == ["Q4 scheme: duplicate point ids in a: P1"]
    assert outcome.progress == "7 of 8 questions extracted"  # the other 15 results are kept

    retry = FakeExtract()
    outcome = run(sessions, paper_id, retry)
    assert retry.calls == [("scheme", 4, [4])]
    assert paper_status(sessions, paper_id) == "needs_check"


@pytest.mark.parametrize("status", ["published", "unpublished"])
def test_published_and_unpublished_papers_are_never_extracted_again(sessions, status):
    paper_id = add_paper(sessions, full_map())
    run(sessions, paper_id, FakeExtract())
    with sessions() as db:
        db.get_one(Paper, paper_id).status = status
        db.commit()
    before = draft(sessions, paper_id)

    extract = FakeExtract()
    with pytest.raises(ValueError, match=status):
        run(sessions, paper_id, extract)
    with sessions() as db, pytest.raises(ValueError, match=status):
        request_reextract(db, paper_id, [2])

    assert extract.calls == []
    assert paper_status(sessions, paper_id) == status
    assert draft(sessions, paper_id) == before
    with sessions() as db:
        assert db.scalar(select(func.count()).select_from(ExtractionRun)) == 16


def test_two_papers_deriving_the_same_ref_prefix_are_refused_before_any_request(sessions):
    first = add_paper(sessions, full_map(), source="Kuala Lumpur")
    run(sessions, first, FakeExtract())
    second = add_paper(sessions, full_map(), source="Kuala Langat")  # also "kl26"

    extract = FakeExtract()
    with pytest.raises(ValueError, match="kl26"):
        run(sessions, second, extract)
    assert extract.calls == []


def test_section_a_marks_that_differ_from_the_paper_total_are_a_review_warning(sessions):
    paper_id = add_paper(sessions, full_map(), total_marks=60)
    run(sessions, paper_id, FakeExtract())  # eight questions of 2 marks each

    with sessions() as db:
        assert paper_warnings(db, paper_id) == [
            "Section A marks add up to 16, not 60: check for missing or extra parts"]
        assert publish_problems(db, paper_id) == []  # a warning, not a block
        db.get_one(Paper, paper_id).total_marks = 16
        db.commit()
        assert paper_warnings(db, paper_id) == []


# --- publishing the draft ------------------------------------------------------------------------

def sub_question(db, ref: str) -> SubQuestion:
    return db.scalars(select(SubQuestion).where(SubQuestion.ref == ref)).one()


def test_blank_marks_and_missing_points_block_publishing_until_corrected(sessions):
    paper_id = add_paper(sessions, full_map())
    run(sessions, paper_id, FakeExtract({
        ("question", 2): question_reply(2, sub("a", None), sub("b", 2)),
        ("scheme", 2): scheme_reply({**part("a", None), "rule": {"type": "all", "n": None}},
                                    {**part("b", 2), "points": [], "rule": {"type": "all", "n": None}}),
    }))

    with sessions() as db:
        problems = publish_problems(db, paper_id)
    assert any("2a" in p and "marks" in p for p in problems)
    assert any("2b" in p and "point" in p for p in problems)

    with sessions() as db:  # the reviewer fills in the mark and adds the missing point
        sub_question(db, "test26-2a").marks = 2
        db.add(SchemePoint(sub_question_id=sub_question(db, "test26-2b").id, code="P1", position=1,
                           text="From the scan", alternatives=[], mandatory_terms=[]))
        db.commit()
        assert publish_problems(db, paper_id) == []
