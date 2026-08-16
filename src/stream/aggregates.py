"""Mergeable online aggregates for pane-based windows.

Hot-path statistics used by stream-worker (§4.3). Every accumulator is a
monoid: associative ``merge`` plus an ``empty`` identity so five 1-minute
panes combine in O(1) instead of rescanning raw samples.

Complexity
    ``add`` is O(1) (TDigest amortized O(1) with periodic compression).
    ``merge`` is O(1) for Welford/SlopeAgg and O(centroids) for TDigest.

Invariants
    Sample variance uses Welford ``M2`` (never naive ``Σx²``).
    Slope uses time relative to a stored origin (never square absolute epoch).
    ``stats`` (these classes) stay separate from derived quantities.
"""

from __future__ import annotations

import math
from typing import Iterable, Mapping

from fastdigest import TDigest

_INF = math.inf


class Welford:
    """Online mean / sample variance (Welford) with Chan–Golub–LeVeque merge.

    §4.3: ``M2 += d * (x - mean)`` uses the **updated** mean so variance of
    values near 1010.3 stays accurate (naive ``Σx²`` catastrophically cancels).

    Complexity: O(1) add, O(1) merge. Identity: ``n == 0``.
    """

    __slots__ = ("n", "mean", "M2", "min_v", "max_v")

    def __init__(self) -> None:
        self.n: int = 0
        self.mean: float = 0.0
        self.M2: float = 0.0
        self.min_v: float = _INF
        self.max_v: float = -_INF

    @classmethod
    def empty(cls) -> Welford:
        return cls()

    def copy(self) -> Welford:
        out = Welford()
        out.n = self.n
        out.mean = self.mean
        out.M2 = self.M2
        out.min_v = self.min_v
        out.max_v = self.max_v
        return out

    def add(self, x: float) -> None:
        self.n += 1
        d = x - self.mean
        self.mean += d / self.n
        self.M2 += d * (x - self.mean)  # new mean — §4.3
        if x < self.min_v:
            self.min_v = x
        if x > self.max_v:
            self.max_v = x

    @property
    def var(self) -> float:
        if self.n < 2:
            return 0.0
        return self.M2 / (self.n - 1)

    @property
    def std(self) -> float:
        return math.sqrt(self.var)

    def merge(self, other: Welford) -> Welford:
        """Chan–Golub–LeVeque combine; does not mutate operands."""
        if self.n == 0:
            return other.copy()
        if other.n == 0:
            return self.copy()
        out = Welford()
        n = self.n + other.n
        d = other.mean - self.mean
        out.n = n
        out.mean = self.mean + d * other.n / n
        out.M2 = self.M2 + other.M2 + d * d * self.n * other.n / n
        out.min_v = min(self.min_v, other.min_v)
        out.max_v = max(self.max_v, other.max_v)
        return out

    def dump(self) -> dict:
        return {"n": self.n, "mean": self.mean, "M2": self.M2, "min_v": self.min_v, "max_v": self.max_v}

    @classmethod
    def load(cls, d: dict) -> Welford:
        w = cls()
        w.n = int(d.get("n") or 0)
        w.mean = float(d.get("mean") or 0.0)
        w.M2 = float(d.get("M2") or 0.0)
        w.min_v = float(d.get("min_v", _INF))
        w.max_v = float(d.get("max_v", -_INF))
        return w


