"""assemble(): pages → one trial-paper draft, with warnings for anything that can change a mark.

Synthetic pages only (no scan content). The shapes mirror what the pilot's
real extractions looked like (docs/extraction-pilot.md).
"""

import pytest

from app.ingestion.assemble import assemble, normalize_label
from app.ingestion.extraction import SCHEMAS, QuestionPage, SchemePage

PAPER = {"source": "Test", "year": 2026, "paper_code": "4551/2", "section": "A", "total_marks": 60,
         "question_pdf": "q.pdf", "scheme_pdf": "s.pdf", "ref_prefix": "test26"}


def qpage(*questions) -> QuestionPage:
    return QuestionPage.model_validate({"page_kind": "questions", "section": "A",
                                        "questions": list(questions), "warnings": []})


def question(number, *subs, cont=False, stem="Diagram 1 shows a cell.", diagrams=()):
    return {"number": number, "continues_from_previous_page": cont, "stem": stem,
            "diagrams": list(diagrams), "sub_questions": list(subs)}


def sub(label, marks, answer_type="text"):
    return {"label": label, "prompt": f"Question part {label}.", "marks": marks, "task": "state",
            "answer_type": answer_type}


def spage(*parts) -> SchemePage:
    return SchemePage.model_validate({"page_kind": "scheme", "sub_questions": list(parts), "warnings": []})


def part(number, label, marks, points, *, rule=None, kind="sample", notes=(), cont=False):
    return {"question_number": number, "label": label, "continues_from_previous_page": cont, "marks": marks,
            "scheme_kind": kind, "rule": rule or {"type": "any_n", "n": marks}, "points": list(points),
            "notes": list(notes)}


def point(pid, printed, alternatives=(), mandatory=(), pair=None, text=None):
    return {"id": pid, "printed_text": printed, "text": text or printed.split("/")[0].strip(),
            "alternatives": list(alternatives), "mandatory_terms": list(mandatory), "pair": pair}


def warnings_of(draft, number, label) -> list[str]:
    q = next(q for q in draft.doc["questions"] if q["number"] == number)
    return next(s for s in q["sub_questions"] if s["label"] == label)["extraction_warnings"]


@pytest.mark.parametrize("raw,number,expected", [
    ("a", 1, ("a", None)),
    ("(b)", 1, ("b", None)),
    ("a(iii)", 2, ("a(iii)", None)),
    ("(a)(i)", 8, ("a(i)", None)),
    ("3(a)(i)", 3, ("a(i)", None)),
    ("b (ii)", 5, ("b(ii)", None)),
])
def test_labels_are_normalized(raw, number, expected):
    assert normalize_label(raw, number) == expected


def test_label_problems_are_reported():
    assert "not 4" in normalize_label("3(a)", 4)[1]
    assert "no letter" in normalize_label("(ii)", 4)[1]


def test_pages_are_merged_and_matched_into_a_valid_draft():
    draft = assemble(PAPER, [
        (3, qpage(question(1, sub("a", 1), sub("b", 2), diagrams=["Diagram 1: a cell"]))),
        (4, qpage(question(1, sub("c", 2), cont=True, stem=""), question(2, sub("a", 1)))),
    ], [
        (2, spage(part(1, "1(a)", 1, [point("P1", "Nucleus")], rule={"type": "all", "n": None}, kind="exact"),
                  part(1, "(b)", 2, [point("P1", "Controls activities"), point("P2", "Contains DNA")]))),
        (3, spage(part(1, "(c)", 2, [point("P1", "Osmosis"), point("P2", "Water moves in")]),
                  part(2, "a", 1, [point("P1", "Glucose")], rule={"type": "all", "n": None}, kind="exact"))),
    ])
    assert draft.errors == [] and draft.warnings == []
    q1 = draft.doc["questions"][0]
    assert q1["pages"] == {"question": [3, 4], "scheme": [2, 3]}
    assert [s["label"] for s in q1["sub_questions"]] == ["a", "b", "c"]
    assert q1["diagram_description"] == "Diagram 1: a cell"


def test_a_scheme_part_split_over_two_pages_is_joined():
    draft = assemble(PAPER, [(3, qpage(question(1, sub("a", 3))))], [
        (2, spage(part(1, "a", 3, [point("P1", "One"), point("P2", "Two")]))),
        (3, spage(part(1, "a", None, [point("P3", "Three")], cont=True))),
    ])
    assert [p["id"] for p in draft.doc["questions"][0]["sub_questions"][0]["points"]] == ["P1", "P2", "P3"]
    assert draft.errors == []


def test_unmatched_parts_are_reported_on_both_sides():
    scheme = spage(part(1, "a", 1, [point("P1", "Yes")]), part(1, "c", 1, [point("P1", "No")]))
    draft = assemble(PAPER, [(3, qpage(question(1, sub("a", 1), sub("b", 1))))], [(2, scheme)])
    assert "1b: no scheme found" in draft.warnings
    assert any("1c: matches no sub-question" in w for w in draft.warnings)
    assert draft.errors  # a part with no points cannot be published until it is fixed


