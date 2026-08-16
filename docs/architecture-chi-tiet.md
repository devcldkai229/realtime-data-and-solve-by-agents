# Kiến trúc chi tiết: kỹ thuật, thuật toán, topic, lane, window, guardrail, luồng

Tài liệu này mô tả **đúng những gì đang có trong code** (`src/`, `domain_pack/`, `scripts/topic-init.sh`). Bản tóm tắt tầng cao: [architecture.md](architecture.md).

Có **hai pipeline chạy song song**:

1. **Đường nóng (Control Room)** — MQTT → mapping → QualityGate → Redis HotStore → DeriveEngine → FastAPI `/ops/snapshot` + WebSocket. Agent AG0–AG5 đọc HotStore.
2. **Đường lạnh / bus (Kafka)** — `iot.ingress` → normalizer → `iot.raw` → stream-worker (fast lane + window) → `iot.agg.*` / `iot.anomaly` → Timescale; mesh `src/agent` đọc anomaly.

Control Room **không** đợi Timescale để vẽ số hiện tại.

---

## 1. Luồng di chuyển dữ liệu (end-to-end)

```mermaid
flowchart LR
  MQTT["MQTT BTC / EMQX"] --> Map["mapping.yaml"]
  Map --> DQ["QualityGate"]
  DQ --> HS["Redis HotStore"]
  DQ --> Ing["iot.ingress"]
  Ing --> Norm["normalizer"]
  Norm --> Raw["iot.raw"]
  Norm --> DLQ["iot.dlq"]
  Raw --> SW["stream-worker"]
  SW --> Fast["Fast lane → iot.anomaly"]
  SW --> W1["Tumbling 1m → iot.agg.1m"]
  SW --> W5["Sliding 5m → iot.agg.5m"]
  SW --> Late["iot.late"]
  SW --> St["iot.entity.state compact"]
  Fast --> Mesh["agent mesh"]
  W1 --> Sink["ts_sink"]
  W5 --> Sink
  Fast --> Sink
  Sink --> TS["Timescale agg / anomalies"]
  HS --> API["API :8000"]
  API --> UI["Control Room"]
  API --> AG["AG0-AG5"]
  AG --> GR["Guardrail R1-R11"]
  GR --> FA["Factory API :8100 SQLite"]
```

### Bước từng hop

| Bước | Component | Input | Output | Lý do |
|------|-----------|-------|--------|--------|
| 1 | MQTT adapter | topic `hackathon/#` (BTC) | JSON thô | Thiết bị không nói schema nội bộ |
| 2 | `MappingLoader` | payload + `mapping.yaml` | `entity_id`, `signals`, `event_time` | Một mapping, nhiều consumer |
| 3 | `sanitize_event_time` | event_time vs now | clamp + flag FUTURE/TOO_OLD | Không để timestamp độc watermark |
| 4 | `QualityGate.check` | Record | `ok` / `drop` / `dlq` + flags | Flag-and-continue; thiếu entity → DLQ; trùng seq → drop |
| 5 | `IntervalTracker` | inter-arrival | FRESH/AGING/STALE/OFFLINE | Độ mới là công dân hạng nhất |
| 6a | `HotStore.set_state` | metrics + freshness | Redis HASH + Stream ~600 điểm | UI 1 Hz, agent đọc O(1) |
| 6b | `DeriveEngine.compute_all` | series/state | derived JSON (OK / UNAVAILABLE / ESTIMATED) | Không bịa số cũ khi thiếu input |
| 7 | Kafka produce | Record | `iot.raw` (key = device) | Fan-out stream/detector/sink |
| 8 | `WindowManager.on_event` | event-time | pane 60s | Watermark per-entity |
| 9a Fast lane | Kalman NIS + robust-z | mỗi sample | `iot.anomaly` ngay | Phát hiện nhảy, không đợi đóng cửa sổ |
| 9b Slow lane | đóng pane | Welford, TDigest, slope | `iot.agg.1m` rồi merge 5 pane → `iot.agg.5m` | Thống kê ổn định |
| 10 | `ts_sink` | agg + anomaly | UPSERT Timescale | Offset Kafka **sau** commit PG |
| 11 | Người / auto request | tiếng Việt | Orchestrator AG0…AG5 | Quyết định + evidence |
| 12 | Guardrail | action dict | ALLOW / REQUIRE_HUMAN / VETO | Không tự dừng line, không tin STALE |
| 13 | Factory API | WO/incident/approval | SQLite + idempotency | Nghiệp vụ ≠ timeseries |

