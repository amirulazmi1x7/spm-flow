"""Step 08's pure part: one explanation per scheme point, grounded in its linked chunks.

docs/plans/textbook-ingestion.md, "Explanations (`08_explain.py`)". Builds the request (trusted
scheme text in plain tags, textbook passages wrapped as untrusted), its cache key and schema,
checks the output and prices it. Nothing here touches the network or the disk.
"""

import hashlib
import json
import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, ValidationError, create_model

from extraction import CheckFailed

PROMPT_VERSION = "explain-v2"  # bump with every edit of explain_prompt.md

# The request settings. Every one of them is in the cache key. Same model as the backend's
# llm_explanation_model (core/config.py).
MODEL = "gemini-3.5-flash-lite"
LOCATION = "global"
THINKING_LEVEL = "MINIMAL"
MAX_OUTPUT_TOKENS = 512
TEMPERATURE = 0.0

# USD per 1M tokens, online, location global (app/llm/gateway.py ONLINE_PRICES).
INPUT_PRICE = 0.30
OUTPUT_PRICE = 2.50
EXPECTED_OUTPUT_TOKENS = 150  # for the dry run's expected cost only
WORST_INPUT_TOKENS = 4000
BILLED_ATTEMPTS = 2  # a timeout and its retry

MAX_WORDS = 70  # the prompt asks for 60
MIN_QUOTE_WORDS = 2


# --- The scheme points --------------------------------------------------------------------

@dataclass(frozen=True)
class PointContext:
    ref: str  # sub-question ref, e.g. "kl26-8b"
    point: str  # point code, e.g. "P1"
    stem: str
    diagram: str | None
    prompt: str
    task: str
    text: str
    alternatives: tuple[str, ...] = ()
    mandatory_terms: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()  # examiner notes on this point, "reject: …"
    paired_fact: str | None = None  # F + P: the text of the fact this point explains


def contexts(papers: Iterable[dict[str, Any]], ref: Callable[[str, str, str], str]
             ) -> list[PointContext]:
    """Every scheme point of the trial papers (dicts in the trial-paper format), in file order.
    `ref` is the backend's sub_question_ref(prefix, number, label)."""
    out = []
    for paper in papers:
        prefix = paper["paper"]["ref_prefix"]
        for q in paper["questions"]:
            for sub in q["sub_questions"]:
                texts = {p["id"]: p["text"] for p in sub["points"]}
                for p in sub["points"]:
                    notes = tuple(f"{n['kind']}: {n['text']}" for n in sub.get("notes", [])
                                  if n.get("point_id") == p["id"])
                    out.append(PointContext(
                        ref=ref(prefix, q["number"], sub["label"]), point=p["id"],
                        stem=q["stem"], diagram=q.get("diagram_description"),
                        prompt=sub["prompt"], task=sub["task"], text=p["text"],
                        alternatives=tuple(p.get("alternatives", [])),
                        mandatory_terms=tuple(p.get("mandatory_terms", [])), notes=notes,
                        paired_fact=texts.get(p["pair"]) if p.get("pair") else None,
                    ))
    return out


# --- The user message ---------------------------------------------------------------------

@dataclass(frozen=True)
class Passage:
    n: int
    chunk_key: str
    content: str


def wrap_untrusted(tag: str, text: str, attrs: str = "") -> str:
    """`<tag attrs>text</tag>`, with any closing tag inside `text` defused so it can't end the
    wrapper (the same rule as backend/app/ask/prompt.py)."""
    safe = text.replace(f"</{tag}", f"<\\/{tag}")
    opening = f"<{tag} {attrs}>" if attrs else f"<{tag}>"
    return f"{opening}\n{safe}\n</{tag}>"


def user_text(ctx: PointContext, passages: Sequence[Passage]) -> str:
    question = ctx.stem + (f"\nDiagram: {ctx.diagram}" if ctx.diagram else "")
    point = [ctx.text]
    if ctx.alternatives:
        point.append("Also accepted: " + "; ".join(ctx.alternatives))
    if ctx.mandatory_terms:
        point.append("Key terms the examiner requires: " + "; ".join(ctx.mandatory_terms))
    point += [f"Examiner note ({note})" for note in ctx.notes]
    if ctx.paired_fact:
        point.append(f"This point explains the fact: {ctx.paired_fact}")
    # Defusing "</passage" also defuses "</passages", so a passage can't close the outer tag.
    inner = "\n".join(wrap_untrusted("passage", p.content, f'n="{p.n}"') for p in passages)
    return (
        f"<question>\n{question}\n</question>\n\n"
        f'<sub_question task="{ctx.task}">\n{ctx.prompt}\n</sub_question>\n\n'
        f'<scheme_point code="{ctx.point}">\n' + "\n".join(point) + "\n</scheme_point>\n\n"
        f"<passages>\n{inner or '(no passages)'}\n</passages>"
    )


