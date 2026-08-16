"""L0–L4 detectors + ECDF ensemble (§4.4). Feature names come from the window."""

from __future__ import annotations

import logging
import math
import time
from collections import defaultdict, deque
from typing import Any

import numpy as np
from scipy.stats import chi2

from stream.fastlane import EWMA, Kalman1D, RobustStats

log = logging.getLogger(__name__)

LAYERS = ("L0", "L1", "L2", "L3", "L4")
CONF = {"L0": 1.0, "L1": 0.8, "L2": 0.7, "L3": 0.6, "L4": 0.5}


def window_features(w: dict[str, Any]) -> tuple[np.ndarray, list[str], dict[str, dict]]:
    stats = w.get("stats") or {}
    names: list[str] = []
    vals: list[float] = []
    clean: dict[str, dict] = {}
    for sig in sorted(stats):
        st = stats[sig]
        if not isinstance(st, dict):
            continue
        clean[sig] = st
        for k in ("mean", "std", "min", "max", "p95", "slope"):
            names.append(f"{sig}:{k}")
            vals.append(float(st.get(k) or 0.0))
    for k in sorted(w.get("derived") or {}):
        names.append(str(k))
        vals.append(float((w.get("derived") or {})[k]))
    return np.asarray(vals, dtype=float), names, clean


def _ecdf_score(samples: list[float], x: float) -> float:
    if not samples:
        return 0.0
    arr = np.asarray(samples, dtype=float)
    return float(np.mean(arr <= x))


def _severity(fused: float, n_agree: int, l0: bool) -> str:
    if l0:
        return "CRITICAL"
    if fused >= 0.85 and n_agree >= 3:
        return "CRITICAL"
    if fused >= 0.7 and n_agree >= 2:
        return "WARNING"
    if fused >= 0.5:
        return "WATCH"
    return "NORMAL"


class PhysicsGuard:
    def __init__(
        self,
        bounds: dict[str, tuple[float, float]] | None = None,
        cross_rules: list[dict[str, Any]] | None = None,
        max_abs_slope: float = 5.0,
        stuck_std: float = 1e-9,
        stuck_n: int = 8,
    ) -> None:
        self.bounds = bounds or {}
        self.cross_rules = cross_rules or []
        self.max_abs_slope = max_abs_slope
        self.stuck_std = stuck_std
        self.stuck_n = stuck_n
        self._means: dict[str, list[float]] = defaultdict(list)

    def observe(self, stats: dict[str, dict]) -> None:
        for sig, st in stats.items():
            self._means[sig].append(float(st.get("mean") or 0.0))

    def _learned_bounds(self, sig: str) -> tuple[float, float] | None:
        xs = self._means.get(sig) or []
        if len(xs) < 20:
            return None
        arr = np.asarray(xs, dtype=float)
        q1, q99 = np.quantile(arr, [0.001, 0.999])
        iqr = float(np.subtract(*np.quantile(arr, [0.75, 0.25])))
        lo = float(q1 - 3.0 * iqr)
        hi = float(q99 + 3.0 * iqr)
        return lo, hi

    def score(self, stats: dict[str, dict]) -> tuple[float, list[str]]:
        hits: list[str] = []
        for sig, st in stats.items():
            mean = float(st.get("mean") or 0.0)
            std = float(st.get("std") or 0.0)
            n = int(st.get("n") or 0)
            slope = float(st.get("slope") or 0.0)
            b = self.bounds.get(sig) or self._learned_bounds(sig)
            if b is not None and not (b[0] <= mean <= b[1]):
                hits.append("OUT_OF_RANGE")
            if n >= self.stuck_n and std <= self.stuck_std:
                hits.append("STUCK_AT")
            if abs(slope) > self.max_abs_slope:
                hits.append("IMPOSSIBLE_RATE")
        for rule in self.cross_rules:
            a = stats.get(rule.get("a", ""), {})
            b = stats.get(rule.get("b", ""), {})
            if not a or not b:
                continue
            if float(a.get("mean") or 0) >= float(rule.get("a_min") or 0) and float(
                b.get("mean") or 0
            ) >= float(rule.get("b_min") or 0):
                hits.append("CROSS_SIGNAL_CONFLICT")
        return (1.0 if hits else 0.0), list(dict.fromkeys(hits))


