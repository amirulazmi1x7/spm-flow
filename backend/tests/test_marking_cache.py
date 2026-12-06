"""The marking cache in the worker path (docs/plans/feedback-and-cache.md, "Marking cache").

Demo seed, mock model. 1b is "any 3 of 4": "Oxygen debt" hits P1 and P3 in mock mode. 1a has one
point ("Lactic acid fermentation"): "Glucose" misses it.
"""

from dataclasses import replace
from functools import partial

import pytest
from sqlalchemy import func, select

from app.jobs.worker import run_once
from app.llm import LlmError
from app.marking import cache
from app.marking.handler import mark_answer_handler
from app.marking.service import default_mock_reply, load_context, mark_sub_question
from app.models import (
    AcceptedWording,
    Answer,
    LlmCall,
    Paper,
    PointVerdict,
    ReviewRequest,
    SchemePoint,
    SchemePointPage,
    SubQuestion,
    User,
)


@pytest.fixture
def ids(seeded) -> dict[str, int]:
    with seeded() as db:
        found = {"paper": db.scalar(select(Paper.id))}
        for sub in db.scalars(select(SubQuestion)):
            found[sub.ref.removeprefix("demo26-")] = sub.id
    return found


class CountingMarker:
    """The real marker (mock model), counting how often the worker had to call it."""

    def __init__(self, **kwargs):
        self.calls = 0
        self.kwargs = kwargs

    def __call__(self, db, sub_question_id, answer_text, **kw):
        self.calls += 1
        return mark_sub_question(db, sub_question_id, answer_text, **self.kwargs, **kw)


@pytest.fixture
def marker() -> CountingMarker:
    return CountingMarker()


@pytest.fixture
def submit(sign_in, ids, seeded, marker):
    """submit(email, sub, body) → the answer ID, after saving, Mark and one worker round."""

    def run(email: str, sub: str, body: str, *, handler_marker=None, lease_seconds: int = 120) -> int:
        client = sign_in(email)
        attempt = client.post("/api/attempts", json={"paper_id": ids["paper"]}).json()["id"]
        client.put(f"/api/attempts/{attempt}/answers/{ids[sub]}", json={"body": body})
        answer_id = client.post(f"/api/attempts/{attempt}/sub-questions/{ids[sub]}/mark").json()["answer_id"]
        handler = mark_answer_handler(marker=handler_marker or marker, lease_seconds=lease_seconds)
        assert run_once(seeded, "w", {"mark_answer": handler}) is not None
        return answer_id

    return run


A, B, C = "student@demo.test", "b.student@example.test", "c.student@example.test"


def llm_calls(seeded) -> int:
    with seeded() as db:
        return db.scalar(select(func.count()).select_from(LlmCall))


def stored(seeded, answer_id: int) -> tuple[Answer, list[tuple]]:
    with seeded() as db:
        answer = db.get_one(Answer, answer_id)
        verdicts = db.execute(select(PointVerdict.id, SchemePoint.code, PointVerdict.verdict,
                                     PointVerdict.issue, PointVerdict.quote, PointVerdict.awarded,
                                     PointVerdict.reason, PointVerdict.model, PointVerdict.prompt_version,
                                     PointVerdict.note, PointVerdict.intended_term, PointVerdict.quote_found)
                              .join(SchemePoint).where(PointVerdict.answer_id == answer_id)
                              .order_by(SchemePoint.position)).all()
    return answer, [tuple(v) for v in verdicts]


# --- hits -------------------------------------------------------------------------------------------

def test_an_identical_answer_reuses_the_verdicts_without_a_model_call(submit, seeded, marker):
    first = submit(A, "1b", "Oxygen debt")
    calls = llm_calls(seeded)
    second = submit(B, "1b", "Oxygen debt")

    assert marker.calls == 1 and llm_calls(seeded) == calls  # no gateway call, no fake usage row
    source, source_verdicts = stored(seeded, first)
    copy, copy_verdicts = stored(seeded, second)
    assert (copy.marking_status, copy.marks_awarded) == ("marked", source.marks_awarded)
    assert copy.marking_key == source.marking_key is not None
    assert [v[1:] for v in copy_verdicts] == [v[1:] for v in source_verdicts]  # same decisions, model, prompt
    assert {v[0] for v in copy_verdicts}.isdisjoint(v[0] for v in source_verdicts)  # its own rows
    assert copy_verdicts[0][7:9] == ("mock", "marking-v1")  # provenance of the reused result


