"""Feedback on one point: the scheme-point reveal, the prepared explanation, related textbook pages
and the hint fallback (docs/plans/feedback-and-cache.md). No model call; prepared content only.

Demo seed, 1b ("Oxygen debt" → P1 hit, P2 miss). Links: 1b P1 and P2 → "fermentation" (Form 4
p. 902, 7.3 Fermentation); 1b P3 and P4 → "oxygen-debt" (p. 903); "aerobic" and "training" are
on p. 901 (7.2).
"""

import pytest
from sqlalchemy import delete, select

from app.models import Paper, PointVerdict, SchemePoint, SchemePointPage, SubQuestion, TextbookChunk


@pytest.fixture
def ids(seeded) -> dict[str, int]:
    with seeded() as db:
        found = {"paper": db.scalar(select(Paper.id))}
        for sub in db.scalars(select(SubQuestion)):
            found[sub.ref.removeprefix("demo26-")] = sub.id
    return found


@pytest.fixture
def marked(sign_in, ids, seeded):
    """The demo student's 1b answer "Oxygen debt", marked: (client, answer id, {code: verdict id})."""
    from app.jobs.worker import run_once
    from app.marking.handler import mark_answer_handler

    client = sign_in()
    attempt = client.post("/api/attempts", json={"paper_id": ids["paper"]}).json()["id"]
    client.put(f"/api/attempts/{attempt}/answers/{ids['1b']}", json={"body": "Oxygen debt"})
    answer_id = client.post(f"/api/attempts/{attempt}/sub-questions/{ids['1b']}/mark").json()["answer_id"]
    assert run_once(seeded, "w", {"mark_answer": mark_answer_handler()}) is not None
    with seeded() as db:
        verdicts = dict(db.execute(select(SchemePoint.code, PointVerdict.id).join(SchemePoint)
                                   .where(PointVerdict.answer_id == answer_id)).all())
    return client, answer_id, verdicts


def point(db, ids, code: str, sub: str = "1b") -> SchemePoint:
    return db.scalar(select(SchemePoint)
                     .where(SchemePoint.sub_question_id == ids[sub], SchemePoint.code == code))


def chunk_id(db, section: str, page: int, n: int = 0) -> int:
    return db.scalars(select(TextbookChunk.id).where(TextbookChunk.section_code == section,
                                                     TextbookChunk.page_start == page)
                      .order_by(TextbookChunk.id)).all()[n]


def result_points(client, answer_id) -> dict[str, dict]:
    return {p["code"]: p for p in client.get(f"/api/answers/{answer_id}/result").json()["points"]}


# --- ownership ---------------------------------------------------------------------------------

@pytest.mark.parametrize("route", ["scheme-point", "explanation"])
def test_only_the_answers_student_can_open_a_verdict(marked, sign_in, route):
    client, _, verdicts = marked
    url = f"/api/verdicts/{verdicts['P2']}/{route}"
    assert client.get(url).status_code == 200
    other = sign_in("other.student@example.test").get(url)
    assert (other.status_code, other.json()["error"]["code"]) == (404, "not_found")
    assert client.get(f"/api/verdicts/999999/{route}").status_code == 404
    assert sign_in("teacher@demo.test").get(url).status_code == 403  # student-only route


# --- scheme-point reveal -------------------------------------------------------------------------

def test_reveal_returns_the_verdicts_own_point(marked, seeded, ids):
    client, _, verdicts = marked
    with seeded() as db:
        p2 = point(db, ids, "P2")
        expected = {"verdict_id": verdicts["P2"], "code": "P2", "text": p2.text,
                    "alternatives": list(p2.alternatives)}
    assert client.get(f"/api/verdicts/{verdicts['P2']}/scheme-point").json() == expected
    hit = client.get(f"/api/verdicts/{verdicts['P1']}/scheme-point").json()
    assert (hit["verdict_id"], hit["code"]) == (verdicts["P1"], "P1")


# --- explanation ---------------------------------------------------------------------------------

def test_explanation_is_the_prepared_text_with_its_related_passages(marked, seeded, ids):
    client, _, verdicts = marked
    with seeded() as db:
        prepared = point(db, ids, "P2").explanation
        fermentation = db.get_one(TextbookChunk, chunk_id(db, "7.3", 902))
    body = client.get(f"/api/verdicts/{verdicts['P2']}/explanation").json()
    assert body == {"verdict_id": verdicts["P2"], "code": "P2", "explanation": prepared, "passages": [{
        "chunk_id": fermentation.id, "form": 4, "printed_page": 902, "chapter_title": "Cellular Respiration",
        "section_code": "7.3", "text": fermentation.content}]}


def test_a_restatement_of_the_point_is_shown_as_prepared(marked, seeded, ids):
    client, _, verdicts = marked
    with seeded() as db:
        p2 = point(db, ids, "P2")
        p2.explanation = f"{p2.text}."  # no supporting passage was found: the point restated
        restated = p2.explanation
        db.commit()
    assert client.get(f"/api/verdicts/{verdicts['P2']}/explanation").json()["explanation"] == restated


