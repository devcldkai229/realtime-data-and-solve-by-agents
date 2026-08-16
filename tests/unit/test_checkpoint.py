"""Checkpoint store roundtrip with in-memory redis stub."""

from __future__ import annotations

from stream.checkpoint import CheckpointStore
from stream.worker import StreamProcessor
from common.contracts import Record


class _Pipe:
    def __init__(self, store: dict) -> None:
        self.store = store
        self._ops: list[tuple] = []

    def setex(self, key, ttl, val):
        self._ops.append((key, val))
        return self

    def execute(self):
        for k, v in self._ops:
            self.store[k] = v
        self._ops.clear()
        return [True]


class FakeRedis:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}

    def pipeline(self):
        return _Pipe(self.data)

    def get(self, key):
        return self.data.get(key)


def test_checkpoint_roundtrip_kalman():
    fake = FakeRedis()
    store = CheckpointStore(fake)
    proc = StreamProcessor(pane_size_s=60.0)
    rec = Record(entity_id="E1", event_time=100.0, ingestion_ts=101.0, signals={"x": 10.0})
    proc.process_record(rec, now=101.0)
    rec2 = Record(entity_id="E1", event_time=101.0, ingestion_ts=102.0, signals={"x": 10.2})
    proc.process_record(rec2, now=102.0)
    blob = proc.dump_state()
    store.save(3, blob)
    got = store.restore(3)
    assert got is not None
    proc2 = StreamProcessor(pane_size_s=60.0)
    proc2.load_state(got)
    k1 = proc._fl[("E1", "x")][0]
    k2 = proc2._fl[("E1", "x")][0]
    assert abs(k1.x - k2.x) < 1e-9
    assert abs(k1.P - k2.P) < 1e-9


def test_restore_missing_is_none():
    store = CheckpointStore(None)
    assert store.restore(99) is None
