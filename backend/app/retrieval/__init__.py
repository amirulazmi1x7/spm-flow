"""Textbook retrieval: search over the chunks (design-notes §6). Never touches HTTP."""

from app.retrieval.search import ChunkLike, SearchHit, rank, search

__all__ = ["ChunkLike", "SearchHit", "rank", "search"]