def test_a_missing_explanation_gets_the_fallback_with_or_without_pages(marked, seeded, ids):
    client, _, verdicts = marked
    url = f"/api/verdicts/{verdicts['P2']}/explanation"
    with seeded() as db:
        point(db, ids, "P2").explanation = None
        db.commit()
    body = client.get(url).json()
    assert body["explanation"] == ("No explanation has been prepared for this point yet. "
                                   "The related textbook pages are below.")
    assert len(body["passages"]) == 1

    with seeded() as db:
        p2 = point(db, ids, "P2")
        p2.explanation = "   "  # blank counts as missing
        db.execute(delete(SchemePointPage).where(SchemePointPage.scheme_point_id == p2.id))
        db.commit()
    assert client.get(url).json() == {"verdict_id": verdicts["P2"], "code": "P2", "passages": [],
                                      "explanation": "No explanation has been prepared for this point yet."}


def test_passages_are_the_top_two_ranks_in_order_each_chunk_once(marked, seeded, ids):
    client, _, verdicts = marked
    with seeded() as db:
        p2 = point(db, ids, "P2")
        aerobic, training = chunk_id(db, "7.2", 901, 0), chunk_id(db, "7.2", 901, 1)
        oxygen_debt = chunk_id(db, "7.3", 903)
        training_row = db.get_one(TextbookChunk, training)
        training_row.topic_id = None  # a chunk without a topic: "Chapter N"
        db.add_all([SchemePointPage(scheme_point_id=p2.id, chunk_id=training, printed_page=901, rank=2),
                    SchemePointPage(scheme_point_id=p2.id, chunk_id=aerobic, printed_page=901, rank=2),
                    SchemePointPage(scheme_point_id=p2.id, chunk_id=oxygen_debt, printed_page=903, rank=3)])
        db.commit()
        fermentation = chunk_id(db, "7.3", 902)
    passages = client.get(f"/api/verdicts/{verdicts['P2']}/explanation").json()["passages"]
    assert [(p["chunk_id"], p["printed_page"]) for p in passages] == [
        (fermentation, 902), *sorted([(aerobic, 901), (training, 901)])]  # rank 3 left out
    assert {p["chunk_id"]: p["chapter_title"] for p in passages}[training] == "Chapter 7"


# --- textbook pages and hints on the result --------------------------------------------------------

def test_result_lists_each_points_pages_by_rank_without_duplicates(marked, seeded, ids):
    client, answer_id, _ = marked
    with seeded() as db:
        p1, p4 = point(db, ids, "P1"), point(db, ids, "P4")
        form5 = TextbookChunk(form=5, chapter=1, section_code="1.1", type="text",
                              content="Made-up Form 5 text", page_start=12, page_end=12)
        db.add(form5)
        db.flush()
        db.add_all([SchemePointPage(scheme_point_id=p1.id, chunk_id=chunk_id(db, "7.2", 901, 0),
                                    printed_page=901, rank=2),
                    SchemePointPage(scheme_point_id=p1.id, chunk_id=chunk_id(db, "7.2", 901, 1),
                                    printed_page=901, rank=2),  # same page again
                    SchemePointPage(scheme_point_id=p1.id, chunk_id=form5.id, printed_page=12, rank=3)])
        db.execute(delete(SchemePointPage).where(SchemePointPage.scheme_point_id == p4.id))
        db.add(SchemePointPage(scheme_point_id=p4.id, chunk_id=form5.id, printed_page=12, rank=1))
        db.commit()
    points = result_points(client, answer_id)
    assert points["P1"]["textbook_pages"] == [{"form": 4, "printed_page": 902},
                                              {"form": 4, "printed_page": 901}]
    assert points["P3"]["textbook_pages"] == [{"form": 4, "printed_page": 903}]
    assert points["P4"]["textbook_pages"] == [{"form": 5, "printed_page": 12}]


def test_points_without_links_have_no_pages(marked, seeded, ids):
    client, answer_id, _ = marked
    with seeded() as db:
        db.execute(delete(SchemePointPage))
        db.commit()
    assert all(p["textbook_pages"] == [] for p in result_points(client, answer_id).values())


def test_a_miss_without_a_hint_points_to_its_first_page_or_has_none(marked, seeded, ids):
    client, answer_id, _ = marked
    with seeded() as db:
        prepared = point(db, ids, "P2").hint
    assert result_points(client, answer_id)["P2"]["hint"] == prepared

    with seeded() as db:
        point(db, ids, "P2").hint = None
        db.commit()
    miss = result_points(client, answer_id)["P2"]
    assert miss["hint"] == "Read Form 4, page 902 of your textbook, then try again."
    assert miss["expected"] is None  # the scheme wording still waits for the reveal

    with seeded() as db:
        db.execute(delete(SchemePointPage).where(SchemePointPage.scheme_point_id == point(db, ids, "P2").id))
        db.commit()
    assert result_points(client, answer_id)["P2"]["hint"] is None
    hit = result_points(client, answer_id)["P1"]
    assert (hit["verdict"], hit["hint"]) == ("hit", None)
