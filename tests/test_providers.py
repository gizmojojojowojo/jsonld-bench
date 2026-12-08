"""Request/response shapes for the HTTP providers, with the network stubbed out."""

import pytest

from jsonld_bench import providers
from jsonld_bench.providers import AnthropicProvider, OpenAICompatProvider, ProviderError, make_provider


class FakeResponse:
    def __init__(self, status, payload):
        self.status_code, self._payload, self.text = status, payload, str(payload)

    def json(self):
        return self._payload


def test_anthropic_request_and_parsing(monkeypatch):
    seen = {}

    def fake_post(url, headers, json, timeout):
        seen.update(url=url, headers=headers, body=json)
        return FakeResponse(
            200,
            {
                "content": [{"type": "text", "text": '{"@type": "Product"}'}],
                "usage": {"input_tokens": 120, "output_tokens": 30},
            },
        )

    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.setattr(providers.requests, "post", fake_post)
    out = AnthropicProvider("h", "claude-haiku-5-5").complete("sys", "user", page_id="p")
    assert seen["url"].endswith("/v1/messages") and seen["headers"]["x-api-key"] == "k"
    assert seen["body"]["system"] == "sys" and "temperature" not in seen["body"]  # not sent unless configured
    assert out.text == '{"@type": "Product"}' and (out.input_tokens, out.output_tokens) == (120, 30)


def test_openai_compat_options(monkeypatch):
    seen = {}

    def fake_post(url, headers, json, timeout):
        seen.update(url=url, headers=headers, body=json)
        return FakeResponse(
            200, {"choices": [{"message": {"content": "{}"}}], "usage": {"prompt_tokens": 10, "completion_tokens": 2}}
        )

    monkeypatch.setattr(providers.requests, "post", fake_post)
    spec = {
        "name": "local",
        "provider": "openai_compat",
        "model": "m",
        "base_url": "http://localhost:11434/v1",
        "api_key_env": None,
        "max_tokens_param": "max_completion_tokens",
        "temperature": None,
        "price_per_mtok": None,
    }
    out = make_provider(spec).complete("s", "u", page_id="p")
    assert seen["url"] == "http://localhost:11434/v1/chat/completions"
    assert "authorization" not in seen["headers"] and "temperature" not in seen["body"]
    assert seen["body"]["max_completion_tokens"] == 2048 and out.output_tokens == 2


def test_retries_then_raises(monkeypatch):
    calls = []
    monkeypatch.setattr(providers.time, "sleep", lambda s: None)
    monkeypatch.setattr(
        providers.requests, "post", lambda *a, **k: calls.append(1) or FakeResponse(429, {"error": "rate limited"})
    )
    with pytest.raises(ProviderError, match="429"):
        OpenAICompatProvider("o", "m", api_key_env=None).complete("s", "u", page_id="p")
    assert len(calls) == 5


def test_missing_key_is_a_clear_error(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(ProviderError, match="ANTHROPIC_API_KEY"):
        AnthropicProvider("h", "m").complete("s", "u", page_id="p")


def test_rejected_temperature_is_dropped_and_retried(monkeypatch):
    bodies = []

    def fake_post(url, headers, json, timeout):
        bodies.append(dict(json))
        if "temperature" in json:
            return FakeResponse(400, {"error": {"message": "`temperature` is deprecated for this model."}})
        return FakeResponse(200, {"content": [{"type": "text", "text": "{}"}], "usage": {}})

    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.setattr(providers.requests, "post", fake_post)
    provider = AnthropicProvider("h", "m", temperature=0)
    assert provider.complete("s", "u", page_id="p").text == "{}"
    assert provider.complete("s", "u", page_id="q").text == "{}"
    assert ["temperature" in b for b in bodies] == [True, False, False]  # remembered after the first rejection


def test_other_400s_are_not_retried(monkeypatch):
    calls = []
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.setattr(
        providers.requests,
        "post",
        lambda *a, **k: calls.append(1) or FakeResponse(400, {"error": "credit balance is too low"}),
    )
    with pytest.raises(ProviderError, match="credit balance"):
        AnthropicProvider("h", "m", temperature=0).complete("s", "u", page_id="p")
    assert len(calls) == 1


@pytest.mark.parametrize("raw", ["k\n", "  k  ", '"k"', "ANTHROPIC_API_KEY=k", "ANTHROPIC_API_KEY='k'\n"])
def test_api_key_copy_paste_damage_is_cleaned(monkeypatch, raw):
    monkeypatch.setenv("ANTHROPIC_API_KEY", raw)
    assert providers._api_key("ANTHROPIC_API_KEY") == "k"


def test_blank_key_counts_as_missing(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", " \n")
    with pytest.raises(ProviderError, match="not set"):
        providers._api_key("ANTHROPIC_API_KEY")
