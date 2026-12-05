"""Scoring rules (marking/rules.py): spelling, wrong terms, mandatory terms, F + P pairing and caps.

Pure functions; the judgements stand in for validated model replies. Answers are made up.
"""

import pytest

from app.marking.rules import (
    FACT_ALONE_NOTE,
    apply_pairing,
    count_marks,
    judge_point,
    term_present,
)

ANSWER = "Lactic acid accumulates in the muscles, so the athlete breathes fast to repay the oxygen debt."


def judge(verdict="hit", issue="none", quote="Lactic acid accumulates", intended_term=None,
          mandatory_terms=(), answer=ANSWER):
    return judge_point(verdict=verdict, issue=issue, quote=quote, intended_term=intended_term,
                       mandatory_terms=mandatory_terms, answer=answer)


# --- pass 1: one point on its own -----------------------------------------------------------------

def test_a_clean_hit_is_correct():
    decision = judge()
    assert (decision.verdict, decision.issue, decision.correct, decision.note) == ("hit", "none", True, None)


@pytest.mark.parametrize("verdict,issue", [("close", "loose_wording"), ("close", "missing_qualifier"),
                                           ("miss", "absent"), ("miss", "contradiction")])
def test_close_and_miss_never_score(verdict, issue):
    assert not judge(verdict, issue, quote=None if verdict == "miss" else "Lactic acid").correct


def test_a_misspelled_key_term_is_not_awarded_and_shows_the_spelling():
    decision = judge("hit", "misspelled_key_term", quote="glycolisis", intended_term="glycolysis",
                     answer="It is glycolisis.")
    assert (decision.verdict, decision.issue, decision.intended_term, decision.correct) == (
        "hit", "misspelled_key_term", "glycolysis", False)
    assert "write “glycolysis”" in decision.note


def test_another_real_term_is_a_wrong_term_not_a_misspelling():
    decision = judge("hit", "misspelled_key_term", quote="Glycogen is released", intended_term="glucagon",
                     answer="Glycogen is released by the pancreas.")
    assert (decision.verdict, decision.issue, decision.intended_term, decision.correct) == (
        "miss", "wrong_term", None, False)
    assert decision.note == "“glycogen” is a different term from “glucagon”."


def test_a_hit_missing_a_mandatory_term_is_downgraded_with_the_term_named():
    # The model claims a hit, but the reviewed scheme requires "lactic acid", which isn't there.
    answer = "Waste builds up in the muscles."
    decision = judge("hit", "none", quote="Waste builds up", mandatory_terms=["lactic acid"], answer=answer)
    assert (decision.verdict, decision.issue, decision.correct) == ("close", "loose_wording", False)
    assert decision.note == "This point needs the term “lactic acid”."


def test_a_hit_with_its_mandatory_terms_is_correct():
    assert judge(mandatory_terms=["lactic acid", "oxygen debt"]).correct


def test_mandatory_terms_keep_meaningful_case():
    assert term_present("lactic acid", "Lactic Acid builds up")  # lowercase term: any case
    assert term_present("ATP", "less ATP is made")
    assert not term_present("ATP", "less atp is made")  # capitals in the scheme are meaningful
    assert not term_present("TB", "genotype tb")
    assert term_present("alveolus", "the alveoluses")  # plural allowed
    assert not term_present("acid", "it is acidic")  # whole words only


# --- pass 2: F + P pairing --------------------------------------------------------------------

# Demo 1c shape: F1, P1 (explains F1), F2, P2 (explains F2).
FP = [("F1", None), ("P1", "F1"), ("F2", None), ("P2", "F2")]


def awarded(result):
    return [a for a, _ in result]


def test_a_fact_with_its_explanation_scores_both():
    assert awarded(apply_pairing(FP, [True, True, False, False])) == [True, True, False, False]


def test_a_fact_alone_does_not_score():
    result = apply_pairing(FP, [True, False, False, False])
    assert awarded(result) == [False, False, False, False]
    assert result[0][1] == FACT_ALONE_NOTE


def test_lenient_pairing_counts_an_explanation_without_its_fact_with_a_note():
    result = apply_pairing(FP, [False, True, False, False], strict=False)
    assert awarded(result) == [False, True, False, False]
    assert result[1][1] == "In SPM, this explanation usually needs its matching fact (F1) to score."


def test_strict_pairing_needs_the_fact():
    assert awarded(apply_pairing(FP, [False, True, False, False], strict=True)) == [False] * 4
    assert awarded(apply_pairing(FP, [True, True, False, False], strict=True)) == [True, True, False, False]


def test_pairing_uses_the_stored_links_not_the_code_letters():
    # A P/E-labelled scheme: E1 explains P1. Nothing is inferred from "F" or "P" in a code.
    points = [("P1", None), ("E1", "P1"), ("P2", None)]
    assert awarded(apply_pairing(points, [True, False, True])) == [False, False, True]
    assert awarded(apply_pairing(points, [True, True, True])) == [True, True, True]


def test_two_explanations_of_one_fact():
    points = [("F1", None), ("P1", "F1"), ("P2", "F1")]
    assert awarded(apply_pairing(points, [True, False, True], strict=True)) == [True, False, True]


def test_points_without_links_are_unchanged():
    assert apply_pairing([("P1", None), ("P2", None)], [True, False]) == [(True, None), (False, None)]


# --- counting --------------------------------------------------------------------------------

@pytest.mark.parametrize("awarded_points,rule_type,rule_n,marks,expected", [
    ([True, True, True, True], "any_n", 3, 3, 3),
    ([True, False, True], "all", None, 3, 2),
    ([True, True, True], "all", None, 2, 2),
    ([False, False], "any_n", 1, 1, 0),
    ([True, True], "all", None, None, 2),
])
def test_count_marks(awarded_points, rule_type, rule_n, marks, expected):
    assert count_marks(awarded_points, rule_type=rule_type, rule_n=rule_n, marks=marks) == expected
