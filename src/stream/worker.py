"""stream-worker: fast lane + panes + checkpoint. Signal names from the record."""

from __future__ import annotations

import json
import logging
import os
import time
from typing import Any, Callable

from common.contracts import AggWindow, AnomalyEvent, Record, SignalStats
from common.entity_state import write_entity_state
from common.kafka_io import BatchConsumer, SafeProducer, get_lag, make_consumer
from confluent_kafka import OFFSET_END
from common.metrics import (
    seal_anomalies_total,
    seal_degradation_mode,
    seal_e2e_latency_seconds,
    seal_kafka_lag,
    seal_late_events_total,
    seal_quality_ratio,
    seal_watermark_idle_advances_total,
    seal_watermark_jumps_rejected_total,
    seal_windows_closed_total,
)
from stream.aggregates import PaneState
from stream.checkpoint import CheckpointStore
from stream.fastlane import EWMA, Kalman1D, RobustStats
from stream.features import build_features
from stream.windows import WindowManager

log = logging.getLogger(__name__)

RAW = "iot.raw"
AGG_1M = "iot.agg.1m"
AGG_5M = "iot.agg.5m"
ANOMALY = "iot.anomaly"
LATE = "iot.late"

NIS_THRESH = 9.0
ROBUST_THRESH = 6.0
STATE_CHANGE_STEP = 0.5
DEFAULT_FASTLANE = "kalman+robust_z"
MODE_NUM = {"FULL": 0, "DEGRADED": 1, "SURVIVAL": 2}

Emit = Callable[[str, dict, str | None], None]


def pick_mode(lag: int, cpu: float = 0.0) -> str:
    if lag > 100_000 or cpu > 92:
        return "SURVIVAL"
    if lag > 20_000 or cpu > 80:
        return "DEGRADED"
    return "FULL"


def _dump_fl(k: Kalman1D, e: EWMA, r: RobustStats, last_t: float | None) -> dict:
    return {
        "kalman": {"q": k.q, "r": k.r, "x": k.x, "P": k.P, "_ready": k._ready},
        "ewma": {"tau": e.tau, "ewma": e.ewma, "ewmvar": e.ewmvar, "_ready": e._ready},
        "robust": {"window": r._window, "buf": list(r._buf)},
        "last_t": last_t,
    }


def _load_fl(d: dict) -> tuple[Kalman1D, EWMA, RobustStats, float | None]:
    kd = d.get("kalman") or {}
    k = Kalman1D(q=float(kd.get("q") or 1e-6), r=float(kd.get("r") or 0.01))
    k.x = float(kd.get("x") or 0.0)
    k.P = float(kd.get("P") or 1.0)
    k._ready = bool(kd.get("_ready"))
    ed = d.get("ewma") or {}
    e = EWMA(tau=float(ed.get("tau") or 30.0))
    e.ewma = float(ed.get("ewma") or 0.0)
    e.ewmvar = float(ed.get("ewmvar") or 0.0)
    e._ready = bool(ed.get("_ready"))
    rd = d.get("robust") or {}
    r = RobustStats(window=int(rd.get("window") or 30))
    for x in rd.get("buf") or []:
        r._buf.append(float(x))
    last_t = d.get("last_t")
    return k, e, r, (float(last_t) if last_t is not None else None)


