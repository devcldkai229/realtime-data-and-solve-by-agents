"""LLM provider port. Heuristic always produces output; cloud stubs fail closed."""

from __future__ import annotations

from typing import Any, Protocol


class LLMProvider(Protocol):
    name: str

    def complete(self, prompt: str, **kwargs: Any) -> dict[str, Any]: ...


class CircuitOpen(Exception):
    pass


class CircuitBreaker:
    def __init__(self, fail_max: int = 3) -> None:
        self.fail_max = fail_max
        self.fails = 0
        self.open = False

    def record(self, ok: bool) -> None:
        if ok:
            self.fails = 0
            self.open = False
            return
        self.fails += 1
        if self.fails >= self.fail_max:
            self.open = True

    def guard(self) -> None:
        if self.open:
            raise CircuitOpen("provider circuit open")


class HeuristicProvider:
    name = "heuristic"

    def complete(self, prompt: str, **kwargs: Any) -> dict[str, Any]:
        return {"text": "heuristic", "provider": self.name, "prompt": prompt[:80]}


class HeuristicCriticProvider:
    name = "heuristic_critic"

    def complete(self, prompt: str, **kwargs: Any) -> dict[str, Any]:
        return {"text": "critic", "provider": self.name, "prompt": prompt[:80]}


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


_REGISTRY = {
    "heuristic": HeuristicProvider,
    "heuristic_critic": HeuristicCriticProvider,
    "bedrock": BedrockProvider,
    "gemini": GeminiProvider,
    "ollama": OllamaProvider,
}

_BREAKERS: dict[str, CircuitBreaker] = {}


def get_provider(name: str) -> LLMProvider:
    cls = _REGISTRY.get(name, HeuristicProvider)
    return cls()


def breaker_for(name: str) -> CircuitBreaker:
    if name not in _BREAKERS:
        _BREAKERS[name] = CircuitBreaker()
    return _BREAKERS[name]


def call_with_fallback(primary: str, prompt: str, **kwargs: Any) -> dict[str, Any]:
    from common.metrics import seal_llm_calls_total

    chain = [primary, "heuristic"]
    last: Exception | None = None
    for name in chain:
        br = breaker_for(name)
        try:
            br.guard()
            out = get_provider(name).complete(prompt, **kwargs)
            br.record(True)
            seal_llm_calls_total.labels(agent=kwargs.get("agent", ""), provider=name, result="ok").inc()
            return {**out, "provider": name}
        except Exception as e:
            br.record(False)
            last = e
            seal_llm_calls_total.labels(agent=kwargs.get("agent", ""), provider=name, result="fail").inc()
    raise last or RuntimeError("no provider")
