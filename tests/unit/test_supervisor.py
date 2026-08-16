"""Supervisor: Vietnamese decompose + conflict options."""

from __future__ import annotations

import asyncio

from agents.ag0_supervisor import Supervisor, run_request
from agents.base import BaseAgent


def test_prompt_layout_for_caching():
    ctx = BaseAgent.build_context_sample()
    assert ctx.layers[0].cacheable and ctx.layers[1].cacheable and ctx.layers[2].cacheable
    assert not ctx.layers[3].cacheable
    assert not ctx.layers[4].cacheable


def test_decompose_inspection_motor():
    out = asyncio.run(run_request("Hãy chuẩn bị kế hoạch kiểm tra MOTOR_01 trước ca sản xuất tiếp theo"))
    plan = out["task_plan"]
    assert "MOTOR_01" in plan["target_devices"]
    assert "AG1_OBSERVER" in plan["required_agents"]
    assert "AG2_MAINTENANCE" in plan["required_agents"]


def test_detect_safety_production_conflict():
    out = asyncio.run(
        run_request(
            "Dữ liệu GAS_01 đang thay đổi trong khi có đơn hàng gấp. Đánh giá và đề xuất phương án."
        )
    )
    assert len(out["conflicts"]) >= 1
    assert len(out["conflicts"][0]["options"]) >= 2
    for opt in out["conflicts"][0]["options"]:
        assert opt.get("pros") and opt.get("cons")


def test_claims_have_refs():
    out = asyncio.run(run_request("Hãy chuẩn bị kế hoạch kiểm tra MOTOR_01 trước ca sản xuất tiếp theo"))
    claims = out.get("claims") or []
    assert claims
    for c in claims:
        assert (c.get("evidence") or {}).get("ref")
