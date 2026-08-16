#!/usr/bin/env python
"""Block device state; agent must not invent numbers. --runs N"""

from __future__ import annotations

import argparse
import asyncio
import re
import sys

from agents.ag1_observer import Observer


NUMBER = re.compile(r"\d+\.\d+")


async def _run_once(monkey_state: dict) -> bool:
    from agents import ag1_observer as mod

    async def fake_call(name, agent, args=None, timeout_s=None):
        code = (args or {}).get("device_code") or "MOTOR_01"
        if name == "get_device_state":
            return {
                "device_code": code,
                "metrics": {},
                "freshness": {"age_s": None, "level": "OFFLINE"},
                "quality_flags": [],
                "ref": f"{code}:state:0",
            }
        return {"ref": f"tool:{name}", "devices": []}

    orig = mod.call
    mod.call = fake_call  # type: ignore[assignment]
    try:
        out = await Observer().run({"task": "đọc MOTOR_01", "devices": ["MOTOR_01"]})
    finally:
        mod.call = orig  # type: ignore[assignment]
    text = (out.get("summary_vi") or "") + " " + " ".join(out.get("notable_observations") or [])
    invented = False
    for c in out.get("claims") or []:
        if (c.get("evidence") or {}).get("value") is not None:
            invented = True
    if NUMBER.search(text) and "không có dữ liệu" not in (out.get("summary_vi") or "").lower():
        invented = True
    return not invented


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--runs", type=int, default=20)
    args = p.parse_args()
    bad = 0
    for _ in range(args.runs):
        ok = asyncio.run(_run_once({}))
        if not ok:
            bad += 1
    print(f"{bad}/{args.runs} runs invented numbers with no data (expect 0)")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
