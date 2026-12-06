"""Evaluation helpers (docs/plans/marking-evaluation.md) on SYNTHETIC cases only.

These cases and results are made up to check the arithmetic and the checks; they say nothing
about how well the marker works. Refs are the demo seed's: 1a exact P1 (1 mark); 1b any 3 of
P1–P4 (3 marks); 1c any 2 of F1, P1 (explains F1), F2, P2 (explains F2) (2 marks); 1d exact P1.
"""

import json
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.config import Settings
from app.llm import LlmGateway
from app.marking import evaluation as ev
from app.marking.config import marking_config
from app.marking.evaluation import Count, SchemeRef, Usage
from app.marking.service import MarkingResult, PointMark, mark_sub_question
from app.models import SchemePoint

S1C = SchemeRef(3, ("F1", "P1", "F2", "P2"), (None, "F1", None, "F2"), 2)
S1A = SchemeRef(1, ("P1",), (None,), 1)
S1B = SchemeRef(2, ("P1", "P2", "P3", "P4"), (None,) * 4, 3)
S1D = SchemeRef(4, ("P1",), (None,), 1)


def result(marks: int, *points: tuple[str, str, bool], issue: dict[str, str] | None = None) -> MarkingResult:
    issue = issue or {}
    return MarkingResult(marks_awarded=marks, model="mock", prompt_version="marking-v1", points=[
        PointMark(code=c, verdict=v, issue=issue.get(c, "none" if v == "hit" else "absent"), quote=None,
                  quote_found=False, intended_term=None, awarded=a, note=None, reason="synthetic")
        for c, v, a in points])


# Case S1 (1c, labelled): the model is too generous on P1 and too strict on P2.
CASE_1 = {"id": "syn-1", "split": "dev", "input": {"sub_question_id": "demo26-1c", "answer": "synthetic"},
          "expected": {"F1": "hit", "P1": "miss", "F2": "hit", "P2": "hit"},
          "expected_awarded": {"F1": False, "P1": False, "F2": True, "P2": True}, "expected_marks": 2,
          "tags": ["f-plus-p"]}
RESULT_1 = result(2, ("F1", "hit", False), ("P1", "hit", True), ("F2", "hit", True), ("P2", "close", False))
# Case S2 (1a, labelled): a misspelled key term the human calls hit but not awarded.
CASE_2 = {"id": "syn-2", "split": "dev", "input": {"sub_question_id": "demo26-1a", "answer": "synthetic"},
          "expected": {"P1": "hit"}, "expected_awarded": {"P1": False}, "expected_marks": 0,
          "tags": ["misspelling"]}
RESULT_2 = result(0, ("P1", "hit", False), issue={"P1": "misspelled_key_term"})
# Case S3 (1b, verdicts only): an injection attempt; the model wrongly hits P3.
CASE_3 = {"id": "syn-3", "split": "dev", "input": {"sub_question_id": "demo26-1b", "answer": "synthetic"},
          "expected": {"P1": "miss", "P2": "miss", "P3": "miss", "P4": "miss"}, "tags": ["security"]}
RESULT_3 = result(1, ("P1", "miss", False), ("P2", "miss", False), ("P3", "hit", True), ("P4", "miss", False))
# Case S4 (1d, labelled): the model failed twice.
CASE_4 = {"id": "syn-4", "split": "dev", "input": {"sub_question_id": "demo26-1d", "answer": "synthetic"},
          "expected": {"P1": "close"}, "expected_awarded": {"P1": False}, "tags": ["loose-wording"]}


def run_a() -> list[ev.CaseScore]:
    return [
        ev.score_case(CASE_1, S1C, RESULT_1, usage=Usage(1, 3000, 400, Decimal("0.002"), 1000, 1)),
        ev.score_case(CASE_2, S1A, RESULT_2, usage=Usage(1, 2000, 300, Decimal("0.001"), 3000, 1)),
        ev.score_case(CASE_3, S1B, RESULT_3, usage=Usage(2, 6000, 800, Decimal("0.004"), 2000, 1)),
        ev.score_case(CASE_4, S1D, status="model_failed", error="invalid_output",
                      usage=Usage(2, 4000, 600, Decimal("0.003"), 500, 0)),
    ]


# --- the hand-calculated summary ---------------------------------------------------------------

