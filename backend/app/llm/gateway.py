"""Validate structured model responses and record one usage row per attempt."""

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from functools import cached_property, lru_cache
from time import monotonic, sleep
from typing import Literal

import httpx
import httpx2
from google import genai
from google.auth.exceptions import GoogleAuthError
from google.genai import errors, types
from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.db import get_sessionmaker
from app.models import LlmCall

Purpose = Literal["marking", "ask", "explanation", "extraction_paper", "extraction_textbook"]
CallStatus = Literal["ok", "error", "timeout", "invalid_output"]
# Gemini 3.x thinking levels (docs/plans/marking-evaluation.md). Thinking can't be turned fully off
# on these models; `minimal` is the lowest level. `thinking_budget` is deprecated there: never sent.
ThinkingLevel = Literal["minimal", "low", "medium", "high"]

# Per-request timeout. A full scanned page at high resolution takes far longer
# than marking one short answer.
TIMEOUT_MS: dict[Purpose, int] = {
    "marking": 30_000,
    "ask": 30_000,
    "explanation": 30_000,
    "extraction_paper": 120_000,
    "extraction_textbook": 120_000,
}

# Standard online USD per million input and output tokens (text and images).
# Non-global endpoints add 10%. The log estimates cost using reported usage.
# https://cloud.google.com/model-garden/pricing
ONLINE_PRICES = {
    "gemini-3.1-flash-lite": (Decimal("0.25"), Decimal("1.50")),
    "gemini-3.5-flash-lite": (Decimal("0.30"), Decimal("2.50")),
    "gemini-3.5-flash": (Decimal("1.50"), Decimal("9.00")),
}


@dataclass(frozen=True)
class LlmResult[ResponseT: BaseModel]:
    data: ResponseT
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: Decimal