def test_invented_alternative_is_removed_and_printed_one_kept():
    draft = assemble(PAPER, [(3, qpage(question(3, sub("a", 1))))], [(2, spage(part(3, "a", 1, [
        point("P1", "Zinc / Zink // trace element", alternatives=["Zink", "trace element", "Iron"])])))])
    p1 = draft.doc["questions"][0]["sub_questions"][0]["points"][0]
    assert p1["alternatives"] == ["Zink", "trace element"]
    assert any("removed alternative 'Iron'" in w for w in warnings_of(draft, 3, "a"))


def test_short_symbols_are_checked_too():
    draft = assemble(PAPER, [(3, qpage(question(3, sub("b", 1))))], [(2, spage(part(3, "b", 1, [
        point("P1", "Iron / Ferum", alternatives=["Fe", "Ferum"], mandatory=["Fe"])])))])
    p1 = draft.doc["questions"][0]["sub_questions"][0]["points"][0]
    assert (p1["alternatives"], p1["mandatory_terms"]) == (["Ferum"], [])


def test_mandatory_terms_must_be_printed_and_are_flagged_for_review():
    draft = assemble(PAPER, [(3, qpage(question(4, sub("b", 1))))], [(2, spage(part(4, "b", 1, [
        point("P1", "Cholesterol increases as LDL", mandatory=["LDL", "lipoprotein"])])))])
    p1 = draft.doc["questions"][0]["sub_questions"][0]["points"][0]
    assert p1["mandatory_terms"] == ["LDL"]
    found = warnings_of(draft, 4, "b")
    assert any("'LDL': confirm it is marked on the scan" in w for w in found)
    assert any("removed mandatory term 'lipoprotein'" in w for w in found)


def test_marks_and_cap_problems_are_flagged():
    three = [point("P1", "A"), point("P2", "B"), point("P3", "C")]
    draft = assemble(PAPER, [(3, qpage(question(5, sub("a", 2), sub("b", 2), sub("c", 3))))], [(2, spage(
        part(5, "a", 3, three, rule={"type": "any_n", "n": 3}),
        part(5, "b", 2, three, rule={"type": "all", "n": None}),
        part(5, "c", 3, three[:2], rule={"type": "any_n", "n": 3}),
    ))])
    assert "marks differ: question paper 2, scheme 3" in warnings_of(draft, 5, "a")
    assert "cap is any 3, but the part is worth 2 marks" in warnings_of(draft, 5, "a")
    assert "3 points for 2 marks with no cap: is it 'any 2'?" in warnings_of(draft, 5, "b")
    assert "any 3 of only 2 points: a point may be missing" in warnings_of(draft, 5, "c")


def test_point_number_gaps_are_flagged():
    draft = assemble(PAPER, [(3, qpage(question(6, sub("a", 2))))], [(2, spage(part(6, "a", 2, [
        point("P1", "A"), point("P2", "B"), point("P4", "D")])))])
    assert any("P3 missing" in w for w in warnings_of(draft, 6, "a"))


def test_unlabelled_points_are_renamed_and_notes_follow():
    draft = assemble(PAPER, [(3, qpage(question(4, sub("a(i)", 2))))], [(2, spage(part(
        4, "(a)(i)", 2, [point("M", "Alcohol fermentation"), point("N", "Lactic acid fermentation")],
        rule={"type": "all", "n": None}, kind="exact",
        notes=[{"kind": "reject", "text": "without the word fermentation", "point_id": "M"}])))])
    s = draft.doc["questions"][0]["sub_questions"][0]
    assert [(p["id"], p["text"]) for p in s["points"]] == [("P1", "M: Alcohol fermentation"),
                                                         ("P2", "N: Lactic acid fermentation")]
    assert s["notes"][0]["point_id"] == "P1"
    assert draft.errors == []


def test_f_plus_p_without_pairs_is_flagged():
    points = [point("F1", "Training"), point("P1", "More oxygen reaches the muscles")]
    draft = assemble(PAPER, [(3, qpage(question(7, sub("c", 2))))],
                     [(2, spage(part(7, "c", 2, points, kind="f_plus_p")))])
    assert "F + P scheme, but no explanation is paired with a fact" in warnings_of(draft, 7, "c")


def test_extraction_schemas_are_strict():
    for schema in SCHEMAS.values():
        assert schema.model_config.get("extra") == "forbid"


def test_extract_page_runs_through_the_gateway_in_mock_mode(db_session):
    from sqlalchemy.orm import sessionmaker

    from app.core.config import Settings
    from app.ingestion.extraction import extract_page
    from app.llm import LlmGateway

    canned = {"page_kind": "scheme", "warnings": [], "sub_questions": [part(1, "a", 1, [point("P1", "Yes")])]}
    llm = LlmGateway(Settings(model_provider="mock"), sessionmaker(bind=db_session.get_bind()))
    result = extract_page(llm, "scheme", b"png", mock_response=canned)
    assert isinstance(result.data, SchemePage)
    assert result.data.sub_questions[0].points[0].printed_text == "Yes"
