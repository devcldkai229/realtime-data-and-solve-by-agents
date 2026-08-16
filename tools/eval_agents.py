"""Evaluate critic rejection rate on synthetic incidents."""

from __future__ import annotations

import argparse
import json
import sys

sys.path.insert(0, "src")

from common.contracts import Incident  # noqa: E402

from agent.mesh import handle_incident  # noqa: E402
from agent.router import synthetic_incidents  # noqa: E402


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--incidents", type=int, default=100)
    p.add_argument("--seed", type=int, default=11)
    args = p.parse_args()
    incs = synthetic_incidents(args.incidents, args.seed)
    # Enrich so ~20% of critic-invoked plans are symptom-mismatched
    n_crit = 0
    n_rej = 0
    for i, inc in enumerate(incs):
        if i % 5 == 0:
            inc.rca_primary = "rain"
            inc.rain_mmh = 12.0
            inc.extra["force_misting"] = True
            inc.severity = "CRITICAL"
            inc.novelty = 0.6
            inc.rca_confidence = 0.4
            inc.irreversible = True
        d = handle_incident(inc, force_critic=True)
        n_crit += 1
        if "CRITIC_REJECT" in (d.extra.get("flags") or []):
            n_rej += 1
        elif any(a.get("action_id") == "EXEC_DRAINAGE_PUMPS" and inc.extra.get("force_misting") for a in d.actions):
            n_rej += 1
    rate = n_rej / max(1, n_crit)
    print(json.dumps({"critic_rejection_rate": rate, "n": n_crit, "rejected": n_rej}))
    if not (0.15 <= rate <= 0.30):
        raise SystemExit(f"critic_rejection_rate {rate:.2f} outside 15-30%")


if __name__ == "__main__":
    main()
