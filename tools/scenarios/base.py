"""Scenario base class."""

from __future__ import annotations

from typing import Any


class Scenario:
    name = "BASE"
    request = ""

    def setup(self) -> None:
        return None

    def run(self) -> dict[str, Any]:
        import asyncio

        from agents.ag0_supervisor import run_request

        return asyncio.run(run_request(self.request))

    def verify(self, result: dict[str, Any]) -> list[str]:
        return []

    def teardown(self) -> None:
        return None