class StreamProcessor:
    """Kafka-free core used by the consumer loop and unit tests."""

    def __init__(
        self,
        *,
        pane_size_s: float = 60.0,
        allowed_lateness_s: float = 120.0,
        bounds: dict[str, tuple[float, float]] | None = None,
        fastlane_modes: dict[str, str] | None = None,
        max_rate: dict[str, float] | None = None,
        emit: Emit | None = None,
        robust_window: int = 30,
        ewma_tau: float = 30.0,
    ) -> None:
        self.bounds = bounds or {}
        self.fastlane_modes = {k: str(v) for k, v in (fastlane_modes or {}).items()}
        self.max_rate = {k: float(v) for k, v in (max_rate or {}).items()}
        self.emit = emit or self._buf_emit
        self.out: list[tuple[str, dict, str | None]] = []
        self.robust_window = robust_window
        self.ewma_tau = ewma_tau
        self.mode = "FULL"
        self._fl: dict[tuple[str, str], tuple[Kalman1D, EWMA, RobustStats, float | None]] = {}
        self._snap: dict[tuple[str, str], dict[str, float]] = {}
        self._prev_val: dict[tuple[str, str], float] = {}
        self.wm = WindowManager(
            pane_size_s=pane_size_s,
            allowed_lateness_s=allowed_lateness_s,
        )
        self.wm.on_close = self._on_close
        self.wm.on_late = self._on_late
        self._jumps_seen = 0

    def _buf_emit(self, topic: str, payload: dict, key: str | None) -> None:
        self.out.append((topic, payload, key))

    def _lane(self, entity: str, sig: str) -> tuple[Kalman1D, EWMA, RobustStats, float | None]:
        key = (entity, sig)
        st = self._fl.get(key)
        if st is None:
            st = (Kalman1D(), EWMA(self.ewma_tau), RobustStats(self.robust_window), None)
            self._fl[key] = st
        return st

    def dump_state(self) -> dict[str, Any]:
        fl = {}
        for (eid, sig), (k, e, r, lt) in self._fl.items():
            fl.setdefault(eid, {})[sig] = _dump_fl(k, e, r, lt)
        return {"wm": self.wm.dump(), "fl": fl}

    def load_state(self, d: dict[str, Any] | None) -> None:
        if not d:
            return
        if d.get("wm"):
            tmp = WindowManager(
                pane_size_s=self.wm.pane_size_s,
                allowed_lateness_s=self.wm.allowed_lateness_s,
            )
            tmp.load(d["wm"])
            self.wm.delta = tmp.delta
            self.wm._watermark = max(self.wm._watermark, tmp._watermark)
            self.wm._max_et_global = max(self.wm._max_et_global, tmp._max_et_global)
            self.wm._entity_max_et.update(tmp._entity_max_et)
            self.wm._entity_wm.update(tmp._entity_wm)
            for eid, starts in tmp._closed.items():
                self.wm._closed.setdefault(eid, set()).update(starts)
            self.wm._last_ingestion.update(tmp._last_ingestion)
            if tmp._last_ingest_global is not None:
                prev = self.wm._last_ingest_global
                self.wm._last_ingest_global = (
                    tmp._last_ingest_global if prev is None else max(prev, tmp._last_ingest_global)
                )
            for eid, by in tmp.panes.items():
                self.wm.panes.setdefault(eid, {}).update(by)
        for eid, sigs in (d.get("fl") or {}).items():
            for sig, blob in sigs.items():
                self._fl[(eid, sig)] = _load_fl(blob)

    def process_record(self, rec: Record, *, now: float, sample_pane: bool = True) -> None:
        snap: dict[str, dict[str, float]] = {}
        for sig, val in rec.signals.items():
            k, e, r, last_t = self._lane(rec.entity_id, sig)
            prev = self._prev_val.get((rec.entity_id, sig))
            dt = 1.0 if last_t is None else max(1e-3, rec.event_time - last_t)
            _, nis = k.step(val, dt)
            ewma, _, _ez = e.update(val, dt)
            _, _, rz = r.update(val)
            self._fl[(rec.entity_id, sig)] = (k, e, r, rec.event_time)
            self._prev_val[(rec.entity_id, sig)] = val
            ewma_diff = val - ewma
            snap[sig] = {"robust_z": rz, "ewma_diff": ewma_diff, "kalman_nis": nis}
            self._snap[(rec.entity_id, sig)] = snap[sig]
            self._fast_lane_maybe(rec, sig, val, nis, rz, now, dt=dt, prev=prev)

        if sample_pane:
            self.wm.on_event(
                rec.entity_id,
                rec.event_time,
                rec.ingestion_ts or now,
                rec.signals,
                rec.quality,
            )
            jumps = self.wm.watermark_jumps_rejected - self._jumps_seen
            if jumps:
                seal_watermark_jumps_rejected_total.inc(jumps)
                self._jumps_seen = self.wm.watermark_jumps_rejected

    def tick(self, now: float) -> None:
        prev = self.wm.watermark_idle_advances
        self.wm.tick(now)
        delta = self.wm.watermark_idle_advances - prev
        if delta:
            seal_watermark_idle_advances_total.inc(delta)
        jumps = self.wm.watermark_jumps_rejected - getattr(self, "_jumps_seen", 0)
        if jumps:
            seal_watermark_jumps_rejected_total.inc(jumps)
            self._jumps_seen = self.wm.watermark_jumps_rejected

    def _fast_lane_maybe(
        self,
        rec: Record,
        sig: str,
        val: float,
        nis: float,
        rz: float,
        now: float,
        *,
        dt: float,
        prev: float | None,
    ) -> None:
        mode = self.fastlane_modes.get(sig) or DEFAULT_FASTLANE
        detectors: list[str] = []
        score = 0.0
        lo_hi = self.bounds.get(sig)
        if lo_hi is not None and not (lo_hi[0] <= val <= lo_hi[1]):
            detectors.append("physics")
            score = max(score, 1.0)
        if mode in ("kalman", DEFAULT_FASTLANE) and nis > NIS_THRESH:
            detectors.append("kalman_nis")
            score = max(score, min(1.0, nis / 20.0))
        if mode in ("robust_z", DEFAULT_FASTLANE) and abs(rz) > ROBUST_THRESH:
            detectors.append("robust_z")
            score = max(score, min(1.0, abs(rz) / 12.0))
        if mode == "threshold_rate":
            max_r = self.max_rate.get(sig)
            if max_r is not None and prev is not None and dt > 0:
                if abs(val - prev) / dt > max_r:
                    detectors.append("threshold_rate")
                    score = max(score, min(1.0, (abs(val - prev) / dt) / (max_r * 4.0)))
        if mode == "state_change" and prev is not None and abs(val - prev) >= STATE_CHANGE_STEP:
            detectors.append("state_change")
            score = max(score, 1.0)
        if not detectors:
            return
        severity = "WARNING" if "physics" in detectors or len(detectors) > 1 else "WATCH"
        ev = AnomalyEvent(
            entity_id=rec.entity_id,
            signal=sig,
            detector="+".join(detectors),
            severity=severity,
            score=score,
            event_time=rec.event_time,
            emitted_at=now,
            extra={"nis": nis, "robust_z": rz, "value": val},
        )
        self.emit(ANOMALY, ev.to_dict(), rec.entity_id)
        seal_anomalies_total.labels(severity=severity, detector=ev.detector).inc()
        seal_e2e_latency_seconds.labels(lane="fast").observe(max(0.0, now - rec.event_time))

    def _on_close(self, entity_id: str, window_end: float, pane: PaneState, corrected: bool) -> None:
        start = window_end - self.wm.pane_size_s
        pane5 = self.wm.sliding(entity_id, 5)
        snap = {
            sig: self._snap.get((entity_id, sig), {})
            for sig in pane.signals
        }
        qr = pane.quality_ratio()
        vec, names = build_features(
            pane,
            event_time=window_end,
            fastlane_snap=snap,
            quality_ratio=qr,
            pane_5m=pane5,
        )
        stats: dict[str, SignalStats] = {}
        for sig, acc in pane.signals.items():
            w = acc.welford
            stats[sig] = SignalStats(
                n=w.n,
                mean=w.mean,
                std=w.std,
                min=0.0 if w.n == 0 else w.min_v,
                max=0.0 if w.n == 0 else w.max_v,
                p95=acc.tdigest.percentile(95),
                slope=acc.slope.slope(),
                r2=acc.slope.r2(),
            )
        agg = AggWindow(
            entity_id=entity_id,
            window_type="1m",
            start=start,
            end=window_end,
            record_count=pane.record_count,
            quality_ratio=qr,
            stats=stats,
            derived={n: float(v) for n, v in zip(names, vec.tolist(), strict=False)},
            closed_at=window_end,
            corrected=corrected,
        )
        self.emit(AGG_1M, agg.to_dict(), entity_id)
        seal_windows_closed_total.labels(type="1m").inc()
        seal_quality_ratio.set(qr)
        n_panes = len(self.wm.panes.get(entity_id) or {})
        if n_panes >= 5 or pane5.record_count > pane.record_count:
            a5 = AggWindow(
                entity_id=entity_id,
                window_type="5m",
                start=window_end - 5 * self.wm.pane_size_s,
                end=window_end,
                record_count=pane5.record_count,
                quality_ratio=pane5.quality_ratio(),
                stats={
                    sig: SignalStats(
                        n=acc.welford.n,
                        mean=acc.welford.mean,
                        std=acc.welford.std,
                        min=0.0 if acc.welford.n == 0 else acc.welford.min_v,
                        max=0.0 if acc.welford.n == 0 else acc.welford.max_v,
                        p95=acc.tdigest.percentile(95),
                        slope=acc.slope.slope(),
                        r2=acc.slope.r2(),
                    )
                    for sig, acc in pane5.signals.items()
                },
                derived={},
                closed_at=window_end,
                corrected=corrected,
            )
            self.emit(AGG_5M, a5.to_dict(), entity_id)
            seal_windows_closed_total.labels(type="5m").inc()

    def _on_late(self, entity_id: str, event_time: float, payload: dict) -> None:
        body = {"entity_id": entity_id, "event_time": event_time, **payload}
        self.emit(LATE, body, entity_id)
        seal_late_events_total.inc()


