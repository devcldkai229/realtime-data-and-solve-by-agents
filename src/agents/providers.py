"""LLM providers + circuit breaker (5 failures → open 60s)."""

from __future__ import annotations

import time
from typing import Any, Protocol


class CircuitOpen(Exception):
    pass


class CircuitBreaker:
    def __init__(self, fail_max: int = 5, open_s: float = 60.0) -> None:
        self.fail_max = fail_max
        self.open_s = open_s
        self.fails = 0
        self.open_until = 0.0

    @property
    def open(self) -> bool:
        return time.time() < self.open_until

    def record(self, ok: bool) -> None:
        if ok:
            self.fails = 0
            self.open_until = 0.0
            return
        self.fails += 1
        if self.fails >= self.fail_max:
            self.open_until = time.time() + self.open_s

    def guard(self) -> None:
        if self.open:
            raise CircuitOpen("provider circuit open")


class LLMProvider(Protocol):
    name: str

    def complete(self, prompt: str, **kwargs: Any) -> dict[str, Any]: ...


class HeuristicProvider:
    name = "heuristic"

    def complete(self, prompt: str, **kwargs: Any) -> dict[str, Any]:
        return {"text": "heuristic", "provider": self.name, "cached_prefix": True}


class BedrockProvider:
    name = "bedrock"

    def complete(self, prompt: str, **kwargs: Any) -> dict[str, Any]:
        raise RuntimeError("Bedrock unavailable")


class GeminiProvider:
    name = "gemini"

    def complete(self, prompt: str, **kwargs: Any) -> dict[str, Any]:
        raise RuntimeError("Gemini unavailable")


class OllamaProvider:
    name = "ollama"

    def complete(self, prompt: str, **kwargs: Any) -> dict[str, Any]:
        raise RuntimeError("Ollama unavailable")


class OpenAIProvider:
    name = "openai"

    def __init__(self, model: str | None = None) -> None:
        import os

        self.model = model or os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
        self.api_key = os.environ.get("OPENAI_API_KEY", "")
        self.base = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")

    def complete(self, prompt: str, **kwargs: Any) -> dict[str, Any]:
        import json
        import urllib.error
        import urllib.request

        if not self.api_key:
            raise RuntimeError("OPENAI_API_KEY missing")
        body = json.dumps(
            {
                "model": self.model,
                "messages": [
                    {
                        "role": "system",
                        "content": "You are a factory operations agent. Never invent numbers. Cite evidence.ref.",
                    },
                    {"role": "user", "content": prompt},
                ],
                "temperature": float(kwargs.get("temperature", 0.1)),
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base}/chat/completions",
            data=body,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=float(kwargs.get("timeout", 20))) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"OpenAI HTTP {e.code}: {e.read()[:200]!r}") from e
        text = (((data.get("choices") or [{}])[0].get("message") or {}).get("content")) or ""
        usage = data.get("usage") or {}
        return {
            "text": text,
            "provider": self.name,
            "model": self.model,
            "usage": usage,
            "cached_prefix": True,
        }


class OpenAICriticProvider(OpenAIProvider):
    name = "openai_critic"

    def __init__(self) -> None:
        import os

        super().__init__(model=os.environ.get("OPENAI_CRITIC_MODEL") or os.environ.get("OPENAI_MODEL", "gpt-4o-mini"))


_REGISTRY = {
    "heuristic": HeuristicProvider,
    "heuristic_critic": HeuristicProvider,
    "bedrock": BedrockProvider,
    "gemini": GeminiProvider,
    "ollama": OllamaProvider,
    "openai": OpenAIProvider,
    "openai_critic": OpenAICriticProvider,
}
_BREAKERS: dict[str, CircuitBreaker] = {}
_FALLBACK: dict[str, list[str]] = {
    "default": ["openai", "heuristic"],
    "AG0_SUPERVISOR": ["openai", "heuristic"],
    "AG1_OBSERVER": ["openai", "heuristic"],
    "AG2_MAINTENANCE": ["openai", "heuristic"],
    "AG3_SAFETY": ["openai_critic", "heuristic"],
    "AG4_PRODUCTION": ["openai", "heuristic"],
    "AG5_ACTION": ["openai", "heuristic"],
}


def get_provider(name: str) -> LLMProvider:
    return _REGISTRY.get(name, HeuristicProvider)()


def breaker_for(name: str) -> CircuitBreaker:
    if name not in _BREAKERS:
        _BREAKERS[name] = CircuitBreaker(fail_max=5, open_s=60.0)
    return _BREAKERS[name]


def call_with_fallback(primary: str, prompt: str, *, agent: str = "", **kwargs: Any) -> dict[str, Any]:
    from common.metrics import seal_llm_calls_total

    chain = [primary, *(_FALLBACK.get(agent) or _FALLBACK["default"])]
    seen: list[str] = []
    last: Exception | None = None
    for name in chain:
        if name in seen:
            continue
        seen.append(name)
        br = breaker_for(name)
        try:
            br.guard()
            out = get_provider(name).complete(prompt, **kwargs)
            br.record(True)
            seal_llm_calls_total.labels(agent=agent, provider=name, result="ok").inc()
            return {**out, "provider": name}
        except Exception as e:
            br.record(False)
            last = e
            seal_llm_calls_total.labels(agent=agent, provider=name, result="fail").inc()
    raise last or RuntimeError("no provider")