def test_a_copy_keeps_notes_from_the_scoring_rules(submit, seeded, marker):
    first = submit(A, "1c", "Regular aerobic training")  # a fact without its explanation (F + P)
    second = submit(B, "1c", "Regular aerobic training")
    source, copy = stored(seeded, first)[1], stored(seeded, second)[1]
    assert marker.calls == 1
    assert [v[1:] for v in copy] == [v[1:] for v in source]
    assert any(v[9] for v in copy)  # a pairing note was copied, not recomputed away


def test_case_and_symbols_are_part_of_the_answer(submit, seeded, marker):
    first = submit(A, "1b", "Oxygen debt")
    second = submit(B, "1b", "oxygen debt")
    assert marker.calls == 2
    assert stored(seeded, first)[0].marking_key != stored(seeded, second)[0].marking_key


def test_a_teacher_award_on_the_source_is_not_copied(submit, seeded):
    first = submit(A, "1a", "Glucose")
    with seeded() as db:  # a teacher awards the missed point on review; marks are recounted
        verdict = db.scalar(select(PointVerdict).where(PointVerdict.answer_id == first))
        student = db.scalar(select(User.id).where(User.email == A))
        db.add(ReviewRequest(point_verdict_id=verdict.id, student_id=student, reason="Same idea",
                             status="awarded", teacher_comment="Accepted"))
        db.get_one(Answer, first).marks_awarded = 1
        db.commit()

    second = submit(B, "1a", "Glucose")
    copy, verdicts = stored(seeded, second)
    assert copy.marks_awarded == 0
    assert [(v[2], v[5]) for v in verdicts] == [("miss", False)]  # the AI's decision only
    with seeded() as db:
        assert db.scalar(select(func.count()).select_from(ReviewRequest)
                         .join(PointVerdict).where(PointVerdict.answer_id == second)) == 0


def test_a_failed_answer_is_never_a_source(submit, seeded, marker):
    def timing_out(db, sub_question_id, answer_text, **_):
        raise LlmError("timeout")

    failed = submit(A, "1b", "Oxygen debt", handler_marker=timing_out)
    answer, verdicts = stored(seeded, failed)
    assert (answer.marking_status, answer.marking_key, verdicts) == ("failed", None, [])
    submit(B, "1b", "Oxygen debt")
    assert marker.calls == 1


def test_a_hit_after_a_lost_lease_commits_nothing(submit, seeded, marker):
    submit(A, "1b", "Oxygen debt")
    late = submit(B, "1b", "Oxygen debt", lease_seconds=-1)  # the lease runs out before finishing
    answer, verdicts = stored(seeded, late)
    assert (answer.marking_status, answer.marking_key, verdicts) == ("marking", None, [])
    assert marker.calls == 1


def test_mark_sub_question_never_reads_the_cache(submit, seeded, ids):
    submit(A, "1b", "Oxygen debt")
    calls = llm_calls(seeded)
    with seeded() as db:
        mark_sub_question(db, ids["1b"], "Oxygen debt")  # what the evaluation runner calls
    assert llm_calls(seeded) == calls + 1


# --- invalidation -------------------------------------------------------------------------------------

def test_an_approved_accepted_wording_changes_the_key(submit, seeded, marker, ids):
    submit(A, "1b", "Oxygen debt")
    with seeded() as db:
        point = db.scalar(select(SchemePoint.id).where(SchemePoint.sub_question_id == ids["1b"]))
        db.add(AcceptedWording(scheme_point_id=point, wording="O2 debt", status="pending"))
        db.commit()
    submit(B, "1b", "Oxygen debt")
    assert marker.calls == 1  # a pending wording isn't in the prompt
    with seeded() as db:
        db.scalar(select(AcceptedWording)).status = "approved"
        db.commit()
    submit(C, "1b", "Oxygen debt")
    assert marker.calls == 2


