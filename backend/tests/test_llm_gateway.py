import base64
import json
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from google.oauth2.credentials import Credentials
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.llm import LlmError, LlmGateway, get_llm_gateway
from app.llm import gateway as gateway_module
from app.models import LlmCall


class Verdict(BaseModel):
    model_config = ConfigDict(extra="forbid")
    awarded: bool


@pytest.fixture
def calls(db_session):
    return sessionmaker(bind=db_session.get_bind())


def test_mock_validates_and_logs_without_credentials(monkeypatch, calls):
    def unexpected_vertex(**kwargs):
        pytest.fail("the mock must not construct a Vertex client")

    monkeypatch.setattr(gateway_module.genai, "Client", unexpected_vertex)
    monkeypatch.setattr(gateway_module, "get_sessionmaker", lambda: calls)
    get_llm_gateway.cache_clear()
    try:
        result = get_llm_gateway().generate("marking", "private student answer", Verdict,
                                             mock_response={"awarded": True})
    finally:
        get_llm_gateway.cache_clear()

    assert result.data == Verdict(awarded=True)
    assert result.model == "mock"
    with calls() as db:
        row = db.scalar(select(LlmCall))
        assert (row.purpose, row.status, row.error) == ("marking", "ok", None)
        assert (row.input_tokens, row.output_tokens, row.cost_usd) == (0, 0, Decimal(0))


def test_invalid_mock_is_retried_and_logs_only_a_code(calls):
    llm = LlmGateway(Settings(model_provider="mock"), calls)
    with pytest.raises(LlmError, match="^invalid_output$"):
        llm.generate("ask", "private prompt", Verdict,
                     mock_response={"unexpected": "private model output"})
    with calls() as db:
        assert list(db.execute(select(LlmCall.status, LlmCall.error).order_by(LlmCall.id))) == [
            ("invalid_output", "invalid_output"),
            ("invalid_output", "invalid_output"),
        ]


@pytest.fixture
def vertex_transport(monkeypatch):
    actual_client = gateway_module.genai.Client

    def install(handler):
        transport = httpx.MockTransport(handler)
        http_client = httpx.Client(transport=transport)

        def client(**kwargs):
            kwargs["credentials"] = Credentials(token="unit-test-only")
            options = kwargs["http_options"]
            assert options.timeout == 30_000
            assert options.retry_options.attempts == 1
            options.httpx_client = http_client
            return actual_client(**kwargs)

        monkeypatch.setattr(gateway_module.genai, "Client", client)
        monkeypatch.setattr(gateway_module, "sleep", lambda seconds: None)
        return LlmGateway(Settings(model_provider="vertex", google_cloud_project="unit-test-project"))

    return install


def vertex_response(text):
    return httpx.Response(200, json={
        "candidates": [{"content": {"role": "model", "parts": [{"text": text}]}}],
        "usageMetadata": {
            "promptTokenCount": 1000, "candidatesTokenCount": 100,
            "thoughtsTokenCount": 50, "cachedContentTokenCount": 100,
        },
    })


def test_vertex_uses_purpose_model_and_logs_each_retry(vertex_transport, calls):
    requests = []

    def respond(request):
        requests.append(request)
        if len(requests) == 1:
            return httpx.Response(429, json={"error": {"message": "private provider detail"}})
        return vertex_response('{"awarded": true}')

    llm = vertex_transport(respond)
    llm.session_factory = calls
    result = llm.generate("extraction_paper", "Read this page.", Verdict,
                          system_instruction="Return JSON.", image_pngs=(b"image",))

    assert result.data.awarded is True
    assert (result.model, result.input_tokens, result.output_tokens) == ("gemini-3.5-flash", 1000, 150)
    assert result.cost_usd == Decimal("0.002715")
    assert len(requests) == 2
    assert requests[1].url.path.endswith("/models/gemini-3.5-flash:generateContent")
    body = json.loads(requests[1].content)
    inline = body["contents"][0]["parts"][1]["inlineData"]
    # google-genai 3.6.1 writes the blob's proto field name (`mime_type`) inside
    # camelCase `inlineData`; Vertex's proto3 JSON parser accepts both spellings.
    assert inline.get("mimeType", inline.get("mime_type")) == "image/png"
    assert base64.b64decode(inline["data"]) == b"image"
    assert requests[1].extensions["timeout"]["read"] == 120  # extraction gets a longer timeout
    assert body["systemInstruction"]["parts"][0]["text"] == "Return JSON."
    assert body["generationConfig"]["responseMimeType"] == "application/json"
    assert body["generationConfig"]["mediaResolution"] == "MEDIA_RESOLUTION_HIGH"
    with calls() as db:
        assert list(db.execute(select(LlmCall.status, LlmCall.error).order_by(LlmCall.id))) == [
            ("error", "vertex_http_429"),
            ("ok", None),
        ]


