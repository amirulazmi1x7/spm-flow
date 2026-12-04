"""Heading matching on made-up strings (no textbook text)."""

from textlayer import edge_lines, find_phrase, has_word


def _interleave(a: str, b: str) -> str:
    """Two strings with their letters alternated, like an overprinted heading."""
    out = []
    for i in range(max(len(a), len(b))):
        out.extend(s[i] for s in (a, b) if i < len(s))
    return "".join(out)


def test_exact_ignores_case_and_line_breaks():
    assert find_phrase("intro\nMEMORY\n  flashback here", "Memory Flashback") == "exact"


def test_loose_matches_an_overprinted_heading():
    garbled = _interleave("PracticeQuiz", "FormativeSet")
    assert "formative" not in garbled.lower()
    assert find_phrase(garbled, "Formative") == "loose"


def test_no_match_when_letters_are_too_far_apart():
    spread = "S" + "x" * 30 + "u" + "x" * 30 + "mmary"
    assert find_phrase(spread, "Summary", slack=10) is None


def test_no_match_when_a_letter_is_missing():
    assert find_phrase("Sumary of the chapter", "Summary") is None


def test_has_word_rejects_longer_codes_and_numbers():
    assert has_word("13.2 The Urinary System", "13.2")
    assert not has_word("Learning standard 13.2.1", "13.2")
    assert not has_word("see 113.2 here", "13.2")
    assert has_word("page\n54\nfooter", "54")
    assert not has_word("page 154", "54")


def test_edge_lines():
    text = "\n".join(f"line {i}" for i in range(10))
    assert edge_lines(text, 2) == ["line 0", "line 1", "line 8", "line 9"]
    assert edge_lines("a\n\nb", 3) == ["a", "b"]