class SlopeAgg:
    """Least-squares slope via five mergeable sums on **relative** time.

    State: ``(n, Σt, Σv, Σt², Σtv)`` plus ``origin`` (§4.3 / Why 8).
    Absolute epoch (~1.78e9) is never squared. Merge rebases both sides
    onto ``min(origin_a, origin_b)``.

    Complexity: O(1) add, O(1) merge.
    """

    __slots__ = (
        "n",
        "origin",
        "_sum_t",
        "_sum_v",
        "_sum_t2",
        "_sum_tv",
        "_mean_v",
        "_m2_v",
        "_has_origin",
    )

    def __init__(self) -> None:
        self.n: int = 0
        self.origin: float = 0.0
        self._has_origin: bool = False
        self._sum_t: float = 0.0
        self._sum_v: float = 0.0
        self._sum_t2: float = 0.0
        self._sum_tv: float = 0.0
        self._mean_v: float = 0.0
        self._m2_v: float = 0.0

    @classmethod
    def empty(cls) -> SlopeAgg:
        return cls()

    def copy(self) -> SlopeAgg:
        out = SlopeAgg()
        out.n = self.n
        out.origin = self.origin
        out._has_origin = self._has_origin
        out._sum_t = self._sum_t
        out._sum_v = self._sum_v
        out._sum_t2 = self._sum_t2
        out._sum_tv = self._sum_tv
        out._mean_v = self._mean_v
        out._m2_v = self._m2_v
        return out

    def add(self, t: float, v: float) -> None:
        if not self._has_origin:
            self.origin = t
            self._has_origin = True
        t_rel = t - self.origin
        self.n += 1
        self._sum_t += t_rel
        self._sum_v += v
        self._sum_t2 += t_rel * t_rel
        self._sum_tv += t_rel * v
        d = v - self._mean_v
        self._mean_v += d / self.n
        self._m2_v += d * (v - self._mean_v)

    def _rebased_sums(self, new_origin: float) -> tuple[float, float, float, float]:
        """Return (Σt, Σv, Σt², Σtv) relative to ``new_origin``."""
        delta = self.origin - new_origin
        n = self.n
        sum_t = self._sum_t + n * delta
        sum_t2 = self._sum_t2 + 2.0 * delta * self._sum_t + n * delta * delta
        sum_tv = self._sum_tv + delta * self._sum_v
        return sum_t, self._sum_v, sum_t2, sum_tv

    def slope(self) -> float:
        if self.n < 2:
            return 0.0
        n = self.n
        denom = n * self._sum_t2 - self._sum_t * self._sum_t
        if denom == 0.0:
            return 0.0
        return (n * self._sum_tv - self._sum_t * self._sum_v) / denom

    def r2(self) -> float:
        if self.n < 2:
            return 0.0
        ss_tot = self._m2_v
        if ss_tot <= 0.0:
            return 1.0
        n = self.n
        ss_t = n * self._sum_t2 - self._sum_t * self._sum_t
        if ss_t <= 0.0:
            return 0.0
        # SS_reg = slope² · Σ(t − mean_t)² ; Σ(t − mean_t)² = ss_t / n
        sl = self.slope()
        ss_reg = sl * sl * (ss_t / n)
        return min(1.0, max(0.0, ss_reg / ss_tot))

    def merge(self, other: SlopeAgg) -> SlopeAgg:
        if self.n == 0:
            return other.copy()
        if other.n == 0:
            return self.copy()
        origin = min(self.origin, other.origin)
        a_t, a_v, a_t2, a_tv = self._rebased_sums(origin)
        b_t, b_v, b_t2, b_tv = other._rebased_sums(origin)
        out = SlopeAgg()
        out.n = self.n + other.n
        out.origin = origin
        out._has_origin = True
        out._sum_t = a_t + b_t
        out._sum_v = a_v + b_v
        out._sum_t2 = a_t2 + b_t2
        out._sum_tv = a_tv + b_tv
        n = out.n
        d = other._mean_v - self._mean_v
        out._mean_v = self._mean_v + d * other.n / n
        out._m2_v = self._m2_v + other._m2_v + d * d * self.n * other.n / n
        return out

    def dump(self) -> dict:
        return {
            "n": self.n,
            "origin": self.origin,
            "_has_origin": self._has_origin,
            "_sum_t": self._sum_t,
            "_sum_v": self._sum_v,
            "_sum_t2": self._sum_t2,
            "_sum_tv": self._sum_tv,
            "_mean_v": self._mean_v,
            "_m2_v": self._m2_v,
        }

    @classmethod
    def load(cls, d: dict) -> SlopeAgg:
        s = cls()
        s.n = int(d.get("n") or 0)
        s.origin = float(d.get("origin") or 0.0)
        s._has_origin = bool(d.get("_has_origin"))
        s._sum_t = float(d.get("_sum_t") or 0.0)
        s._sum_v = float(d.get("_sum_v") or 0.0)
        s._sum_t2 = float(d.get("_sum_t2") or 0.0)
        s._sum_tv = float(d.get("_sum_tv") or 0.0)
        s._mean_v = float(d.get("_mean_v") or 0.0)
        s._m2_v = float(d.get("_m2_v") or 0.0)
        return s


class TDigestAgg:
    """Approximate percentiles via a mergeable t-digest (``fastdigest``).

    Design doc names ``pytdigest``; that package needs a C compiler. This
    wrapper keeps the same monoid API (``add`` / ``merge`` / ``percentile``).

    Complexity: amortized O(1) add, O(centroids) merge.
    ``percentile(p)`` takes ``p`` on 0–100 (e.g. 95).
    """

    __slots__ = ("_td",)

    def __init__(self) -> None:
        self._td = TDigest()

    @classmethod
    def empty(cls) -> TDigestAgg:
        return cls()

    def add(self, x: float) -> None:
        self._td.update(x)

    def percentile(self, p: float) -> float:
        if self._td.is_empty():
            return 0.0
        return float(self._td.percentile(p))

    def copy(self) -> TDigestAgg:
        out = TDigestAgg()
        out._td = self._td.copy()
        return out

    def merge(self, other: TDigestAgg) -> TDigestAgg:
        if self._td.is_empty():
            return other.copy()
        if other._td.is_empty():
            return self.copy()
        out = TDigestAgg()
        out._td = self._td.merge(other._td)
        return out


