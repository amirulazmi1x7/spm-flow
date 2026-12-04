"""Textbook retrieval: search over the chunks (design-notes §6). Never touches HTTP."""

from app.retrieval.search import SearchHit, search

__all__ = ["SearchHit", "search"]