def test_vertex_timeout_is_bounded_and_provider_detail_is_hidden(vertex_transport, calls):
    def timeout(request):
        raise httpx.ReadTimeout("private request detail", request=request)

    llm = vertex_transport(timeout)
    llm.session_factory = calls
    with pytest.raises(LlmError, match="^timeout$") as failure:
        llm.generate("marking", "private prompt", Verdict)
    assert failure.value.__context__ is None
    with calls() as db:
        assert list(db.scalars(select(LlmCall.status).order_by(LlmCall.id))) == ["timeout", "timeout"]


def test_vertex_rejects_http_400_without_retry(vertex_transport, calls):
    llm = vertex_transport(lambda request: httpx.Response(400, json={"error": {"message": "private"}}))
    llm.session_factory = calls
    with pytest.raises(LlmError, match="^vertex_http_400$"):
        llm.generate("marking", "prompt", Verdict, model="gemini-3.1-flash-lite")
    with calls() as db:
        assert list(db.scalars(select(LlmCall.model))) == ["gemini-3.1-flash-lite"]


def test_unexpected_failure_is_logged_once_and_not_retried(vertex_transport, calls, monkeypatch):
    llm = vertex_transport(lambda request: vertex_response('{"awarded": true}'))
    llm.session_factory = calls

    def broken(*args):
        raise KeyError("private response detail")

    monkeypatch.setattr(llm, "_generate_vertex", broken)
    with pytest.raises(LlmError, match="^unexpected_KeyError$"):
        llm.generate("marking", "prompt", Verdict)
    with calls() as db:
        assert list(db.execute(select(LlmCall.status, LlmCall.error))) == [("error", "unexpected_KeyError")]


def test_marking_keeps_the_short_timeout(vertex_transport, calls):
    requests = []
    llm = vertex_transport(lambda request: requests.append(request) or vertex_response('{"awarded": false}'))
    llm.generate("marking", "prompt", Verdict)
    assert requests[0].extensions["timeout"]["read"] == 30



def thinking_level_sent(generation_config: dict) -> str:
    # Like `mime_type` above, google-genai 3.6.1 writes the proto field name inside camelCase
    # `thinkingConfig`; Vertex's proto3 JSON parser accepts both spellings.
    config = generation_config["thinkingConfig"]
    return config.get("thinkingLevel", config.get("thinking_level"))


def test_a_thinking_level_is_sent_as_a_level_and_never_as_a_budget(vertex_transport, calls):
    requests = []
    llm = vertex_transport(lambda request: requests.append(request) or vertex_response('{"awarded": false}'))
    llm.generate("marking", "prompt", Verdict, thinking_level="low")
    llm.generate("marking", "prompt", Verdict)
    asked, default = (json.loads(r.content)["generationConfig"] for r in requests)
    assert thinking_level_sent(asked) == "LOW"
    assert not {"thinkingBudget", "thinking_budget"} & set(asked["thinkingConfig"])
    assert "thinkingConfig" not in default  # unset: the model's own default, as before


def test_an_unsupported_thinking_level_is_refused_not_replaced(vertex_transport, calls):
    requests = []

    def refuse(request):
        requests.append(request)
        return httpx.Response(400, json={"error": {"message": "private"}})

    llm = vertex_transport(refuse)
    llm.session_factory = calls
    with pytest.raises(LlmError, match="^vertex_http_400$"):
        llm.generate("marking", "prompt", Verdict, thinking_level="high")
    assert len(requests) == 1
    assert thinking_level_sent(json.loads(requests[0].content)["generationConfig"]) == "HIGH"


def test_mock_ignores_the_thinking_level(calls):
    llm = LlmGateway(Settings(model_provider="mock"), calls)
    result = llm.generate("marking", "prompt", Verdict, mock_response={"awarded": True}, thinking_level="low")
    assert result.data.awarded is True and result.model == "mock"

def test_sdk_imports_stay_in_gateway():
    app = Path(__file__).resolve().parents[1] / "app"
    offenders = [
        path.relative_to(app) for path in app.rglob("*.py")
        if "llm" not in path.relative_to(app).parts
        and any(
            line.lstrip().startswith(("from google import genai", "from google.genai", "import google.genai"))
            for line in path.read_text().splitlines()
        )
    ]
    assert offenders == []
