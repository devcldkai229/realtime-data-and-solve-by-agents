"""KB1: prepare MOTOR_01 inspection."""

from __future__ import annotations

from typing import Any

from scenarios.assertions import agents_at_least, all_claims_have_ref, checklist_ok, verification_ok, wo_has_motor_evidence
from scenarios.base import Scenario
from scenarios import seed_motor_degradation


class InspectionScenario(Scenario):
    name = "KB1_INSPECTION"
    request = "Hãy chuẩn bị kế hoạch kiểm tra MOTOR_01 trước ca sản xuất tiếp theo."

    def setup(self) -> None:
        seed_motor_degradation()

    def verify(self, result: dict[str, Any]) -> list[str]:
        checks = [
            agents_at_least(result, 2),
            checklist_ok(result, 3),
            verification_ok(result),
            all_claims_have_ref(result),
            wo_has_motor_evidence(result),
        ]
        return [e for e in checks if e]
