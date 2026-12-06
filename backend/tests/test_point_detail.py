"""Point detail: the scheme-point reveal and the explanation (spec: docs/plans/point-detail.md).

Demo paper demo26: 1a has P1 ("Lactic acid fermentation", alternative "anaerobic respiration");
1b has P1–P4, with hints and explanations, and P4 has one alternative. Rank-1 textbook links:
1b P1/P2 → page 902 (fermentation chunk), P3/P4 → page 903 (oxygen-debt chunk). The fake model
misses every point whose key words are absent, so NOTHING misses everything.
"""

import pytest
from sqlalchemy import delete, select

from app.models import PointVerdict, SchemePoint, SchemePointPage, SubQuestion, TextbookChunk

NOTHING = "I am not sure."


@pytest.fixture
def ids(seeded) -> dict[str, int]:
    from app.models import Paper

    with seeded() as db:
        found = {"paper": db.scalar(select(Paper.id))}
        for sub in db.scalars(select(SubQuestion)):
            found[sub.ref.removeprefix("demo26-")] = sub.id
    return found


def run_worker(seeded) -> None:
    from app.jobs.worker import run_once
    from app.marking.handler import mark_answer_handler

    handler = mark_answer_handler()
    while run_once(seeded, "test-worker", {"mark_answer": handler}) is not None:
        pass


def start(client, ids) -> int:
    return client.post("/api/attempts", json={"paper_id": ids["paper"], "start_fresh": False}).json()["id"]


def answer(client, seeded, attempt: int, sub_id: int, body: str) -> int:
    """Save and mark one answer; returns the marked answer row's id."""
    assert client.put(f"/api/attempts/{attempt}/answers/{sub_id}", json={"body": body}).status_code == 200
    answer_id = client.post(f"/api/attempts/{attempt}/sub-questions/{sub_id}/mark").json()["answer_id"]
    run_worker(seeded)
    return answer_id


def verdict_ids(seeded, answer_id: int) -> dict[str, int]:
    """`{point code: verdict id}` for one marked answer."""
    with seeded() as db:
        return {code: vid for vid, code in db.execute(
            select(PointVerdict.id, SchemePoint.code)
            .join(SchemePoint, PointVerdict.scheme_point_id == SchemePoint.id)
            .where(PointVerdict.answer_id == answer_id))}


def point_id(seeded, sub_id: int, code: str) -> int:
    with seeded() as db:
        return db.scalar(select(SchemePoint.id).where(SchemePoint.sub_question_id == sub_id,
                                                       SchemePoint.code == code))


def get_ok(client, url: str) -> dict:
    response = client.get(url)
    assert response.status_code == 200, response.text
    return response.json()


# 1 -----------------------------------------------------------------------------------------------

def test_reveal_returns_the_point_and_its_alternatives(sign_in, seeded, ids):
    client = sign_in()
    attempt = start(client, ids)
    v1a = verdict_ids(seeded, answer(client, seeded, attempt, ids["1a"], NOTHING))
    v1b = verdict_ids(seeded, answer(client, seeded, attempt, ids["1b"], NOTHING))

    reveal = get_ok(client, f"/api/verdicts/{v1a['P1']}/scheme-point")
    assert reveal == {"verdict_id": v1a["P1"], "code": "P1", "text": "Lactic acid fermentation",
                      "alternatives": ["anaerobic respiration"]}
    p4 = get_ok(client, f"/api/verdicts/{v1b['P4']}/scheme-point")
    assert p4["alternatives"] == ["to repay the oxygen debt by removing lactic acid"]
    assert get_ok(client, f"/api/verdicts/{v1b['P2']}/scheme-point")["alternatives"] == []


# 2 -----------------------------------------------------------------------------------------------

