"""Textbook retrieval: search over the chunks (design-notes §6). Never touches HTTP.

- `app.retrieval.search`: the pure hybrid search (no database). `scripts/textbook/06` imports it
  from a venv without SQLAlchemy, so this package file imports nothing.
- `app.retrieval.index`: the app's index over `textbook_chunks` and `search_textbook()`.

Nothing is re-exported here: a `search` name in this package would hide the `search` module.
"""