class LlmError(RuntimeError):
    """A model failure with a short code safe for logs and job records."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class LlmGateway:
    """App callers use get_llm_gateway; offline evaluations may omit the database."""

    def __init__(self, settings: Settings, session_factory: Callable[[], Session] | None = None):
        self.settings = settings
        self.session_factory = session_factory

    @cached_property
    def _vertex(self) -> genai.Client:
        return genai.Client(
            enterprise=True,
            project=self.settings.google_cloud_project,
            location=self.settings.google_cloud_location,
            http_options=types.HttpOptions(
                api_version="v1",
                timeout=30_000,
                # The gateway owns retries so each attempt is visible in llm_calls.
                retry_options=types.HttpRetryOptions(attempts=1),
            ),
        )

    def generate[ResponseT: BaseModel](
        self,
        purpose: Purpose,
        prompt: str,
        response_schema: type[ResponseT],
        *,
        system_instruction: str | None = None,
        image_pngs: Sequence[bytes] = (),
        user_id: int | None = None,
        model: str | None = None,
        mock_response: dict[str, object] | str | None = None,
        thinking_level: ThinkingLevel | None = None,
    ) -> LlmResult[ResponseT]:
        """Send one structured request, with at most one retry.

        The calling feature supplies its canned JSON in mock mode. Both modes
        run the same local schema validation.

        `thinking_level`: sent as Vertex's thinking level; None sends no thinking
        setting (the model's own default). A level the model doesn't support is
        refused by Vertex (HTTP 400, no retry), never replaced by another. Mock
        mode ignores it.
        """
        mock = self.settings.model_provider == "mock"
        if mock:
            if mock_response is None:
                raise LlmError("mock_response_required")
            selected_model = "mock"
        else:
            if not self.settings.google_cloud_project.strip():
                raise LlmError("vertex_project_required")
            selected_model = model or getattr(self.settings, f"llm_{purpose}_model")
            if selected_model not in ONLINE_PRICES:
                raise LlmError("unpriced_model")

        for attempt in (1, 2):
            input_tokens = output_tokens = cached_tokens = 0
            status: CallStatus = "ok"
            error = None
            retry = True
            start = monotonic()
            try:
                if mock:
                    answer = mock_response if isinstance(mock_response, str) else json.dumps(mock_response)
                else:
                    response = self._generate_vertex(
                        selected_model, prompt, response_schema, system_instruction, image_pngs,
                        TIMEOUT_MS[purpose], thinking_level,
                    )
                    usage = response.usage_metadata
                    if usage is not None:
                        input_tokens = usage.prompt_token_count or 0
                        output_tokens = (usage.candidates_token_count or 0) + (
                            usage.thoughts_token_count or 0
                        )
                        cached_tokens = usage.cached_content_token_count or 0
                    answer = response.text or ""
                data = response_schema.model_validate_json(answer)
            except ValidationError:
                status = error = "invalid_output"
            except (httpx.TimeoutException, httpx2.TimeoutException, TimeoutError):
                status = error = "timeout"
            except (httpx.TransportError, httpx2.TransportError):
                status, error = "error", "transport_error"
            except errors.APIError as exc:
                if exc.code in (408, 504):
                    status = error = "timeout"
                else:
                    status, error = "error", f"vertex_http_{exc.code}"
                    retry = exc.code == 429 or 500 <= exc.code < 600
            except GoogleAuthError:
                status, error, retry = "error", "vertex_auth_error", False
            except Exception as exc:  # noqa: BLE001 - every attempt gets its llm_calls row
                # Only the exception's class name: its message may quote the prompt or response.
                status, error, retry = "error", f"unexpected_{type(exc).__name__}"[:100], False

            latency_ms = round((monotonic() - start) * 1_000)
            cost = Decimal(0)
            if not mock:
                input_price, output_price = ONLINE_PRICES[selected_model]
                global_endpoint = self.settings.google_cloud_location == "global"
                regional_rate = Decimal("1") if global_endpoint else Decimal("1.1")
                billable_input = input_tokens - min(cached_tokens, input_tokens) * Decimal("0.9")
                cost = (billable_input * input_price + output_tokens * output_price) * regional_rate
                cost = (cost / 1_000_000).quantize(Decimal("0.000001"))
            if self.session_factory is not None:
                # Use a separate transaction so a later marking or ingestion
                # rollback does not erase the usage of an already billed call.
                with self.session_factory() as db, db.begin():
                    db.add(LlmCall(
                        purpose=purpose, model=selected_model, user_id=user_id,
                        input_tokens=input_tokens, output_tokens=output_tokens,
                        cost_usd=cost, latency_ms=latency_ms, status=status, error=error,
                    ))
            if error is None:
                return LlmResult(data, selected_model, input_tokens, output_tokens, cost)
            if attempt == 2 or not retry:
                raise LlmError(error)
            if status != "invalid_output":
                sleep(1)
        raise AssertionError("expected a model result or failure")

    def _generate_vertex(
        self,
        model: str,
        prompt: str,
        response_schema: type[BaseModel],
        system_instruction: str | None,
        image_pngs: Sequence[bytes],
        timeout_ms: int,
        thinking_level: ThinkingLevel | None = None,
    ) -> types.GenerateContentResponse:
        parts = [types.Part.from_text(text=prompt)]
        parts.extend(types.Part.from_bytes(data=image, mime_type="image/png") for image in image_pngs)
        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            temperature=0,
            response_mime_type="application/json",
            response_json_schema=response_schema.model_json_schema(),
            media_resolution=types.MediaResolution.MEDIA_RESOLUTION_HIGH if image_pngs else None,
            thinking_config=(types.ThinkingConfig(thinking_level=types.ThinkingLevel(thinking_level.upper()))
                             if thinking_level else None),
            http_options=types.HttpOptions(timeout=timeout_ms),
        )
        return self._vertex.models.generate_content(model=model, contents=parts, config=config)


@lru_cache
def get_llm_gateway() -> LlmGateway:
    return LlmGateway(get_settings(), get_sessionmaker())
