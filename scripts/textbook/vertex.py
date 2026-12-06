"""A small Vertex AI client for step 02, instead of the team gateway (spec D6).

It returns the raw response text and all four token counts (the gateway validates inside,
drops the raw answer and folds thinking into output), sets the thinking level, and leaves
retries to the caller so every attempt is logged.
"""

import os
import shutil
import subprocess
from dataclasses import dataclass
from typing import Any, Literal

import httpx2
from google import genai
from google.auth.exceptions import GoogleAuthError
from google.genai import errors, types

import extraction as ex

TIMEOUT_MS = 120_000
ErrorKind = Literal["retry", "timeout", "stop", "error"]


def live_project() -> str:
    """GOOGLE_CLOUD_PROJECT, else the gcloud default project. Never a command-line argument:
    the session log records commands. Copied from Khayyum's backend/scripts/gcp_project.py
    (these scripts import nothing from backend/)."""
    project = os.environ.get("GOOGLE_CLOUD_PROJECT", "").strip()
    gcloud = shutil.which("gcloud")  # full path, so gcloud.cmd also runs on Windows
    if not project and gcloud:
        project = subprocess.run([gcloud, "config", "get-value", "project"],  # noqa: S603
                                 capture_output=True, text=True, timeout=30,
                                 check=False).stdout.strip()
    if not project:
        raise SystemExit("No GCP project: set GOOGLE_CLOUD_PROJECT, or run `gcloud config set project`.")
    return project


def make_client(project: str) -> genai.Client:
    return genai.Client(
        enterprise=True, project=project, location=ex.LOCATION,
        http_options=types.HttpOptions(
            api_version="v1", timeout=TIMEOUT_MS,
            retry_options=types.HttpRetryOptions(attempts=1),  # the caller retries and logs
        ),
    )


@dataclass(frozen=True)
class Reply:
    text: str
    finish_reason: str
    input_tokens: int
    output_tokens: int
    thinking_tokens: int
    cached_tokens: int
    model_version: str | None


def config(request: ex.Request) -> types.GenerateContentConfig:
    return types.GenerateContentConfig(
        system_instruction=request.system,
        response_mime_type="application/json",
        response_json_schema=request.schema,
        media_resolution=types.MediaResolution[ex.MEDIA_RESOLUTION],
        thinking_config=types.ThinkingConfig(thinking_level=types.ThinkingLevel[ex.THINKING_LEVEL]),
        max_output_tokens=ex.MAX_OUTPUT_TOKENS,
        temperature=ex.TEMPERATURE,
    )


def generate(client: Any, request: ex.Request) -> Reply:
    parts = [types.Part.from_bytes(data=request.png, mime_type="image/png")]
    if request.user:
        parts.append(types.Part.from_text(text=request.user))
    response = client.models.generate_content(model=ex.MODEL, contents=parts, config=config(request))
    return _reply(response)


def generate_text(client: Any, *, model: str, system: str, user: str, schema: dict[str, Any],
                  thinking: str, max_output_tokens: int, temperature: float) -> Reply:
    """A text-only request with a JSON schema (step 08). Same Reply and no retries, as above."""
    settings = types.GenerateContentConfig(
        system_instruction=system,
        response_mime_type="application/json",
        response_json_schema=schema,
        thinking_config=types.ThinkingConfig(thinking_level=types.ThinkingLevel[thinking]),
        max_output_tokens=max_output_tokens,
        temperature=temperature,
    )
    response = client.models.generate_content(
        model=model, contents=[types.Part.from_text(text=user)], config=settings)
    return _reply(response)


def _reply(response: Any) -> Reply:
    usage = response.usage_metadata
    candidates = response.candidates or []
    reason = candidates[0].finish_reason if candidates else None
    return Reply(
        text=response.text or "",
        finish_reason=getattr(reason, "name", str(reason)),
        input_tokens=(usage and usage.prompt_token_count) or 0,
        output_tokens=(usage and usage.candidates_token_count) or 0,
        thinking_tokens=(usage and usage.thoughts_token_count) or 0,
        cached_tokens=(usage and usage.cached_content_token_count) or 0,
        model_version=response.model_version,
    )


def classify(error: BaseException) -> tuple[ErrorKind, str]:
    """What to do after a failed attempt, and an error code without any message text (a
    message may quote the request)."""
    if isinstance(error, errors.ClientError):
        if error.code == 429:
            return "retry", "http_429"
        if error.code == 408:
            return "timeout", "http_408"
        return "stop", f"http_{error.code}"  # auth or a bad request: every page would fail
    if isinstance(error, errors.ServerError):
        return "retry", f"http_{error.code}"
    if isinstance(error, httpx2.TimeoutException | TimeoutError):
        return "timeout", "timeout"
    if isinstance(error, httpx2.TransportError):
        return "retry", f"network_{type(error).__name__}"
    if isinstance(error, GoogleAuthError):
        return "stop", "auth"
    return "error", f"unexpected_{type(error).__name__}"
