"""Step 02's run loop and error sorting, with a fake Vertex client (no network, made-up page)."""

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import httpx2
import pytest
from google.auth.exceptions import DefaultCredentialsError
from google.genai import errors

import extraction as ex
import vertex
from labels import LabelList

_spec = importlib.util.spec_from_file_location(
    "extract02", Path(__file__).resolve().parents[1] / "02_extract.py")
extract02 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(extract02)

TEMPLATE = "Form {form}\n{labels}\n<!-- variant: blocks -->\nB\n<!-- variant: image -->\nI\n"
LABELS = LabelList.model_validate({"form": 4, "labels": [{"id": "main_text", "description": "x"}]})
PAGE = {"pdf_page": 30, "printed_page": 24, "width": 500.0, "height": 700.0,
        "blocks": [{"id": "b1", "text": "Made-up text.", "bbox": [0, 0, 1, 1], "words": []}]}
GOOD = json.dumps({"printed_page": 24, "sections": [], "learning_standards": [],
                   "blocks": [{"id": "b1", "label": "main_text", "corrected_text": None}],
                   "figures": []})


def _response(text=GOOD, reason="STOP"):
    usage = SimpleNamespace(prompt_token_count=3000, candidates_token_count=400,
                            thoughts_token_count=100, cached_content_token_count=None)
    return SimpleNamespace(text=text, usage_metadata=usage, model_version="fake-1",
                           candidates=[SimpleNamespace(finish_reason=SimpleNamespace(name=reason))])


class FakeClient:
    """Returns (or raises) the scripted items in order and counts calls."""

    def __init__(self, *script):
        self.script = list(script)
        self.calls = 0
        self.models = self

    def generate_content(self, model, contents, config):
        self.calls += 1
        item = self.script.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


def _job(tmp_path, pdf=30):
    page = PAGE | {"pdf_page": pdf}
    return extract02.job_for(tmp_path, ex.build_request(TEMPLATE, LABELS, page, b"png", "blocks"))


def _run(tmp_path, client, limit=15.0, **kwargs):
    return extract02.Run(tmp_path, ex.Budget(limit), client=client, sleep=lambda _: None, **kwargs)


def _log(tmp_path):
    return [json.loads(line) for line in (tmp_path / "llm_calls.jsonl").read_text().splitlines()]


def test_first_run_calls_and_second_run_skips(tmp_path):
    job, client = _job(tmp_path), FakeClient(_response())
    run = _run(tmp_path, client)
    run.run([job], 3)
    assert client.calls == 1 and run.outcomes == {"done": 1}
    assert job.raw.exists() and job.result.exists()
    result = json.loads(job.result.read_text())
    assert result["result"]["blocks"][0]["label"] == "main_text"
    line = _log(tmp_path)[0]
    assert (line["status"], line["thinking_tokens"]) == ("ok", 100)
    assert line["cost_usd"] == pytest.approx(ex.cost(3000, 400, 100))
    assert "Made-up" not in (tmp_path / "llm_calls.jsonl").read_text()

    again = _run(tmp_path, FakeClient())
    again.run([job], 3)
    assert again.outcomes == {"skipped": 1}


def test_raw_without_result_is_parsed_again_without_a_call(tmp_path):
    job = _job(tmp_path)
    _run(tmp_path, FakeClient(_response())).run([job], 3)
    job.result.unlink()
    client = FakeClient()
    run = _run(tmp_path, client)
    run.run([job], 3)
    assert client.calls == 0 and job.result.exists() and run.outcomes == {"done": 1}


def test_invalid_output_goes_to_failed_and_is_not_retried(tmp_path):
    job = _job(tmp_path)
    run = _run(tmp_path, FakeClient(_response(text='{"printed_page": 2')))
    run.run([job], 3)
    assert json.loads(job.failed.read_text())["code"] == "json_invalid"
    assert job.raw.exists() and not job.result.exists()
    assert _log(tmp_path)[0]["status"] == "invalid:json_invalid"

    job.raw.unlink()
    client = FakeClient()
    later = _run(tmp_path, client)
    later.run([job], 3)
    assert client.calls == 0 and later.outcomes == {"skipped_failed": 1}

    retry = _run(tmp_path, FakeClient(_response()), retry_failed=True)
    retry.run([job], 3)
    assert retry.outcomes == {"done": 1} and not job.failed.exists()


def test_truncated_output_fails(tmp_path):
    job = _job(tmp_path)
    _run(tmp_path, FakeClient(_response(reason="MAX_TOKENS"))).run([job], 3)
    assert json.loads(job.failed.read_text())["code"] == "truncated"


def test_429_and_5xx_are_retried_then_succeed(tmp_path):
    client = FakeClient(errors.ClientError(429, {}), errors.ServerError(503, {}), _response())
    run = _run(tmp_path, client)
    run.run([_job(tmp_path)], 3)
    assert client.calls == 3 and run.outcomes == {"done": 1}
    assert [line["status"] for line in _log(tmp_path)] == ["retry", "retry", "ok"]


def test_retries_give_up_after_three_waits(tmp_path):
    client = FakeClient(*[errors.ServerError(500, {}) for _ in range(4)])
    run = _run(tmp_path, client)
    job = _job(tmp_path)
    run.run([job], 3)
    assert client.calls == 4
    assert json.loads(job.failed.read_text())["code"] == "http_500"


def test_timeout_is_retried_once(tmp_path):
    client = FakeClient(httpx2.ReadTimeout("t"), httpx2.ReadTimeout("t"))
    run = _run(tmp_path, client)
    run.run([_job(tmp_path)], 1)
    assert client.calls == 2 and run.outcomes == {"failed:timeout": 1}


def test_auth_error_stops_the_whole_run(tmp_path):
    client = FakeClient(errors.ClientError(403, {}))
    run = _run(tmp_path, client)
    run.run([_job(tmp_path, 30), _job(tmp_path, 31)], 1)
    assert client.calls == 1 and run.stop.is_set()
    assert run.outcomes["stopped"] == 1 and "done" not in run.outcomes


def test_budget_stops_before_a_call_that_could_exceed_it(tmp_path):
    client = FakeClient(_response(), _response())
    run = _run(tmp_path, client, limit=ex.worst_case() + 0.001)  # room for one call only
    run.run([_job(tmp_path, 30), _job(tmp_path, 31)], 1)
    assert client.calls == 1
    assert any("--max-cost" in p for p in run.problems)


@pytest.mark.parametrize(("error", "kind", "code"), [
    (errors.ClientError(429, {}), "retry", "http_429"),
    (errors.ClientError(400, {}), "stop", "http_400"),
    (errors.ClientError(401, {}), "stop", "http_401"),
    (errors.ServerError(503, {}), "retry", "http_503"),
    (httpx2.ReadTimeout("t"), "timeout", "timeout"),
    (httpx2.ConnectError("c"), "retry", "network_ConnectError"),
    (DefaultCredentialsError("no adc"), "stop", "auth"),
    (ValueError("x"), "error", "unexpected_ValueError"),
])
def test_errors_are_sorted(error, kind, code):
    assert vertex.classify(error) == (kind, code)


def test_request_config_uses_the_spec_settings():
    request = ex.build_request(TEMPLATE, LABELS, PAGE, b"png", "blocks")
    config = vertex.config(request)
    assert config.thinking_config.thinking_level.name == "MINIMAL"
    assert config.media_resolution.name == "MEDIA_RESOLUTION_HIGH"
    assert (config.max_output_tokens, config.temperature) == (8192, 0.0)
    assert config.response_json_schema == request.schema
