# Kiến trúc SEAL Smart Ops (KHTN)

Nền tảng **AI-Driven Smart Operations** cho dây chuyền nhà máy: thu thập MQTT, chuẩn hóa, kiểm tra chất lượng, lưu nóng/lạnh, suy luận liên thiết bị, mesh agent + guardrail, và Control Room realtime.

Chi tiết thuật toán, Kafka topic, fast/slow lane, window/watermark, detector L0–L4 và từng luật guardrail: **[architecture-chi-tiet.md](architecture-chi-tiet.md)**.

---

## 1. Sơ đồ tổng thể

```mermaid
flowchart TB
  subgraph field [Lop hien truong]
    Sensors["6 thiet bi MQTT<br/>MOTOR LINE CONVEYOR PRESS GAS PROBE"]
    BrokerBTC["MQTT Broker BTC<br/>WSS :443"]
  end

  subgraph ingest [Lop thu thap va chuan hoa]
    MqttIngest["mqtt_ingest / adapters"]
    Mapping["mapping.yaml + devices.yaml"]
    QGate["QualityGate<br/>freshness FRESH AGING STALE OFFLINE"]
    Normalizer["normalizer<br/>iot.ingress to iot.raw / iot.dlq"]
    Derive["DeriveEngine<br/>OK UNAVAILABLE ESTIMATED"]
  end

  subgraph bus [Lop bus su kien]
    Kafka["Redpanda Kafka<br/>:19092"]
  end

  subgraph storeLayer [Lop luu tru]
    Redis["Redis HotStore<br/>state series derived idem"]
    TSDB["TimescaleDB PostgreSQL<br/>agg anomalies"]
    FactoryDB["Factory SQLite<br/>WO incident approval"]
  end

  subgraph compute [Lop tinh toan]
    Stream["stream-worker<br/>cua so 1m/5m + fastlane"]
    Detectors["ai/detectors RCA forecast"]
    Sink["ts_sink Kafka to Timescale"]
  end

  subgraph decision [Lop quyet dinh]
    API["FastAPI Control API :8000"]
    Orch["Orchestrator AG0"]
    Agents["AG1 Observer<br/>AG2 Maintenance<br/>AG3 Safety<br/>AG4 Production<br/>AG5 Action"]
    Guard["Guardrail R1-R10"]
    FAPI["Factory API :8100"]
    LLM["OpenAI / heuristic"]
  end

  subgraph ui [Lop hien thi]
    Vite["Vite React Control Room :5173"]
    WS["WebSocket telemetry + events"]
  end

  Sensors --> BrokerBTC
  BrokerBTC --> MqttIngest
  MqttIngest --> Mapping --> QGate --> Derive
  QGate --> Redis
  Derive --> Redis
  MqttIngest --> Kafka
  Normalizer --> Kafka
  Kafka --> Stream --> Kafka
  Kafka --> Sink --> TSDB
  Kafka --> Detectors
  Redis --> API
  TSDB --> API
  API --> Orch --> Agents
  Agents --> Guard
  Agents --> FAPI --> FactoryDB
  Agents --> LLM
  API --> WS --> Vite
  FAPI --> Vite
```

Luồng đọc từ trái sang phải: **cảm biến → MQTT → chuẩn hóa → Redis (nóng) + Kafka (bus) → Timescale (lạnh) → API/Agent → UI**.

---

## 2. Các lớp (layers) — việc gì, vì sao tách

| Lớp | Việc | Vì sao tách |
|-----|------|-------------|
| Hiện trường | Gửi telemetry theo topic MQTT | Thiết bị thật / BTC hackathon không phụ thuộc code nội bộ |
| Thu thập & chuẩn hóa | Map topic → `device.metric`, DQ, freshness | Một lần normalize, nhiều consumer dùng chung schema |
| Bus sự kiện | Kafka/Redpanda fan-out | Ingest không bị chặn bởi UI hay Timescale |
| Lưu trữ nóng | Redis HASH + series ngắn | Control Room 1 Hz, agent đọc HotStore, không query PG mỗi tick |
| Lưu trữ lạnh | Timescale hypertables | Lịch sử cửa sổ, anomaly, slope — không phải realtime |
| Lưu trữ nghiệp vụ | SQLite Factory API | WO / incident / approval có idempotency, không trộn với timeseries |
| Tính toán dòng | tumbling 1m / sliding 5m, Kalman, detector | Nặng CPU, chạy worker riêng, checkpoint offset |
| Quyết định | AG0–AG5 + guardrail + HITL | Mọi số phải có evidence; hành động tự động bị R7/R9/R10 chặn khi dữ liệu xấu |
| Hiển thị | React Control Room + WS | Tách frontend; API snapshot là nguồn sự thật UI |

---

## 3. Thành phần theo thư mục

