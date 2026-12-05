"""GET /sub-questions/{id}/study-pages over the demo seed (team-written text, printed pages 901–903)."""

from sqlalchemy import select

from app.models import Paper, SchemePoint, SchemePointPage, SubQuestion, TextbookChunk


def sub_id(sessions, ref: str) -> int:
    with sessions() as db:
        return db.scalar(select(SubQuestion.id).where(SubQuestion.ref == ref))


def test_pages_come_from_scheme_point_links_without_scheme_text(seeded, sign_in):
    response = sign_in().get(f"/api/sub-questions/{sub_id(seeded, 'demo26-1b')}/study-pages")
    assert response.status_code == 200
    body = response.json()
    assert body["pages"] == [{"form": 4, "printed_page": 902}, {"form": 4, "printed_page": 903}]
    assert body["topic"]["section_code"] == "7.3"
    with seeded() as db:
        point_texts = db.scalars(select(SchemePoint.text)).all()
    assert not any(text in response.text for text in point_texts)
    assert "P1" not in response.text


def test_best_rank_first_then_pages_more_points_link_to(seeded, sign_in):
    sid = sub_id(seeded, "demo26-1b")
    with seeded() as db:
        points = db.scalars(select(SchemePoint).where(SchemePoint.sub_question_id == sid)
                            .order_by(SchemePoint.position)).all()
        chunk = db.scalar(select(TextbookChunk).where(TextbookChunk.page_start == 901).limit(1))
        # 901 is every point's 2nd match: more points than 902/903, but a worse rank.
        for point in points:
            db.add(SchemePointPage(scheme_point_id=point.id, chunk_id=chunk.id, printed_page=901, rank=2))
        # 903 gets a third point at rank 1, so it now beats 902 (two points).
        chunk_903 = db.scalar(select(TextbookChunk.id).where(TextbookChunk.page_start == 903))
        db.add(SchemePointPage(scheme_point_id=points[0].id, chunk_id=chunk_903, printed_page=903, rank=1))
        db.commit()
    pages = sign_in().get(f"/api/sub-questions/{sid}/study-pages").json()["pages"]
    assert [p["printed_page"] for p in pages] == [903, 902, 901]


def test_without_links_the_topic_pages_are_used(seeded, sign_in):
    sid = sub_id(seeded, "demo26-1d")  # no scheme_point_pages rows in the seed
    body = sign_in().get(f"/api/sub-questions/{sid}/study-pages").json()
    assert body["topic"]["section_code"] == "7.2"
    assert body["pages"] == [{"form": 4, "printed_page": 901}]


def test_unpublished_paper_is_not_found(seeded, sign_in):
    sid = sub_id(seeded, "demo26-1b")
    with seeded() as db:
        db.scalar(select(Paper)).status = "unpublished"
        db.commit()
    response = sign_in().get(f"/api/sub-questions/{sid}/study-pages")
    assert response.status_code == 404
    assert sign_in().get("/api/sub-questions/999999/study-pages").status_code == 404


def test_teacher_is_forbidden(seeded, sign_in):
    sid = sub_id(seeded, "demo26-1b")
    assert sign_in("teacher@demo.test").get(f"/api/sub-questions/{sid}/study-pages").status_code == 403
