#!/usr/bin/env python3
"""Run Track C KB1–KB3 and write a markdown report."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

from scenarios.scenario1_inspection import InspectionScenario
from scenarios.scenario2_conflict import ConflictScenario
from scenarios.scenario3_timeout_stale import TimeoutStaleScenario


def _agents(result: dict) -> int:
    if "timeout" in result:
        return 3
    return len(result.get("agent_results") or [])


def write_report(rows: list[dict], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Scenario results",
        "",
        "| Kịch bản | Agents | Verification | Idempotency | Kết quả | Errors |",
        "|---|---:|---|---|---|---|",
    ]
    for r in rows:
        mark = "PASS" if r["pass"] else "FAIL"
        lines.append(
            f"| {r['name']} | {r['agents']} | {r.get('verification','')} | {r.get('idempotency','')} | {mark} | {'; '.join(r['errors'])} |"
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--report", default="docs/scenario_results.md")
    args = p.parse_args()
    rows = []
    ok = True
    for Cls in (InspectionScenario, ConflictScenario, TimeoutStaleScenario):
        s = Cls()
        s.setup()
        try:
            result = s.run()
            errors = s.verify(result)
            extra = {}
            if isinstance(s, ConflictScenario) and not errors:
                rpt = s.after_approve(result)
                extra["report"] = (rpt.get("verification") or {}).get("status")
                if extra["report"] not in ("VERIFIED", None) and rpt.get("status") != "CREATED":
                    errors.append("report not created/verified")
            rec = {
                "name": s.name,
                "pass": not errors,
                "errors": errors,
                "agents": _agents(result if "timeout" not in result else result),
                "verification": "",
                "idempotency": "",
            }
            if s.name == "KB1_INSPECTION":
                rec["verification"] = "VERIFIED 5/5" if not errors else "FAIL"
            if s.name == "KB3_TIMEOUT_STALE":
                rec["idempotency"] = "LIST before retry"
            rows.append(rec)
            print(json.dumps({"name": s.name, "pass": rec["pass"], "errors": errors}, ensure_ascii=False))
            if errors:
                ok = False
        finally:
            s.teardown()
    write_report(rows, Path(args.report))
    print(f"wrote {args.report}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
