"""Track C tools: ref, allowlist, freshness."""

from __future__ import annotations

import asyncio

from agents import tools as T


def test_read_tools_have_ref():
    async def m():
        missing = []
        for n, t in T.TOOLS.items():
            if t.is_read_only:
                r = await t.execute(T.sample_args(n))
                if "ref" not in r:
                    missing.append(n)
        assert not missing, missing
        assert len(T.TOOLS) >= 17

    asyncio.run(m())


def test_allowlist_blocks_observer_from_write():
    r = asyncio.run(T.call("create_work_order", agent="AG1_OBSERVER", args={}))
    assert r.get("error") == "TOOL_NOT_ALLOWED"


def test_get_device_state_has_freshness():
    async def m():
        r = await T.call("get_device_state", agent="AG1_OBSERVER", args={"device_code": "MOTOR_01"})
        assert "freshness" in r
        assert "level" in r["freshness"]
        assert r.get("ref")

    asyncio.run(m())


def test_write_requires_idempotency_key():
    r = asyncio.run(
        T.call(
            "create_work_order",
            agent="AG5_ACTION",
            args={"device_code": "MOTOR_01", "task_type": "INSPECTION"},
        )
    )
    assert r.get("error") == "IDEMPOTENCY_KEY_REQUIRED"


def test_create_work_order_allowed_for_action():
    r = asyncio.run(
        T.call(
            "create_work_order",
            agent="AG5_ACTION",
            args={
                "device_code": "MOTOR_01",
                "task_type": "INSPECTION",
                "idempotency_key": "idem_tool_wo_1",
                "title": "from tool",
            },
        )
    )
    assert r.get("error") is None
    assert r.get("id")
    r2 = asyncio.run(
        T.call(
            "list_work_orders",
            agent="AG5_ACTION",
            args={"idempotency_key": "idem_tool_wo_1"},
        )
    )
    assert len(r2.get("work_orders") or []) == 1
