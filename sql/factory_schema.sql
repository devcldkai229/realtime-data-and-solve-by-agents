-- Factory Tool API tables. SQLite-compatible; also runs on Postgres.

CREATE TABLE IF NOT EXISTS work_orders (
  id TEXT PRIMARY KEY,
  idempotency_key TEXT UNIQUE,
  device_code TEXT NOT NULL,
  task_type TEXT,
  priority TEXT,
  status TEXT,
  title TEXT,
  description TEXT,
  checklist TEXT,
  evidence TEXT,
  estimated_duration_min INTEGER,
  required_parts TEXT,
  shift_id TEXT,
  requested_by TEXT,
  approved_by TEXT,
  created_at REAL,
  verification TEXT
);

CREATE TABLE IF NOT EXISTS incidents (
  id TEXT PRIMARY KEY,
  idempotency_key TEXT UNIQUE,
  device_code TEXT,
  severity TEXT,
  status TEXT,
  title TEXT,
  description TEXT,
  evidence TEXT,
  created_at REAL
);

CREATE TABLE IF NOT EXISTS approvals (
  id TEXT PRIMARY KEY,
  idempotency_key TEXT UNIQUE,
  action TEXT,
  rationale TEXT,
  options TEXT,
  status TEXT,
  requested_by TEXT,
  decided_by TEXT,
  decision TEXT,
  created_at REAL,
  decided_at REAL
);

CREATE TABLE IF NOT EXISTS notifications (
  id TEXT PRIMARY KEY,
  idempotency_key TEXT UNIQUE,
  channel TEXT,
  recipient TEXT,
  title TEXT,
  body TEXT,
  created_at REAL
);

CREATE TABLE IF NOT EXISTS reports (
  id TEXT PRIMARY KEY,
  idempotency_key TEXT UNIQUE,
  title TEXT,
  body TEXT,
  related_ids TEXT,
  created_at REAL
);

CREATE TABLE IF NOT EXISTS maintenance_history (
  id TEXT PRIMARY KEY,
  idempotency_key TEXT,
  device_code TEXT NOT NULL,
  performed_at REAL,
  task_type TEXT,
  summary TEXT,
  parts TEXT
);

CREATE TABLE IF NOT EXISTS spare_parts (
  id TEXT PRIMARY KEY,
  sku TEXT,
  name TEXT,
  device_code TEXT,
  qty INTEGER,
  lead_time_days INTEGER
);

CREATE TABLE IF NOT EXISTS shift_schedule (
  id TEXT PRIMARY KEY,
  shift_id TEXT,
  start_at REAL,
  end_at REAL,
  crew TEXT,
  supervisor TEXT
);

CREATE TABLE IF NOT EXISTS production_orders (
  id TEXT PRIMARY KEY,
  code TEXT,
  product TEXT,
  qty INTEGER,
  deadline REAL,
  penalty_vnd REAL,
  status TEXT,
  urgent INTEGER
);

CREATE TABLE IF NOT EXISTS manuals (
  id TEXT PRIMARY KEY,
  title TEXT,
  device_code TEXT,
  body TEXT
);

CREATE TABLE IF NOT EXISTS audit_log (
  id TEXT PRIMARY KEY,
  ts REAL,
  who TEXT,
  what TEXT,
  resource_id TEXT,
  idempotency_key TEXT,
  result TEXT
);