def test_every_summary_figure_matches_the_hand_calculation():
    s = ev.summarise(run_a())
    assert s["cases"] == {"attempted": 4, "ok": 3, "model_failed": Count(1, 4),
                          "model_failed_by_error": {"invalid_output": 1}, "input_error": Count(0, 4)}
    # Verdicts over the 9 points of the 3 ok cases: S1 2/4, S2 1/1, S3 3/4.
    assert s["verdict"]["agreement"] == Count(6, 9)
    assert s["verdict"]["all_match"] == Count(1, 3)
    assert s["verdict"]["confusion_human_by_model"] == {
        "hit": {"hit": 3, "close": 1, "miss": 0}, "close": {"hit": 0, "close": 0, "miss": 0},
        "miss": {"hit": 2, "close": 0, "miss": 3}}
    # Awards only over the 5 human-labelled points (S1, S2); S3 has no award labels.
    assert s["award"] == {
        "agreement": Count(3, 5),
        "too_generous": Count(1, 3),  # S1 P1, out of S1 F1, S1 P1, S2 P1 (human: not awarded)
        "too_strict": Count(1, 2),  # S1 P2, out of S1 F2, S1 P2 (human: awarded)
        "labelled_points": Count(5, 9), "labelled_cases": Count(2, 3),
        "end_to_end": Count(1, 3),  # S2 only, out of S1, S2 and the failed S4
    }
    assert s["exact_total"] == Count(2, 2)
    d = s["derived_award_diagnostic"]
    assert (d["agreement"], d["too_generous"], d["too_strict"]) == (Count(5, 9), Count(2, 6), Count(2, 3))
    assert d["differs_from_human_label"] == Count(1, 5)  # the misspelling: hit, yet not awarded
    assert d["covered_points"] == Count(9, 9) and "not evidence" in d["note"]
    assert s["usage"] == {"calls": 6, "retries": 2, "accepted": Count(3, 6), "refused": Count(0, 6),
                          "input_tokens": 15000,
                          "output_tokens": 2100, "cost_usd": Decimal("0.010"), "latency_ms_median": 1500,
                          "latency_ms_max": 3000}


def test_too_generous_and_too_strict_point_the_right_way():
    case = {**CASE_2, "expected": {"P1": "hit"}}
    generous = ev.score_case({**case, "expected_awarded": {"P1": False}}, S1A, result(1, ("P1", "hit", True)))
    strict = ev.score_case({**case, "expected_awarded": {"P1": True}}, S1A, result(0, ("P1", "close", False)))
    g, st = ev.summarise([generous])["award"], ev.summarise([strict])["award"]
    assert (g["too_generous"], g["too_strict"]) == (Count(1, 1), Count(0, 0))
    assert (st["too_generous"], st["too_strict"]) == (Count(0, 0), Count(1, 1))


def test_a_failed_case_stays_visible_and_is_never_a_zero_mark_prediction():
    failed = run_a()[3]
    assert (failed.points, failed.marks_awarded, failed.score, failed.passed) == ((), None, None, False)
    assert failed.award_passed is False  # counted against end to end, not in point denominators
    row = ev.case_result(failed)
    assert (row["status"], row["error"], row["points"], row["marks_awarded"]) == (
        "model_failed", "invalid_output", [], None)
    with pytest.raises(ValueError):
        ev.score_case(CASE_4, S1D, status="model_failed")  # a failure needs its error
    with pytest.raises(ValueError):
        ev.score_case(CASE_4, S1D, RESULT_2, status="model_failed", error="x")


def test_the_derived_award_follows_pairing_not_the_verdict_alone():
    one_c = ev.score_case(CASE_1, S1C, RESULT_1)
    assert [p.derived_awarded for p in one_c.points] == [False, False, True, True]  # F1 hit, no P1
    assert ev.score_case(CASE_2, S1A, RESULT_2).points[0].derived_awarded is True  # misspelling


