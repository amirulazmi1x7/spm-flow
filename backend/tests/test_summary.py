"""Practice summary on the demo seed (spec: docs/plans/practice-summary.md).

The demo paper (demo26) has three text sub-questions, all in Form 4 chapter 7:
1a = 1 mark; 1b = 3 marks, any 3 of 4 points; 1c = 2 marks. The fake model hits a point when
one of its key words is in the answer and otherwise misses it ("absent"); it never says "close",
so test 8 edits a verdict directly.
"""

from types import SimpleNamespace

import pytest
from sqlalchemy import delete, select

from app.models import Paper, PointVerdict, SchemePoint, SchemePointPage, SubQuestion
from app.summary.service import chapter_of

FULL = {
    "1a": "Lactic acid fermentation",
    "1b": "Oxygen is used faster than supplied, so lactic acid accumulates; the oxygen debt means "
          "extra oxygen is needed to oxidise the lactic acid.",
}
NOTHING = "I am not sure."


@pytest.fixture
def ids(seeded) -> dict[str, int]:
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


def start(client, ids, fresh: bool = False) -> int:
    return client.post("/api/attempts", json={"paper_id": ids["paper"], "start_fresh": fresh}).json()["id"]


def answer(client, seeded, attempt: int, sub_id: int, body: str) -> int:
    """Save and mark one answer; returns the marked answer row's id."""
    assert client.put(f"/api/attempts/{attempt}/answers/{sub_id}", json={"body": body}).status_code == 200
    answer_id = client.post(f"/api/attempts/{attempt}/sub-questions/{sub_id}/mark").json()["answer_id"]
    run_worker(seeded)
    return answer_id


def summary(client, attempt: int | None = None) -> dict:
    url = f"/api/attempts/{attempt}/summary" if attempt else "/api/me/summary"
    response = client.get(url)
    assert response.status_code == 200, response.text
    return response.json()


# 1 -----------------------------------------------------------------------------------------------

def test_nothing_marked_gives_an_empty_summary(sign_in, ids):
    client = sign_in()
    attempt = start(client, ids)
    client.put(f"/api/attempts/{attempt}/answers/{ids['1a']}", json={"body": "draft only"})
    for data in (summary(client, attempt), summary(client)):
        assert (data["topics"], data["wording_to_practise"]) == ([], [])
        assert data["disclaimer"]
    assert summary(client, attempt)["scope"] == "attempt"
    assert (summary(client)["scope"], summary(client)["attempt_id"]) == ("all", None)


# 2 -----------------------------------------------------------------------------------------------

def test_one_chapter_matches_the_results_marks(sign_in, seeded, ids):
    client = sign_in()
    attempt = start(client, ids)
    answer_id = answer(client, seeded, attempt, ids["1a"], FULL["1a"])
    marks = client.get(f"/api/answers/{answer_id}/result").json()["marks_awarded"]

    [topic] = summary(client, attempt)["topics"]
    assert (topic["topic"]["form"], topic["topic"]["chapter"], topic["topic"]["section_code"]) == (4, 7, "7")
    assert topic["topic"]["title"] == topic["topic"]["chapter_title"]
    assert topic["first_try"] == {"earned": marks, "total": 1}
    assert topic["after_feedback"] is None
    assert topic["paper_count"] == 1


# 3 -----------------------------------------------------------------------------------------------

def test_a_rewrite_sets_after_feedback_and_keeps_the_first_try(sign_in, seeded, ids):
    client = sign_in()
    attempt = start(client, ids)
    answer(client, seeded, attempt, ids["1b"], NOTHING)
    answer(client, seeded, attempt, ids["1a"], FULL["1a"])  # never rewritten: counts once in both
    first = summary(client, attempt)["topics"][0]["first_try"]
    answer(client, seeded, attempt, ids["1b"], FULL["1b"])

    [topic] = summary(client, attempt)["topics"]
    assert topic["first_try"] == first == {"earned": 1, "total": 4}
    assert topic["after_feedback"] == {"earned": 4, "total": 4}


# 4 -----------------------------------------------------------------------------------------------

def test_a_teacher_award_on_the_first_try_counts(sign_in, seeded, ids):
    student = sign_in()
    attempt = start(student, ids)
    answer_id = answer(student, seeded, attempt, ids["1b"], "Oxygen debt.")
    result = student.get(f"/api/answers/{answer_id}/result").json()
    before = summary(student, attempt)["topics"][0]["first_try"]
    missed = next(p for p in result["points"] if not p["counted"])

    review = student.post(f"/api/verdicts/{missed['verdict_id']}/review-requests",
                          json={"reason": "I meant the same thing."}).json()
    teacher = sign_in("teacher@demo.test")
    decided = teacher.post(f"/api/teacher/review-requests/{review['id']}/decision",
                           json={"decision": "award", "comment": "Fair."})
    assert decided.status_code == 200, decided.text

    after = summary(student, attempt)["topics"][0]["first_try"]
    assert after == {"earned": min(before["earned"] + 1, 3), "total": 3}


# 5 -----------------------------------------------------------------------------------------------

def test_any_n_counts_out_of_n(sign_in, seeded, ids):
    client = sign_in()
    attempt = start(client, ids)
    answer(client, seeded, attempt, ids["1b"], FULL["1b"])  # all 4 points hit, "any 3 of 4"
    assert summary(client, attempt)["topics"][0]["first_try"] == {"earned": 3, "total": 3}


# 6 -----------------------------------------------------------------------------------------------

