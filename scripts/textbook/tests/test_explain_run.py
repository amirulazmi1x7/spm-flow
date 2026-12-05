"""Step 08's run loop with a fake Vertex client (no network, made-up points and chunks)."""

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from google.genai import errors

import explain as xp
from extraction import Budget

_spec = importlib.util.spec_from_file_location(
    "explain08", Path(__file__).resolve().parents[1] / "08_explain.py")
explain08 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(explain08)

PAPER = {
    "paper": {"ref_prefix": "demo26"},
    "questions": [{
        "number": 1, "stem": "Made-up stem.", "diagram_description": None,
        "sub_questions": [{
            "label": "a", "prompt": "Name the made-up part.", "task": "name", "notes": [],
            "points": [{"id": "P1", "text": "Glowcell"}, {"id": "P2", "text": "Dimcell"}],
        }],
    }],
}
GOOD = json.dumps({"explanation": "Glowcells make light in the organ.", "passage": 1,
                   "quote": "glowcells make light"})


def _work(tmp_path):
    chunks = [{"key": "c-1", "content": "Hdr\n\nGlowcells make light at night."},
              {"key": "c-2", "content": "Hdr\n\nDimcells rest."}]
    links = [{"ref": "demo26-1a", "point": "P1", "chunk_key": "c-2", "rank": 2},
             {"ref": "demo26-1a", "point": "P1", "chunk_key": "c-1", "rank": 1}]
    (tmp_path / "chunks.jsonl").write_text("".join(json.dumps(c) + "\n" for c in chunks))
    (tmp_path / "links.jsonl").write_text("".join(json.dumps(r) + "\n" for r in links))
    return explain08.build_jobs(tmp_path, [PAPER], "SYSTEM")


def _response(text=GOOD, reason="STOP"):
    usage = SimpleNamespace(prompt_token_count=1500, candidates_token_count=90,
                            thoughts_token_count=0, cached_content_token_count=None)
    return SimpleNamespace(text=text, usage_metadata=usage, model_version="fake-lite",
                           candidates=[SimpleNamespace(finish_reason=SimpleNamespace(name=reason))])


class FakeClient:
    def __init__(self, *script):
        self.script = list(script)
        self.calls = 0
        self.models = self

    def generate_content(self, model, contents, config):
        self.calls += 1
        assert model == xp.MODEL
        item = self.script.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


def _run(tmp_path, client, limit=3.0, **kwargs):
    return explain08.Run(tmp_path, Budget(limit), client=client, sleep=lambda _: None, **kwargs)


def test_jobs_follow_link_rank_and_points_without_links_get_none(tmp_path):
    p1, p2 = _work(tmp_path)
    assert [p.chunk_key for p in p1.request.passages] == ["c-1", "c-2"]
    assert p2.request.passages == ()
    assert p1.result.parent == tmp_path / "explanations"


def test_unknown_linked_point_stops(tmp_path):
    _work(tmp_path)
    with (tmp_path / "links.jsonl").open("a") as f:
        f.write(json.dumps({"ref": "demo26-9z", "point": "P1", "chunk_key": "c-1", "rank": 1}) + "\n")
    with pytest.raises(SystemExit):
        explain08.build_jobs(tmp_path, [PAPER], "SYSTEM")


def test_run_logs_cost_without_text_then_skips_and_collects(tmp_path):
    job = _work(tmp_path)[0]
    client = FakeClient(_response())
    run = _run(tmp_path, client)
    run.run([job], 2)
    assert client.calls == 1 and run.outcomes == {"done": 1}
    log = (tmp_path / "explain_calls.jsonl").read_text()
    line = json.loads(log)
    assert (line["status"], line["step"], line["ref"], line["point"]) == ("ok", "explain",
                                                                         "demo26-1a", "P1")
    assert line["cost_usd"] == pytest.approx(xp.cost(1500, 90))
    assert "Glowcell" not in log

    again = _run(tmp_path, FakeClient())
    again.run([job], 2)
    assert again.outcomes == {"skipped": 1}
    rows, warnings = explain08.collect(_work(tmp_path))
    assert rows == [{"ref": "demo26-1a", "point": "P1",
                     "explanation": "Glowcells make light in the organ.", "grounded": True}]
    assert warnings == []


def test_raw_without_result_is_parsed_again_without_a_call(tmp_path):
    job = _work(tmp_path)[0]
    _run(tmp_path, FakeClient(_response())).run([job], 1)
    job.result.unlink()
    client = FakeClient()
    run = _run(tmp_path, client)
    run.run([job], 1)
    assert client.calls == 0 and job.result.exists()


def test_invalid_output_fails_once_and_is_skipped_until_retry_failed(tmp_path):
    job = _work(tmp_path)[0]
    bad = json.dumps({"explanation": "x y z", "passage": 1, "quote": "not in the passage"})
    run = _run(tmp_path, FakeClient(_response(bad)))
    run.run([job], 1)
    assert run.outcomes == {"failed:quote_not_found": 1}
    assert json.loads(job.failed.read_text())["code"] == "quote_not_found"
    skip = _run(tmp_path, FakeClient())
    skip.run([job], 1)
    assert skip.outcomes == {"skipped_failed": 1}
    client = FakeClient(_response())  # the raw file is still there: --retry-failed calls anyway
    retry = _run(tmp_path, client, retry_failed=True)
    retry.run([job], 1)
    assert client.calls == 1
    assert retry.outcomes == {"done": 1} and not job.failed.exists()


def test_429_is_retried_and_400_stops_the_run(tmp_path):
    p1, p2 = _work(tmp_path)
    busy = errors.ClientError(429, {"error": {"message": "busy"}})
    run = _run(tmp_path, FakeClient(busy, _response()))
    run.run([p1], 1)
    assert run.outcomes == {"done": 1}
    bad = errors.ClientError(400, {"error": {"message": "bad thinking level"}})
    stop = _run(tmp_path, FakeClient(bad))
    stop.run([p2], 1)
    assert stop.outcomes == {"stopped": 1} and stop.stop.is_set()


def test_budget_stops_before_a_call(tmp_path):
    jobs = _work(tmp_path)
    client = FakeClient()
    run = _run(tmp_path, client, limit=0.0001)
    run.run(jobs, 1)
    assert client.calls == 0
    assert "--max-cost reached" in run.problems[0]


def test_select_and_dry_run_make_no_call(tmp_path, capsys):
    jobs = _work(tmp_path)
    assert len(explain08.select(jobs, "demo26-1a", 1)) == 1
    with pytest.raises(SystemExit):
        explain08.select(jobs, "nope-1a", None)
    explain08.dry_run(jobs, _run(tmp_path, None), show_prompt=True)
    out = capsys.readouterr().out
    assert "2 calls would be sent" in out and "Expected cost $" in out
    assert "<passages>" in out
    assert not (tmp_path / "explain_calls.jsonl").exists()
