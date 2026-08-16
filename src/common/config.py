"""Process settings. AG-3 provider MUST differ from AG-2."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass
class Settings:
    AG2_PROVIDER: str = os.environ.get("AG2_PROVIDER", "heuristic")
    AG3_PROVIDER: str = os.environ.get("AG3_PROVIDER", "heuristic_critic")
    GLOBAL_AUTOMATION_DISABLED: bool = os.environ.get("GLOBAL_AUTOMATION_DISABLED", "") in (
        "1",
        "true",
        "TRUE",
    )
    LLM_PROVIDER: str = os.environ.get("LLM_PROVIDER", "heuristic")

    def __post_init__(self) -> None:
        assert self.AG3_PROVIDER != self.AG2_PROVIDER, "AG-3 PHẢI khác model AG-2"


settings = Settings()
