"""The pure parts of step 02: request, cache key, response schema, checks, cost, budget.

See docs/plans/textbook-ingestion.md, "Extraction request" and "Cache key and resumability".
Nothing here touches the network or the disk, so all of it is tested with made-up pages.
"""

import hashlib
import json
import threading
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, create_model

from labels import LabelList

Variant = Literal["blocks", "image"]
VARIANTS: tuple[Variant, ...] = ("blocks", "image")

# The request settings. Every one of them is in the cache key.
MODEL = "gemini-3.5-flash"
LOCATION = "global"
MEDIA_RESOLUTION = "MEDIA_RESOLUTION_HIGH"
THINKING_LEVEL = "MINIMAL"  # the lowest level; if the model rejects it, the run stops unbilled
MAX_OUTPUT_TOKENS = 8192
TEMPERATURE = 0.0

# USD per 1M tokens, online, location global (app/llm/gateway.py ONLINE_PRICES). Thinking is
# billed as output; cached input at 10%.
INPUT_PRICE = 1.50
OUTPUT_PRICE = 9.00
IMAGE_TOKENS = 1120  # one image at high media resolution (estimate for --dry-run only)
WORST_INPUT_TOKENS = 5000
BILLED_ATTEMPTS = 2  # a timeout and its retry; 429/5xx are not billed

_MARKER = "<!-- variant: "


# --- Prompt and user text -------------------------------------------------------------------

def label_lines(labels: LabelList) -> str:
    lines = []
    for label in labels.labels:
        line = f"- `{label.id}`"
        if label.printed_name:
            line += f' ("{label.printed_name}")'
        line += f": {label.description}"
        if label.look:
            line += f" Looks like: {label.look}."
        lines.append(line)
    return "\n".join(lines)


def system_text(template: str, labels: LabelList, variant: Variant) -> str:
    """prompt.md: the shared part, then only this variant's section, with {form} and {labels}
    filled in (plain replacement, so braces elsewhere stay as they are)."""
    shared, *sections = template.split(_MARKER)
    chosen = [s.split("-->", 1)[1] for s in sections if s.startswith(f"{variant} -->")]
    if len(chosen) != 1:
        raise ValueError(f"prompt.md has no single section for variant {variant!r}")
    text = shared.rstrip() + "\n\n" + chosen[0].strip() + "\n"
    return text.replace("{form}", str(labels.form)).replace("{labels}", label_lines(labels))


def user_text(blocks: list[dict[str, Any]], variant: Variant) -> str:
    """Variant blocks: one `[bN] text` line per block, whitespace collapsed. Variant image: none."""
    if variant == "image":
        return ""
    return "\n".join(f"[{b['id']}] {' '.join(b['text'].split())}" for b in blocks)


# --- Response schema ------------------------------------------------------------------------

class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


def response_model(labels: LabelList, block_ids: list[str], variant: Variant) -> type[BaseModel]:
    """The page's response schema: labels limited to the book's list; in variant blocks, ids
    limited to the page's block ids so the model cannot invent one."""
    label_type = Literal[tuple(labels.ids)]  # type: ignore[valid-type]
    if variant == "blocks":
        if not block_ids:
            raise ValueError("variant blocks needs at least one block")
        id_type = Literal[tuple(block_ids)]  # type: ignore[valid-type]
        block = create_model("Block", __base__=_Strict, id=(id_type, ...), label=(label_type, ...),
                             corrected_text=(str | None, ...))
        figure_ids: dict[str, Any] = {"block_ids": (list[id_type], ...)}
    else:
        block = create_model("Block", __base__=_Strict, label=(label_type, ...), text=(str, ...),
                             bbox=(list[int], Field(..., min_length=4, max_length=4)))
        figure_ids = {}
    figure = create_model(
        "Figure", __base__=_Strict, number=(str | None, ...), **figure_ids,
        caption=(str | None, ...), description=(str | None, ...), labels=(list[str], ...),
        decorative=(bool, ...),
    )
    return create_model(
        "Page", __base__=_Strict, printed_page=(int | None, ...), sections=(list[str], ...),
        learning_standards=(list[str], ...), blocks=(list[block], ...),
        figures=(list[figure], ...),
    )


# --- The request and its cache key ----------------------------------------------------------

@dataclass(frozen=True)
class Request:
    form: int
    pdf_page: int
    printed_page: int
    variant: Variant
    system: str
    user: str
    png: bytes
    schema: dict[str, Any]
    block_ids: list[str]
    width: float
    height: float
    model: type[BaseModel] = field(repr=False, compare=False)

    @property
    def key(self) -> str:
        return cache_key(self.system, self.user, self.png, self.schema)

    def estimated_input_tokens(self) -> int:
        chars = len(self.system) + len(self.user) + len(json.dumps(self.schema))
        return chars // 4 + IMAGE_TOKENS


