"""Text helpers for prompts: wrapping untrusted text, and the spacing-only normaliser quote checks use.

`wrap_untrusted` follows Hazim's Ask version (`ask/prompt.py` on `ask/endpoints`), and also defuses
a closing tag written in another case or with spaces (`</Student_Answer >`).

`normalise_spacing` keeps case and symbols on purpose: in biology they carry meaning (`TB` and
`tb` are different genotypes, `Na+` is not `Na`). The Ask box's normaliser also ignores case and
markdown emphasis, which suits textbook passages but not student answers.
"""

import re

_TYPOGRAPHY = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-", " ": " "})


def wrap_untrusted(tag: str, text: str, attrs: str = "") -> str:
    """`<tag attrs>text</tag>`, with any closing tag of the same name inside `text` defused, so the
    text can't end the wrapper early. Apply length limits to `text` before calling: a finished
    wrapper must never be cut."""
    safe = re.sub(rf"<\s*/\s*({re.escape(tag)})", lambda m: f"<\\/{m.group(1)}", text, flags=re.IGNORECASE)
    opening = f"<{tag} {attrs}>" if attrs else f"<{tag}>"
    return f"{opening}\n{safe}\n</{tag}>"


def normalise_spacing(text: str) -> str:
    """Plain quotes and dashes, and single spaces. Case and symbols are kept.

    Marking's quote check uses this: a change here needs marking/cache.MARKING_LOGIC_VERSION bumped.
    """
    return " ".join(text.translate(_TYPOGRAPHY).split())