class UnivariateLane:
    def __init__(self) -> None:
        self._k: dict[tuple[str, str], Kalman1D] = {}
        self._e: dict[tuple[str, str], EWMA] = {}
        self._r: dict[tuple[str, str], RobustStats] = {}

    def score(self, entity: str, stats: dict[str, dict], dt: float = 60.0) -> float:
        best = 0.0
        for sig, st in stats.items():
            z = float(st.get("mean") or 0.0)
            if not math.isfinite(z):
                continue
            key = (entity, sig)
            k = self._k.setdefault(key, Kalman1D())
            e = self._e.setdefault(key, EWMA(30.0))
            r = self._r.setdefault(key, RobustStats(30))
            _, nis = k.step(z, dt)
            _, _, ez = e.update(z, dt)
            _, _, rz = r.update(z)
            p = 0.0
            if math.isfinite(nis) and nis > 0:
                p = float(chi2.cdf(nis, df=1))
                if not math.isfinite(p):
                    p = 0.0
            rz_s = 0.0 if not math.isfinite(rz) else min(1.0, abs(rz) / 8.0)
            ez_s = 0.0 if not math.isfinite(ez) else min(1.0, abs(ez) / 8.0)
            best = max(best, p, rz_s, ez_s)
        return best


class MahalanobisLane:
    def __init__(self, alpha: float = 0.05) -> None:
        self.alpha = alpha
        self.mean: np.ndarray | None = None
        self.cov: np.ndarray | None = None
        self.n = 0

    def observe(self, x: np.ndarray) -> None:
        x = x.astype(float)
        if self.mean is None:
            self.mean = x.copy()
            self.cov = np.eye(x.size) * 1e-3
            self.n = 1
            return
        if x.size != self.mean.size:
            return
        self.n += 1
        a = self.alpha
        delta = x - self.mean
        self.mean = (1 - a) * self.mean + a * x
        self.cov = (1 - a) * self.cov + a * np.outer(delta, delta)

    def score(self, x: np.ndarray) -> float:
        if self.mean is None or self.n < 10 or x.size != self.mean.size:
            return 0.0
        if not np.all(np.isfinite(x)):
            return 0.0
        cov = self.cov + np.eye(self.mean.size) * 1e-6
        try:
            inv = np.linalg.pinv(cov)
        except np.linalg.LinAlgError:
            return 0.0
        d = x - self.mean
        d2 = float(d @ inv @ d)
        if not math.isfinite(d2) or d2 < 0:
            return 0.0
        p = float(chi2.sf(d2, df=max(1, x.size)))
        if not math.isfinite(p):
            return 0.0
        return float(min(1.0, max(0.0, 1.0 - p)))


class IsolationLane:
    def __init__(self) -> None:
        self.model = None
        self.scaler = None
        self.threshold = 0.0
        self.ready = False

    def fit(self, X: np.ndarray) -> None:
        if X.shape[0] < 50:
            self.ready = False
            return
        from sklearn.ensemble import IsolationForest
        from sklearn.preprocessing import RobustScaler

        self.scaler = RobustScaler()
        Xs = self.scaler.fit_transform(X)
        self.model = IsolationForest(contamination="auto", random_state=42)
        self.model.fit(Xs)
        raw = -self.model.decision_function(Xs)
        self.threshold = float(np.quantile(raw, 0.995))
        self.ready = True

    def score(self, x: np.ndarray) -> float:
        if not self.ready or self.model is None or self.scaler is None:
            return 0.0
        if not np.all(np.isfinite(x)):
            return 0.0
        try:
            xs = self.scaler.transform(x.reshape(1, -1))
            raw = float(-self.model.decision_function(xs)[0])
        except Exception:
            return 0.0
        if not math.isfinite(raw) or self.threshold <= 0:
            return 0.0
        return float(min(1.0, max(0.0, raw / (self.threshold + 1e-9))))


