"""retrieval.index over the demo seed (4 Form 4 chapter 7 chunks: 7.2 on p. 901, 7.3 on
p. 902–903). A fake bag-of-words embedder stands in for the model, which is never loaded."""

import zlib

import numpy as np
import pytest
from sqlalchemy import select

from app.models import TextbookChunk
from app.retrieval import index
from app.retrieval import search as search_module
from app.retrieval.index import fill_missing_embeddings, search_textbook
from app.retrieval.search import tokenize

DIM = 64


def fake_vector(text: str) -> np.ndarray:
    vector = np.zeros(DIM, dtype=np.float32)
    for word in tokenize(text):
        vector[zlib.crc32(word.encode()) % DIM] += 1
    return vector


@pytest.fixture(autouse=True)
def _fake_model(monkeypatch):
    def refuse():
        raise AssertionError("a test tried to load the real embedding model")

    calls = []

    def embed_passages(texts):
        calls.append(list(texts))
        return np.stack([fake_vector(t) for t in texts])

    monkeypatch.setattr(search_module, "_model", refuse)
    monkeypatch.setattr(search_module, "embed_passages", embed_passages)
    monkeypatch.setattr(search_module, "embed_query", fake_vector)
    index.reset_index()
    yield calls
    index.reset_index()


def test_fill_embeds_only_null_rows_and_stores_float32(seeded, _fake_model):
    with seeded() as db:
        rows = db.scalars(select(TextbookChunk).order_by(TextbookChunk.id)).all()
        assert rows and all(row.embedding is None for row in rows)
        kept = np.full(DIM, 7, dtype=np.float32).tobytes()
        rows[0].embedding = kept
        db.commit()

        assert fill_missing_embeddings(db) == len(rows) - 1
        assert fill_missing_embeddings(db) == 0
    assert sum(len(batch) for batch in _fake_model) == len(rows) - 1

    with seeded() as db:
        rows = db.scalars(select(TextbookChunk).order_by(TextbookChunk.id)).all()
        assert rows[0].embedding == kept
        for row in rows[1:]:
            stored = np.frombuffer(row.embedding, dtype=np.float32)
            assert np.array_equal(stored, fake_vector(row.content))


def test_fill_rejects_a_wrong_number_of_vectors(seeded):
    with seeded() as db, pytest.raises(ValueError):
        fill_missing_embeddings(db, embed=lambda texts: np.zeros((1, DIM), dtype=np.float32))


def test_first_search_fills_embeddings_and_later_ones_reuse_the_index(seeded, _fake_model):
    with seeded() as db:
        search_textbook(db, "oxygen debt")
        search_textbook(db, "lactic acid")
        assert db.scalar(select(TextbookChunk).where(TextbookChunk.embedding.is_(None))) is None
    assert len(_fake_model) == 1


def test_lactic_acid_query_finds_the_fermentation_chunk(seeded):
    with seeded() as db:
        hits = search_textbook(db, "Why does lactic acid cause muscle fatigue?")
    assert hits[0].section_code == "7.3"
    assert hits[0].page_start == 902


def test_oxygen_debt_query_finds_the_oxygen_debt_chunk(seeded):
    with seeded() as db:
        hits = search_textbook(db, "oxygen debt")
    assert hits[0].page_start == 903
    assert "oxygen debt" in hits[0].text


def test_aerobic_query_finds_the_aerobic_chunk(seeded):
    with seeded() as db:
        hits = search_textbook(db, "glucose oxidised to carbon dioxide and water")
    assert hits[0].section_code == "7.2"
    assert "glucose is oxidised" in hits[0].text


def test_form_and_chapter_filters(seeded):
    with seeded() as db:
        assert search_textbook(db, "oxygen", form=5) == []
        assert search_textbook(db, "oxygen", chapter=8) == []
        hits = search_textbook(db, "oxygen", form=4, chapter=7)
    assert hits
    assert {(hit.form, hit.chapter) for hit in hits} == {(4, 7)}


def test_k_limits_and_hits_are_sorted_best_first(seeded):
    with seeded() as db:
        all_hits = search_textbook(db, "oxygen muscle energy")
        one = search_textbook(db, "oxygen muscle energy", k=1)
    assert len(all_hits) > 1
    assert [hit.score for hit in all_hits] == sorted((hit.score for hit in all_hits), reverse=True)
    assert one == all_hits[:1]


def test_empty_query_and_bad_k(seeded):
    with seeded() as db:
        assert search_textbook(db, "") == []
        with pytest.raises(ValueError):
            search_textbook(db, "oxygen", k=0)


def test_hit_fields_match_the_chunk_row(seeded):
    with seeded() as db:
        hit = search_textbook(db, "lactic acid", k=1)[0]
        row = db.scalar(select(TextbookChunk).where(TextbookChunk.id == hit.chunk_id))
    assert (hit.form, hit.chapter, hit.section_code) == (row.form, row.chapter, row.section_code)
    assert hit.type == row.type
    assert (hit.page_start, hit.page_end, hit.text) == (row.page_start, row.page_end, row.content)
    assert hit.score > 0


def test_reset_index_picks_up_new_chunks(seeded):
    with seeded() as db:
        before = len(search_textbook(db, "oxygen", k=50))
        template = db.scalars(select(TextbookChunk)).first()
        db.add(TextbookChunk(form=4, chapter=7, section_code="7.9", type="text",
                             content="Form 4 › Ch 7 › 7.9 Oxygen in made-up test text.",
                             page_start=template.page_start, page_end=template.page_end))
        db.commit()
        assert len(search_textbook(db, "oxygen", k=50)) == before  # cached
        index.reset_index()
        assert len(search_textbook(db, "oxygen", k=50)) == before + 1
