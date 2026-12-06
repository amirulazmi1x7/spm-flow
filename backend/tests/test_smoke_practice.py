"""Smoke test: the Dec 2 flow on the demo seed, as Amirul's practice screen drives it.

Sign in → start → type → reload and find it saved → Mark → poll → result → Mark all written
→ poll → results. Paper and sub-question IDs come from the seeded database (the papers/ read
API is Amirul's). The worker runs one round between polls, as it would in the background.
"""

from sqlalchemy import select

from app.jobs.worker import run_once
from app.marking.handler import mark_answer_handler
from app.models import Paper, SubQuestion


def test_practise_mark_and_see_results_on_the_demo_seed(seeded, sign_in):
    with seeded() as db:
        paper_id = db.scalar(select(Paper.id).where(Paper.source == "SPM Flow demo"))
        sub = {s.ref: s.id for s in db.scalars(select(SubQuestion))}
    handlers = {"mark_answer": mark_answer_handler()}

    def poll(client, attempt: int) -> dict:
        for _ in range(10):
            status = client.get(f"/api/attempts/{attempt}/status").json()
            if not status["still_marking"]:
                return status
            run_once(seeded, "smoke-worker", handlers)
        raise AssertionError("still marking after 10 polls")

    # Open the paper and type an answer.
    client = sign_in()
    attempt = client.post("/api/attempts", json={"paper_id": paper_id}).json()
    saved = client.put(f"/api/attempts/{attempt['id']}/answers/{sub['demo26-1a']}",
                       json={"body": "Lactic acid fermentation"})
    assert saved.status_code == 200

    # Reload: "Continue" finds the attempt and the saved answer.
    client = sign_in()
    resumed = client.post("/api/attempts", json={"paper_id": paper_id}).json()
    assert resumed["id"] == attempt["id"]
    assert [a["body"] for a in resumed["answers"]] == ["Lactic acid fermentation"]

    # Mark one answer, poll, and read the result.
    queued = client.post(f"/api/attempts/{attempt['id']}/sub-questions/{sub['demo26-1a']}/mark")
    assert queued.status_code == 202
    status = poll(client, attempt["id"])
    assert status["sub_questions"][0]["marking_status"] == "marked"
    result = client.get(f"/api/answers/{queued.json()['answer_id']}/result").json()
    assert (result["marks_awarded"], result["points"][0]["verdict"]) == (1, "hit")

    # Answer two more and the graph, then "Mark all written answers".
    for ref, body in [("demo26-1b", "The athlete has an oxygen debt"),
                      ("demo26-1c", "Regular aerobic training makes the heart more efficient"),
                      ("demo26-1d", "Drawn on paper")]:
        client.put(f"/api/attempts/{attempt['id']}/answers/{sub[ref]}", json={"body": body})
    bulk = client.post(f"/api/attempts/{attempt['id']}/mark-written").json()["queued"]
    assert [q["sub_question_id"] for q in bulk] == [sub["demo26-1b"], sub["demo26-1c"]]

    status = poll(client, attempt["id"])
    assert [s["marking_status"] for s in status["sub_questions"]] == ["marked", "marked", "marked", "draft"]
    for q in bulk:
        result = client.get(f"/api/answers/{q['answer_id']}/result").json()
        assert result["marking_status"] == "marked"
        assert result["points"] and all(p["reason"].startswith("Mock marking") for p in result["points"])
    progress = client.get(f"/api/attempts/{attempt['id']}").json()["progress"]
    assert (progress["marked"], progress["markable"]) == (3, 3)