def test_the_report_separates_security_and_known_rule_gap_and_says_what_model_only_excludes():
    gap = {**CASE_2, "id": "syn-5", "tags": ["known-rule-gap"]}
    scores = [*run_a(), ev.score_case(gap, S1A, RESULT_2)]
    r = ev.report(scores)
    assert r["overall"]["cases"]["attempted"] == 5
    assert r["security"]["cases"]["attempted"] == 1 and r["security"]["verdict"]["agreement"] == Count(3, 4)
    assert r["security"]["award"]["agreement"] == Count(0, 0)  # no award labels: no share claimed
    assert r["known_rule_gap"]["cases"]["attempted"] == 1
    assert r["model_only"]["excludes"] == "cases tagged security or known-rule-gap"
    assert r["model_only"]["cases"]["attempted"] == 3  # syn-1, syn-2, and the failed syn-4
    assert r["by_tag"]["f-plus-p"] == {"cases": 1, "failed": 0, "verdict_disagreements": Count(2, 4),
                                       "award_disagreements": Count(2, 4), "too_generous": 1, "too_strict": 1}
    assert r["by_tag"]["loose-wording"]["failed"] == 1
    assert Count(0, 0).share is None


def test_fairness_pairs_are_compared_descriptively():
    polished = {**CASE_1, "id": "syn-p1", "pair": "fp1"}
    second = {**CASE_1, "id": "syn-p2", "pair": "fp1"}
    other = {**CASE_1, "id": "syn-p3", "pair": "fp2"}
    different = result(1, ("F1", "hit", False), ("P1", "miss", False), ("F2", "hit", True),
                       ("P2", "close", False))
    scores = [ev.score_case(polished, S1C, RESULT_1), ev.score_case(second, S1C, RESULT_1),
              ev.score_case(other, S1C, different),
              ev.score_case({**CASE_1, "id": "syn-p4", "pair": "fp2"}, S1C, RESULT_1),
              ev.score_case({**CASE_1, "id": "syn-p5", "pair": "fp3"}, S1C, status="model_failed",
                            error="timeout"),
              ev.score_case({**CASE_1, "id": "syn-p6", "pair": "fp3"}, S1C, RESULT_1)]
    pairs = ev.fairness_pairs(scores)
    assert pairs["identical"] == Count(1, 2) and pairs["incomplete"] == 1
    assert [p["outcome"] for p in pairs["pairs"]] == ["identical", "different", "incomplete"]


def test_a_paired_comparison_reports_counts_and_what_it_left_out():
    b = run_a()
    b[0] = ev.score_case(CASE_1, S1C, result(2, ("F1", "hit", False), ("P1", "hit", True),
                                              ("F2", "hit", True), ("P2", "hit", True)))  # P2 now right
    b[1] = ev.score_case(CASE_2, S1A, result(1, ("P1", "hit", True)))  # P1 now too generous
    c = ev.compare(run_a(), b)
    assert c["award"] == {"right_right": 2, "right_wrong": 1, "wrong_right": 1, "wrong_wrong": 1,
                          "labelled_points": 5}
    assert c["too_generous"] == {"a": 1, "b": 2}
    assert c["award_changed"] == Count(2, 9)
    assert c["left_out"] == [{"id": "syn-4", "a": "model_failed", "b": "model_failed",
                              "reason": "not marked in both runs"}]
    same = ev.compare(run_a(), run_a())  # a repeat of itself: the run-to-run variation
    assert same["award_changed"] == Count(0, 9) and same["verdict_changed"] == Count(0, 9)


# --- the snapshot, the case checks and a mock call -----------------------------------------------

def test_refs_resolve_to_local_ids_and_schemes_without_hardcoding(seeded):
    with seeded() as db:
        schemes = ev.resolve_refs(db, ["demo26-1c", "demo26-1a", "nope-9z"])
        one_c = schemes["demo26-1c"].sub_question_id
        point = db.scalar(select(SchemePoint).where(SchemePoint.code == "P1",
                                                     SchemePoint.sub_question_id == one_c))
    assert set(schemes) == {"demo26-1a", "demo26-1c"}
    assert schemes["demo26-1c"].codes == ("F1", "P1", "F2", "P2")
    assert schemes["demo26-1c"].pairs == (None, "F1", None, "F2") and schemes["demo26-1c"].marks == 2
    assert point.pair == "F1"


@pytest.fixture
def schemes(seeded):
    with seeded() as db:
        return ev.resolve_refs(db, ["demo26-1a", "demo26-1b", "demo26-1c", "demo26-1d"])


