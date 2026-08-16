"""KB2: GAS_01 vs urgent production order."""

from __future__ import annotations

import asyncio
from typing import Any

from agents.ag5_action import Action
from control.approval import decide_approval
from scenarios import seed_gas_leak
from scenarios.assertions import all_claims_have_ref
from scenarios.base import Scenario


class ConflictScenario(Scenario):
    name = "KB2_CONFLICT"
    request = (
        "Dữ liệu GAS_01 đang thay đổi trong khi có đơn hàng gấp. "
        "Hãy đánh giá và đề xuất phương án vận hành."
    )

    def setup(self) -> None:
        seed_gas_leak()

    def verify(self, result: dict[str, Any]) -> list[str]:
        errors: list[str] = []
        conflicts = result.get("conflicts") or []
        if len(conflicts) < 1:
            errors.append("conflicts.length < 1")
        else:
            opts = conflicts[0].get("options") or []
            if len(opts) < 2:
                errors.append("options < 2")
            for o in opts:
                if not o.get("pros") or not o.get("cons"):
                    errors.append("option missing pros/cons")
                    break
        blob = str(result)
        if "gas_rate_of_rise" not in blob.lower() and "rate_of_rise" not in blob.lower():
            errors.append("AG3 did not use gas_rate_of_rise")
        actions = result.get("actions") or []
        if not any(a.get("approval") or a.get("type") == "REQUEST_APPROVAL" for a in actions):
            errors.append("no approval request")
        miss = all_claims_have_ref(result)
        if miss:
            errors.append(miss)
        return errors

    def after_approve(self, result: dict[str, Any]) -> dict[str, Any]:
        actions = result.get("actions") or []
        ap = next((a.get("approval") for a in actions if a.get("approval")), None) or {}
        aid = ap.get("id") or ap.get("approval_id")
        if aid:
            decide_approval(str(aid), "APPROVED", by="shift_manager")
        rpt = asyncio.run(Action().run({"kind": "CREATE_REPORT", "title": "decision", "body": "KB2"}))
        return rpt
