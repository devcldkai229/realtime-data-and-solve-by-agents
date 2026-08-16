"""WebSocket load: expect ~1 tick/s per client, no drops, payload budget."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time

sys.path.insert(0, "src")


async def one_client(url: str, duration: float, entity: str) -> dict:
    import websockets

    n = 0
    bytes_n = 0
    max_payload = 0
    drops_hint = 0
    t0 = time.perf_counter()
    async with websockets.connect(url) as ws:
        await ws.send(json.dumps({"subscribe": [entity]}))
        while time.perf_counter() - t0 < duration:
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=2.0)
            except TimeoutError:
                continue
            n += 1
            if isinstance(raw, bytes):
                size = len(raw)
            else:
                size = len(str(raw).encode())
            bytes_n += size
            max_payload = max(max_payload, size)
            try:
                msg = json.loads(raw)
                if msg.get("dropped"):
                    drops_hint += 1
            except Exception:
                continue
    elapsed = max(1e-6, time.perf_counter() - t0)
    return {
        "n": n,
        "rate": n / elapsed,
        "bytes_s": bytes_n / elapsed,
        "max_payload": max_payload,
        "drops": drops_hint,
    }


async def run(url: str, clients: int, duration: float, entity: str) -> dict:
    rows = await asyncio.gather(*[one_client(url, duration, entity) for _ in range(clients)])
    summary = {
        "clients": rows,
        "avg_rate": sum(r["rate"] for r in rows) / max(1, len(rows)),
        "avg_bytes_s": sum(r["bytes_s"] for r in rows) / max(1, len(rows)),
        "max_payload": max((r["max_payload"] for r in rows), default=0),
    }
    print(json.dumps(summary, indent=2))
    for i, r in enumerate(rows):
        if r["drops"]:
            raise SystemExit(f"client {i} dropped frames")
        if duration >= 8 and not (0.5 <= r["rate"] <= 2.5):
            raise SystemExit(f"client {i} rate {r['rate']:.2f} msg/s not ~1")
        if r["bytes_s"] > 50_000:
            raise SystemExit(f"client {i} {r['bytes_s']:.0f} B/s exceeds 50 KB/s")
    print("ws_load_test OK")
    return summary


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="ws://127.0.0.1:8000/ws/telemetry")
    p.add_argument("--clients", type=int, default=5)
    p.add_argument("--duration", type=float, default=12)
    p.add_argument("--entity", default="MOTOR_01")
    args = p.parse_args()
    asyncio.run(run(args.url, args.clients, args.duration, args.entity))


if __name__ == "__main__":
    main()