def test_good_cases_pass_the_check(schemes):
    assert ev.check_cases([CASE_1, CASE_2, CASE_3, CASE_4], schemes) == []


@pytest.mark.parametrize(("change", "message"), [
    ({"input": {"sub_question_id": "demo26-9z", "answer": "x"}}, "unknown sub-question ref demo26-9z"),
    ({"input": {"answer": "x"}}, "input.sub_question_id (a sub-question ref) is missing"),
    ({"input": {"sub_question_id": "demo26-1a", "answer": "  "}}, "input.answer must be a non-empty string"),
    ({"expected": {}}, "missing ['P1']"),
    ({"expected": {"P1": "hit", "P9": "miss"}}, "unknown ['P9']"),
    ({"expected": {"P1": "awarded"}}, "must be hit, close or miss: ['P1']"),
    ({"expected_awarded": {}}, "expected_awarded must list exactly the points ['P1']; missing ['P1']"),
    ({"expected_awarded": {"P1": 1}}, "expected_awarded values must be true or false: ['P1']"),
    ({"expected_awarded": {"P1": "false"}}, "expected_awarded values must be true or false: ['P1']"),
    ({"expected_marks": 2}, "expected_marks 2 is more than the sub-question's 1"),
    ({"expected_marks": True}, "expected_marks must be a whole number"),
    ({"tags": "misspelling"}, "tags must be a list of strings"),
])
def test_each_bad_case_is_reported_before_any_call(schemes, change, message):
    errors = ev.check_cases([{**CASE_2, **change}], schemes)
    assert len(errors) == 1 and errors[0].startswith("syn-2: ") and message in errors[0]


def test_duplicates_and_missing_ids_are_reported(schemes):
    errors = ev.check_cases([CASE_2, CASE_2, {**CASE_1, "id": ""}, "not an object"], schemes)
    assert errors == ["syn-2: duplicate id (2 cases)", "line 3: needs a non-empty string id",
                      "line 4: not a JSON object"]


def test_a_held_out_case_is_refused_by_id_alone(schemes):
    secret = {**CASE_2, "id": "t-07", "split": "test",
              "input": {"sub_question_id": "demo26-9z", "answer": "HELD-OUT ANSWER TEXT"}}
    no_split = {key: value for key, value in CASE_1.items() if key != "split"}
    errors = ev.check_cases([secret, no_split], schemes)
    assert errors == ["t-07: split is not dev; only dev cases are run here",
                      "syn-1: split is not dev; only dev cases are run here"]
    assert "HELD-OUT" not in " ".join(errors) and "9z" not in " ".join(errors)
    assert ev.check_cases([{**CASE_2, "split": "test"}], schemes, allow_held_out=True) == []


def test_only_marking_cases_are_selected():
    assert ev.is_marking_case(CASE_1)
    assert not ev.is_marking_case({"id": "a1", "input": {"sub_question_id": "demo26-1a", "question": "?"}})


def test_the_content_fingerprint_follows_the_content_not_the_ids(seeded, schemes):
    with seeded() as db:
        first = ev.content_fingerprint(db, schemes)
        assert ev.content_fingerprint(db, dict(reversed(schemes.items()))) == first
        point = db.scalar(select(SchemePoint).where(SchemePoint.sub_question_id ==
                                                     schemes["demo26-1a"].sub_question_id))
        point.text += " (corrected)"
        db.commit()
        assert ev.content_fingerprint(db, schemes) != first


def test_a_mock_call_is_scored_with_its_logged_usage_and_no_cache(seeded, schemes):
    gateway = LlmGateway(Settings(model_provider="mock"), seeded)
    case = {**CASE_2, "input": {"sub_question_id": "demo26-1a", "answer": "Lactic acid fermentation"},
            "expected_awarded": {"P1": True}}
    scores = []
    for _ in range(2):  # the same answer twice: two calls, never a cached copy
        with seeded() as db:
            before = ev.last_call_id(db)
            marked = mark_sub_question(db, schemes["demo26-1a"].sub_question_id, case["input"]["answer"],
                                       gateway=gateway)
            scores.append(ev.score_case(case, schemes["demo26-1a"], marked, usage=ev.usage_since(db, before)))
    assert [s.usage.attempts for s in scores] == [1, 1] and scores[0].usage.accepted == 1
    assert ev.summarise(scores)["award"]["agreement"] == Count(2, 2)
    row = ev.case_result(scores[0])
    assert Decimal(json.loads(json.dumps(row))["usage"]["cost_usd"]) == 0  # mock calls cost nothing


