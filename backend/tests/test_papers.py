"""Paper library, paper structure and page images on the demo seed.

The demo paper (demo26) is published with one question: 1a, 1b and 1c are text answers;
1d is a graph. Its question PDF has one page; the seed has Form 4 textbook pages 901–903.
"""

import pytest
from sqlalchemy import select

from app.models import Paper, SubQuestion


@pytest.fixture
def paper_id(seeded) -> int:
    with seeded() as db:
        return db.scalar(select(Paper.id))


def _set_status(seeded, paper_id: int, status: str) -> None:
    with seeded() as db:
        db.get(Paper, paper_id).status = status
        db.commit()


# --- library ----------------------------------------------------------------------------------

def test_library_lists_published_papers_with_counts(sign_in, paper_id):
    papers = sign_in().get("/api/papers").json()
    assert papers == [{
        "id": paper_id, "source": "SPM Flow demo", "year": 2026, "paper_code": "4551/2", "section": "A",
        "total_marks": 7, "question_count": 1, "question_page_count": 1,
    }]


@pytest.mark.parametrize("status", ["unpublished", "needs_check", "extracting"])
def test_library_hides_papers_that_are_not_published(sign_in, seeded, paper_id, status):
    _set_status(seeded, paper_id, status)
    assert sign_in().get("/api/papers").json() == []


def test_library_needs_sign_in(sign_in):
    client = sign_in()
    client.post("/api/auth/logout")
    response = client.get("/api/papers")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "not_signed_in"


# --- paper detail -----------------------------------------------------------------------------

def test_paper_has_questions_and_sub_questions_in_order_without_the_scheme(sign_in, paper_id):
    response = sign_in().get(f"/api/papers/{paper_id}")
    assert response.status_code == 200
    paper = response.json()
    assert paper["id"] == paper_id and paper["question_count"] == 1
    [question] = paper["questions"]
    assert question["number"] == 1 and question["question_pages"]
    subs = question["sub_questions"]
    assert [s["ref"] for s in subs] == ["demo26-1a", "demo26-1b", "demo26-1c", "demo26-1d"]
    assert [s["markable"] for s in subs] == [True, True, True, False]
    assert subs[3]["answer_type"] == "graph"
    text = response.text.lower()
    for scheme_field in ("scheme_kind", "scheme_points", "hint", "alternatives", "notes"):
        assert scheme_field not in text


def test_sub_question_topics_come_from_the_syllabus(sign_in, seeded, paper_id):
    with seeded() as db:
        expected = {s.ref: s.topic_id is not None for s in db.scalars(select(SubQuestion))}
    subs = sign_in().get(f"/api/papers/{paper_id}").json()["questions"][0]["sub_questions"]
    assert {s["ref"]: s["topic"] is not None for s in subs} == expected
    for s in subs:
        if s["topic"]:
            assert s["topic"]["form"] in (4, 5) and s["topic"]["section_code"]


def test_unknown_paper_is_not_found(sign_in):
    response = sign_in().get("/api/papers/999999")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_unpublished_paper_is_hidden_from_a_student_without_an_attempt(sign_in, seeded, paper_id):
    _set_status(seeded, paper_id, "unpublished")
    assert sign_in().get(f"/api/papers/{paper_id}").status_code == 404
    assert sign_in().get(f"/api/papers/{paper_id}/pages/1").status_code == 404


def test_unpublished_paper_stays_readable_for_a_student_with_an_attempt(sign_in, seeded, paper_id):
    student = sign_in()
    assert student.post("/api/attempts", json={"paper_id": paper_id}).status_code == 201
    _set_status(seeded, paper_id, "unpublished")

    assert student.get("/api/papers").json() == []
    assert student.get(f"/api/papers/{paper_id}").status_code == 200
    assert student.get(f"/api/papers/{paper_id}/pages/1").status_code == 200
    # Another student's attempt doesn't count.
    assert sign_in("someone.else@demo.test").get(f"/api/papers/{paper_id}").status_code == 404


def test_a_draft_paper_is_hidden_even_from_teachers_and_admins(sign_in, seeded, paper_id):
    _set_status(seeded, paper_id, "needs_check")
    for email in ("teacher@demo.test", "admin@demo.test"):
        assert sign_in(email).get(f"/api/papers/{paper_id}").status_code == 404


# --- page images ------------------------------------------------------------------------------

def test_question_page_is_the_image_from_the_data_volume(sign_in, paper_id):
    response = sign_in().get(f"/api/papers/{paper_id}/pages/1")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/svg+xml")
    assert response.content.lstrip().startswith(b"<")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "sandbox" in response.headers["content-security-policy"]


def test_missing_question_page_is_not_found(sign_in, paper_id):
    client = sign_in()
    assert client.get(f"/api/papers/{paper_id}/pages/2").status_code == 404
    assert client.get(f"/api/papers/{paper_id}/pages/0").status_code == 422


def test_scheme_pages_are_never_served_here(sign_in, seeded, paper_id):
    """The scheme's page 1 is on the volume too; this route serves the question's page 1."""
    from app.core import files
    from app.models import PaperPage
    with seeded() as db:
        paths = dict(db.execute(select(PaperPage.kind, PaperPage.image_path)
                                .where(PaperPage.paper_id == paper_id, PaperPage.page_no == 1)).all())
    assert set(paths) == {"question", "scheme"}
    served = sign_in().get(f"/api/papers/{paper_id}/pages/1").content
    assert served == files.resolve(paths["question"]).read_bytes()
    assert served != files.resolve(paths["scheme"]).read_bytes()


def test_page_whose_file_is_gone_is_not_found(sign_in, seeded, paper_id):
    from app.core import files
    from app.models import PaperPage
    with seeded() as db:
        path = db.scalar(select(PaperPage.image_path).where(PaperPage.paper_id == paper_id,
                                                            PaperPage.kind == "question"))
    files.resolve(path).unlink()
    assert sign_in().get(f"/api/papers/{paper_id}/pages/1").status_code == 404


def test_textbook_page_by_printed_page(sign_in):
    client = sign_in()
    response = client.get("/api/textbook/4/pages/901")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/")
    assert client.get("/api/textbook/4/pages/1").status_code == 404
    assert client.get("/api/textbook/5/pages/901").status_code == 404
    assert client.get("/api/textbook/3/pages/901").status_code == 422


def test_page_images_need_sign_in(sign_in, paper_id):
    client = sign_in()
    client.post("/api/auth/logout")
    assert client.get(f"/api/papers/{paper_id}/pages/1").status_code == 401
    assert client.get("/api/textbook/4/pages/901").status_code == 401