class AutoencoderLane:
    def __init__(self) -> None:
        self.W1: np.ndarray | None = None
        self.b1: np.ndarray | None = None
        self.W2: np.ndarray | None = None
        self.b2: np.ndarray | None = None
        self.sess = None
        self.threshold = 0.0

    def load_numpy(self, W1, b1, W2, b2, threshold: float) -> None:
        self.W1, self.b1, self.W2, self.b2 = W1, b1, W2, b2
        self.threshold = threshold

    def load_onnx(self, path: str) -> None:
        import onnxruntime as ort

        self.sess = ort.InferenceSession(path, providers=["CPUExecutionProvider"])

    def _forward(self, x: np.ndarray) -> np.ndarray:
        if self.sess is not None:
            inp = self.sess.get_inputs()[0].name
            return self.sess.run(None, {inp: x.reshape(1, -1).astype(np.float32)})[0].ravel()
        if self.W1 is None:
            return x
        h = np.maximum(0.0, x @ self.W1 + self.b1)
        return h @ self.W2 + self.b2

    def score(self, x: np.ndarray) -> tuple[float, np.ndarray]:
        if self.W1 is None and self.sess is None:
            return 0.0, np.zeros_like(x)
        if not np.all(np.isfinite(x)):
            return 0.0, np.zeros_like(x)
        try:
            hat = self._forward(x)
        except Exception:
            return 0.0, np.zeros_like(x)
        err = (x - hat) ** 2
        mse = float(np.mean(err))
        if not math.isfinite(mse):
            return 0.0, np.zeros_like(x)
        s = 0.0 if self.threshold <= 0 else min(1.0, mse / (self.threshold + 1e-12))
        tot = float(np.sum(err)) + 1e-12
        return s, err / tot


