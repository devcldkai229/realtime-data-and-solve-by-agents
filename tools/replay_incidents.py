"""Replay router depths; print JSON (no FastAPI in GĐ 11)."""

from __future__ import annotations

import argparse
import json
import sys

sys.path.insert(0, "src")

from agent.router import replay_depths  # noqa: E402


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--n", type=int, default=200)
    p.add_argument("--seed", type=int, default=11)
    args = p.parse_args()
    d = replay_depths(args.n, args.seed)
    tot = sum(d.values()) or 1
    out = {
        "router_depth": d,
        "ratios": {k: v / tot for k, v in d.items()},
        "n": tot,
    }
    print(json.dumps(out, indent=2))
    l0 = d["L0"] / tot
    if not (0.55 <= l0 <= 0.75):
        raise SystemExit(f"L0 ratio {l0:.2f} outside 55-75%")


if __name__ == "__main__":
    main()
