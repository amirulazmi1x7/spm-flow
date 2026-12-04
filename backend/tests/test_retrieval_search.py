"""retrieval.search over the demo seed: 4 Form 4 chapter 7 chunks (7.2 on p. 901, 7.3 on p. 902–903)."""

import pytest
from sqlalchemy import select

from app.models import TextbookChunk
from app.retrieval import search
from app.retrieval.search import tokenize


def test_lactic_acid_query_finds_the_fermentation_chunk(seeded):
    with seeded() as db:
        hits = search(db, "Why does lactic acid cause muscle fatigue?")
    assert hits[0].section_code == "7.3"
    assert hits[0].page_start == 902


def test_oxygen_debt_query_finds_the_oxygen_debt_chunk(seeded):
    with seeded() as db:
        hits = search(db, "oxygen debt")
    assert hits[0].page_start == 903
    assert "oxygen debt" in hits[0].text


def test_aerobic_query_finds_the_aerobic_chunk(seeded):
    with seeded() as db:
        hits = search(db, "glucose oxidised to carbon dioxide and water")
    assert hits[0].section_code == "7.2"
    assert "glucose is oxidised" in hits[0].text


def test_form_and_chapter_filters(seeded):
    with seeded() as db:
        assert search(db, "oxygen", form=5) == []
        assert search(db, "oxygen", chapter=8) == []
        hits = search(db, "oxygen", form=4, chapter=7)
    assert hits
    assert {(hit.form, hit.chapter) for hit in hits} == {(4, 7)}


def test_k_limits_and_hits_are_sorted_best_first(seeded):
    with seeded() as db:
        all_hits = search(db, "oxygen muscle energy")
        one = search(db, "oxygen muscle energy", k=1)
    assert len(all_hits) > 1
    assert [hit.score for hit in all_hits] == sorted((hit.score for hit in all_hits), reverse=True)
    assert one == all_hits[:1]


def test_no_match_returns_nothing(seeded):
    with seeded() as db:
        assert search(db, "") == []
        assert search(db, "what is the") == []
        assert search(db, "photosynthesis chloroplast") == []


def test_k_below_one_is_rejected(seeded):
    with seeded() as db, pytest.raises(ValueError):
        search(db, "oxygen", k=0)


def test_hit_fields_match_the_chunk_row(seeded):
    with seeded() as db:
        hit = search(db, "lactic acid", k=1)[0]
        row = db.scalar(select(TextbookChunk).where(TextbookChunk.id == hit.chunk_id))
    assert (hit.form, hit.chapter, hit.section_code) == (row.form, row.chapter, row.section_code)
    assert hit.type == row.type
    assert (hit.page_start, hit.page_end, hit.text) == (row.page_start, row.page_end, row.content)
    assert hit.score > 0


def test_tokenize_drops_stopwords_and_plurals():
    assert tokenize("The muscles AND cells, glass") == ["muscle", "cell", "glass"]
