CREATE EXTENSION IF NOT EXISTS timescaledb;

CREATE TABLE IF NOT EXISTS agg (
  ts TIMESTAMPTZ NOT NULL,
  entity_id TEXT NOT NULL,
  signal TEXT NOT NULL,
  window_type TEXT NOT NULL,
  n INT,
  quality_ratio REAL,
  mean_v DOUBLE PRECISION,
  std_v DOUBLE PRECISION,
  min_v DOUBLE PRECISION,
  max_v DOUBLE PRECISION,
  p95_v DOUBLE PRECISION,
  slope DOUBLE PRECISION,
  r2 DOUBLE PRECISION,
  PRIMARY KEY (entity_id, signal, window_type, ts)
);

SELECT create_hypertable('agg', 'ts', chunk_time_interval => INTERVAL '1 hour', if_not_exists => TRUE);

CREATE TABLE IF NOT EXISTS anomalies (
  ts TIMESTAMPTZ NOT NULL,
  entity_id TEXT NOT NULL,
  signal TEXT NOT NULL,
  detector TEXT,
  severity TEXT,
  score DOUBLE PRECISION,
  extra JSONB,
  PRIMARY KEY (entity_id, signal, detector, ts)
);

SELECT create_hypertable('anomalies', 'ts', chunk_time_interval => INTERVAL '1 hour', if_not_exists => TRUE);

CREATE TABLE IF NOT EXISTS decisions (
  ts TIMESTAMPTZ NOT NULL DEFAULT now(),
  decision_id TEXT NOT NULL,
  entity_id TEXT,
  verdict TEXT,
  payload JSONB,
  PRIMARY KEY (decision_id, ts)
);

SELECT create_hypertable('decisions', 'ts', chunk_time_interval => INTERVAL '1 hour', if_not_exists => TRUE);

CREATE TABLE IF NOT EXISTS action_log (
  ts TIMESTAMPTZ NOT NULL DEFAULT now(),
  action_id TEXT NOT NULL,
  entity_id TEXT,
  status TEXT,
  evidence JSONB,
  PRIMARY KEY (action_id, ts)
);

SELECT create_hypertable('action_log', 'ts', chunk_time_interval => INTERVAL '1 hour', if_not_exists => TRUE);

CREATE TABLE IF NOT EXISTS agent_trace (
  ts TIMESTAMPTZ NOT NULL DEFAULT now(),
  trace_id TEXT NOT NULL,
  agent TEXT,
  prompt_hash TEXT,
  result TEXT,
  meta JSONB,
  PRIMARY KEY (trace_id, ts)
);

SELECT create_hypertable('agent_trace', 'ts', chunk_time_interval => INTERVAL '1 hour', if_not_exists => TRUE);