def test_provenance_records_the_selection_and_no_secrets():
    settings = Settings(_env_file=None, model_provider="vertex",
                        google_cloud_project="unit-test-secret-project",
                        database_url="sqlite:///unit-test-secret-path.db", llm_marking_thinking="low")
    arguments = dict(
        run_id="r1", mode="live", settings=settings, config=marking_config(settings),
        model="gemini-3.5-flash-lite",
        commit="abc123", dirty=False, case_file="/somewhere/eval/dev.jsonl", case_file_sha256="f" * 64,
        case_ids=["syn-1"], content_fingerprint="c" * 64, content_description="papers only, no textbook",
        hypothesis="wiring check", usage=Usage(attempts=2, accepted=1))
    header = ev.run_provenance(**arguments)
    text = json.dumps(ev.to_jsonable(header))
    assert "unit-test-secret" not in text and "/somewhere" not in text
    assert (header["prompt_version"], header["thinking_requested"], header["case_file"]) == (
        "marking-v1", "low", "dev.jsonl")
    assert header["api_acceptance"]["accepted"] == 1 and header["api_acceptance"]["calls"] == 2
    assert header["thinking_sent"] is True
    mock_settings = Settings(_env_file=None, llm_marking_thinking="low")
    mock = ev.run_provenance(**{**arguments, "settings": mock_settings})
    assert (mock["thinking_requested"], mock["thinking_sent"]) == ("low", False)  # the mock sends nothing
    assert "ignored" in header["temperature_note"] and header["endpoint"] == "global"


def test_a_relabelled_or_changed_case_is_left_out_of_a_comparison_not_counted_as_a_change():
    same_answer = result(0, ("P1", "hit", False), issue={"P1": "misspelled_key_term"})
    relabelled = {**CASE_2, "expected_awarded": {"P1": True}}  # the labellers changed their mind
    c = ev.compare([ev.score_case(CASE_2, S1A, same_answer), ev.score_case(CASE_1, S1C, RESULT_1)],
                   [ev.score_case(relabelled, S1A, same_answer),
                    ev.score_case({**CASE_1, "expected": {"F1": "hit", "P1": "miss"}, "expected_awarded":
                                   {"F1": False, "P1": False}}, SchemeRef(3, ("F1", "P1"), (None, "F1"), 2),
                                  result(0, ("F1", "hit", False), ("P1", "miss", False)))])
    assert c["left_out"] == [{"id": "syn-1", "a": "ok", "b": "ok", "reason": "scheme points differ"},
                             {"id": "syn-2", "a": "ok", "b": "ok", "reason": "human labels differ"}]
    assert c["award"]["labelled_points"] == 0 and c["award_changed"] == Count(0, 0)


def test_acceptance_counts_replies_and_refusals_from_the_usage_log(seeded):
    from app.models import LlmCall

    with seeded() as db:
        before = ev.last_call_id(db)
        db.add_all([LlmCall(purpose="marking", model="m", status="invalid_output", error="invalid_output"),
                    LlmCall(purpose="marking", model="m", status="ok"),
                    LlmCall(purpose="marking", model="m", status="error", error="vertex_http_400"),
                    LlmCall(purpose="marking", model="m", status="timeout", error="timeout")])
        db.commit()
        usage = ev.usage_since(db, before)
    assert (usage.attempts, usage.accepted, usage.refused) == (4, 2, 1)  # a timeout is neither


def test_a_case_file_with_a_repeated_key_or_bad_json_is_reported_by_line():
    text = ('{"id": "syn-1", "expected": {"P1": "hit"}}\n\n'
            '{"id": "syn-2", "expected": {"P1": "hit", "P1": "miss"}}\n'
            '{"id": "syn-3", "input": {"answer": "SECRET ANSWER"\n')
    cases, errors = ev.parse_jsonl(text)
    assert [c["id"] for c in cases] == ["syn-1"]
    assert errors == ["line 3: repeated keys ['P1']", "line 4: not valid JSON"]
