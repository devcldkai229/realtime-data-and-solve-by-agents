# Sniff report

- messages: 24 (parse fail 0)
- duration_s: 42.023
- rate_total_msg_s: 0.6
- entity_id candidate: `$.device_id`
- event_time candidate: `$.timestamp` unit=iso8601
- suggested watermark delta (p99 ingestion_ts - event_time): **0.8248238515853881**
- out_of_order_ratio: 0.0000
- median_sample_interval_s: 5.999935030937195
- seq/message_id fields: none detected
- hot entities: [('DEV_KHTN_002', 7), ('DEV_KHTN_003', 5), ('DEV_KHTN_001', 3)]

## Fields
- `$.device_id` type=string coverage=62.5%
- `$.devices` type=array coverage=37.5%
- `$.devices[0].deviceCode` type=string coverage=37.5%
- `$.devices[0].metrics` type=object coverage=37.5%
- `$.devices[0].metrics.load` type=float coverage=37.5%
- `$.devices[0].metrics.speed` type=float coverage=37.5%
- `$.devices[0].status` type=string coverage=37.5%
- `$.devices[1].deviceCode` type=string coverage=37.5%
- `$.devices[1].metrics` type=object coverage=37.5%
- `$.devices[1].metrics.gas` type=float coverage=37.5%
- `$.devices[1].status` type=string coverage=37.5%
- `$.devices[2].deviceCode` type=string coverage=37.5%
- `$.devices[2].metrics` type=object coverage=37.5%
- `$.devices[2].metrics.current` type=float coverage=37.5%
- `$.devices[2].metrics.voltage` type=float coverage=37.5%
- `$.devices[2].status` type=string coverage=37.5%
- `$.environment` type=string coverage=37.5%
- `$.epoch` type=int coverage=37.5%
- `$.sensor_location` type=string coverage=62.5%
- `$.teamCode` type=string coverage=37.5%
- `$.telemetry` type=object coverage=62.5%
- `$.telemetry.humidity` type=float coverage=62.5%
- `$.telemetry.rssi` type=int coverage=62.5%
- `$.telemetry.status` type=string coverage=62.5%
- `$.telemetry.temperature` type=float coverage=62.5%
- `$.telemetry.voltage` type=float coverage=62.5%
- `$.timestamp` type=string coverage=100.0%

## Numeric ranges
- `$.devices[0].metrics.load` min=251.1 p50=580.9 p99=593.116 max=593.3 unit=TODO: unknown physical unit
- `$.devices[0].metrics.speed` min=0.9 p50=1.4 p99=2.184 max=2.2 unit=TODO: unknown physical unit
- `$.devices[1].metrics.gas` min=183.4 p50=308.3 p99=348.364 max=349.9 unit=TODO: unknown physical unit
- `$.devices[2].metrics.current` min=28.0 p50=50.5 p99=70.55199999999999 max=70.6 unit=TODO: unknown physical unit
- `$.devices[2].metrics.voltage` min=391.0 p50=404.0 p99=408.81199999999995 max=408.9 unit=TODO: unknown physical unit
- `$.epoch` min=1786846653.0 p50=1786846659.0 p99=1786846664.8400002 max=1786846665.0 unit=TODO: unknown physical unit
- `$.telemetry.humidity` min=46.87 p50=54.0 p99=83.94739999999999 max=84.31 unit=%
- `$.telemetry.rssi` min=-90.0 p50=-69.0 p99=-42.56 max=-42.0 unit=TODO: unknown physical unit
- `$.telemetry.temperature` min=24.67 p50=31.68 p99=36.5786 max=36.58 unit=°C
- `$.telemetry.voltage` min=3.26 p50=3.83 p99=4.1 max=4.1 unit=TODO: unknown physical unit

## TODOs
- (none)

## Transport
- host: `mqtt-hackathon.lexatek.vn:443` (DNS; `.env` had typo `mqtt-hackthon`)
- winner: **WSS** `wss://host:443/mqtt` CONNACK rc=0
- TCP 443 and TLS MQTT (no WS) timed out (Cloudflare)
- `telemetry/#` = 0 messages; live topics: `hackathon/khtn/test/telemetry`, `hackathon/winfast/test/telemetry`

## Mapping vs BTC
- Factory (WINFAST): one JSON `devices[]` with `deviceCode` + `metrics.*` — split by `expand_payloads`.
- Entity: `deviceCode` → MOTOR_01 … PROBE_01 (all six present).
- Time: `timestamp` ISO-8601 (fallback `epoch`).
- Signals: `metrics.current|vibration|temperature|voltage|speed|load|pressure|gas` (not `$.data.*`).
- Second schema (KHTN weather): `device_id` + `telemetry.temperature|humidity|voltage`.
- `raw_extra: "*"` kept. No invented values; load bound raised to 700 from sniffed max 593.3.
