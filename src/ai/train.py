"""Retrain L2/L3/L4. Drop windows already flagged anomalous (self-poisoning)."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

import numpy as np

from ai.detectors import IsolationLane, MahalanobisLane, window_features

MODEL_DIR = Path(os.environ.get("MODEL_DIR", "models/current"))


def is_anomaly(w: dict[str, Any]) -> bool:
    if w.get("is_anomaly") or w.get("anomaly_flag"):
        return True
    q = w.get("quality") or {}
    flags = q.get("flags") if isinstance(q, dict) else getattr(q, "flags", None)
    if flags:
        return True
    if w.get("quality_ratio") is not None and float(w["quality_ratio"]) < 0.8:
        return True
    return False


def filter_train(windows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [w for w in windows if not is_anomaly(w)]


def _fit_ae(X: np.ndarray, hidden: int = 8, epochs: int = 40, lr: float = 0.05) -> tuple[np.ndarray, ...]:
    n, d = X.shape
    h = min(hidden, max(2, d // 2))
    rng = np.random.default_rng(42)
    W1 = rng.normal(0, 0.1, size=(d, h))
    b1 = np.zeros(h)
    W2 = rng.normal(0, 0.1, size=(h, d))
    b2 = np.zeros(d)
    for _ in range(epochs):
        H = np.maximum(0.0, X @ W1 + b1)
        Y = H @ W2 + b2
        err = Y - X
        dW2 = H.T @ err / n
        db2 = err.mean(axis=0)
        dH = err @ W2.T
        dH = dH * (H > 0)
        dW1 = X.T @ dH / n
        db1 = dH.mean(axis=0)
        W1 -= lr * dW1
        b1 -= lr * db1
        W2 -= lr * dW2
        b2 -= lr * db2
    return W1, b1, W2, b2


def export_ae_onnx(path: Path, W1: np.ndarray, b1: np.ndarray, W2: np.ndarray, b2: np.ndarray) -> None:
    import onnx
    from onnx import TensorProto, helper, numpy_helper

    d, h = W1.shape
    X = helper.make_tensor_value_info("X", TensorProto.FLOAT, [None, d])
    Y = helper.make_tensor_value_info("Y", TensorProto.FLOAT, [None, d])
    nodes = [
        helper.make_node("Gemm", ["X", "W1", "B1"], ["Hpre"], name="enc"),
        helper.make_node("Relu", ["Hpre"], ["H"], name="relu"),
        helper.make_node("Gemm", ["H", "W2", "B2"], ["Y"], name="dec"),
    ]
    graph = helper.make_graph(
        nodes,
        "ae",
        [X],
        [Y],
        [
            numpy_helper.from_array(W1.astype(np.float32), "W1"),
            numpy_helper.from_array(b1.astype(np.float32), "B1"),
            numpy_helper.from_array(W2.astype(np.float32), "W2"),
            numpy_helper.from_array(b2.astype(np.float32), "B2"),
        ],
    )
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 13)])
    onnx.checker.check_model(model)
    path.parent.mkdir(parents=True, exist_ok=True)
    onnx.save(model, str(path))


def train(windows: list[dict[str, Any]], out_dir: Path | None = None) -> dict[str, Any]:
    out_dir = out_dir or MODEL_DIR
    clean = filter_train(windows)
    Xs = []
    names: list[str] = []
    for w in clean:
        x, nm, _ = window_features(w)
        if x.size == 0:
            continue
        if not names:
            names = nm
        if x.size == len(names):
            Xs.append(x)
    if len(Xs) < 8:
        raise ValueError("not enough clean windows to train")
    X = np.vstack(Xs)
    l2 = MahalanobisLane()
    for row in X:
        l2.observe(row)
    l3 = IsolationLane()
    l3.fit(X)
    W1, b1, W2, b2 = _fit_ae(X)
    recon = np.maximum(0.0, X @ W1 + b1) @ W2 + b2
    mse = np.mean((X - recon) ** 2, axis=1)
    ae_thr = float(np.quantile(mse, 0.995))
    out_dir.mkdir(parents=True, exist_ok=True)
    onnx_path = out_dir / "ae.onnx"
    export_ae_onnx(onnx_path, W1, b1, W2, b2)
    meta = {
        "feature_names": names,
        "threshold": {"ae_mse": ae_thr, "iforest": l3.threshold},
        "metrics": {"n_train": int(X.shape[0]), "n_dropped": len(windows) - len(clean)},
        "anomaly_flag": "filtered",
        "is_anomaly": "filtered",
    }
    (out_dir / "metadata.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    np.savez(out_dir / "ae_weights.npz", W1=W1, b1=b1, W2=W2, b2=b2)
    return meta


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--input", required=True, help="JSON list of AggWindow dicts")
    p.add_argument("--out", default=str(MODEL_DIR))
    args = p.parse_args()
    windows = json.loads(Path(args.input).read_text(encoding="utf-8"))
    meta = train(windows, Path(args.out))
    print(json.dumps(meta))


if __name__ == "__main__":
    main()
