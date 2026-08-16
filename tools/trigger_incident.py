"""Trigger a synthetic incident through the in-process mesh."""

from __future__ import annotations

import argparse
import json
import sys
import time

sys.path.insert(0, "src")

from common.contracts import Incident  # noqa: E402

from agent.mesh import handle_incident, _maybe_produce  # noqa: E402


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--severity", default="WATCH")
    p.add_argument("--scenario", default="")
    args = p.parse_args()
    if args.scenario == "misting_while_raining":
        inc = Incident(
            incident_id=f"demo-mist-{int(time.time())}",
            entity_id="farm-1",
            severity="CRITICAL",
            rain_mmh=12.0,
            rca_primary="rain",
            quality_ratio=1.0,
            rca_confidence=0.9,
        )
        d = handle_incident(
            inc,
            force_actions=[{"action_id": "EXEC_MISTING", "confidence": 0.9}],
        )
    else:
        inc = Incident(
            incident_id=f"demo-{args.severity}-{int(time.time())}",
            entity_id="farm-1",
            severity=args.severity,
            rain_mmh=0.0,
            rca_primary="heat",
            quality_ratio=1.0,
            rca_confidence=0.4 if args.severity == "CRITICAL" else 0.9,
            novelty=0.7 if args.severity == "CRITICAL" else 0.05,
            irreversible=args.severity == "CRITICAL",
        )
        d = handle_incident(inc)
    print(json.dumps(d.to_dict(), ensure_ascii=False, indent=2))
    _maybe_produce("iot.decision", d.to_dict())


if __name__ == "__main__":
    main()
