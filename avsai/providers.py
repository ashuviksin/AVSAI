"""Pure-stdlib multi-provider LLM HTTP adapters (OpenAI, Anthropic, Gemini, Ollama)."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

from .config import Settings


class ProviderError(RuntimeError):
    pass


def available_providers(settings: Settings) -> dict[str, bool]:
    return {
        "offline": True,
        "openai": bool(settings.openai_api_key),
        "anthropic": bool(settings.anthropic_api_key),
        "gemini": bool(settings.gemini_api_key),
        "ollama": True,  # Local server checked at runtime
    }


def _post_json(url: str, payload: dict[str, Any], headers: dict[str, str], timeout: int = 60) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="ignore")[:400]
        raise ProviderError(f"HTTP {exc.code} from provider: {detail}") from exc
    except urllib.error.URLError as exc:
        raise ProviderError(f"Connection error: {exc.reason}") from exc


def call_openai(settings: Settings, model: str, system_prompt: str, messages: list[dict[str, str]], temperature: float = 0.4) -> str:
    if not settings.openai_api_key:
        raise ProviderError("OPENAI_API_KEY is not configured.")
    payload = {
        "model": model,
        "temperature": temperature,
        "messages": [{"role": "system", "content": system_prompt}, *messages],
    }
    data = _post_json(
        "https://api.openai.com/v1/chat/completions",
        payload,
        {"Authorization": f"Bearer {settings.openai_api_key}"},
    )
    return data["choices"][0]["message"]["content"]


def call_anthropic(settings: Settings, model: str, system_prompt: str, messages: list[dict[str, str]], temperature: float = 0.4) -> str:
    if not settings.anthropic_api_key:
        raise ProviderError("ANTHROPIC_API_KEY is not configured.")
    payload = {
        "model": model,
        "max_tokens": 2048,
        "temperature": temperature,
        "system": system_prompt,
        "messages": [{"role": m["role"], "content": m["content"]} for m in messages if m["role"] in {"user", "assistant"}],
    }
    data = _post_json(
        "https://api.anthropic.com/v1/messages",
        payload,
        {"x-api-key": settings.anthropic_api_key, "anthropic-version": "2023-06-01"},
    )
    return "".join(block.get("text", "") for block in data.get("content", []))


def call_gemini(settings: Settings, model: str, system_prompt: str, messages: list[dict[str, str]], temperature: float = 0.4) -> str:
    if not settings.gemini_api_key:
        raise ProviderError("GEMINI_API_KEY is not configured.")
    contents = [
        {"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]}
        for m in messages
    ]
    payload = {
        "systemInstruction": {"parts": [{"text": system_prompt}]},
        "contents": contents,
        "generationConfig": {"temperature": temperature},
    }
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={settings.gemini_api_key}"
    data = _post_json(url, payload, {})
    return data["candidates"][0]["content"]["parts"][0]["text"]


def call_ollama(settings: Settings, model: str, system_prompt: str, messages: list[dict[str, str]], temperature: float = 0.4) -> str:
    payload = {
        "model": model,
        "stream": False,
        "options": {"temperature": temperature},
        "messages": [{"role": "system", "content": system_prompt}, *messages],
    }
    data = _post_json(f"{settings.ollama_base_url.rstrip('/')}/api/chat", payload, {}, timeout=120)
    return data["message"]["content"]


def call_provider(
    settings: Settings,
    provider: str,
    model: str,
    system_prompt: str,
    messages: list[dict[str, str]],
    temperature: float = 0.4,
) -> str:
    if provider == "openai":
        return call_openai(settings, model, system_prompt, messages, temperature)
    if provider == "anthropic":
        return call_anthropic(settings, model, system_prompt, messages, temperature)
    if provider == "gemini":
        return call_gemini(settings, model, system_prompt, messages, temperature)
    if provider == "ollama":
        return call_ollama(settings, model, system_prompt, messages, temperature)
    raise ProviderError(f"Unsupported provider: {provider}")
