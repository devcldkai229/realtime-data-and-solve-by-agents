#!/usr/bin/env python3
"""Compare Kalman/EWMA checkpoint before vs after worker restart (rel err < 5%)."""

from __future__ import annotations

import argparse
import json
import os
import sys

from stream.checkpoint import CheckpointStore


def _flatten_fl(blob: dict) -> dict[str, tuple[float, float]]:
    """entity:sig -> (kalman.x, ewma)."""
    out: dict[str, tuple[float, float]] = {}
    for eid, sigs in (blob.get("fl") or {}).items():
        for sig, st in sigs.items():
            kx = float((st.get("kalman") or {}).get("x") or 0.0)
            ew = float((st.get("ewma") or {}).get("ewma") or 0.0)
            out[f"{eid}:{sig}"] = (kx, ew)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--after", action="store_true", help="compare against snapshot file")
    ap.add_argument("--snapshot", default="tmp/ckpt_before.json")
    ap.add_argument("--part", type=int, default=0)
    args = ap.parse_args()

    store = CheckpointStore.from_url(os.environ.get("REDIS_URL"))
    blob = None
    for p in range(24):
        blob = store.restore(p)
        if blob:
            break
    if blob is None:
        blob = store.restore(args.part)
    if blob is None:
        print("no checkpoint in redis", file=sys.stderr)
        raise SystemExit(1)

    os.makedirs(os.path.dirname(args.snapshot) or ".", exist_ok=True)
    if not args.after:
        with open(args.snapshot, "w", encoding="utf-8") as f:
            json.dump(blob, f)
        print(f"wrote {args.snapshot} keys={len(_flatten_fl(blob))}")
        return

    with open(args.snapshot, encoding="utf-8") as f:
        before = json.load(f)
    a = _flatten_fl(before)
    b = _flatten_fl(blob)
    common = set(a) & set(b)
    if not common:
        raise SystemExit("no overlapping entity/signal state")
    bad = []
    for k in common:
        x0, e0 = a[k]
        x1, e1 = b[k]
        for name, u, v in (("kalman", x0, x1), ("ewma", e0, e1)):
            den = max(abs(u), 1e-9)
            rel = abs(v - u) / den
            if rel >= 0.05:
                bad.append((k, name, rel))
    if bad:
        print("continuity FAIL", bad[:8])
        raise SystemExit(1)
    print(f"continuity OK n={len(common)}")


if __name__ == "__main__":
    main()