def _mapping_stream_cfg(path: str) -> tuple[dict[str, tuple[float, float]], dict[str, str], dict[str, float]]:
    try:
        import yaml
    except ImportError:
        return {}, {}, {}
    try:
        with open(path, encoding="utf-8") as f:
            spec = yaml.safe_load(f) or {}
    except OSError:
        return {}, {}, {}
    bounds: dict[str, tuple[float, float]] = {}
    for k, v in (spec.get("bounds") or {}).items():
        if isinstance(v, (list, tuple)) and len(v) == 2:
            bounds[str(k)] = (float(v[0]), float(v[1]))
    modes: dict[str, str] = {}
    for name, node in (spec.get("signals") or {}).items():
        if isinstance(node, dict) and node.get("fastlane"):
            modes[str(name)] = str(node["fastlane"])
    max_rate: dict[str, float] = {}
    for k, v in (spec.get("max_rate") or {}).items():
        max_rate[str(k)] = float(v)
    for name, node in (spec.get("signals") or {}).items():
        if isinstance(node, dict) and node.get("max_rate") is not None:
            max_rate[str(name)] = float(node["max_rate"])
    return bounds, modes, max_rate


def _maybe_redis_state(rec: Record) -> None:
    sigs = rec.signals or {}
    if not sigs:
        return
    primary = os.environ.get("PRIMARY_SIGNAL") or ""
    name = primary if primary in sigs else next(iter(sigs))
    q = rec.quality
    qr = 1.0 if getattr(q, "valid", True) else 0.0
    write_entity_state(
        rec.entity_id,
        {
            "value": float(sigs[name]),
            "signal": name,
            "ts": rec.event_time or time.time(),
            "quality": qr,
            "offline": False,
        },
    )