def cache_key(system: str, user: str, png: bytes, schema: dict[str, Any], *,
              model: str = MODEL, location: str = LOCATION,
              media_resolution: str = MEDIA_RESOLUTION, thinking: str = THINKING_LEVEL,
              max_output_tokens: int = MAX_OUTPUT_TOKENS,
              temperature: float = TEMPERATURE) -> str:
    """First 12 hex characters of SHA-256 over the exact request. Word positions are not in
    the request, so they are not in the key (spec D4)."""
    material = {
        "model": model, "location": location, "system": system, "user": user,
        "png_sha256": hashlib.sha256(png).hexdigest(), "schema": schema,
        "media_resolution": media_resolution, "thinking": thinking,
        "max_output_tokens": max_output_tokens, "temperature": temperature,
    }
    encoded = json.dumps(material, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:12]


def build_request(template: str, labels: LabelList, page: dict[str, Any], png: bytes,
                  variant: Variant) -> Request:
    """`page` is the blocks JSON written by 01_render.py."""
    block_ids = [b["id"] for b in page["blocks"]]
    model = response_model(labels, block_ids, variant)
    return Request(
        form=labels.form, pdf_page=page["pdf_page"], printed_page=page["printed_page"],
        variant=variant, system=system_text(template, labels, variant),
        user=user_text(page["blocks"], variant), png=png, schema=model.model_json_schema(),
        block_ids=block_ids, width=page["width"], height=page["height"], model=model,
    )


# --- Parsing and checks ---------------------------------------------------------------------

class CheckFailed(Exception):
    """Invalid output. `code` goes into failed/ and the cost log; never the page text."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


def to_pdf_points(box: list[int], width: float, height: float) -> list[float]:
    """Gemini's [ymin, xmin, ymax, xmax] in 0-1000 page units → [x0, y0, x1, y1] in points."""
    ymin, xmin, ymax, xmax = box
    if not (0 <= ymin <= ymax <= 1000 and 0 <= xmin <= xmax <= 1000):
        raise CheckFailed("bad_bbox", str(box))
    return [round(xmin * width / 1000, 2), round(ymin * height / 1000, 2),
            round(xmax * width / 1000, 2), round(ymax * height / 1000, 2)]


def parse(request: Request, text: str, finish_reason: str) -> tuple[dict[str, Any], list[str]]:
    """The checked result and its warnings, or CheckFailed."""
    if finish_reason == "MAX_TOKENS":
        raise CheckFailed("truncated")
    try:
        data = request.model.model_validate_json(text).model_dump()
    except ValidationError as error:
        codes = {e["type"] for e in error.errors()}
        raise CheckFailed("json_invalid" if "json_invalid" in codes else "schema_invalid",
                          f"{error.error_count()} errors") from None
    warnings = []
    if request.variant == "blocks":
        ids = [b["id"] for b in data["blocks"]]
        missing = [i for i in request.block_ids if i not in ids]
        duplicates = sorted({i for i in ids if ids.count(i) > 1})
        if missing:
            raise CheckFailed("missing_blocks", ",".join(missing))
        if duplicates:
            raise CheckFailed("duplicate_blocks", ",".join(duplicates))
    else:
        for block in data["blocks"]:
            block["bbox"] = to_pdf_points(block["bbox"], request.width, request.height)
    if data["printed_page"] != request.printed_page:
        warnings.append(f"printed_page {data['printed_page']} != expected {request.printed_page}")
    return data, warnings


# --- Cost and budget ------------------------------------------------------------------------

def cost(input_tokens: int, output_tokens: int, thinking_tokens: int, cached_tokens: int = 0) -> float:
    billable_input = input_tokens - 0.9 * min(cached_tokens, input_tokens)
    return (billable_input * INPUT_PRICE + (output_tokens + thinking_tokens) * OUTPUT_PRICE) / 1e6


def worst_case(estimated_input_tokens: int = 0) -> float:
    """The most one call can cost: 2 billed attempts at the largest input and full output."""
    tokens = max(estimated_input_tokens, WORST_INPUT_TOKENS)
    return BILLED_ATTEMPTS * cost(tokens, MAX_OUTPUT_TOKENS, 0)


class Budget:
    """--max-cost: a call starts only if spent + (calls in flight + this one) × worst case
    stays within the limit. Thread-safe."""

    def __init__(self, limit: float) -> None:
        self.limit = limit
        self.spent = 0.0
        self._reserved: list[float] = []
        self._lock = threading.Lock()

    def reserve(self, worst: float) -> bool:
        with self._lock:
            if self.spent + sum(self._reserved) + worst > self.limit:
                return False
            self._reserved.append(worst)
            return True

    def settle(self, worst: float, actual: float) -> None:
        with self._lock:
            self._reserved.remove(worst)
            self.spent += actual