def test_points_are_private(sign_in, seeded, ids):
    owner = sign_in()
    attempt = start(owner, ids)
    verdict = verdict_ids(seeded, answer(owner, seeded, attempt, ids["1a"], NOTHING))["P1"]

    other = sign_in("other.student@demo.test")
    teacher = sign_in("teacher@demo.test")
    for path in ("scheme-point", "explanation"):
        response = other.get(f"/api/verdicts/{verdict}/{path}")
        assert response.status_code == 404
        assert response.json()["error"] == {"code": "not_found", "message": "Point not found."}
        assert owner.get(f"/api/verdicts/999999/{path}").status_code == 404
        assert teacher.get(f"/api/verdicts/{verdict}/{path}").status_code == 403


# 3 -----------------------------------------------------------------------------------------------

def test_explanation_has_the_prepared_text_and_the_linked_passage(sign_in, seeded, ids):
    client = sign_in()
    attempt = start(client, ids)
    verdict = verdict_ids(seeded, answer(client, seeded, attempt, ids["1b"], NOTHING))["P1"]
    with seeded() as db:
        prepared = db.get(SchemePoint, point_id(seeded, ids["1b"], "P1")).explanation

    data = get_ok(client, f"/api/verdicts/{verdict}/explanation")
    assert (data["verdict_id"], data["code"], data["explanation"]) == (verdict, "P1", prepared)
    assert prepared
    [passage] = data["passages"]
    assert (passage["form"], passage["printed_page"]) == (4, 902)
    assert passage["chapter_title"] == "Cellular Respiration"
    assert passage["text"] and not passage["text"].startswith("Demo textbook")
    assert passage["text"] == passage["text"].strip()


# 4 -----------------------------------------------------------------------------------------------

def test_a_point_without_an_explanation_still_has_passages(sign_in, seeded, ids):
    with seeded() as db:
        db.get(SchemePoint, point_id(seeded, ids["1b"], "P3")).explanation = None
        db.commit()
    client = sign_in()
    attempt = start(client, ids)
    verdict = verdict_ids(seeded, answer(client, seeded, attempt, ids["1b"], NOTHING))["P3"]

    data = get_ok(client, f"/api/verdicts/{verdict}/explanation")
    assert data["explanation"] is None
    assert [p["printed_page"] for p in data["passages"]] == [903]


# 5 -----------------------------------------------------------------------------------------------

def test_a_point_without_links_has_no_passages(sign_in, seeded, ids):
    with seeded() as db:
        db.execute(delete(SchemePointPage).where(
            SchemePointPage.scheme_point_id == point_id(seeded, ids["1b"], "P2")))
        db.commit()
    client = sign_in()
    attempt = start(client, ids)
    verdict = verdict_ids(seeded, answer(client, seeded, attempt, ids["1b"], NOTHING))["P2"]
    assert get_ok(client, f"/api/verdicts/{verdict}/explanation")["passages"] == []


# 6 -----------------------------------------------------------------------------------------------

def test_passages_are_best_rank_first_and_at_most_three(sign_in, seeded, ids):
    pid = point_id(seeded, ids["1b"], "P1")
    with seeded() as db:
        db.execute(delete(SchemePointPage).where(SchemePointPage.scheme_point_id == pid))
        chunks = list(db.scalars(select(TextbookChunk).order_by(TextbookChunk.id)))
        assert len(chunks) == 4
        ranks = [3, 1, 2, 1]
        db.add_all([SchemePointPage(scheme_point_id=pid, chunk_id=c.id, printed_page=c.page_start, rank=r)
                    for c, r in zip(chunks, ranks, strict=True)])
        db.commit()
        expected = [chunks[1].id, chunks[3].id, chunks[2].id]  # rank 1, 1 (by chunk id), then 2
    client = sign_in()
    attempt = start(client, ids)
    verdict = verdict_ids(seeded, answer(client, seeded, attempt, ids["1b"], NOTHING))["P1"]

    data = get_ok(client, f"/api/verdicts/{verdict}/explanation")
    assert [p["chunk_id"] for p in data["passages"]] == expected
