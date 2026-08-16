#!/usr/bin/env python3
"""Sniff MQTT for  N seconds and emit a domain_pack + sniff_report.md.

Does not assume a mapping. Guesses entity_id / event_time; writes TODO where unsure.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any

import yaml

ID_HINTS = ("id", "station", "device", "machine", "sensor", "tag")
TIME_HINTS = ("time", "ts", "timestamp", "epoch", "datetime")
ISO_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}"
)

UNIT_GUESSES = (
    ("temp", "°C", ( -40, 80)),
    ("humid", "%", (0, 100)),
    ("pressure", "hPa", (800, 1100)),
    ("rain", "mm/h", (0, 500)),
    ("wind", "m/s", (0, 80)),
)


def walk(obj: Any, prefix: str = "$") -> list[tuple[str, Any]]:
    out: list[tuple[str, Any]] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            path = f"{prefix}.{k}"
            out.append((path, v))
            out.extend(walk(v, path))
    elif isinstance(obj, list) and obj and not isinstance(obj[0], (dict, list)):
        out.append((prefix, obj))
    elif isinstance(obj, list):
        for i, v in enumerate(obj[:3]):
            out.extend(walk(v, f"{prefix}[{i}]"))
    return out


def _kind(v: Any) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, int):
        return "int"
    if isinstance(v, float):
        return "float"
    if isinstance(v, str):
        return "string"
    if isinstance(v, dict):
        return "object"
    if isinstance(v, list):
        return "array"
    return type(v).__name__


def _leaf_name(path: str) -> str:
    return path.rsplit(".", 1)[-1].lower()


def _as_epoch_seconds(v: Any) -> float | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        x = float(v)
        if 1.0e9 <= x <= 2.0e9:
            return x
        if 1.0e12 <= x <= 2.0e12:
            return x / 1e3
        if 1.0e15 <= x <= 2.0e15:
            return x / 1e6
        return None
    if isinstance(v, str) and ISO_RE.match(v):
        try:
            s = v.replace("Z", "+00:00")
            dt = datetime.fromisoformat(s)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.timestamp()
        except ValueError:
            return None
    return None


def _percentile(xs: list[float], p: float) -> float:
    if not xs:
        return 0.0
    s = sorted(xs)
    k = (len(s) - 1) * p / 100.0
    lo = int(math.floor(k))
    hi = int(math.ceil(k))
    if lo == hi:
        return s[lo]
    return s[lo] * (hi - k) + s[hi] * (k - lo)


def analyze_messages(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """rows: {payload: dict|None, raw: bytes, topic: str, ingestion_ts: float}."""
    n = len(rows)
    field_types: dict[str, Counter[str]] = defaultdict(Counter)
    field_present: Counter[str] = Counter()
    field_values: dict[str, list[Any]] = defaultdict(list)
    parse_fail = 0

    for row in rows:
        payload = row.get("payload")
        if not isinstance(payload, dict):
            parse_fail += 1
            continue
        seen: set[str] = set()
        for path, val in walk(payload):
            if path in seen:
                continue
            seen.add(path)
            field_present[path] += 1
            field_types[path][_kind(val)] += 1
            if isinstance(val, (int, float, str, bool)) and not isinstance(val, bool):
                field_values[path].append(val)
            elif isinstance(val, bool):
                field_values[path].append(val)

    fields = []
    for path, count in sorted(field_present.items()):
        types = field_types[path]
        fields.append(
            {
                "path": path,
                "coverage_pct": 100.0 * count / max(n - parse_fail, 1),
                "types": dict(types),
                "primary_type": types.most_common(1)[0][0],
            }
        )

    entity_candidates = []
    for f in fields:
        name = _leaf_name(f["path"])
        if f["primary_type"] != "string":
            continue
        if not any(h in name for h in ID_HINTS):
            continue
        vals = [str(v) for v in field_values[f["path"]]]
        card = len(set(vals))
        cov = f["coverage_pct"]
        ok = 2 <= card <= 10_000 and cov >= 99.9
        entity_candidates.append(
            {
                "path": f["path"],
                "cardinality": card,
                "coverage_pct": cov,
                "stable": ok,
                "score": (cov / 100.0) * min(card, 1000),
            }
        )
    entity_candidates.sort(key=lambda c: (-c["coverage_pct"], -c["cardinality"]))

    time_candidates = []
    for f in fields:
        name = _leaf_name(f["path"])
        epochs: list[float] = []
        unit = "unknown"
        monotonic = 0
        prev = None
        for v in field_values[f["path"]]:
            e = _as_epoch_seconds(v)
            if e is None:
                continue
            epochs.append(e)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                x = float(v)
                if 1e9 <= x <= 2e9:
                    unit = "s"
                elif 1e12 <= x <= 2e12:
                    unit = "ms"
                elif 1e15 <= x <= 2e15:
                    unit = "us"
            elif isinstance(v, str):
                unit = "iso8601"
            if prev is not None and e >= prev:
                monotonic += 1
            prev = e
        if n >= 3 and len(epochs) < max(3, 0.5 * (n - parse_fail)):
            continue
        if n < 3 and not epochs:
            continue
        hint = any(h in name for h in TIME_HINTS)
        time_candidates.append(
            {
                "path": f["path"],
                "unit": unit,
                "n": len(epochs),
                "monotonic_frac": monotonic / max(len(epochs) - 1, 1),
                "hint": hint,
                "epochs": epochs,
            }
        )
    time_candidates.sort(key=lambda c: (-int(c["hint"]), -c["monotonic_frac"], -c["n"]))

    entity_path = entity_candidates[0]["path"] if entity_candidates else None
    time_path = time_candidates[0]["path"] if time_candidates else None
    time_unit = time_candidates[0]["unit"] if time_candidates else None

    delays: list[float] = []
    ooo = 0
    last_et: dict[str, float] = {}
    per_entity_ts: dict[str, list[float]] = defaultdict(list)
    entity_counts: Counter[str] = Counter()
    seq_paths = [f["path"] for f in fields if _leaf_name(f["path"]) in ("seq", "sequence", "message_id", "msgid", "msg_id")]

    for row in rows:
        payload = row.get("payload")
        if not isinstance(payload, dict):
            continue
        flat = {p: v for p, v in walk(payload)}
        eid = None
        if entity_path and entity_path in flat:
            eid = str(flat[entity_path])
        et = _as_epoch_seconds(flat.get(time_path)) if time_path else None
        if eid:
            entity_counts[eid] += 1
        if eid and et is not None:
            if eid in last_et and et < last_et[eid]:
                ooo += 1
            last_et[eid] = et
            per_entity_ts[eid].append(et)
            delays.append(row["ingestion_ts"] - et)

    intervals = []
    for ts_list in per_entity_ts.values():
        ts_list.sort()
        intervals.extend(b - a for a, b in zip(ts_list, ts_list[1:]) if b > a)
    median_interval = _percentile(intervals, 50) if intervals else None
    delta_p99 = _percentile(delays, 99) if delays else None

    numeric_stats = {}
    for f in fields:
        if f["primary_type"] not in ("int", "float"):
            continue
        nums = [float(v) for v in field_values[f["path"]] if isinstance(v, (int, float)) and not isinstance(v, bool)]
        if not nums:
            continue
        numeric_stats[f["path"]] = {
            "min": min(nums),
            "p0.1": _percentile(nums, 0.1),
            "p1": _percentile(nums, 1),
            "p50": _percentile(nums, 50),
            "p99": _percentile(nums, 99),
            "p99.9": _percentile(nums, 99.9),
            "max": max(nums),
        }

    unit_guess = {}
    for path, st in numeric_stats.items():
        name = _leaf_name(path)
        guessed = "TODO: unknown physical unit"
        for key, unit, (lo, hi) in UNIT_GUESSES:
            if key in name and lo <= st["p50"] <= hi:
                guessed = unit
                break
        unit_guess[path] = guessed

    duration = 0.0
    if rows:
        duration = max(r["ingestion_ts"] for r in rows) - min(r["ingestion_ts"] for r in rows)
    rate = n / duration if duration > 0 else 0.0
    hot = entity_counts.most_common(5)

    todos = []
    if not entity_path:
        todos.append("TODO: cannot infer entity_id — which JSON field is the device key?")
    if not time_path:
        todos.append("TODO: cannot infer event_time — is the timestamp missing or not epoch/ISO?")
    if delta_p99 is None:
        todos.append("TODO: cannot compute watermark delta (need event_time)")

    return {
        "n": n,
        "parse_fail": parse_fail,
        "fields": fields,
        "entity_candidates": [{k: v for k, v in c.items() if k != "epochs"} for c in entity_candidates],
        "time_candidates": [
            {k: v for k, v in c.items() if k != "epochs"} for c in time_candidates
        ],
        "entity_path": entity_path,
        "time_path": time_path,
        "time_unit": time_unit,
        "delta_p99": delta_p99,
        "ooo_ratio": ooo / max(n, 1),
        "median_interval_s": median_interval,
        "rate_total": rate,
        "hot_entities": hot,
        "numeric_stats": numeric_stats,
        "unit_guess": unit_guess,
        "seq_paths": seq_paths,
        "entity_counts": dict(entity_counts),
        "todos": todos,
        "duration_s": duration,
    }


def jmes_from_path(path: str) -> str:
    # $.device.id -> device.id
    p = path[2:] if path.startswith("$.") else path.lstrip("$")
    return p.lstrip(".")


def write_pack(result: dict[str, Any], out_dir: str) -> None:
    os.makedirs(out_dir, exist_ok=True)
    signals = []
    for path, st in result["numeric_stats"].items():
        name = _leaf_name(path)
        if name in ("ts", "time", "timestamp", "seq", "epoch"):
            continue
        signals.append(
            {
                "name": name,
                "path": path,
                "unit": result["unit_guess"].get(path, "TODO: unit"),
                "min": st["min"],
                "max": st["max"],
            }
        )
    with open(os.path.join(out_dir, "signals.yaml"), "w", encoding="utf-8") as f:
        yaml.safe_dump({"signals": signals}, f, sort_keys=False)

    entity_from = jmes_from_path(result["entity_path"]) if result["entity_path"] else "TODO: entity_id path"
    time_from = jmes_from_path(result["time_path"]) if result["time_path"] else "TODO: event_time path"
    mapping = {
        "entity_id": {"from": f"$.{entity_from}" if not entity_from.startswith("TODO") else entity_from},
        "event_time": {
            "from": f"$.{time_from}" if not time_from.startswith("TODO") else time_from,
            "format": "auto",
            "unit": result["time_unit"] or "TODO: epoch unit",
        },
        "signals": {s["name"]: {"from": s["path"]} for s in signals},
        "raw_extra": "*",
    }
    with open(os.path.join(out_dir, "mapping.yaml"), "w", encoding="utf-8") as f:
        yaml.safe_dump(mapping, f, sort_keys=False)

    entities = [{"entity_id": eid, "count": c} for eid, c in sorted(result["entity_counts"].items())]
    with open(os.path.join(out_dir, "entities.yaml"), "w", encoding="utf-8") as f:
        yaml.safe_dump({"entities": entities}, f, sort_keys=False)

    delta = result["delta_p99"]
    lines = [
        "# Sniff report",
        "",
        f"- messages: {result['n']} (parse fail {result['parse_fail']})",
        f"- duration_s: {result['duration_s']:.3f}",
        f"- rate_total_msg_s: {result['rate_total']:.1f}",
        f"- entity_id candidate: `{result['entity_path'] or 'TODO'}`",
        f"- event_time candidate: `{result['time_path'] or 'TODO'}` unit={result['time_unit']}",
        f"- suggested watermark delta (p99 ingestion_ts - event_time): **{delta if delta is not None else 'TODO'}**",
        f"- out_of_order_ratio: {result['ooo_ratio']:.4f}",
        f"- median_sample_interval_s: {result['median_interval_s']}",
        f"- seq/message_id fields: {result['seq_paths'] or 'none detected'}",
        f"- hot entities: {result['hot_entities'][:5]}",
        "",
        "## Fields",
    ]
    for fmeta in result["fields"]:
        lines.append(
            f"- `{fmeta['path']}` type={fmeta['primary_type']} coverage={fmeta['coverage_pct']:.1f}%"
        )
    lines.append("")
    lines.append("## Numeric ranges")
    for path, st in result["numeric_stats"].items():
        lines.append(
            f"- `{path}` min={st['min']} p50={st['p50']} p99={st['p99']} max={st['max']} unit={result['unit_guess'][path]}"
        )
    lines.append("")
    lines.append("## TODOs")
    for t in result["todos"] or ["(none)"]:
        lines.append(f"- {t}")
    with open(os.path.join(out_dir, "sniff_report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def collect_mqtt(
    host: str,
    port: int,
    topic: str,
    seconds: float,
    *,
    transport_override: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    import sys

    sys.path.insert(0, "src")
    from ingestion.mqtt_transport import build_client

    rows: list[dict[str, Any]] = []
    client = build_client("seal-sniff", clean_session=True, override=transport_override)
    connected = {"ok": False, "rc": None}

    def _on_connect(_c, _u, _flags, rc, properties=None):
        connected["ok"] = rc == 0
        connected["rc"] = rc
        if rc == 0:
            client.subscribe(topic, qos=1)

    def _on_message(_c, _u, msg):
        ingestion_ts = time.time()
        payload = None
        try:
            payload = json.loads(msg.payload.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            payload = None
        rows.append(
            {
                "payload": payload,
                "raw": msg.payload[:4000].decode("utf-8", errors="replace"),
                "topic": msg.topic,
                "ingestion_ts": ingestion_ts,
            }
        )

    client.on_connect = _on_connect
    client.on_message = _on_message
    client.connect(host, port, keepalive=30)
    client.loop_start()
    time.sleep(seconds)
    client.loop_stop()
    client.disconnect()
    if not connected["ok"] and not rows:
        raise RuntimeError(f"MQTT subscribe failed CONNACK rc={connected['rc']}")
    return rows


def main() -> None:
    import sys

    sys.path.insert(0, "src")
    from ingestion.mqtt_transport import load_dotenv, persist_transport_env, probe_all

    load_dotenv()
    p = argparse.ArgumentParser()
    p.add_argument("--host", default=os.environ.get("BTC_MQTT_HOST", "localhost"))
    p.add_argument("--port", type=int, default=int(os.environ.get("BTC_MQTT_PORT", "1883")))
    p.add_argument("--topic", default=os.environ.get("BTC_TOPIC_FILTER", "telemetry/#"))
    p.add_argument("--seconds", type=float, default=45)
    p.add_argument("--out", default="domain_pack")
    p.add_argument("--probe-only", action="store_true")
    p.add_argument(
        "--rewrite-mapping",
        action="store_true",
        help="overwrite mapping.yaml from sniff guesses (default: report only)",
    )
    args = p.parse_args()

    print(f"probe {args.host}:{args.port} topic={args.topic}")
    probed = probe_all(args.host, args.port, timeout_s=8.0)
    for line in probed["logs"]:
        print(line)
    winner = probed["winner"]
    if not winner:
        raise SystemExit("all MQTT transports failed")
    override = {
        "tls": winner["tls"],
        "transport": winner["transport"],
        "ws_path": winner["ws_path"],
    }
    persist_transport_env(winner)
    print("winner", winner["name"], override)
    if args.probe_only:
        return
    try:
        rows = collect_mqtt(args.host, args.port, args.topic, args.seconds, transport_override=override)
    except RuntimeError:
        if args.topic != "#":
            print("no messages on", args.topic, "retry #")
            rows = collect_mqtt(args.host, args.port, "#", args.seconds, transport_override=override)
        else:
            raise
    if not rows and args.topic != "#":
        print("0 messages on", args.topic, "retry #")
        rows = collect_mqtt(args.host, args.port, "#", args.seconds, transport_override=override)
    result = analyze_messages(rows)
    if args.rewrite_mapping:
        write_pack(result, args.out)
    else:
        os.makedirs(args.out, exist_ok=True)
        # report only — keep factory mapping.yaml unless --rewrite-mapping
        tmp_report = os.path.join("tmp", "sniff_pack")
        write_pack(result, tmp_report)
        report_src = os.path.join(tmp_report, "sniff_report.md")
        report_dst = os.path.join(args.out, "sniff_report.md")
        if os.path.isfile(report_src):
            with open(report_src, encoding="utf-8") as f:
                body = f.read()
            with open(report_dst, "w", encoding="utf-8") as f:
                f.write(body)
    os.makedirs("tmp", exist_ok=True)
    samples = []
    for r in rows[:20]:
        samples.append({"topic": r.get("topic"), "payload": r.get("payload"), "raw": r.get("raw")})
    with open("tmp/sniff_samples.json", "w", encoding="utf-8") as f:
        json.dump({"n": len(rows), "winner": winner, "samples": samples}, f, ensure_ascii=False, indent=2, default=str)
    print(
        f"wrote report n={result['n']} entity={result['entity_path']} "
        f"time={result['time_path']} delta={result['delta_p99']} samples=tmp/sniff_samples.json"
    )


if __name__ == "__main__":
    main()
