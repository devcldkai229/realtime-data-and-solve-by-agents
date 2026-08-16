"""Hard budget per incident (§5.5)."""

from __future__ import annotations

import time
from dataclasses import dataclass, field


class BudgetExceeded(Exception):
    def __init__(self, reason: str = "BUDGET_EXCEEDED") -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass
class Budget:
    max_turns: int = 6
    max_tokens: int = 15_000
    max_wall_ms: int = 10_000
    max_revise_loops: int = 2
    turns: int = 0
    tokens: int = 0
    revise_loops: int = 0
    started_at: float = field(default_factory=time.monotonic)

    def check(self) -> None:
        elapsed_ms = (time.monotonic() - self.started_at) * 1000.0
        if self.turns > self.max_turns:
            raise BudgetExceeded("BUDGET_EXCEEDED")
        if self.tokens > self.max_tokens:
            raise BudgetExceeded("BUDGET_EXCEEDED")
        if elapsed_ms > self.max_wall_ms:
            raise BudgetExceeded("BUDGET_EXCEEDED")
        if self.revise_loops > self.max_revise_loops:
            raise BudgetExceeded("BUDGET_EXCEEDED")

    def add_turn(self, tokens: int = 0) -> None:
        self.turns += 1
        self.tokens += tokens
        self.check()

    def add_revise(self) -> None:
        self.revise_loops += 1
        self.check()

    def snapshot(self) -> dict:
        return {
            "turns": self.turns,
            "tokens": self.tokens,
            "elapsed_ms": int((time.monotonic() - self.started_at) * 1000),
            "revise_loops": self.revise_loops,
        }
