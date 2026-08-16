#!/usr/bin/env python
"""Every claim in recent agent traces must have a resolvable evidence.ref."""

from __future__ import annotations

import argparse
import sys

from agents.base import TRACES
from control.verifier import verify_claims


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--last", type=int, default=50)
    args = p.parse_args()
    claims: list[dict] = []
    for rec in TRACES[-args.last :]:
        out = rec.get("out") or {}
        claims.extend(out.get("claims") or [])
    if not claims:
        print("0 claims in traces — run an agent request first")
        return 0
    missing = [c for c in claims if not (c.get("evidence") or {}).get("ref")]
    errs = verify_claims(claims)
    print(f"{len(claims) - len(missing)}/{len(claims)} claim có evidence.ref")
    if errs:
        print("verify errors:", errs[:5])
        return 1
    if missing:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