class SignalAcc:
    """Per-signal bundle: Welford + SlopeAgg + TDigest + first/last sample."""

    __slots__ = ("welford", "slope", "tdigest", "first", "last", "_has")

    def __init__(self) -> None:
        self.welford = Welford.empty()
        self.slope = SlopeAgg.empty()
        self.tdigest = TDigestAgg.empty()
        self.first: float = 0.0
        self.last: float = 0.0
        self._has: bool = False

    def copy(self) -> SignalAcc:
        out = SignalAcc()
        out.welford = self.welford.copy()
        out.slope = self.slope.copy()
        out.tdigest = self.tdigest.copy()
        out.first = self.first
        out.last = self.last
        out._has = self._has
        return out

    def add(self, t: float, v: float) -> None:
        if not self._has:
            self.first = v
            self._has = True
        self.last = v
        self.welford.add(v)
        self.slope.add(t, v)
        self.tdigest.add(v)

    def merge(self, other: SignalAcc) -> SignalAcc:
        if not self._has:
            return other.copy()
        if not other._has:
            return self.copy()
        out = SignalAcc()
        out.welford = self.welford.merge(other.welford)
        out.slope = self.slope.merge(other.slope)
        out.tdigest = self.tdigest.merge(other.tdigest)
        out.first = self.first
        out.last = other.last
        out._has = True
        return out

    def dump(self) -> dict:
        return {
            "welford": self.welford.dump(),
            "slope": self.slope.dump(),
            "first": self.first,
            "last": self.last,
            "_has": self._has,
        }

    @classmethod
    def load(cls, d: dict) -> SignalAcc:
        a = cls()
        a.welford = Welford.load(d.get("welford") or {})
        a.slope = SlopeAgg.load(d.get("slope") or {})
        a.first = float(d.get("first") or 0.0)
        a.last = float(d.get("last") or 0.0)
        a._has = bool(d.get("_has"))
        return a


class PaneState:
    """One pane: per-signal accumulators + quality-flag counts.

    ``merge`` is a monoid over panes so a 5-minute sliding window is
    ``merge`` of five 1-minute panes (§4.3 pane merge). Identity: ``empty()``.
    """

    __slots__ = ("signals", "quality_flag_counts", "record_count", "flagged_count")

    def __init__(self) -> None:
        self.signals: dict[str, SignalAcc] = {}
        self.quality_flag_counts: dict[str, int] = {}
        self.record_count: int = 0
        self.flagged_count: int = 0

    @classmethod
    def empty(cls) -> PaneState:
        return cls()

    def copy(self) -> PaneState:
        out = PaneState()
        out.signals = {k: v.copy() for k, v in self.signals.items()}
        out.quality_flag_counts = dict(self.quality_flag_counts)
        out.record_count = self.record_count
        out.flagged_count = self.flagged_count
        return out

    def add(
        self,
        event_time: float,
        signals: Mapping[str, float],
        quality_flags: Iterable[str] | None = None,
    ) -> None:
        self.record_count += 1
        for name, value in signals.items():
            acc = self.signals.get(name)
            if acc is None:
                acc = SignalAcc()
                self.signals[name] = acc
            acc.add(event_time, float(value))
        flags = list(quality_flags) if quality_flags else []
        if flags:
            self.flagged_count += 1
            for flag in flags:
                self.quality_flag_counts[flag] = self.quality_flag_counts.get(flag, 0) + 1

    def merge(self, other: PaneState) -> PaneState:
        if self.record_count == 0:
            return other.copy()
        if other.record_count == 0:
            return self.copy()
        out = PaneState()
        out.record_count = self.record_count + other.record_count
        out.flagged_count = self.flagged_count + other.flagged_count
        names = set(self.signals) | set(other.signals)
        for name in names:
            a = self.signals.get(name)
            b = other.signals.get(name)
            if a is None:
                out.signals[name] = b.copy()  # type: ignore[union-attr]
            elif b is None:
                out.signals[name] = a.copy()
            else:
                out.signals[name] = a.merge(b)
        counts: dict[str, int] = dict(self.quality_flag_counts)
        for flag, n in other.quality_flag_counts.items():
            counts[flag] = counts.get(flag, 0) + n
        out.quality_flag_counts = counts
        return out

    def quality_ratio(self) -> float:
        if self.record_count <= 0:
            return 1.0
        return max(0.0, min(1.0, 1.0 - self.flagged_count / self.record_count))

    def dump(self) -> dict:
        return {
            "signals": {k: v.dump() for k, v in self.signals.items()},
            "quality_flag_counts": dict(self.quality_flag_counts),
            "record_count": self.record_count,
            "flagged_count": self.flagged_count,
        }

    @classmethod
    def load(cls, d: dict) -> PaneState:
        p = cls()
        p.signals = {k: SignalAcc.load(v) for k, v in (d.get("signals") or {}).items()}
        p.quality_flag_counts = dict(d.get("quality_flag_counts") or {})
        p.record_count = int(d.get("record_count") or 0)
        p.flagged_count = int(d.get("flagged_count") or 0)
        return p