def test_a_scheme_edit_or_changed_textbook_links_change_the_key(submit, seeded, marker, ids):
    submit(A, "1b", "Oxygen debt")
    with seeded() as db:
        point = db.scalar(select(SchemePoint).where(SchemePoint.sub_question_id == ids["1b"]))
        point.mandatory_terms = ["oxygen debt"]
        db.commit()
    submit(B, "1b", "Oxygen debt")
    assert marker.calls == 2
    with seeded() as db:
        db.delete(db.scalar(select(SchemePointPage).join(SchemePoint)
                            .where(SchemePoint.sub_question_id == ids["1b"])))
        db.commit()
    submit(C, "1b", "Oxygen debt")
    assert marker.calls == 3


def test_provider_model_logic_version_and_scoring_settings_change_the_key(seeded, ids, monkeypatch):
    with seeded() as db:
        context = load_context(db, ids["1b"], "Oxygen debt")
    key = partial(cache.marking_key, context, sub_question_id=ids["1b"], answer_text="Oxygen debt")
    base = key(provider="mock", model="mock")
    assert base == key(provider="mock", model="mock")
    assert len({base, key(provider="vertex", model="mock"),
                key(provider="vertex", model="gemini-3.5-flash-lite"),
                key(provider="vertex", model="gemini-3.5-flash")}) == 4
    assert cache.marking_key(context, sub_question_id=ids["1a"], answer_text="Oxygen debt",
                             provider="mock", model="mock") != base
    with monkeypatch.context() as m:
        m.setattr(cache, "MARKING_LOGIC_VERSION", "marking-logic-2")
        assert key(provider="mock", model="mock") != base
    with monkeypatch.context() as m:
        m.setattr(cache, "FP_PAIRING_STRICT", True)
        assert key(provider="mock", model="mock") != base
    assert cache.marking_key(replace(context, marks=4), sub_question_id=ids["1b"], answer_text="Oxygen debt",
                             provider="mock", model="mock") != base


def test_the_lookup_model_follows_the_provider():
    from app.core.config import Settings

    assert cache.selected_model(Settings(model_provider="mock")) == "mock"
    assert cache.selected_model(Settings(model_provider="vertex", llm_marking_model="gemini-x")) == "gemini-x"


def test_a_scheme_change_during_marking_keeps_the_old_inputs_key(submit, seeded, marker, ids):
    with seeded() as db:
        before = load_context(db, ids["1b"], "Oxygen debt")

    marked_text = []

    def recording_reply(context):
        marked_text.append(context.points[0].text)
        return default_mock_reply(context)

    def edited_meanwhile(db, sub_question_id, answer_text, **kw):
        with seeded() as other:  # an admin corrects the scheme just before the model call
            point = other.scalar(select(SchemePoint).where(SchemePoint.sub_question_id == sub_question_id))
            point.text = f"{point.text} (corrected)"
            other.commit()
        return marker(db, sub_question_id, answer_text, mock_reply=recording_reply, **kw)

    first = submit(A, "1b", "Oxygen debt", handler_marker=edited_meanwhile)
    assert marked_text == [before.points[0].text]  # the model got the context the key was taken from
    old_key = cache.marking_key(before, sub_question_id=ids["1b"], answer_text="Oxygen debt",
                                provider="mock", model="mock")
    assert stored(seeded, first)[0].marking_key == old_key  # the inputs it was marked with
    submit(B, "1b", "Oxygen debt")
    assert marker.calls == 2  # never reused for the corrected scheme


def test_a_context_for_another_answer_is_refused(seeded, ids):
    with seeded() as db:
        context = load_context(db, ids["1b"], "Oxygen debt")
        with pytest.raises(ValueError, match="different answer"):
            mark_sub_question(db, ids["1b"], "oxygen debt", context=context)
