"""Assert 100% of traced claims have evidence.ref."""

from __future__ import annotations

import argparse
import json
import sys

sys.path.insert(0, "src")

from agent.base import last_traces  # noqa: E402
from agent.mesh import handle_incident  # noqa: E402
from agent.router import synthetic_incidents  # noqa: E402


def _check(claims: list) -> int:
    bad = 0
    for c in claims:
        ref = (c.get("evidence") or {}).get("ref")
        if not ref:
            bad += 1
    return bad


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--last", type=int, default=100)
    args = p.parse_args()
    if not last_traces(1):
        for inc in synthetic_incidents(min(20, args.last)):
            handle_incident(inc, force_critic=True)
    traces = last_traces(args.last)
    n_claims = 0
    bad = 0
    for t in traces:
        claims = (t.get("out") or {}).get("claims") or []
        n_claims += len(claims)
        bad += _check(claims)
    ratio = 1.0 if n_claims and bad == 0 else (0.0 if n_claims else 1.0)
    print(json.dumps({"claims": n_claims, "missing_ref": bad, "ok_ratio": ratio}))
    if bad:
        raise SystemExit("claims missing evidence.ref")


if __name__ == "__main__":
    main()
