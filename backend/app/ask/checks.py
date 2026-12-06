"""Output checks for the Ask box (spec: "Ask output"). Pure functions, no database.

A sentence is kept only if it cites a passage that was retrieved for this question and its quote
really appears in that passage's text (P4's excerpt check). Comparison ignores case, runs of
spaces, markdown emphasis and curly quotes; anything else must match. Quotes are never edited.
"""

import re
from collections.abc import Mapping, Sequence
from typing import Protocol

MAX_WORDS = 120
MIN_QUOTE_WORDS = 3

_EMPHASIS = re.compile(r"[*_`]")
_TYPOGRAPHY = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"',
                             "–": "-", "—": "-", " ": " "})


class Sentence(Protocol):
    text: str
    chunk_id: int
    quote: str


def normalise(text: str) -> str:
    return " ".join(_EMPHASIS.sub("", text.translate(_TYPOGRAPHY)).casefold().split())


def chunk_body(content: str) -> str:
    """The chunk text without its first line, the context header ("Form 4 › Ch 7 … › 7.3 …")."""
    header, sep, body = content.partition("\n")
    return body if sep else content


def quote_found(quote: str, content: str) -> bool:
    wanted = normalise(quote)
    return len(wanted.split()) >= MIN_QUOTE_WORDS and wanted in normalise(chunk_body(content))


def checked_sentences[S: Sentence](sentences: Sequence[S], chunks: Mapping[int, str],
                                   max_words: int = MAX_WORDS) -> list[S]:
    """The sentences whose quote is found in their cited, retrieved chunk, in order, until the
    word budget is spent (a sentence that would pass it is dropped, and so are the rest)."""
    kept: list[S] = []
    words = 0
    for sentence in sentences:
        content = chunks.get(sentence.chunk_id)
        if content is None or not quote_found(sentence.quote, content):
            continue
        words += len(sentence.text.split())
        if words > max_words:
            break
        kept.append(sentence)
    return kept
