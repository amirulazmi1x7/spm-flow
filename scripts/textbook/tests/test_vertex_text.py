"""vertex.generate_text with a fake client (no network)."""

from types import SimpleNamespace

import vertex


class Capture:
    def __init__(self, response):
        self.models = self
        self.response = response
        self.args = None

    def generate_content(self, model, contents, config):
        self.args = (model, contents, config)
        return self.response


def test_generate_text_sends_text_only_and_reads_usage():
    usage = SimpleNamespace(prompt_token_count=900, candidates_token_count=80,
                            thoughts_token_count=None, cached_content_token_count=None)
    response = SimpleNamespace(text='{"a": 1}', usage_metadata=usage, model_version="fake-2",
                               candidates=[SimpleNamespace(finish_reason=SimpleNamespace(name="STOP"))])
    client = Capture(response)
    reply = vertex.generate_text(client, model="m-lite", system="S", user="U",
                                 schema={"type": "object"}, thinking="MINIMAL",
                                 max_output_tokens=512, temperature=0.0)
    model, contents, config = client.args
    assert model == "m-lite"
    assert [part.text for part in contents] == ["U"]
    assert config.system_instruction == "S"
    assert config.max_output_tokens == 512
    assert config.media_resolution is None
    assert (reply.text, reply.finish_reason, reply.input_tokens, reply.output_tokens,
            reply.thinking_tokens, reply.model_version) == ('{"a": 1}', "STOP", 900, 80, 0, "fake-2")
