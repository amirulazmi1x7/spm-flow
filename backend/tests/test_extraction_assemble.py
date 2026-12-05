"""assemble_question(): one question's extracted text and scheme → one draft question, with warnings.

Synthetic replies only (no scan content). The shapes mirror the pilot's real
extractions (docs/extraction-pilot.md); the rules are in
docs/plans/section-a-extraction.md ("Assembly").
"""

from decimal import Decimal

import pytest

from app.core.config import get_settings
from app.ingestion.assemble import assemble_question, normalize_label, repair_candidates
from app.ingestion.extract_job import make_extract
from app.ingestion.extraction import QuestionExtract, SchemeExtract
from app.llm import LlmResult
from app.models import Paper, PaperPage

PAGES = {"question_pages": [3], "scheme_pages": [2]}


def question(*subs, stem="Diagram 1 shows a cell.", diagrams=()) -> QuestionExtract:
    return QuestionExtract.model_validate({"found": True, "stem": stem, "diagrams": list(diagrams),
                                           "sub_questions": list(subs), "warnings": []})


def sub(label, marks, answer_type="text"):
    return {"label": label, "prompt": f"Question part {label}.", "marks": marks, "task": "state",
            "answer_type": answer_type}


def scheme(*parts) -> SchemeExtract:
    return SchemeExtract.model_validate({"found": True, "sub_questions": list(parts), "warnings": []})


def part(label, marks, points, *, rule=None, kind="sample", notes=()):
    return {"label": label, "marks": marks, "scheme_kind": kind,
            "rule": rule or {"type": "any_n", "n": marks}, "points": list(points), "notes": list(notes)}


def point(pid, printed, alternatives=(), mandatory=(), pair=None, text=None):
    return {"id": pid, "printed_text": printed, "text": text or printed.split("/")[0].strip(),
            "alternatives": list(alternatives), "mandatory_terms": list(mandatory), "pair": pair}


def warnings_of(q: dict, label: str) -> list[str]:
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


def test_question_and_scheme_are_joined_by_label_with_pages_from_the_map():
    q = assemble_question(1, question(sub("a", 1), sub("b", 2), diagrams=["Diagram 1: a cell"]), scheme(
        part("1(a)", 1, [point("P1", "Nucleus")], rule={"type": "all", "n": None}, kind="exact"),
        part("(b)", 2, [point("P1", "Controls activities"), point("P2", "Contains DNA")]),
    ), {"question_pages": [2, 3], "scheme_pages": [2]})
    assert q["pages"] == {"question": [2, 3], "scheme": [2]}
    assert q["diagram_description"] == "Diagram 1: a cell"
    assert [(s["label"], len(s["points"]), s["extraction_warnings"]) for s in q["sub_questions"]] == [
        ("a", 1, []), ("b", 2, [])]


def test_a_neighbouring_question_on_a_shared_scheme_page_is_flagged_not_matched():
    q = assemble_question(1, question(sub("a", 1)), scheme(
        part("a", 1, [point("P1", "Yes")]),
        part("2(a)", 2, [point("P1", "From question 2")]),
    ), PAGES)
    assert [len(s["points"]) for s in q["sub_questions"]] == [1]
    found = warnings_of(q, "a")
    assert any("names question 2, not 1" in w for w in found)
    assert any("matches no sub-question" in w for w in found)


def test_a_scheme_label_without_a_letter_takes_the_letter_printed_before_it():
    # KL 2026 Q1: the scheme prints "(ii)" under "(b)(i)" and again under "(c)(i)".
    q = assemble_question(1, question(sub("a", 1), sub("b(i)", 2), sub("b(ii)", 1), sub("c(i)", 1),
                                      sub("c(ii)", 1)), scheme(
        part("(a)", 1, [point("P1", "Mangrove")]),
        part("(b)(i)", 2, [point("P1", "Prop roots"), point("P2", "Support")]),
        part("(ii)", 1, [point("P1", "Water diffuses in by osmosis")]),
        part("(c)(i)", 1, [point("P1", "Thorny")]),
        part("(ii)", 1, [point("P1", "Xerophytes")]),
    ), PAGES)
    by_label = {s["label"]: s for s in q["sub_questions"]}
    assert by_label["b(ii)"]["points"][0]["text"] == "Water diffuses in by osmosis"
    assert by_label["c(ii)"]["points"][0]["text"] == "Xerophytes"
    assert "scheme label '(ii)' has no letter; matched to b(ii), the part after b(i): check the scan" in (
        by_label["b(ii)"]["extraction_warnings"])
    every = [w for s in q["sub_questions"] for w in s["extraction_warnings"]]
    assert not any("matches no sub-question" in w or "no scheme found" in w for w in every)