```
src/
  ingestion/     MQTT, mapping, quality_gate, normalizer
  derive/        công thức liên thiết bị (derived.yaml)
  store/         HotStore Redis / in-memory
  stream/        worker cửa sổ, fastlane, checkpoint
  sink/          Kafka → Timescale UPSERT
  ai/            detector, RCA, forecast, SHAP
  agents/        AG0–AG5 Control Room (demo chính)
  agent/         mesh cũ (farm / incident pipeline)
  control/       guardrail, idempotency, verifier, approval
  api/           FastAPI :8000, snapshot, WS hub, evidence
  factory_api/   FastAPI :8100, SQLite nghiệp vụ
  common/        devices, freshness, contracts, kafka_io
web/             Vite + React Control Room
domain_pack/     devices.yaml, mapping.yaml, derived.yaml, guardrails.yaml
sql/             schema Timescale + factory
```

---

## 4. Công nghệ

| Vai trò | Tech | Cổng / DSN điển hình |
|---------|------|----------------------|
| Frontend | React, Vite, TypeScript | `5173` |
| API Control Room | FastAPI, Uvicorn | `8000` |
| Factory tools | FastAPI | `8100` |
| MQTT nội bộ (compose) | EMQX 5 | `1883`, dashboard `18083` |
| MQTT BTC | Broker hackathon WSS | host/port trong env, không hardcode secret |
| Event bus | Redpanda (Kafka API) | `localhost:19092` |
| Hot cache | Redis 7 | `redis://localhost:6379/0` |
| Timeseries | TimescaleDB trên PostgreSQL 16 | `postgresql://…@localhost:5432/seal` |
| Nghiệp vụ WO | SQLite (`factory.db` / memory) | Factory API process |
| Công thức derived | YAML + `asteval` | `domain_pack/derived.yaml` |
| LLM (tùy chọn) | OpenAI-compatible | `AG2_PROVIDER` ≠ `AG3_PROVIDER` |
| Metrics | Prometheus client | `/ops/metrics` |

Infra local: `docker-compose.yml` (Redpanda, Redis, Timescale, EMQX). Process Python (`mqtt_ingest`, `api.main`, `factory_api`, Vite) chạy trên máy host.

---

## 5. Luồng dữ liệu chính

### 5.1 Ingest realtime (Control Room đang dùng)

```
MQTT broker
  → mqtt_ingest / MqttAdapter
  → MappingLoader (topic → entity_id + signals)
  → QualityGate (OUT_OF_RANGE, STUCK_AT, clock skew)
  → IntervalTracker.classify → FRESH | AGING | STALE | OFFLINE
  → HotStore.set_state / append_series
  → DeriveEngine.compute_all (motor_specific_current, gas_rate_of_rise, …)
  → (tuỳ chọn) Kafka iot.raw
```

Kill sensor (`POST /demo/kill-sensor`): HotStore bỏ qua `set_state` của device đó → age tăng theo tường → STALE/OFFLINE dù broker vẫn gửi.

### 5.2 Pipeline Kafka đầy đủ (stream + lịch sử)

```
iot.ingress  →  normalizer  →  iot.raw | iot.dlq
iot.raw      →  stream-worker
                 ├─ iot.agg.1m / iot.agg.5m
                 ├─ iot.anomaly
                 └─ Redis entity_state (phụ)
iot.agg.* + iot.anomaly  →  ts_sink  →  Timescale (UPSERT, commit rồi mới commit Kafka offset)
```

**Lý do:** Redis trả lời “thiết bị đang thế nào”; Timescale trả lời “xu hướng 2 giờ / anomaly lúc nào”. Không ghi từng sample MQTT vào PG.

### 5.3 Người hỏi / auto SENSOR_LOSS

```
UI POST /requests
  → Orchestrator
  → AG0 parse intent (INSPECTION | SAFETY_VS_PRODUCTION | CREATE_WORK_ORDER | SENSOR_LOSS)
  → AG1 đọc HotStore (cấm bịa số, STALE chỉ nói “giá trị cuối”)
  → AG2/AG3/AG4 song song
  → Guardrail check_all
  → AG5: create_work_order / incident / notification / approval
  → Factory API (idempotency_key)
  → WS agent.turn, guardrail, work_order
  → Control Room AgentTrace + Approval + WO
```

Auto-trigger: `ws_hub` mỗi ~5s, nếu device STALE ≥ 40s thì `ORCH.submit(...)`.

---

## 6. Lưu trữ — cái gì nằm DB nào

### 6.1 Redis — HotStore (`src/store/hot_store.py`)

| Key pattern | Nội dung | TTL / giới hạn |
|-------------|---------|----------------|
| `dev:state:{code}` | metrics hiện tại, `ts`, freshness, flags | ~1h |
| `dev:series:{code}:{metric}` | stream điểm (Redis Stream / deque) | maxlen ~600 |
| `dev:derived:{code}` | derived JSON (value, status, missing_inputs) | ~1h |
| `idem:{key}` | chống tạo trùng WO | ~1 ngày |
| `agent:cache:{sig}` | cache tool agent | ~15 phút |

