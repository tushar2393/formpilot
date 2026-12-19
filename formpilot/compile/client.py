"""A small, provider-agnostic client for "give me JSON back" calls.

Two real adapters, both on the standard library (urllib), so FormPilot gains no
SDK dependency and works the same against any provider:

  * AnthropicClient         Anthropic Messages API (/v1/messages)
  * OpenAICompatibleClient  anything that speaks /chat/completions: OpenAI,
                            xAI (Grok), OpenRouter, or a custom --base-url
                            (vLLM, Ollama, LM Studio, a gateway, ...)

plus MockModelClient for offline tests and demos. Swapping providers is a
flag (--provider / --model / --base-url) or an environment variable, never a
code change; to support a brand-new API shape, write one class with a
complete_json method (the ModelClient protocol).

This module is used only by the compile step. The fill path must never import
it (tests/test_runtime_guard.py enforces that).
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable


class ModelError(RuntimeError):
    """Base class for everything that can go wrong talking to a model."""


class MissingApiKey(ModelError):
    """No API key is configured for the requested provider."""


class ModelHTTPError(ModelError):
    def __init__(self, status: int, body: str):
        super().__init__(f"HTTP {status}: {body[:300]}")
        self.status = status


class ModelResponseError(ModelError):
    """The model answered, but not with usable JSON."""


@dataclass
class CompletionResult:
    text: str
    parsed: Any  # the JSON value found in text
    input_tokens: int
    output_tokens: int
    model: str
    provider: str
    latency_ms: int


@runtime_checkable
class ModelClient(Protocol):
    provider: str
    model: str

    def complete_json(self, system_prompt: str, user_prompt: str) -> CompletionResult: ...


# --------------------------------------------------------------------------- JSON parsing

_FENCE = re.compile(r"^\s*`{3}[A-Za-z0-9_-]*\s*\n?|\n?`{3}\s*$")


def parse_json_text(text: str) -> Any:
    """Find the JSON value in a model reply: plain, fenced, or wrapped in prose."""
    s = text.strip()
    candidates = [s, _FENCE.sub("", s).strip()]
    for c in candidates:
        try:
            return json.loads(c)
        except ValueError:
            pass
    # Last resort: the outermost {...} in the text.
    start, end = s.find("{"), s.rfind("}")
    if start != -1 and end > start:
        try:
            return json.loads(s[start : end + 1])
        except ValueError:
            pass
    raise ModelResponseError("the reply did not contain valid JSON: " + s[:200].replace("\n", " "))


# --------------------------------------------------------------------------- transport

# (url, headers, body) -> (status, response body). Replaceable in tests.
Transport = Callable[[str, dict[str, str], bytes], tuple[int, bytes]]


def _timeout() -> int:
    try:
        return max(10, int(os.environ.get("FORMPILOT_TIMEOUT", "600")))
    except ValueError:
        return 600


def urllib_transport(url: str, headers: dict[str, str], body: bytes) -> tuple[int, bytes]:
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=_timeout()) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except urllib.error.URLError as e:
        raise ModelError(f"could not reach {url}: {e.reason}") from None
    except TimeoutError:  # a slow model: report the chunk as failed instead of crashing the compile
        raise ModelError(
            f"no reply from {url} within {_timeout()}s (raise FORMPILOT_TIMEOUT for slow models)"
        ) from None


def _post_json(transport: Transport, url: str, headers: dict, payload: dict, retries: int = 2):
    body = json.dumps(payload).encode()
    delay = 2.0
    for attempt in range(retries + 1):
        status, raw = transport(url, {"content-type": "application/json", **headers}, body)
        if status in (429, 500, 502, 503, 529) and attempt < retries:
            time.sleep(delay)
            delay *= 2
            continue
        if status >= 400:
            raise ModelHTTPError(status, raw.decode("utf-8", "replace"))
        try:
            return json.loads(raw)
        except ValueError:
            raise ModelResponseError("the API reply was not JSON") from None
    raise ModelError("unreachable")


# --------------------------------------------------------------------------- adapters

ANTHROPIC_URL = "https://api.anthropic.com"
DEFAULT_MODELS = {
    "anthropic": "claude-sonnet-4-5",
    "openai": "gpt-4o",
    "xai": "grok-4",
    "openrouter": "anthropic/claude-sonnet-4.5",
    "custom": "default",
}
OPENAI_COMPATIBLE_URLS = {
    "openai": "https://api.openai.com/v1",
    "xai": "https://api.x.ai/v1",
    "openrouter": "https://openrouter.ai/api/v1",
}


class AnthropicClient:
    provider = "anthropic"

    def __init__(
        self,
        api_key: str,
        model: str | None = None,
        base_url: str | None = None,
        max_tokens: int = 16000,
        transport: Transport = urllib_transport,
    ):
        self.api_key = api_key
        self.model = model or DEFAULT_MODELS["anthropic"]
        self.base_url = (base_url or ANTHROPIC_URL).rstrip("/")
        self.max_tokens = max_tokens
        self._transport = transport

    def complete_json(self, system_prompt: str, user_prompt: str) -> CompletionResult:
        started = time.monotonic()
        data = _post_json(
            self._transport,
            f"{self.base_url}/v1/messages",
            {"x-api-key": self.api_key, "anthropic-version": "2023-06-01"},
            {
                "model": self.model,
                "max_tokens": self.max_tokens,
                "temperature": 0,
                "system": system_prompt,
                "messages": [{"role": "user", "content": user_prompt}],
            },
        )
        text = "".join(
            b.get("text", "") for b in data.get("content", []) if b.get("type") == "text"
        )
        usage = data.get("usage") or {}
        return CompletionResult(
            text=text,
            parsed=parse_json_text(text),
            input_tokens=int(usage.get("input_tokens", 0)),
            output_tokens=int(usage.get("output_tokens", 0)),
            model=data.get("model", self.model),
            provider=self.provider,
            latency_ms=int((time.monotonic() - started) * 1000),
        )


class OpenAICompatibleClient:
    """POST {base_url}/chat/completions. provider is a label: openai, xai, openrouter, custom."""

    def __init__(
        self,
        api_key: str,
        model: str | None = None,
        base_url: str | None = None,
        provider: str = "openai",
        json_mode: bool | None = None,
        max_tokens: int = 16000,
        transport: Transport = urllib_transport,
    ):
        self.provider = provider
        self.api_key = api_key
        self.model = model or DEFAULT_MODELS.get(provider, DEFAULT_MODELS["custom"])
        url = base_url or OPENAI_COMPATIBLE_URLS.get(provider)
        if not url:
            raise ModelError("a custom provider needs a base URL (--base-url)")
        self.base_url = url.rstrip("/")
        # response_format=json_object is supported by OpenAI and xAI; gateways vary.
        self.json_mode = provider in ("openai", "xai") if json_mode is None else json_mode
        self.max_tokens = max_tokens
        self._transport = transport

    def complete_json(self, system_prompt: str, user_prompt: str) -> CompletionResult:
        started = time.monotonic()
        payload: dict[str, Any] = {
            "model": self.model,
            "temperature": 0,
            "max_tokens": self.max_tokens,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        if self.json_mode:
            payload["response_format"] = {"type": "json_object"}
        data = _post_json(
            self._transport,
            f"{self.base_url}/chat/completions",
            {"authorization": f"Bearer {self.api_key}"},
            payload,
        )
        try:
            text = data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError):
            raise ModelResponseError("unexpected /chat/completions reply shape") from None
        usage = data.get("usage") or {}
        return CompletionResult(
            text=text,
            parsed=parse_json_text(text),
            input_tokens=int(usage.get("prompt_tokens", 0)),
            output_tokens=int(usage.get("completion_tokens", 0)),
            model=data.get("model", self.model),
            provider=self.provider,
            latency_ms=int((time.monotonic() - started) * 1000),
        )


class MockModelClient:
    """Deterministic offline client. responder(system, user) returns a JSON string or a
    JSON-serialisable value; every call is recorded in self.calls."""

    provider = "mock"

    def __init__(self, responder: Callable[[str, str], Any], model: str = "mock-1"):
        self.model = model
        self._responder = responder
        self.calls: list[tuple[str, str]] = []

    def complete_json(self, system_prompt: str, user_prompt: str) -> CompletionResult:
        self.calls.append((system_prompt, user_prompt))
        out = self._responder(system_prompt, user_prompt)
        text = out if isinstance(out, str) else json.dumps(out)
        return CompletionResult(
            text=text,
            parsed=parse_json_text(text),
            input_tokens=(len(system_prompt) + len(user_prompt)) // 4,
            output_tokens=len(text) // 4,
            model=self.model,
            provider=self.provider,
            latency_ms=0,
        )


# --------------------------------------------------------------------------- selection

# Checked in this order when --provider is auto.
KEY_VARS = {
    "anthropic": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
    "xai": "XAI_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
}
PROVIDERS = ("auto", *KEY_VARS, "custom")


def detect_provider(env: Mapping[str, str] | None = None) -> str:
    env = os.environ if env is None else env
    for provider, var in KEY_VARS.items():
        if env.get(var):
            return provider
    raise MissingApiKey(
        "no API key found. Set one of "
        + ", ".join(KEY_VARS.values())
        + " (or pass --provider with --base-url and set FORMPILOT_API_KEY)."
    )


def make_client(
    provider: str = "auto",
    model: str | None = None,
    base_url: str | None = None,
    env: Mapping[str, str] | None = None,
    transport: Transport = urllib_transport,
) -> ModelClient:
    env = os.environ if env is None else env
    if provider not in PROVIDERS:
        raise ModelError(f"unknown provider {provider!r}; choose from {', '.join(PROVIDERS)}")
    if provider == "auto":
        if base_url and not any(env.get(v) for v in KEY_VARS.values()):
            provider = "custom"
        else:
            provider = detect_provider(env)
    model = model or env.get("FORMPILOT_MODEL") or None

    if provider == "custom" or (base_url and provider != "anthropic"):
        key = env.get("FORMPILOT_API_KEY") or env.get(KEY_VARS.get(provider, ""), "")
        if not key:
            raise MissingApiKey("set FORMPILOT_API_KEY (any value works for a local server).")
        label = provider if provider in OPENAI_COMPATIBLE_URLS else "custom"
        return OpenAICompatibleClient(key, model, base_url, provider=label, transport=transport)

    key = env.get(KEY_VARS[provider], "")
    if not key:
        raise MissingApiKey(f"{KEY_VARS[provider]} is not set (needed for --provider {provider}).")
    if provider == "anthropic":
        return AnthropicClient(key, model, base_url, transport=transport)
    return OpenAICompatibleClient(key, model, provider=provider, transport=transport)
