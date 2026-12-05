"""retrieval: `rank()` on in-memory chunks (no database), and `search()` over the demo seed
(4 Form 4 chapter 7 chunks: 7.2 on p. 901, 7.3 on p. 902–903)."""

from dataclasses import dataclass

import pytest
from sqlalchemy import select

from app.models import TextbookChunk
from app.retrieval import rank, search
from app.retrieval.search import tokenize


@dataclass(frozen=True)
class Chunk:
    id: int
    form: int
    chapter: int
    section_code: str
    content: str
    type: str = "text"
    page_start: int = 1
    page_end: int = 1


CHUNKS = [
    Chunk(1, 4, 7, "7.2", "Aerobic respiration: glucose is oxidised to carbon dioxide and water."),
    Chunk(2, 4, 7, "7.3", "Lactic acid accumulates in muscles and causes muscle fatigue."),
    Chunk(3, 5, 1, "1.1", "Photosynthesis in the chloroplast uses light energy and carbon dioxide."),
    Chunk(4, 4, 8, "8.1", "Muscle cells contract when stimulated."),
]


def test_rank_orders_best_first():
    ranked = rank("lactic acid muscle fatigue", CHUNKS)
    assert [chunk.id for chunk, _ in ranked] == [2, 4]
    assert ranked[0][1] > ranked[1][1] > 0


def test_rank_filters_by_form_and_chapter():
    assert {c.id for c, _ in rank("carbon dioxide", CHUNKS)} == {1, 3}
    assert [c.id for c, _ in rank("carbon dioxide", CHUNKS, form=5)] == [3]
    assert [c.id for c, _ in rank("muscle", CHUNKS, form=4, chapter=8)] == [4]
    assert rank("muscle", CHUNKS, chapter=99) == []


def test_rank_empty_or_unmatched_query():
    assert rank("", CHUNKS) == []
    assert rank("what is the", CHUNKS) == []
    assert rank("mitochondria", CHUNKS) == []
    assert rank("muscle", []) == []


def test_rank_k():
    assert len(rank("carbon dioxide muscle", CHUNKS, k=1)) == 1
    assert len(rank("carbon dioxide muscle", CHUNKS)) == 4
    with pytest.raises(ValueError):
        rank("muscle", CHUNKS, k=0)


def test_rank_ignores_vectors_for_now():
    assert rank("muscle", CHUNKS, vectors=object()) == rank("muscle", CHUNKS)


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
