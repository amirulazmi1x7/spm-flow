"""Step 05's checks (made-up text and vectors only)."""

from collections import namedtuple

import numpy as np

import qa
from links import Point

Block = namedtuple("Block", "label text")
HEADER = "Form 4 › Ch 2 Widgetry › 2.1 Round Widgets\n"


def point(ref="zz-1a", pid="F1", terms=(), alternatives=()):
    return Point(ref, pid, "widgets spin", tuple(terms), tuple(alternatives))


def link(ref, pid, key, cosine, page=10, rank=1):
    return {"ref": ref, "point": pid, "chunk_key": key, "printed_page": page, "rank": rank,
            "score": 0.03, "cosine": cosine}


def test_sentences_skip_header_headings_and_tables():
    content = HEADER + "### Spinning\nWidgets spin. Gears mesh!\n| a | b |\nWhy?"
    assert qa.sentences(content) == ["Widgets spin.", "Gears mesh!", "Why?"]


def test_stray_question_needs_a_third_and_two_hits():
    plain = HEADER + "Widgets spin. Gears mesh. Cogs turn. Why do widgets spin?"
    assert qa.stray_question(plain) is None  # one of four
    exercise = HEADER + "Widgets spin. 1. State two uses of widgets. Explain why gears mesh."
    assert qa.stray_question(exercise) == (2, 3)
    questions = HEADER + "What is a widget? Gears mesh. Which cog turns? Cogs turn. Bolts hold. Nuts fit."
    assert qa.stray_question(questions) is None  # two of six is not more than a third


def test_instruction_starts_count_but_ordinary_words_do_not():
    assert qa.is_question_like("(a) Name the part labelled X.")
    assert qa.is_question_like("Describe the widget.")
    assert not qa.is_question_like("Namely, widgets spin.")
    assert not qa.is_question_like("Statements about widgets follow.")


def test_missing_terms_whole_words_and_one_word_alternatives_only():
    points = [point(terms=["spin", "cog"], alternatives=["rotate", "gear", "turns in a circle"])]
    found = qa.missing_terms(points, "Widgets SPIN and rotate; cogwheels too.")
    assert found["mandatory"] == (2, [("zz-1a", "F1", "cog")])  # "cogwheels" is not "cog"
    assert found["alternative"] == (2, [("zz-1a", "F1", "gear")])  # the phrasing is not checked


def test_missing_terms_with_punctuation_edges():
    found = qa.missing_terms([point(terms=["CO2", "pH 7"])], "Water at pH 7 holds CO2.")
    assert found["mandatory"] == (2, [])


def test_best_and_weak_points_and_no_text():
    links = [link("a", "F1", "k1", 0.70), link("a", "F1", "k2", 0.55, rank=2),
             link("b", "F1", "k3", 0.52), link("c", "F2", "k2", 0.58)]
    best = qa.best_links(links)
    assert best[("a", "F1")]["chunk_key"] == "k1"
    weak = qa.weak_points(best, threshold=0.60)
    assert [k for k, _ in weak] == [("b", "F1"), ("c", "F2")]
    types = {"k1": "text", "k2": "figure", "k3": "table"}
    assert qa.no_text_in_top(links, types) == [("b", "F1"), ("c", "F2")]


def test_dropped_passages_join_runs_of_one_label():
    blocks = [Block("activity", "Aim: spin."), Block("activity", "Result: spun."),
              Block("main_text", "Widgets spin."), Block("feature:hots", "Why spin?"),
              Block("activity", "Aim: mesh."), Block("page_furniture", "12")]
    passages = qa.dropped_passages(4, 12, blocks, {"activity", "feature:hots"})
    assert [(p.label, p.text) for p in passages] == [
        ("activity", "Aim: spin.\nResult: spun."), ("feature:hots", "Why spin?"),
        ("activity", "Aim: mesh.")]
    assert {(p.form, p.page) for p in passages} == {(4, 12)}


def test_dropped_support_needs_the_margin():
    weak = [(("a", "F1"), link("a", "F1", "k1", 0.50)), (("b", "F1"), link("b", "F1", "k2", 0.59))]
    queries = {("a", "F1"): np.array([1.0, 0.0]), ("b", "F1"): np.array([0.0, 1.0])}
    passages = [qa.Passage(4, 12, "activity", "x"), qa.Passage(5, 30, "feature:hots", "y")]
    vectors = np.array([[1.0, 0.0], [0.6, 0.8]])  # cosines: a → 1.0; b → 0.8 vs kept 0.59
    found = qa.dropped_support(weak, queries, passages, vectors, margin=0.25)
    assert [(k, p.label, c) for k, _, p, c in found] == [(("a", "F1"), "activity", 1.0)]


def test_label_summary():
    results = {
        10: {"printed_page": 10, "blocks": [{"label": "main_text", "corrected_text": None},
                                            {"label": "heading", "corrected_text": "Widgets"}]},
        11: {"printed_page": 12, "blocks": [{"label": "activity", "corrected_text": None}]},
        12: {"printed_page": None, "blocks": [{"label": "main_text", "corrected_text": None}]},
    }
    s = qa.label_summary(results)
    assert s["totals"] == {"main_text": 2, "heading": 1, "activity": 1}
    assert s["no_main_text"] == [11]
    assert s["corrected"] == 1
    assert s["printed_mismatch"] == [(11, 12)]


def test_cost_chunk_and_section_summaries():
    calls = [{"variant": "blocks", "status": "ok", "cost_usd": 0.02, "input_tokens": 3000,
              "output_tokens": 800, "thinking_tokens": 0},
             {"variant": "blocks", "status": "invalid", "cost_usd": 0.01, "input_tokens": 3000,
              "output_tokens": 400, "thinking_tokens": None}]
    cost = qa.cost_summary(calls)["blocks"]
    assert (cost["calls"], cost["ok"], round(cost["cost_usd"], 2)) == (2, 1, 0.03)
    chunks = [{"form": 4, "chapter": 2, "section_code": "2.1", "type": "text", "content": "a b c"},
              {"form": 4, "chapter": 2, "section_code": "2.1", "type": "figure", "content": "d"}]
    assert qa.chunk_summary(chunks)[(4, 2)] == {"text": 1, "figure": 1, "words": 4}
    assert qa.sections_without_chunks([(4, "2.1"), (4, "2.2")], chunks) == [(4, "2.2")]
    assert qa.chapter_of(["2.3", "2.4"]) == 2