@pytest.mark.parametrize("scheme_parts", [
    [part("(ii)", 1, [point("P1", "X")])],  # nothing printed before it
    [part("(a)", 1, [point("P1", "X")]), part("(ii)", 1, [point("P1", "Y")])],  # a(ii) isn't a question part
    [part("(b)(i)", 1, [point("P1", "X")]), part("(ii)", 1, [point("P1", "Y")]),
     part("(b)(ii)", 1, [point("P1", "Z")])],  # b(ii) is printed with its letter too
])
def test_a_letterless_label_without_one_clear_candidate_stays_unmatched(scheme_parts):
    q = assemble_question(1, question(sub("a", 1), sub("b(i)", 1), sub("b(ii)", 1)), scheme(*scheme_parts),
                          PAGES)
    every = [w for s in q["sub_questions"] for w in s["extraction_warnings"]]
    assert any("'(ii)' has no letter; check which part it belongs to" in w for w in every)
    assert any("scheme (ii): matches no sub-question" in w for w in every)
    assert not any("matched to" in w for w in every)


@pytest.mark.parametrize("question_label,scheme_label", [("a", "3(a)(i)"), ("a(i)", "(a)")])
def test_a_lone_part_matches_the_only_part_with_its_letter(question_label, scheme_label):
    # KL 2026 3(a): one part "(a)" with answer lines (i) and (ii); the scheme prints "3(a) (i)".
    q = assemble_question(3, question(sub(question_label, 2), sub("b", 2)), scheme(
        part(scheme_label, 2, [point("P1", "Zinc"), point("P2", "Iron")]),
        part("(b)", 2, [point("P1", "A"), point("P2", "B")]),
    ), PAGES)
    first = q["sub_questions"][0]
    assert first["label"] == question_label and len(first["points"]) == 2
    expected = "a(i)" if question_label == "a" else "a"
    assert (f"scheme part {expected} matched to {question_label}, the only unmatched part (a) "
            "on either side: check the scan") in first["extraction_warnings"]
    assert not any("no scheme found" in w or "matches no sub-question" in w
                   for w in first["extraction_warnings"])


def test_a_bare_letter_matches_the_one_part_left_unmatched_with_that_letter():
    # MRSM 2025 7(a)(i): the scheme prints "(a)" above "(a)(ii)" and "(a)(iii)".
    q = assemble_question(7, question(sub("a(i)", 1), sub("a(ii)", 1), sub("a(iii)", 1)), scheme(
        part("(a)", 1, [point("P1", "Recombinant plasmid")]),
        part("(a)(ii)", 1, [point("P1", "Contains human insulin gene")]),
        part("(a)(iii)", 1, [point("P1", "DNA ligase")]),
    ), PAGES)
    first = q["sub_questions"][0]
    assert first["points"][0]["text"] == "Recombinant plasmid"
    assert ("scheme part a matched to a(i), the only unmatched part (a) on either side: check the scan"
            in first["extraction_warnings"])


def test_a_bare_letter_is_not_matched_when_two_parts_with_its_letter_are_left():
    q = assemble_question(7, question(sub("a(i)", 1), sub("a(ii)", 1)), scheme(
        part("(a)", 1, [point("P1", "Recombinant plasmid")])), PAGES)
    assert all(s["points"] == [] for s in q["sub_questions"])


def test_a_lone_part_is_not_matched_when_its_letter_has_several_parts():
    q = assemble_question(3, question(sub("a", 2)), scheme(
        part("(a)(i)", 1, [point("P1", "Zinc")]), part("(a)(ii)", 1, [point("P1", "Iron")])), PAGES)
    warnings = q["sub_questions"][0]["extraction_warnings"]
    assert "no scheme found for this part" in warnings
    assert not any("matched to" in w for w in warnings)


def test_a_part_with_no_scheme_is_flagged():
    q = assemble_question(1, question(sub("a", 1), sub("b", 1)),
                          scheme(part("a", 1, [point("P1", "Yes")])), PAGES)
    assert "no scheme found for this part" in warnings_of(q, "b")
    assert next(s for s in q["sub_questions"] if s["label"] == "b")["points"] == []


def test_missing_marks_stay_blank_with_a_warning():
    q = assemble_question(1, question(sub("a", None)), scheme(part("a", None, [point("P1", "Yes")],
                                                                    rule={"type": "all", "n": None})), PAGES)
    assert q["sub_questions"][0]["marks"] is None
    assert "marks not found on the question paper or the scheme" in warnings_of(q, "a")


