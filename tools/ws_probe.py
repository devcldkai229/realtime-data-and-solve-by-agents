"""Measure WS payload rate; expect < 50 KB/s/client."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time

sys.path.insert(0, "src")


async def measure(url: str, seconds: float, entity: str) -> float:
    import websockets

    total = 0
    t0 = time.perf_counter()
    async with websockets.connect(url) as ws:
        await ws.send(json.dumps({"subscribe": [entity]}))
        while time.perf_counter() - t0 < seconds:
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=2.0)
            except TimeoutError:
                continue
            total += len(raw.encode() if isinstance(raw, str) else raw)
    elapsed = max(1e-6, time.perf_counter() - t0)
    return total / elapsed


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--measure-payload", action="store_true")
    p.add_argument("--url", default="ws://127.0.0.1:8000/ws")
    p.add_argument("--seconds", type=float, default=5)
    args = p.parse_args()
    bps = asyncio.run(measure(args.url, args.seconds, "STN_0000"))
    kbs = bps / 1024.0
    print(json.dumps({"bytes_per_s": bps, "kb_per_s": kbs}))
    if kbs >= 50:
        raise SystemExit(f"payload {kbs:.1f} KB/s >= 50")
    print("ws_probe OK")


if __name__ == "__main__":
    main()
