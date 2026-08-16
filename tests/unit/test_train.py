"""Train job drops poisoned windows and writes metadata.feature_names."""

from __future__ import annotations

import json
from pathlib import Path

from ai.train import filter_train, is_anomaly, train
from inject_anomaly import _normal


def test_self_poison_filter():
    good = _normal("E", 1.0)
    bad = _normal("E", 2.0)
    bad["is_anomaly"] = True
    flagged = _normal("E", 3.0)
    flagged["anomaly_flag"] = True
    q = _normal("E", 4.0)
    q["quality"] = {"flags": ["OUT_OF_RANGE"]}
    kept = filter_train([good, bad, flagged, q])
    assert kept == [good]
    assert is_anomaly(bad) and is_anomaly(flagged) and is_anomaly(q)


def test_train_writes_feature_names(tmp_path: Path):
    windows = [_normal("E", 100.0 + i * 60.0, a=5.0 + 0.01 * i, b=5.0) for i in range(40)]
    meta = train(windows, tmp_path)
    assert "feature_names" in meta and meta["feature_names"]
    assert (tmp_path / "metadata.json").exists()
    assert (tmp_path / "ae.onnx").exists()
    dumped = json.loads((tmp_path / "metadata.json").read_text(encoding="utf-8"))
    assert dumped["feature_names"] == meta["feature_names"]
    src = Path("src/ai/train.py").read_text(encoding="utf-8")
    assert "anomaly_flag" in src and "is_anomaly" in src