def test_invented_alternative_is_removed_and_printed_one_kept():
    q = assemble_question(3, question(sub("a", 1)), scheme(part("a", 1, [
        point("P1", "Zinc / Zink // trace element", alternatives=["Zink", "trace element", "Iron"])])), PAGES)
    assert q["sub_questions"][0]["points"][0]["alternatives"] == ["Zink", "trace element"]
    assert any("removed alternative 'Iron'" in w for w in warnings_of(q, "a"))


def test_short_symbols_are_checked_too():
    q = assemble_question(3, question(sub("b", 1)), scheme(part("b", 1, [
        point("P1", "Iron / Ferum", alternatives=["Fe", "Ferum"], mandatory=["Fe"])])), PAGES)
    p1 = q["sub_questions"][0]["points"][0]
    assert (p1["alternatives"], p1["mandatory_terms"]) == (["Ferum"], [])


def test_mandatory_terms_must_be_printed_and_are_flagged_for_review():
    q = assemble_question(4, question(sub("b", 1)), scheme(part("b", 1, [
        point("P1", "Cholesterol increases as LDL", mandatory=["LDL", "lipoprotein"])])), PAGES)
    assert q["sub_questions"][0]["points"][0]["mandatory_terms"] == ["LDL"]
    found = warnings_of(q, "b")
    assert any("'LDL': confirm it is marked on the scan" in w for w in found)
    assert any("removed mandatory term 'lipoprotein'" in w for w in found)


def test_marks_and_cap_problems_are_flagged():
    three = [point("P1", "A"), point("P2", "B"), point("P3", "C")]
    q = assemble_question(5, question(sub("a", 2), sub("b", 2), sub("c", 3)), scheme(
        part("a", 3, three, rule={"type": "any_n", "n": 3}),
        part("b", 2, three, rule={"type": "all", "n": None}),
        part("c", 3, three[:2], rule={"type": "any_n", "n": 3}),
    ), PAGES)
    assert "marks differ: question paper 2, scheme 3" in warnings_of(q, "a")
    assert "cap is any 3, but the part is worth 2 marks" in warnings_of(q, "a")
    assert "3 points for 2 marks with no cap: is it 'any 2'?" in warnings_of(q, "b")
    assert "any 3 of only 2 points: a point may be missing" in warnings_of(q, "c")


def test_point_number_gaps_are_flagged():
    q = assemble_question(6, question(sub("a", 2)), scheme(part("a", 2, [
        point("P1", "A"), point("P2", "B"), point("P4", "D")])), PAGES)
    assert any("P3 missing" in w for w in warnings_of(q, "a"))


def test_unlabelled_points_are_renamed_and_notes_follow():
    q = assemble_question(4, question(sub("a(i)", 2)), scheme(part(
        "(a)(i)", 2, [point("M", "Alcohol fermentation"), point("N", "Lactic acid fermentation")],
        rule={"type": "all", "n": None}, kind="exact",
        notes=[{"kind": "reject", "text": "without the word fermentation", "point_id": "M"}])), PAGES)
    s = q["sub_questions"][0]
    assert [(p["id"], p["text"]) for p in s["points"]] == [("P1", "M: Alcohol fermentation"),
                                                         ("P2", "N: Lactic acid fermentation")]
    assert s["notes"][0]["point_id"] == "P1"


def test_f_plus_p_without_pairs_is_flagged():
    points = [point("F1", "Training"), point("P1", "More oxygen reaches the muscles")]
    q = assemble_question(7, question(sub("c", 2)), scheme(part("c", 2, points, kind="f_plus_p")), PAGES)
    assert "F + P scheme, but no explanation is paired with a fact" in warnings_of(q, "c")


def candidates_for(number, sub_question, scheme_part):
    return repair_candidates(assemble_question(number, question(sub_question), scheme(scheme_part), PAGES))


def test_shared_printed_wording_with_different_answers_is_not_a_repair_candidate():
    # KL 2026 8(a)(ii): one printed line, "1 + 1" marks, one point per sample. This is valid.
    line = "Blood / hair / skin / saliva"
    answers = ["Blood", "hair", "skin", "saliva"]
    points = [point(f"P{i}", line, text=answer) for i, answer in enumerate(answers, 1)]
    assert candidates_for(8, sub("a(ii)", 2), part("(a)(ii)", 2, points, kind="exact")) == []


def test_answers_that_differ_only_in_letter_case_are_different():
    # NS 2026 8(a)(i): gamete genotypes "TB" and "tb".
    points = [point("P1", "TB", text="TB"), point("P2", "tb", text="tb")]
    assert candidates_for(8, sub("a(i)", 2), part("(a)(i)", 2, points, kind="exact",
                                                  rule={"type": "all", "n": None})) == []


