"""Minimal E2E: produce iot.raw → Redis state:{entity} within 30s."""

from __future__ import annotations

import json
import os
import sys
import time

sys.path.insert(0, "src")

from common.contracts import Record
from common.entity_state import has_live_state
from common.kafka_io import SafeProducer


def main() -> None:
    os.environ.setdefault("KAFKA_BOOTSTRAP", "localhost:19092")
    eid = os.environ.get("SMOKE_ENTITY", "STN_0000")
    rec = Record(
        entity_id=eid,
        event_time=time.time(),
        ingestion_ts=time.time(),
        seq=1,
        signals={"sig_a": 1.0},
    )
    with SafeProducer() as p:
        p.produce("iot.raw", value=json.dumps(rec.to_dict()).encode(), key=eid.encode())
    deadline = time.time() + 30
    while time.time() < deadline:
        if has_live_state():
            print(json.dumps({"ok": True, "redis_state": True, "entity": eid}))
            return
        time.sleep(1)
    print(json.dumps({"ok": False, "hint": "start python -m stream.worker"}))
    raise SystemExit(1)


if __name__ == "__main__":
    main()
