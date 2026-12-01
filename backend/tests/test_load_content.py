"""load_content: the demo seed loads, a second run changes nothing, and the format is checked."""

import json
import shutil

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select

from app.auth.passwords import NO_PASSWORD, verify_password
from app.auth.routes import DEMO_ACCOUNTS
from app.core.config import get_settings
from app.ingestion.load_content import SEED_DIR, load_content
from app.ingestion.trial_paper import TrialPaper, sub_question_ref
from app.models import (
    Paper,
    PaperPage,
    SchemePoint,
    SchemePointPage,
    SubQuestion,
    TextbookChunk,
    TextbookPage,
    Topic,
    User,
)

TABLES = [Topic, User, Paper, PaperPage, SubQuestion, SchemePoint,
          TextbookPage, TextbookChunk, SchemePointPage]


@pytest.fixture
def volume(tmp_path, monkeypatch):
    monkeypatch.setenv("FILES_DIR", str(tmp_path / "data"))
    get_settings.cache_clear()
    yield tmp_path / "data"
    get_settings.cache_clear()


def counts(db) -> dict[str, int]:
    return {t.__tablename__: db.scalar(select(func.count()).select_from(t)) for t in TABLES}


def test_seed_loads_and_a_second_run_changes_nothing(db_session, volume):
    report = load_content(db_session, SEED_DIR)
    first = counts(db_session)
    assert first == {"topics": 3, "users": 4, "papers": 1, "paper_pages": 2, "sub_questions": 4,
                     "scheme_points": 10, "textbook_pages": 3, "textbook_chunks": 4,
                     "scheme_point_pages": 8}, report

    again = load_content(db_session, SEED_DIR)
    assert counts(db_session) == first
    assert again.loaded == {}


def test_seed_paper_is_published_with_refs_topics_pairs_and_notes(db_session, volume):
    load_content(db_session, SEED_DIR)
    paper = db_session.scalar(select(Paper))
    assert paper.status == "published" and paper.published_at is not None

    refs = db_session.scalars(select(SubQuestion.ref).order_by(SubQuestion.position)).all()
    assert refs == ["demo26-1a", "demo26-1b", "demo26-1c", "demo26-1d"]
    sub_a = db_session.scalar(select(SubQuestion).where(SubQuestion.ref == "demo26-1a"))
    assert sub_a.topic_id is not None
    assert sub_a.notes == [{"kind": "reject", "text": "wrong spelling of fermentation", "point_id": "P1"}]

    pairs = dict(db_session.execute(
        select(SchemePoint.code, SchemePoint.pair).join(SubQuestion).where(SubQuestion.ref == "demo26-1c")
    ).all())
    assert pairs == {"F1": None, "P1": "F1", "F2": None, "P2": "F2"}


def test_page_images_are_copied_onto_the_volume(db_session, volume):
    load_content(db_session, SEED_DIR)
    for path in db_session.scalars(select(PaperPage.image_path)).all():
        assert (volume / path).is_file()
    for path in db_session.scalars(select(TextbookPage.image_path)).all():
        assert path.startswith("textbook/form4/") and (volume / path).is_file()


def test_demo_accounts_get_a_password_only_when_one_is_given(db_session, volume):
    load_content(db_session, SEED_DIR)
    assert set(db_session.scalars(select(User.password_hash))) == {NO_PASSWORD}


def test_demo_password_is_hashed_with_argon2(db_session, volume):
    load_content(db_session, SEED_DIR, demo_password="a long demo password")
    stored = db_session.scalar(select(User.password_hash).where(User.email == "admin@demo.test"))
    assert stored.startswith("$argon2id$")
    assert verify_password(stored, "a long demo password")
    assert not verify_password(stored, "wrong")
    assert not verify_password(NO_PASSWORD, "")


def test_seed_accounts_match_the_stub_sign_in():
    accounts = json.loads((SEED_DIR / "accounts.json").read_text())
    assert {a["email"]: (a["role"], a["approved"]) for a in accounts} == DEMO_ACCOUNTS


def test_topic_titles_are_updated_by_a_later_pack(db_session, volume, tmp_path):
    load_content(db_session, SEED_DIR)
    pack = tmp_path / "pack"
    pack.mkdir()
    topic = {"form": 4, "chapter": 7, "chapter_title": "Cellular Respiration",
             "section_code": "7.3", "title": "Fermentation (real)"}
    (pack / "topics.json").write_text(json.dumps([topic]))
    load_content(db_session, pack)
    assert db_session.scalar(select(Topic.title).where(Topic.section_code == "7.3")) == "Fermentation (real)"


def test_a_bad_pack_loads_nothing(db_session, volume, tmp_path):
    pack = tmp_path / "pack"
    shutil.copytree(SEED_DIR, pack)
    links = json.loads((pack / "textbook/scheme_point_pages.json").read_text())
    links.append({"ref": "demo26-1b", "point": "P9", "chunk_key": "aerobic", "printed_page": 901, "rank": 2})
    (pack / "textbook/scheme_point_pages.json").write_text(json.dumps(links))
    with pytest.raises(ValueError, match="no point demo26-1b P9"):
        load_content(db_session, pack)
    assert set(counts(db_session).values()) == {0}


# --- the trial-paper format ------------------------------------------------------------------

def seed_paper() -> dict:
    return json.loads((SEED_DIR / "papers/demo-2026.json").read_text())


def sub(doc: dict, label: str) -> dict:
    return next(s for s in doc["questions"][0]["sub_questions"] if s["label"] == label)


def test_seed_paper_is_valid():
    TrialPaper.model_validate(seed_paper())


@pytest.mark.parametrize("break_it,message", [
    (lambda d: sub(d, "c")["points"][1].update(pair="F9"), "pairs with unknown point F9"),
    (lambda d: sub(d, "b")["rule"].update(n=5), "any 5 of only 4 points"),
    (lambda d: sub(d, "a")["notes"][0].update(point_id="P7"), "unknown point P7"),
    (lambda d: sub(d, "b")["points"][1].update(id="P1"), "point ids repeat"),
    (lambda d: sub(d, "a")["rule"].update(n=1), "not allowed for all"),
    (lambda d: sub(d, "a").update(extra_field=1), "Extra inputs are not permitted"),
])
def test_inconsistent_papers_are_rejected(break_it, message):
    doc = seed_paper()
    break_it(doc)
    with pytest.raises(ValidationError, match=message):
        TrialPaper.model_validate(doc)


@pytest.mark.parametrize("prefix,number,label,ref", [
    ("sel25", 2, "a(iii)", "sel25-2a-iii"), ("kl26", 2, "b", "kl26-2b"), ("demo26", 1, "a(i)", "demo26-1a-i"),
])
def test_sub_question_ref(prefix, number, label, ref):
    assert sub_question_ref(prefix, number, label) == ref
