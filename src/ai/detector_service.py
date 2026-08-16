"""Consume iot.agg.* → score → iot.anomaly. Hot-reload models/current every 60s."""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path

from common.contracts import AnomalyEvent
from common.kafka_io import BatchConsumer, SafeProducer, make_consumer
from ai.detectors import Ensemble

log = logging.getLogger(__name__)
MODEL_DIR = Path(os.environ.get("MODEL_DIR", "models/current"))
ANOMALY = "iot.anomaly"
TOPICS = ["iot.agg.1m", "iot.agg.5m"]


def _load_models(ens: Ensemble, d: Path) -> None:
    meta_p = d / "metadata.json"
    w_p = d / "ae_weights.npz"
    onnx_p = d / "ae.onnx"
    if w_p.exists():
        import numpy as np

        z = np.load(w_p)
        thr = 0.0
        if meta_p.exists():
            meta = json.loads(meta_p.read_text(encoding="utf-8"))
            thr = float((meta.get("threshold") or {}).get("ae_mse") or 0.0)
        ens.l4.load_numpy(z["W1"], z["b1"], z["W2"], z["b2"], thr)
    if onnx_p.exists():
        try:
            ens.l4.load_onnx(str(onnx_p))
        except Exception as e:
            log.warning("onnx load failed: %s", e)


class ModelWatcher:
    def __init__(self, path: Path, ens: Ensemble) -> None:
        self.path = path / "metadata.json"
        self.ens = ens
        self._mtime = 0.0
        self.poll()

    def poll(self) -> bool:
        try:
            m = self.path.stat().st_mtime
        except OSError:
            return False
        if m == self._mtime:
            return False
        _load_models(self.ens, self.path.parent)
        self._mtime = m
        return True


def emit_from_result(r: dict, now: float) -> AnomalyEvent | None:
    if r["severity"] == "NORMAL":
        return None
    flags = r.get("flags") or []
    return AnomalyEvent(
        entity_id=r["entity_id"],
        signal=flags[0] if flags else "",
        detector="+".join(k for k, v in (r.get("raw") or {}).items() if v >= 0.5) or "ensemble",
        severity=r["severity"],
        score=float(r["fused"]),
        event_time=float(r["event_time"]),
        emitted_at=now,
        extra={"raw": r.get("raw"), "flags": flags},
        scope=str(r.get("scope") or "ENTITY"),
    )


def run_forever() -> None:
    logging.basicConfig(level=logging.INFO)
    ens = Ensemble()
    watch = ModelWatcher(MODEL_DIR, ens)
    last_poll = 0.0
    producer = SafeProducer()
    consumer = make_consumer(os.environ.get("DETECTOR_GROUP", "detector"), TOPICS)
    batch = BatchConsumer(consumer)

    def handler(msgs) -> None:
        nonlocal last_poll
        now = time.time()
        if now - last_poll >= 60.0:
            watch.poll()
            last_poll = now
        for m in msgs:
            try:
                w = json.loads(m.value() or b"{}")
            except (ValueError, TypeError):
                continue
            r = ens.score(w, now=now)
            ev = emit_from_result(r, now)
            if ev is None:
                continue
            producer.produce(ANOMALY, value=json.dumps(ev.to_dict()).encode(), key=ev.entity_id.encode())

    try:
        while True:
            batch.process_and_commit(handler, producer.flush, n=200, timeout=1.0)
    finally:
        producer.flush()
        consumer.close()


def main() -> None:
    run_forever()


if __name__ == "__main__":
    main()
