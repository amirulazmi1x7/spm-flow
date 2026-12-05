"""retrieval.search: the pure hybrid search (BM25 + cosine, rank fusion) on made-up chunks and
fake 3-d vectors. The real embedding model is never loaded here."""

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pytest

from app.retrieval import search as search_module
from app.retrieval.search import RRF_K, search, tokenize


@pytest.fixture(autouse=True)
def _no_real_model(monkeypatch):
    def refuse():
        raise AssertionError("a test tried to load the real embedding model")

    monkeypatch.setattr(search_module, "_model", refuse)


@dataclass(frozen=True)
class Chunk:
    id: int
    form: int
    chapter: int
    content: str


CHUNKS = [
    Chunk(1, 4, 7, "Aerobic respiration: glucose is oxidised to carbon dioxide and water."),
    Chunk(2, 4, 7, "Lactic acid accumulates in muscles and causes muscle fatigue."),
    Chunk(3, 5, 1, "Photosynthesis in the chloroplast uses light energy and carbon dioxide."),
    Chunk(4, 4, 8, "Muscle cells contract when stimulated."),
]
# Made-up directions: axis 0 "respiration", 1 "muscle", 2 "plants".
VECTORS = np.array([[1, 0, 0], [0, 1, 0], [0, 0, 1], [0.5, 0.8, 0.2]], dtype=np.float32)
MUSCLE = np.array([0, 1, 0], dtype=np.float32)
PLANTS = np.array([0, 0, 1], dtype=np.float32)


def ids(results):
    return [chunk.id for chunk, _ in results]


def test_fusion_adds_both_rankings():
    # BM25: only chunk 2 has "lactic"; cosine to MUSCLE: 2, 4, then 1 and 3 (both 0, by id).
    results = search("lactic acid", CHUNKS, VECTORS, query_vector=MUSCLE)
    assert ids(results) == [2, 4, 1, 3]  # every filtered chunk gets a vector rank
    assert results[0][1] == pytest.approx(2 / (RRF_K + 1))
    assert results[1][1] == pytest.approx(1 / (RRF_K + 2))


def test_vectors_find_chunks_without_a_shared_word():
    results = search("green leaves", CHUNKS, VECTORS, query_vector=PLANTS, k=1)
    assert ids(results) == [3]
    assert results[0][1] == pytest.approx(1 / (RRF_K + 1))


def test_a_keyword_hit_can_outrank_the_nearest_vector():
    # Cosine alone puts chunk 2 first; "contract" appears only in chunk 4 (BM25 rank 1, cosine 2).
    assert ids(search("contract", CHUNKS, VECTORS, query_vector=MUSCLE, k=1)) == [4]


def test_filters_apply_before_ranking():
    assert ids(search("carbon dioxide", CHUNKS, VECTORS, query_vector=PLANTS, form=5)) == [3]
    assert ids(search("muscle", CHUNKS, VECTORS, query_vector=MUSCLE, form=4, chapter=8)) == [4]
    assert search("muscle", CHUNKS, VECTORS, query_vector=MUSCLE, chapter=99) == []


def test_stopword_query_ranks_by_vector_only_and_empty_query_returns_nothing():
    assert ids(search("what is the", CHUNKS, VECTORS, query_vector=PLANTS, k=2)) == [3, 4]
    assert search("", CHUNKS, VECTORS, query_vector=PLANTS) == []
    assert search("  ", CHUNKS, VECTORS, query_vector=PLANTS) == []


def test_ties_break_by_chunk_id():
    same = np.ones((4, 3), dtype=np.float32)
    assert ids(search("zzz", CHUNKS, same, query_vector=MUSCLE)) == [1, 2, 3, 4]


def test_zero_vectors_do_not_crash():
    results = search("muscle", CHUNKS, np.zeros((4, 3)), query_vector=np.zeros(3))
    assert set(ids(results)[:2]) == {2, 4}  # BM25 still ranks; cosine is 0 for all


def test_k_and_bad_shapes_are_rejected():
    assert len(search("muscle", CHUNKS, VECTORS, query_vector=MUSCLE, k=1)) == 1
    with pytest.raises(ValueError):
        search("muscle", CHUNKS, VECTORS, query_vector=MUSCLE, k=0)
    with pytest.raises(ValueError):
        search("muscle", CHUNKS, VECTORS[:3], query_vector=MUSCLE)
    with pytest.raises(ValueError):
        search("muscle", CHUNKS, VECTORS, query_vector=np.ones(4))
    assert search("muscle", [], np.zeros((0, 3)), query_vector=MUSCLE) == []


def test_query_is_embedded_with_the_bge_prefix(monkeypatch):
    seen = []

    class FakeModel:
        def embed(self, texts, batch_size=256):
            seen.extend(texts)
            return iter([np.array([0, 1, 0], dtype=np.float32) for _ in texts])

    monkeypatch.setattr(search_module, "_model", FakeModel)
    assert ids(search("lactic acid", CHUNKS, VECTORS, k=1)) == [2]
    assert seen == [search_module.QUERY_PREFIX + "lactic acid"]
    search_module.embed_passages(["a chunk"])
    assert seen[-1] == "a chunk"  # chunks are embedded without the prefix, as in step 04


def test_tokenize_drops_stopwords_and_plurals():
    assert tokenize("The muscles AND cells, glass") == ["muscle", "cell", "glass"]


def test_search_module_imports_without_sqlalchemy():
    """scripts/textbook/06 imports it from a venv that has no SQLAlchemy (spec D7)."""
    backend = Path(__file__).resolve().parents[1]
    code = ("import sys, app.retrieval.search; "
            "assert 'sqlalchemy' not in sys.modules, 'sqlalchemy imported'; "
            "assert 'fastembed' not in sys.modules, 'fastembed imported eagerly'")
    subprocess.run([sys.executable, "-c", code], cwd=backend, check=True)  # noqa: S603 (fixed code)