Retry khi sink lỗi: `iot.retry.5s` → `1m` → `10m` → cuối cùng `iot.dlq`.

---

## 2. Kafka topics

Khởi tạo: `scripts/topic-init.sh`. Replication factor 1 (dev).

### Telemetry / stream

| Topic | Partitions | Ai ghi | Ai đọc | Ý nghĩa |
|-------|------------|--------|--------|---------|
| `iot.ingress` | 24 | MQTT bridge / ingest | normalizer | Payload gần gốc, chưa DQ xong |
| `iot.raw` | 24 | normalizer | stream-worker | Record chuẩn: entity, signals, quality, event_time |
| `iot.agg.1m` | 12 | stream-worker đóng tumbling | ts_sink, detector | Cửa sổ 60s |
| `iot.agg.5m` | 12 | stream-worker merge 5 pane | ts_sink | Sliding/tổng 5 phút |
| `iot.anomaly` | 12 | fast lane + detector | mesh, ts_sink | Sự kiện bất thường |
| `iot.late` | 6 | WindowManager | quan sát / DLQ phụ | Gói đến sau watermark + lateness |
| `iot.dlq` | 6 | normalizer, sink hết retry | vận hành | Parse lỗi, thiếu entity, hỏng schema |
| `iot.retry.5s` / `1m` / `10m` | 6 | ts_sink | ts_sink | Backoff ghi PG |
| `iot.entity.state` | 12 **compact** | stream-worker | API/state | Snapshot entity, log compacted |
| `iot.decision` | 6 | agent mesh | audit / dispatcher | Quyết định sau guardrail |
| `iot.action.ack` | 6 | (dispatcher) | xác nhận lệnh | Ack hành động hiện trường |

Key Kafka thường là `entity_id` / `device_code` → cùng thiết bị cùng partition, window đúng thứ tự từng key.

### Agent mesh (topic riêng, pipeline farm/incident cũ)

| Topic | Partitions | Vai trò |
|-------|------------|---------|
| `agent.diagnose` | 6 | AG-1 diagnose |
| `agent.plan` | 6 | AG-2 plan |
| `agent.verify` | 6 | critic / verify |
| `agent.revise` | 6 | sửa kế hoạch |
| `agent.trace` | 6 | audit bước agent |
| `agent.dq` | 3 | data-quality specialist |
| `agent.report` | 3 | báo cáo sau sự cố |

Control Room hiện điều phối **in-process** (`agents/orchestrator.py`), không bắt buộc đi các topic `agent.*`.

---

## 3. Hai lane trong stream-worker

File: `src/stream/worker.py`. Mỗi record `iot.raw` đi **cả hai** lane (trừ khi mode SURVIVAL cắt bớt).

### 3.1 Fast lane (mỗi sample, O(1))

Mục tiêu: bắt **bước nhảy / vật lý sai** trước khi cửa sổ 1 phút đóng.

Thuật toán (`src/stream/fastlane.py`), mode mặc định `kalman+robust_z`:

| Detector | Công thức / ý | Ngưỡng trong worker |
|----------|----------------|---------------------|
| **Kalman 1D random-walk** | Dự đoán `x`, innov `z−x`, `NIS = innov²/S`, NIS ~ χ²(1) | `NIS_THRESH = 9.0` (~3σ nếu model đúng) |
| **Kalman 2D** | Trạng thái `[value, velocity]`, Q gia tốc trắng (Bar-Shalom) | Có sẵn, lane mặc định dùng 1D |
| **Robust-z / Hampel** | `0.6745 * (x − median) / MAD` | `ROBUST_THRESH = 6.0` |
| **EWMA** | Trung bình mũ, tau | Hỗ trợ mode ewma |
| **Physics bound** | `val ∉ [lo, hi]` | score 1.0, severity WARNING |
| **threshold_rate** | `\|Δx\|/dt > max_rate` | theo signal |
| **state_change** | `\|Δx\| ≥ 0.5` | tín hiệu rời rạc |

Emit `iot.anomaly` ngay; metric Prometheus `seal_e2e_latency_seconds{lane="fast"}`.

### 3.2 Slow lane (khi đóng window)

Mục tiêu: mean/std/p95/slope **ổn định**, feature cho detector L1–L4.

Emit `iot.agg.1m` khi pane đóng; nếu đủ pane thì merge → `iot.agg.5m`.

