"""Process settings. AG-3 provider MUST differ from AG-2."""

from __future__ import annotations

import os
from dataclasses import dataclass


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


@dataclass
class Settings:
    AG2_PROVIDER: str = "heuristic"
    AG3_PROVIDER: str = "heuristic_critic"
    GLOBAL_AUTOMATION_DISABLED: bool = False
    LLM_PROVIDER: str = "heuristic"

    def __post_init__(self) -> None:
        self.AG2_PROVIDER = _env("AG2_PROVIDER", self.AG2_PROVIDER)
        self.AG3_PROVIDER = _env("AG3_PROVIDER", self.AG3_PROVIDER)
        self.LLM_PROVIDER = _env("LLM_PROVIDER", self.LLM_PROVIDER)
        self.GLOBAL_AUTOMATION_DISABLED = _env("GLOBAL_AUTOMATION_DISABLED", "") in (
            "1",
            "true",
            "TRUE",
        )
        assert self.AG3_PROVIDER != self.AG2_PROVIDER, "AG-3 PHẢI khác model AG-2"


settings = Settings()