def _parse_record(raw: bytes) -> Record | None:
    try:
        d = json.loads(raw)
    except (ValueError, TypeError):
        return None
    if not isinstance(d, dict):
        return None
    return Record.from_dict(d)


def run_forever() -> None:
    logging.basicConfig(level=logging.INFO)
    group = os.environ.get("STREAM_GROUP", "stream-worker")
    pane = float(os.environ.get("PANE_SIZE_S", "60"))
    store = CheckpointStore.from_url()
    map_path = os.environ.get("MAPPING_PATH", "domain_pack/mapping.yaml")
    bounds, modes, max_rate = _mapping_stream_cfg(map_path)
    proc = StreamProcessor(
        pane_size_s=pane,
        bounds=bounds,
        fastlane_modes=modes,
        max_rate=max_rate,
    )
    assigned: set[int] = set()
    last_ckpt = 0.0
    last_lag = 0.0

    def emit(topic: str, payload: dict, key: str | None) -> None:
        producer.produce(topic, value=json.dumps(payload).encode(), key=(key.encode() if key else None))

    proc.emit = emit

    def on_assign(consumer, partitions) -> None:
        offset = os.environ.get("KAFKA_OFFSET", "earliest")
        if offset == "latest":
            for p in partitions:
                p.offset = OFFSET_END
        consumer.incremental_assign(partitions)
        for p in partitions:
            assigned.add(p.partition)
            restored = store.restore(p.partition)
            if restored:
                proc.load_state(restored)

    def on_revoke(consumer, partitions) -> None:
        blob = proc.dump_state()
        for p in partitions:
            store.save(p.partition, blob)
            assigned.discard(p.partition)
        consumer.incremental_unassign(partitions)

    consumer = make_consumer(
        group,
        [RAW],
        on_assign=on_assign,
        on_revoke=on_revoke,
        **{"auto.offset.reset": os.environ.get("KAFKA_OFFSET", "earliest")},
    )
    batch = BatchConsumer(consumer)
    producer = SafeProducer()

    def handler(msgs) -> None:
        nonlocal last_lag
        now = time.time()
        if now - last_lag >= 2.0:
            try:
                lags = get_lag(consumer, RAW)
                total = sum(lags.values())
                proc.mode = pick_mode(total)
                seal_degradation_mode.set(MODE_NUM[proc.mode])
                for pid, lg in lags.items():
                    seal_kafka_lag.labels(topic=RAW, partition=str(pid), group=group).set(lg)
            except Exception as e:
                log.debug("lag scrape skipped: %s", e)
            last_lag = now
        sample = True
        if proc.mode == "SURVIVAL":
            sample = False
        n_seen = 0
        for m in msgs:
            rec = _parse_record(m.value() or b"")
            if rec is None or not rec.entity_id:
                continue
            n_seen += 1
            pane_ok = sample or (hash((rec.entity_id, rec.seq)) % 5 == 0)
            proc.process_record(rec, now=time.time(), sample_pane=pane_ok)
            _maybe_redis_state(rec)
        proc.tick(time.time())

    try:
        while True:
            batch.process_and_commit(handler, producer.flush, n=500, timeout=1.0)
            now = time.time()
            if now - last_ckpt >= 10.0:
                blob = proc.dump_state()
                for p in list(assigned) or [0]:
                    store.save(p, blob)
                last_ckpt = now
    finally:
        blob = proc.dump_state()
        for p in assigned:
            store.save(p, blob)
        producer.flush()
        consumer.close()


def main() -> None:
    run_forever()


if __name__ == "__main__":
    main()