### 3.3 Chế độ quá tải (`pick_mode`)

| Mode | Điều kiện (lag Kafka hoặc CPU) | Ý |
|------|--------------------------------|---|
| FULL | lag ≤ 20k, CPU ≤ 80 | Cả fast + window + feature |
| DEGRADED | lag > 20k hoặc CPU > 80 | Giảm việc nặng |
| SURVIVAL | lag > 100k hoặc CPU > 92 | Ưu tiên không chết worker |

Checkpoint pane/Kalman: Redis `ckpt:part:{partition}` TTL 1h (`stream/checkpoint.py`) — restart không mất watermark.

---

## 4. Window, watermark, dữ liệu trễ

File: `src/stream/windows.py`. **Mọi timestamp là tham số** — `tick(now)` không tự đọc đồng hồ tường bên trong logic đóng cửa sổ (đồng hồ do worker truyền vào).

| Tham số | Mặc định | Ý nghĩa |
|---------|----------|---------|
| `pane_size_s` | 60 | Tumbling 1 phút; `pane_start = floor(event_time/60)*60` |
| `delta` watermark | 5s, adaptive 1–30s | `wm ≈ max(event_time) − delta` |
| `allowed_lateness_s` | 120 | Trong khoảng này: cập nhật pane đã đóng → `corrected=true` |
| `idle_timeout_s` | 30 | Entity im lặng: đẩy wm bằng processing time để cửa sổ vẫn đóng |
| Adaptive delta | mỗi 1000 sample | Median delay ingest − event, buffer 10k |
| `MAX_FUTURE_S` | 60 | Nhảy watermark tương lai bị reject |
| Entity TTL | 3600s | Evict key chết |

Watermark **theo từng entity**: một cảm biến chết không đóng/treo cửa sổ thiết bị khác.

Gói quá late → callback `on_late` → topic `iot.late`.

UI Control Room còn mô phỏng cửa sổ từ Redis series: tumbling 1m / sliding 5m trên snapshot (không phải Kafka pane) — cùng ý niệm, nguồn khác.

---

## 5. Thuật toán thống kê trên pane

File: `src/stream/aggregates.py`. Mỗi accumulator là **monoid** (cộng kết hợp) để 5 pane 1 phút merge O(1), không quét raw.

| Lớp | Thuật toán | Output |
|-----|------------|--------|
| `Welford` | Mean/var online; merge Chan–Golub–LeVeque | mean, sample std, min, max |
| `TDigest` (`fastdigest`) | Quantile xấp xỉ | p95 |
| `SlopeAgg` | Hồi quy tuyến tính theo thời gian **tương đối origin** (tránh bình phương epoch) | slope, r² |
| `PaneState` | Gom per-signal + `quality_ratio` | record_count, flags |

`quality_ratio` trên pane: tỉ lệ điểm không mang cờ blocking — sink ghi vào cột Timescale.

Derived trên cửa sổ (`stream/features.py`): vector feature từ stats + Kalman snapshot, đưa detector.

---

## 6. Detector chậm (sau window) — L0…L4

File: `src/ai/detectors.py`.

| Lớp | Ý tưởng | Confidence gán |
|-----|---------|----------------|
| L0 | PhysicsGuard: bound, slope tuyệt đối, stuck (std ≈ 0, n≥8), cross-rule | 1.0 |
| L1 | Kalman/EWMA trên chuỗi mean cửa sổ | 0.8 |
| L2 | Robust / phân vị | 0.7 |
| L3 | Chi-square / mahalanobis trên vector feature | 0.6 |
| L4 | ECDF ensemble (điểm nằm đâu trên phân phối lịch sử) | 0.5 |

Gộp: fused score + số detector đồng thuận → NORMAL / WATCH / WARNING / CRITICAL. L0 physics → CRITICAL.

Học bound phụ: quantile 0.1%–99.9% + 3×IQR khi đủ ≥20 cửa sổ.

Các module AI khác (không nằm hot path UI): `forecast.py`, `rca.py`, `causal_discovery.py`, `explain.py` (SHAP), `train.py` / ONNX.

---

## 7. Freshness

File: `src/common/freshness.py`.

`expected_interval_s`: median 100 khe inter-arrival (học được sau ≥5 gap); fallback `devices.yaml`.