def test_enough_practice_starts_at_five_points(sign_in, seeded, ids):
    four = sign_in("four@demo.test")
    attempt = start(four, ids)
    answer(four, seeded, attempt, ids["1a"], NOTHING)
    answer(four, seeded, attempt, ids["1b"], NOTHING)
    [topic] = summary(four)["topics"]
    assert (topic["first_try"]["total"], topic["enough_practice"]) == (4, False)

    five = sign_in("five@demo.test")
    attempt = start(five, ids)
    answer(five, seeded, attempt, ids["1b"], NOTHING)
    answer(five, seeded, attempt, ids["1c"], NOTHING)
    [topic] = summary(five)["topics"]
    assert (topic["first_try"]["total"], topic["enough_practice"]) == (5, True)


# 7 -----------------------------------------------------------------------------------------------

def test_summaries_are_private(sign_in, seeded, ids):
    owner = sign_in()
    attempt = start(owner, ids)
    answer(owner, seeded, attempt, ids["1a"], FULL["1a"])

    other = sign_in("other.student@demo.test")
    response = other.get(f"/api/attempts/{attempt}/summary")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"
    assert summary(other)["topics"] == []
    assert sign_in("teacher@demo.test").get("/api/me/summary").status_code == 403


def test_all_scope_combines_attempts_and_counts_papers(sign_in, seeded, ids):
    client = sign_in()
    first = start(client, ids)
    answer(client, seeded, first, ids["1a"], FULL["1a"])
    second = start(client, ids, fresh=True)
    answer(client, seeded, second, ids["1a"], NOTHING)

    [topic] = summary(client)["topics"]
    assert topic["first_try"]["total"] == 2  # two first tries of 1a
    assert topic["paper_count"] == 1  # the same paper
    assert summary(client, second)["topics"][0]["first_try"]["total"] == 1


# 8 -----------------------------------------------------------------------------------------------

def test_wording_comes_from_close_points_and_never_reveals_a_miss(sign_in, seeded, ids):
    client = sign_in()
    attempt = start(client, ids)
    answer_id = answer(client, seeded, attempt, ids["1b"], "The muscles get tired.")
    with seeded() as db:
        verdicts = {p.code: v for v, p in db.execute(
            select(PointVerdict, SchemePoint)
            .join(SchemePoint, PointVerdict.scheme_point_id == SchemePoint.id)
            .where(PointVerdict.answer_id == answer_id))}
        close = verdicts["P2"]
        close.verdict, close.issue, close.quote, close.awarded = "close", "loose_wording", "get tired", False
        hidden = {db.get(SchemePoint, v.scheme_point_id).text for code, v in verdicts.items()
                  if code != "P2" and not v.awarded}
        expected = db.get(SchemePoint, close.scheme_point_id).text
        db.commit()

    data = summary(client, attempt)
    assert data["wording_to_practise"] == [{"you_wrote": "get tired", "scheme_expects": expected}]
    text = str(data)
    for scheme_text in hidden:
        assert scheme_text not in text
    issues = {i["issue"]: i["count"] for i in data["topics"][0]["common_issues"]}
    assert issues["loose_wording"] == 1
    assert data["topics"][0]["pages_to_read"]  # missed points link to pages 902/903
    assert {p["printed_page"] for p in data["topics"][0]["pages_to_read"]} <= {901, 902, 903}


# 9 -----------------------------------------------------------------------------------------------

def _point(pid: int, position: int):
    return SimpleNamespace(id=pid, position=position)


def test_chapter_of_prefers_the_own_topic_then_votes():
    points = [_point(1, 1), _point(2, 2), _point(3, 3)]
    links = {1: (4, 7, 140), 2: (5, 2, 30), 3: (5, 2, 31)}
    assert chapter_of((4, 9), points, links) == (4, 9)
    assert chapter_of(None, points, links) == (5, 2)  # majority
    tie = {1: (5, 2, 30), 2: (4, 7, 140)}
    assert chapter_of(None, points, tie) == (5, 2)  # tie → earliest point
    assert chapter_of(None, list(reversed(points)), tie) == (5, 2)  # order of input doesn't matter
    assert chapter_of(None, points, {}) is None


# 10 ----------------------------------------------------------------------------------------------

def test_a_sub_question_without_topic_or_links_is_left_out(sign_in, seeded, ids):
    with seeded() as db:
        sub = db.get(SubQuestion, ids["1a"])
        sub.topic_id = None
        point_ids = list(db.scalars(select(SchemePoint.id).where(SchemePoint.sub_question_id == sub.id)))
        db.execute(delete(SchemePointPage).where(SchemePointPage.scheme_point_id.in_(point_ids)))
        db.commit()
    client = sign_in()
    attempt = start(client, ids)
    answer(client, seeded, attempt, ids["1a"], FULL["1a"])
    answer(client, seeded, attempt, ids["1b"], FULL["1b"])

    [topic] = summary(client, attempt)["topics"]  # only 1b, chapter 7 from its own topic
    assert topic["first_try"]["total"] == 3


def test_a_sub_question_without_topic_gets_its_chapter_from_links(sign_in, seeded, ids):
    with seeded() as db:
        db.get(SubQuestion, ids["1b"]).topic_id = None
        db.commit()
    client = sign_in()
    attempt = start(client, ids)
    answer(client, seeded, attempt, ids["1b"], NOTHING)
    [topic] = summary(client, attempt)["topics"]
    assert (topic["topic"]["form"], topic["topic"]["chapter"]) == (4, 7)  # the seed's chunks are ch 7