class Ensemble:
    def __init__(
        self,
        bounds: dict[str, tuple[float, float]] | None = None,
        cross_rules: list[dict[str, Any]] | None = None,
        debounce_s: float = 30.0,
        redis: Any | None = None,
        n_entities_hint: int = 0,
        enable_dedup: bool = True,
    ) -> None:
        self.l0 = PhysicsGuard(bounds=bounds, cross_rules=cross_rules)
        self.l1 = UnivariateLane()
        self.l2 = MahalanobisLane()
        self.l3 = IsolationLane()
        self.l4 = AutoencoderLane()
        self.ecdf: dict[str, list[float]] = {k: [] for k in LAYERS}
        self.debounce_s = debounce_s
        self.redis = redis
        self.enable_dedup = enable_dedup
        self._hyst_on: dict[str, bool] = {}
        self._first_hi: dict[str, float] = {}
        self._local_dedup: set[str] = set()
        self._seen_entities: set[str] = set()
        self._recent: deque[tuple[float, str, str]] = deque(maxlen=5000)
        self._n_hint = n_entities_hint
        self._baseline_X: list[np.ndarray] = []

    def observe_baseline(self, w: dict[str, Any]) -> None:
        x, _names, stats = window_features(w)
        if x.size == 0 or not np.all(np.isfinite(x)):
            return
        self.l0.observe(stats)
        self.l2.observe(x)
        self._baseline_X.append(x)
        s0, _ = self.l0.score(stats)
        s1 = self.l1.score(str(w.get("entity_id") or ""), stats)
        s2 = self.l2.score(x)
        if math.isfinite(s0):
            self.ecdf["L0"].append(s0)
        if math.isfinite(s1):
            self.ecdf["L1"].append(s1)
        if math.isfinite(s2):
            self.ecdf["L2"].append(s2)
        if len(self._baseline_X) >= 50 and not self.l3.ready:
            X = np.vstack(self._baseline_X)
            self.l3.fit(X)

    def _dedup(self, key: str) -> bool:
        if self.redis is not None:
            try:
                ok = self.redis.set(f"dedup:{key}", "1", nx=True, ex=300)
                return not bool(ok)
            except Exception as e:
                log.debug("redis dedup skipped: %s", e)
        if key in self._local_dedup:
            return True
        self._local_dedup.add(key)
        return False

    def score(self, w: dict[str, Any], *, now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        entity = str(w.get("entity_id") or "")
        self._seen_entities.add(entity)
        x, names, stats = window_features(w)
        s0, flags = self.l0.score(stats)
        s1 = self.l1.score(entity, stats) if x.size else 0.0
        s2 = self.l2.score(x) if x.size else 0.0
        s3 = self.l3.score(x) if x.size else 0.0
        s4, contrib = self.l4.score(x) if x.size else (0.0, np.array([]))
        raw = {
            "L0": s0 if math.isfinite(s0) else 0.0,
            "L1": s1 if math.isfinite(s1) else 0.0,
            "L2": s2 if math.isfinite(s2) else 0.0,
            "L3": s3 if math.isfinite(s3) else 0.0,
            "L4": s4 if math.isfinite(s4) else 0.0,
        }
        norm = {k: _ecdf_score(self.ecdf[k], v) if self.ecdf[k] else v for k, v in raw.items()}
        num = sum(norm[k] * CONF[k] for k in LAYERS)
        den = sum(CONF[k] for k in LAYERS)
        fused = num / den if den else 0.0
        if not math.isfinite(fused):
            fused = 0.0
        agree = sum(1 for k in LAYERS if (raw[k] >= 0.5 or (k == "L0" and s0 >= 1.0)))
        if s0 >= 1.0:
            agree = max(agree, 3)
        sev = _severity(fused, agree, l0=s0 >= 1.0)

        on = self._hyst_on.get(entity, False)
        if fused >= 0.85:
            self._hyst_on[entity] = True
            on = True
        elif fused < 0.65:
            self._hyst_on[entity] = False
            on = False
        if sev in ("WARNING", "CRITICAL") and not on and fused < 0.85 and s0 < 1.0:
            sev = "WATCH" if fused >= 0.5 else "NORMAL"

        t0 = self._first_hi.get(entity)
        if fused >= 0.5:
            if t0 is None:
                self._first_hi[entity] = now
                t0 = now
        else:
            self._first_hi.pop(entity, None)
            t0 = None
        if sev != "NORMAL" and t0 is not None and (now - t0) < self.debounce_s and s0 < 1.0:
            sev = "NORMAL"

        kind = flags[0] if flags else "ensemble"
        if sev != "NORMAL" and self.enable_dedup and self._dedup(f"{entity}:{kind}"):
            sev = "NORMAL"

        scope = "ENTITY"
        if sev != "NORMAL":
            self._recent.append((now, entity, kind))
            cutoff = now - 60.0
            while self._recent and self._recent[0][0] < cutoff:
                self._recent.popleft()
            ents = {e for _, e, k in self._recent if k == kind}
            n_all = max(self._n_hint, len(self._seen_entities), 1)
            if n_all < 10:
                threshold = max(3, int(0.7 * n_all))
            else:
                threshold = int(0.5 * n_all) + 1
            if n_all >= 2 and len(ents) >= threshold:
                scope = "REGIONAL"

        return {
            "severity": sev,
            "fused": fused,
            "raw": raw,
            "norm": norm,
            "flags": flags,
            "scope": scope,
            "feature_names": names,
            "contrib": contrib,
            "entity_id": entity,
            "event_time": float(w.get("end") or w.get("start") or now),
        }