| Level | Điều kiện | Hành vi hệ thống |
|-------|-----------|------------------|
| FRESH | age ≤ 3× interval | Dùng cho quyết định |
| AGING | ≤ 10× | Hiện vàng; derived gắn `DEGRADED_INPUT` |
| STALE | ≤ 60× | Không dùng quyết định tự động; metric mờ; R9 REQUIRE_HUMAN |
| OFFLINE | > 60× | Coi mất thiết bị; R9 VETO |

Kill sensor: không ghi HotStore → age tăng theo tường. Revive: `trend_reset_ts` — `get_series` cắt điểm trước gap (slope không xuyên lỗ).

---

## 8. Data quality (trước Kafka raw)

`QualityGate` — **gắn cờ rồi vẫn cho đi** (trừ drop/dlq).

| Flag | Phát hiện | Blocking cho guardrail R7? |
|------|-----------|------------------------------|
| `OUT_OF_RANGE` | ngoài `physical_range` | Có |
| `STUCK_AT` | N giá trị giống nhau (mặc định 8) | Có |
| `IMPOSSIBLE_RATE` | vượt max_rate | Có |
| `EVENT_TIME_IN_FUTURE` | > now+60s (sanitize) / clock skew | Có (quality.BLOCKING) |
| `EVENT_TIME_TOO_OLD` | < now−1 ngày | Không trong BLOCKING_FLAGS |
| duplicate `entity:seq` | TTL dedup 300s | **drop** im lặng |

Thiếu `entity_id` hoặc mọi signal null → **dlq**.

---

## 9. Derived metrics (công thức nhà máy)

`domain_pack/derived.yaml` + `derive/engine.py` (`asteval`, cấm import/exec). Load-time bắt ≥2 `test_cases` + `sanity_range`.

| Tên | Công thức | Thiếu input STALE |
|-----|-----------|-------------------|
| `vib_rms_1m` | RMS rung 1 phút; zone ISO 10816 A/B/C/D | skip / fail |
| `gas_rate_of_rise` | `slope(gas,5m)*60` ppm/phút | skip |
| `motor_specific_current` | `MOTOR.current / CONVEYOR.load` | **UNAVAILABLE** MISSING_INPUT |
| `apparent_power_kva` | U×I/1000 | |
| `throughput_kg_per_min` | speed×load | UNAVAILABLE nếu conveyor mất |
| `dP_dt_bar_per_min` | slope áp | |
| `temp_ramp_rate` | slope nhiệt lò | |
| `furnace_coherence` | correlation PRESS↔PROBE | |
| `line_motor_current_gap` | LINE.I − MOTOR.I | vẫn tính nếu motor+line tươi (suy dây chuyền còn chạy) |
| `motor_efficiency_proxy` | load/current | UNAVAILABLE nếu mất load |
| `conveyor_load_estimated` | ước từ dòng motor ±12% | **ESTIMATED**, không dùng auto-action |

Hàm: `rms, slope, r2, ratio, correlation, mean, std, p95, ewma, clamp, …`.

---

## 10. Cascade vật lý

`src/common/cascade.py`:

```
LINE_01 → MOTOR_01 → CONVEYOR_01 → PRESS_01 → PROBE_01
                              ↘ GAS_01
```

Upstream OFFLINE/STALE → `effective_level` trên node phụ thuộc (UI + R11). Không xóa metric node còn FRESH.

---

## 11. Guardrails (hành động)

File: `src/control/guardrail.py`. Verdict: **ALLOW | REQUIRE_HUMAN | VETO**. Luật R1–R6 chạy tuần tự, first non-ALLOW thắng. R7+R9+R10+R11 gom, **VETO ưu tiên** hơn REQUIRE_HUMAN.

| ID | Khi nào | Kết quả |
|----|---------|---------|
| R1 Allowlist | `action_id` không có trong `guardrails.yaml` | VETO |
| R2 Physics | INCREASE_MOTOR_LOAD khi nhiệt ≥80 hoặc vib zone D; VENTILATE khi GAS không FRESH/AGING | VETO |
| R3 Conflict | Đang có action khác trên cùng device | REQUIRE_HUMAN |
| R4 Rate limit | ≥2 lần cùng action+device / 10 phút | REQUIRE_HUMAN |
| R5 Irreversible | STOP_PRODUCTION_LINE, EVACUATE_AREA | REQUIRE_HUMAN |
| R6 Low confidence | confidence < 0.7 | REQUIRE_HUMAN |
| R7 Data quality | Flag blocking trên device; hoặc (hành động process) tỉ lệ FRESH < 80% | VETO |
| R8 Kill switch | `GLOBAL_AUTOMATION_DISABLED` | VETO |
| R9 Freshness | STALE / OFFLINE | REQUIRE_HUMAN / VETO |
| R10 Missing input | `CONVEYOR_01.load` UNAVAILABLE / STALE khi WO phụ thuộc | VETO |
| R11 Cascade | upstream OFFLINE/STALE | VETO / REQUIRE_HUMAN |

