"""Model providers behind one interface, plus a response cache.

Supported:
* ``anthropic``      - Anthropic Messages API
* ``openai_compat``  - any OpenAI-compatible Chat Completions endpoint (OpenAI, Google Gemini's
                       OpenAI-compatible endpoint, OpenRouter, a local Ollama server, ...)
* ``mock``           - canned responses from disk, for tests and offline demos

Every real call goes through :class:`CachedProvider`, so re-running the benchmark or the
report never pays for the same completion twice.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Protocol

import requests

RETRY_STATUS = {408, 409, 429, 500, 502, 503, 504, 529}


@dataclass
class Completion:
    text: str
    input_tokens: int | None
    output_tokens: int | None
    latency_s: float
    cached: bool = False


class Provider(Protocol):
    name: str

    def complete(self, system: str, user: str, *, page_id: str) -> Completion: ...


class ProviderError(RuntimeError):
    pass


def _post_with_retries(url: str, headers: dict, body: dict, timeout: float, retries: int = 4) -> dict:
    delay = 2.0
    for attempt in range(retries + 1):
        response = requests.post(url, headers=headers, json=body, timeout=timeout)
        if response.status_code < 400:
            return response.json()
        if response.status_code in RETRY_STATUS and attempt < retries:
            time.sleep(delay)
            delay *= 2
            continue
        raise ProviderError(f"{response.status_code} from {url}: {response.text[:300]}")
    raise ProviderError("unreachable")


def _post_dropping_unsupported_temperature(provider, url: str, headers: dict, body: dict) -> dict:
    """Send the request; if the model rejects ``temperature``, resend without it and stop sending it.

    Newer models fix their own sampling settings and answer 400 to any temperature value.
    """
    try:
        return _post_with_retries(url, headers, body, provider.timeout)
    except ProviderError as exc:
        if "temperature" not in body or not str(exc).startswith("400") or "temperature" not in str(exc):
            raise
    provider.temperature = None
    body = {k: v for k, v in body.items() if k != "temperature"}
    return _post_with_retries(url, headers, body, provider.timeout)


def _api_key(env_name: str | None) -> str | None:
    if not env_name:
        return None
    # Forgive common copy-paste damage: surrounding whitespace or line breaks, quotes,
    # or the whole "NAME=value" line pasted where only the value belongs.
    key = (os.environ.get(env_name) or "").strip()
    key = key.removeprefix(f"{env_name}=").strip().strip("\"'").strip()
    if not key:
        raise ProviderError(f"environment variable {env_name} is not set")
    return key


class AnthropicProvider:
    def __init__(
        self,
        name: str,
        model: str,
        *,
        api_key_env: str = "ANTHROPIC_API_KEY",
        base_url: str = "https://api.anthropic.com",
        max_tokens: int = 2048,
        temperature: float | None = None,
        timeout: float = 120.0,
        **_: object,
    ):
        self.name, self.model = name, model
        self.api_key_env, self.base_url = api_key_env, base_url.rstrip("/")
        self.max_tokens, self.temperature, self.timeout = max_tokens, temperature, timeout

    def complete(self, system: str, user: str, *, page_id: str) -> Completion:
        body = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        }
        if self.temperature is not None:
            body["temperature"] = self.temperature
        headers = {
            "x-api-key": _api_key(self.api_key_env) or "",
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        start = time.perf_counter()
        data = _post_dropping_unsupported_temperature(self, f"{self.base_url}/v1/messages", headers, body)
        latency = time.perf_counter() - start
        text = "".join(block.get("text", "") for block in data.get("content", []) if block.get("type") == "text")
        usage = data.get("usage", {})
        return Completion(text, usage.get("input_tokens"), usage.get("output_tokens"), latency)


class OpenAICompatProvider:
    def __init__(
        self,
        name: str,
        model: str,
        *,
        base_url: str = "https://api.openai.com/v1",
        api_key_env: str | None = "OPENAI_API_KEY",
        max_tokens: int = 2048,
        max_tokens_param: str = "max_tokens",
        temperature: float | None = None,
        timeout: float = 120.0,
        **_: object,
    ):
        self.name, self.model = name, model
        self.base_url, self.api_key_env = base_url.rstrip("/"), api_key_env
        self.max_tokens, self.max_tokens_param = max_tokens, max_tokens_param
        self.temperature, self.timeout = temperature, timeout

    def complete(self, system: str, user: str, *, page_id: str) -> Completion:
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            self.max_tokens_param: self.max_tokens,
        }
        if self.temperature is not None:
            body["temperature"] = self.temperature
        headers = {"content-type": "application/json"}
        key = _api_key(self.api_key_env)
        if key:
            headers["authorization"] = f"Bearer {key}"
        start = time.perf_counter()
        data = _post_dropping_unsupported_temperature(self, f"{self.base_url}/chat/completions", headers, body)
        latency = time.perf_counter() - start
        choices = data.get("choices") or [{}]
        text = (choices[0].get("message") or {}).get("content") or ""
        usage = data.get("usage") or {}
        return Completion(text, usage.get("prompt_tokens"), usage.get("completion_tokens"), latency)


class MockProvider:
    """Replays ``<responses_dir>/<page_id>.txt`` (or ``.json``); used for tests and the demo."""

    def __init__(self, name: str, responses_dir: str | Path, *, base_dir: Path | None = None, **_: object):
        self.name = name
        path = Path(responses_dir)
        self.responses_dir = path if path.is_absolute() or base_dir is None else base_dir / path

    def complete(self, system: str, user: str, *, page_id: str) -> Completion:
        for suffix in (".txt", ".json"):
            path = self.responses_dir / f"{page_id}{suffix}"
            if path.exists():
                text = path.read_text(encoding="utf-8")
                return Completion(text, len(system + user) // 4, len(text) // 4, 0.0)
        raise ProviderError(f"mock provider {self.name}: no canned response for {page_id}")


class CachedProvider:
    """Wraps a provider; stores each completion under a hash of (model, prompt)."""

    def __init__(self, inner: Provider, cache_dir: Path, *, offline: bool = False, model_key: str = ""):
        self.inner, self.name = inner, inner.name
        self.cache_dir = cache_dir / inner.name
        self.offline = offline
        self.model_key = model_key or inner.name

    def _key(self, system: str, user: str) -> str:
        return hashlib.sha256(f"{self.model_key}\x00{system}\x00{user}".encode()).hexdigest()[:32]

    def complete(self, system: str, user: str, *, page_id: str) -> Completion:
        path = self.cache_dir / f"{self._key(system, user)}.json"
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            data["cached"] = True
            return Completion(**data)
        if self.offline:
            raise ProviderError(f"{self.name}/{page_id}: not in cache and --offline is set")
        completion = self.inner.complete(system, user, page_id=page_id)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(completion), ensure_ascii=False, indent=1), encoding="utf-8")
        return completion


PROVIDERS = {"anthropic": AnthropicProvider, "openai_compat": OpenAICompatProvider, "mock": MockProvider}


def make_provider(spec: dict, *, base_dir: Path | None = None) -> Provider:
    spec = dict(spec)
    kind = spec.pop("provider")
    name = spec.pop("name")
    spec.pop("price_per_mtok", None)
    spec.pop("enabled", None)
    if kind not in PROVIDERS:
        raise ValueError(f"unknown provider {kind!r}; choose from {sorted(PROVIDERS)}")
    if kind == "mock":
        return MockProvider(name, spec.pop("responses_dir"), base_dir=base_dir, **spec)
    return PROVIDERS[kind](name, spec.pop("model"), **spec)