# --- Schema, request and cache key --------------------------------------------------------

class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


def response_model(n_passages: int) -> type[BaseModel]:
    """`passage` is limited to the passages actually given (or null)."""
    numbers = tuple(range(1, n_passages + 1))
    passage_type: Any = (Literal[numbers] | None) if numbers else None  # type: ignore[valid-type]
    return create_model("Explanation", __base__=_Strict, explanation=(str, ...),
                        passage=(passage_type, ...), quote=(str, ...))


def cache_key(system: str, user: str, schema: dict[str, Any]) -> str:
    material = {
        "model": MODEL, "location": LOCATION, "thinking": THINKING_LEVEL,
        "max_output_tokens": MAX_OUTPUT_TOKENS, "temperature": TEMPERATURE,
        "system": system, "user": user, "schema": schema,
    }
    encoded = json.dumps(material, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:12]


@dataclass(frozen=True)
class Request:
    ref: str
    point: str
    system: str
    user: str
    schema: dict[str, Any]
    passages: tuple[Passage, ...]
    mandatory_terms: tuple[str, ...]
    model: type[BaseModel] = field(repr=False, compare=False)

    @property
    def key(self) -> str:
        return cache_key(self.system, self.user, self.schema)

    @property
    def name(self) -> str:
        return f"{self.ref} {self.point}"

    def estimated_input_tokens(self) -> int:
        return (len(self.system) + len(self.user) + len(json.dumps(self.schema))) // 4


def build_request(system: str, ctx: PointContext, passages: Sequence[Passage]) -> Request:
    model = response_model(len(passages))
    return Request(ref=ctx.ref, point=ctx.point, system=system, user=user_text(ctx, passages),
                   schema=model.model_json_schema(), passages=tuple(passages),
                   mandatory_terms=ctx.mandatory_terms, model=model)


# --- Checks -------------------------------------------------------------------------------

_QUOTES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-"})


def normalise(text: str) -> str:
    """Case, spaces, markdown emphasis and curly quotes ignored."""
    text = text.translate(_QUOTES).lower()
    text = re.sub(r"[*_`]", "", text)
    return " ".join(text.split())


def parse(request: Request, text: str, finish_reason: str) -> tuple[dict[str, Any], list[str]]:
    """{explanation, passage, chunk_key, quote, grounded} and warnings, or CheckFailed."""
    if finish_reason == "MAX_TOKENS":
        raise CheckFailed("truncated")
    try:
        data = request.model.model_validate_json(text).model_dump()
    except ValidationError as error:
        codes = {e["type"] for e in error.errors()}
        raise CheckFailed("json_invalid" if "json_invalid" in codes else "schema_invalid",
                          f"{error.error_count()} errors") from None
    explanation = " ".join(data["explanation"].split())
    if not explanation:
        raise CheckFailed("empty")
    words = len(explanation.split())
    if words > MAX_WORDS:
        raise CheckFailed("too_long", f"{words} words")
    chunk_key, quote, passage_n, warnings = None, "", data["passage"], []
    if passage_n is not None:
        quote = " ".join(data["quote"].split())
        if len(quote.split()) < MIN_QUOTE_WORDS:
            # Too short to show support (often just the term itself): kept, but as ungrounded.
            warnings.append(f"short quote: passage {passage_n}")
            quote, passage_n = "", None
        else:
            passage = request.passages[passage_n - 1]
            if normalise(quote) not in normalise(passage.content):
                raise CheckFailed("quote_not_found", f"passage {passage_n}")
            chunk_key = passage.chunk_key
    said = normalise(explanation)
    warnings += [f"missing term: {t}" for t in request.mandatory_terms if normalise(t) not in said]
    return {"explanation": explanation, "passage": passage_n, "chunk_key": chunk_key,
            "quote": quote, "grounded": chunk_key is not None}, warnings


# --- Cost ---------------------------------------------------------------------------------

def cost(input_tokens: int, output_tokens: int, thinking_tokens: int = 0, cached_tokens: int = 0
         ) -> float:
    billable_input = input_tokens - 0.9 * min(cached_tokens, input_tokens)
    return (billable_input * INPUT_PRICE + (output_tokens + thinking_tokens) * OUTPUT_PRICE) / 1e6


def expected(estimated_input_tokens: int) -> float:
    return cost(estimated_input_tokens, EXPECTED_OUTPUT_TOKENS)


def worst_case(estimated_input_tokens: int = 0) -> float:
    """2 billed attempts at the larger of the estimate and WORST_INPUT_TOKENS, full output."""
    return BILLED_ATTEMPTS * cost(max(estimated_input_tokens, WORST_INPUT_TOKENS), MAX_OUTPUT_TOKENS)