Không dùng Redis làm nguồn lịch sử dài. Kill-set nằm **trong process** HotStore (không persist cluster).

### 6.2 TimescaleDB — PostgreSQL `seal`

Sink `src/sink/ts_sink.py`:

| Bảng | Ghi gì | Conflict key |
|------|--------|----------------|
| `agg` | cửa sổ 1m/5m: n, mean, std, min, max, p95, slope, r2, quality_ratio | entity + signal + window + ts |
| `anomalies` | detector, severity, score | entity + signal + detector + ts |

API có thể đọc series/history từ PG khi worker + sink đang chạy. Control Room tick **không** phụ thuộc bảng này.

### 6.3 Factory DB — SQLite (`src/factory_api/db.py`)

Schema `sql/factory_schema.sql`:

- `work_orders`, `incidents`, `approvals`, `notifications`, `reports`
- `maintenance_history`, `spare_parts`, `shift_schedule`, `production_orders`, `manuals`
- `audit_log`

Đây là **tool layer** cho AG5: tạo phiếu, đọc lại để verify, LIST-before-retry. Không lưu rung 1 Hz.

### 6.4 Bộ nhớ process API

`src/api/store.py`, `agents/orchestrator.py`: request đang chạy, trace, incident demo mesh cũ. Mất khi restart API.

---

## 7. Mesh agent Control Room (AG0–AG5)

| Agent | File | Đọc | Viết / quyết định |
|-------|------|-----|-------------------|
| AG0 Supervisor | `agents/ag0_supervisor.py` | parse tiếng Việt, điều phối | 3 phương án, cần duyệt hay không |
| AG1 Observer | `ag1_observer.py` | HotStore, freshness, derived | claim + evidence.ref; thiếu dữ liệu thì nói thiếu |
| AG2 Maintenance | `ag2_maintenance.py` | lịch sử, manual, phụ tùng | checklist + draft WO |
| AG3 Safety | `ag3_safety.py` | gas_rate_of_rise, ISO rung | rủi ro; CONVEYOR mất tín hiệu ≠ dừng máy nếu motor còn dòng |
| AG4 Production | `ag4_production.py` | đơn gấp, ca, chi phí dừng | KEEP_RUNNING / khung giờ |
| AG5 Action | `ag5_action.py` | guardrail + Factory API | WO / incident / notify / approval; re-plan khi timeout hoặc STALE |

Guardrail (`control/guardrail.py`): allowlist hành động, physics, conflict, rate limit, irreversible, confidence, chất lượng, kill-switch, **freshness R9**, **thiếu input R10**. Whitelist không cần dữ liệu tươi: `CREATE_INCIDENT`, `SEND_NOTIFICATION`, `REQUEST_APPROVAL`.

Evidence: mỗi claim có `ref` dạng `DEVICE:metric:ts` hoặc `api:/work-orders/...`. UI mở Evidence Modal qua `GET /evidence/{ref}`.

---

## 8. Control Room UI

- `web/src/pages/ControlRoom.tsx` — layout
- Snapshot `GET /ops/snapshot` + `WS /ws/telemetry` + `WS /ws/events`
- Line diagram, freshness bar, metric (mờ khi STALE), chỉ số liên thiết bị (`UNAVAILABLE` / `ESTIMATED`)
- Demo bar: kịch bản, **Kill / Revive sensor**, chaos tool timeout

Proxy Vite → API `:8000` để `postJson("/demo/kill-sensor")` cùng origin.

---

## 9. Kết nối DB — tóm tắt một dòng

| Nhu cầu | Hệ thống | Ai ghi | Ai đọc |
|---------|----------|--------|--------|
| Số đang hiện trên dashboard | Redis | mqtt_ingest / normalizer | API snapshot, AG1, WS |
| Cửa sổ thống kê / anomaly dài | Timescale | ts_sink | API series, RCA (khi bật) |
| Phiếu việc, sự cố, duyệt | SQLite Factory | AG5 qua Factory API | WO panel, verifier |
| Offset Kafka stream | checkpoint (Redis/file tùy worker) | stream-worker | stream-worker restart |
| Request + trace demo | RAM API | Orchestrator | `/requests`, AgentTrace |

**Quy tắc:** realtime không đi Timescale; lịch sử không nhồi Redis; hành động nghiệp vụ không ghi vào Kafka topic telemetry.

---

## 10. Cấu hình môi trường (không chứa secret)

Biến chính (xem `.env` local, không commit khóa):

- `KAFKA_BOOTSTRAP`, `REDIS_URL`, `PG_DSN`
- `BTC_MQTT_HOST`, `BTC_MQTT_PORT`, `BTC_MQTT_WS`, `BTC_TOPIC_FILTER`, user/pass BTC
- `API_PORT`, `AG2_PROVIDER`, `AG3_PROVIDER`, `LLM_PROVIDER`

AG3 **bắt buộc** khác provider AG2 (`common/config.py`) để critic không tự khen kế hoạch của mình.