def test_identical_answers_with_identical_alternatives_are_a_repair_candidate():
    line = "Blood / hair / skin / saliva"
    points = [point(f"P{i}", line, text="Blood", alternatives=["hair", "skin"]) for i in (1, 2)]
    points.append(point("P3", line, text="Blood", alternatives=["saliva"]))  # different alternatives: fine
    assert candidates_for(8, sub("a(ii)", 2), part("(a)(ii)", 2, points)) == [
        "8a(ii): identical answers in P1, P2 (same text and alternatives)"]


def test_all_with_more_points_than_marks_is_a_candidate_unless_pairs_group_them():
    # KL 2026 7(a)(iii): two sample food chains plus "1m arrowhead, 1m four organisms" read as 4 points.
    four = [point("P1", "Paddy -> rat -> snake -> eagle"), point("P2", "Paddy -> dragonfly -> frog -> snake"),
            point("P3", "arrowhead"), point("P4", "four organisms")]
    all_rule = {"type": "all", "n": None}
    assert candidates_for(7, sub("a(iii)", 2), part("(a)(iii)", 2, four, rule=all_rule)) == [
        "7a(iii): rule 'all' with 4 points for 2 marks, and no pairs to group them"]
    paired = [point("F1", "Fact"), point("P1", "Reason", pair="F1"), point("F2", "Fact 2"),
              point("P2", "Reason 2", pair="F2")]
    assert candidates_for(7, sub("c", 2), part("(c)", 2, paired, kind="f_plus_p",
                                               rule={"type": "all", "n": None})) == []


def test_any_n_with_fewer_than_n_points_is_a_repair_candidate():
    assert candidates_for(5, sub("b", 3), part("(b)", 3, [point("P1", "A"), point("P2", "B")])) == [
        "5b: rule 'any 3' with only 2 points"]


def test_a_missing_scheme_is_for_the_reviewer_not_a_repair_candidate():
    q = assemble_question(1, question(sub("a", 1), sub("b", 1)), scheme(part("a", 1, [point("P1", "Yes")])),
                          PAGES)
    assert repair_candidates(q) == []


def test_extraction_schemas_are_strict():
    for schema in (QuestionExtract, SchemeExtract):
        assert schema.model_config.get("extra") == "forbid"


class RecordingGateway:
    """Stands in for llm.LlmGateway: records the call, answers with a not-found reply."""

    def __init__(self):
        self.calls = []

    def generate(self, purpose, prompt, response_schema, **kwargs):
        self.calls.append({"purpose": purpose, "prompt": prompt, "schema": response_schema, **kwargs})
        reply = {"found": False, "sub_questions": [], "warnings": []}
        if response_schema is QuestionExtract:
            reply |= {"stem": "", "diagrams": []}
        return LlmResult(data=response_schema.model_validate(reply), model="fake", input_tokens=0,
                         output_tokens=0, cost_usd=Decimal(0))


@pytest.fixture
def volume(tmp_path, monkeypatch):
    monkeypatch.setenv("FILES_DIR", str(tmp_path))
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


def test_extract_question_sends_the_pages_in_pdf_order_naming_the_question(db_session, volume):
    paper = Paper(source="Test", year=2026, paper_code="4551/2", section="A", question_pdf="q.pdf",
                  scheme_pdf="s.pdf", status="extracting")
    db_session.add(paper)
    db_session.flush()
    for kind, page in (("question", 10), ("question", 9), ("scheme", 6)):
        relative = f"papers/{paper.id}/pages/{kind}-{page:03d}.png"
        (volume / relative).parent.mkdir(parents=True, exist_ok=True)
        (volume / relative).write_bytes(f"{kind} page {page}".encode())
        db_session.add(PaperPage(paper_id=paper.id, kind=kind, page_no=page, image_path=relative))
    db_session.flush()
    llm = RecordingGateway()
    extract = make_extract(llm, db_session, paper.id)

    extract("question", 6, [9, 10])
    extract("scheme", 6, [6])

    question_call, scheme_call = llm.calls
    assert question_call["purpose"] == "extraction_paper"
    assert question_call["image_pngs"] == [b"question page 9", b"question page 10"]
    assert question_call["schema"] is QuestionExtract and scheme_call["schema"] is SchemeExtract
    assert scheme_call["image_pngs"] == [b"scheme page 6"]
    assert all("Question 6" in call["prompt"] for call in llm.calls)
