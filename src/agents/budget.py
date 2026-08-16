"""Track C request-driven budget."""

from __future__ import annotations

import time
from dataclasses import dataclass, field

BUDGET = {"max_turns": 12, "max_tokens": 30_000, "max_wall_ms": 90_000, "max_conflicts": 2}


class BudgetExceeded(Exception):
    def __init__(self, reason: str = "BUDGET_EXCEEDED") -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass
class Budget:
    max_turns: int = 12
    max_tokens: int = 30_000
    max_wall_ms: int = 90_000
    max_conflicts: int = 2
    turns: int = 0
    tokens: int = 0
    conflicts: int = 0
    started_at: float = field(default_factory=time.monotonic)

    def check(self) -> None:
        elapsed_ms = (time.monotonic() - self.started_at) * 1000.0
        if self.turns > self.max_turns:
            raise BudgetExceeded("BUDGET_EXCEEDED")
        if self.tokens > self.max_tokens:
            raise BudgetExceeded("BUDGET_EXCEEDED")
        if elapsed_ms > self.max_wall_ms:
            raise BudgetExceeded("BUDGET_EXCEEDED")
        if self.conflicts > self.max_conflicts:
            raise BudgetExceeded("BUDGET_EXCEEDED")

    def add_turn(self, tokens: int = 0) -> None:
        self.turns += 1
        self.tokens += tokens
        self.check()

    def snapshot(self) -> dict:
        return {
            "turns": self.turns,
            "tokens": self.tokens,
            "elapsed_ms": int((time.monotonic() - self.started_at) * 1000),
            "conflicts": self.conflicts,
        }