**Whitelist bỏ qua R7/R9/R10:** `CREATE_INCIDENT`, `SEND_NOTIFICATION`, `REQUEST_APPROVAL`.  
**Task cảm biến** `SENSOR_CHECK` / `SENSOR_LOSS`: `freshness_exempt` — vẫn tạo WO khi STALE.

Hành động đăng ký: STOP/INCREASE/DECREASE_MOTOR_LOAD, VENTILATE, EVACUATE, CREATE_WORK_ORDER, CREATE_INCIDENT, SEND_NOTIFICATION, CREATE_REPORT, REQUEST_APPROVAL, EXEC_MISTING, EXEC_DRAINAGE_PUMPS, SEND_ALERT, NOOP.

---

## 12. Hai mesh agent

### 12.1 Control Room — `src/agents/` (demo BTC)

```
User prompt / auto SENSOR_LOSS
  → AG0 parse intent + device
  → AG1 Observer (HotStore, cấm bịa)
  → song song AG2, AG3, AG4
  → AG0 conflict options A/B/C (nếu an toàn vs sản xuất)
  → check_all guardrail
  → AG5: WO an toàn / LIST-before-retry timeout / re-plan SENSOR_LOSS
  → Factory API + WS trace
```

Intent: `INSPECTION`, `CREATE_WORK_ORDER`, `SAFETY_VS_PRODUCTION`, `SENSOR_LOSS`, `ASSESS`.

Idempotency: `sha256(intent|device|task_type|shift|requester)` → `idem_…` trên Redis, **không** nhúng timestamp.

Evidence: `DEVICE:metric:epoch` hoặc `api:/work-orders/id`. `BaseAgent.validate_output` so claim với HotStore `get_at`.

Budget: giới hạn turn/token; vượt → `BUDGET_EXCEEDED`.

### 12.2 Mesh Kafka — `src/agent/` (anomaly → decision)

```
iot.anomaly → Correlator (gộp bucket)
  → router.depth_for → L0..L3
  → L0: heuristic fallback ngay
  → L1+: PlanAgent (AG2)
  → L2/L3: CriticAgent (AG3) bắt buộc khác model AG2
  → apply_guardrails
  → iot.decision
```

`depth_for`: severity, novelty, rca_confidence, irreversible, quality_ratio.

---

## 13. Lưu trữ (nhắc lại theo đường đi)

| Đường | Store | Ghi khi nào |
|-------|-------|-------------|
| Mỗi gói MQTT hợp lệ | Redis `dev:state`, `dev:series` | Ngay |
| Derived | Redis `dev:derived` | Mỗi ingest / snapshot |
| Idempotency / ckpt | Redis `idem:`, `ckpt:part:` | WO / worker |
| Pane đóng | Kafka `iot.agg.*` rồi Timescale `agg` | Chậm hơn realtime |
| Fast anomaly | Kafka `iot.anomaly` rồi Timescale `anomalies` | Nhanh |
| WO/incident | SQLite Factory | Khi AG5 gọi tool |
| Request đang demo | RAM `ORCH.requests` | Mất khi restart API |

---

## 14. File “bản đồ” nhanh

| Muốn hiểu | Đọc |
|-----------|-----|
| Topic list | `scripts/topic-init.sh` |
| Window/watermark | `src/stream/windows.py` |
| Fast lane | `src/stream/fastlane.py`, `worker.py` `_fast_lane_maybe` |
| Welford/TDigest/slope | `src/stream/aggregates.py` |
| Detector L0–L4 | `src/ai/detectors.py` |
| Freshness | `src/common/freshness.py` |
| DQ | `src/ingestion/quality_gate.py` |
| Derived | `domain_pack/derived.yaml` |
| Guardrail | `src/control/guardrail.py` |
| AG Control Room | `src/agents/ag0_supervisor.py` |
| Mesh Kafka | `src/agent/mesh.py` |
| HotStore | `src/store/hot_store.py` |
| Timescale sink | `src/sink/ts_sink.py` |
