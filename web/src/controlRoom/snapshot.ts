export type Severity = "ok" | "warn" | "crit" | "stale" | "offline";

export type Protocol = { id: string; label: string; ok: boolean };

export type MetricMeta = {
  label: string;
  icon?: string;
  unit?: string;
  warn?: number;
  crit?: number;
  setpoint?: number;
  caption_template?: string;
};

export type DeviceMetric = { value: number; caption?: string; severity?: Severity };

export type DeviceSnap = {
  name_vi: string;
  type: string;
  protocol?: string;
  location?: string;
  criticality?: string;
  freshness: { level: string; age_s?: number | null };
  severity: Severity | string;
  metrics: Record<string, DeviceMetric>;
  related_devices?: string[];
  last_seen?: number | null;
  expected_interval_s?: number;
  killed?: boolean;
  quality_flags?: string[];
  quality_ratio?: number | null;
  data_status?: string;
};

export type CrossDevice = {
  id: string;
  label: string;
  value: number | null;
  unit?: string;
  note?: string;
  warn?: boolean;
  tooltip?: string;
  status?: string;
  confidence?: number;
};

export type StreamRow = {
  device: string;
  metric: string;
  window?: string;
  n: number;
  avg: number | null;
  max: number | null;
  min: number | null;
};

export type ActiveRequest = {
  id?: string;
  status?: string;
  text?: string;
  target_devices?: string[];
  trace?: { turns?: unknown[]; claims?: unknown[] };
  conflicts?: { between?: string[]; issue?: string; options?: Record<string, unknown>[] }[];
  actions?: Record<string, unknown>[];
  agent_results?: { agent?: string }[];
  budget?: { turns?: number; tokens?: number; elapsed_ms?: number; conflicts?: number };
  needs_approval?: boolean;
  pending_plan?: {
    device?: string;
    window?: string;
    content?: string;
    priority?: string;
    reason?: string;
  };
};

export type Snapshot = {
  ts: number;
  ai: { label: string; online: boolean };
  mqtt: { connected: boolean; port: number; tls: boolean; qos: number; lag_ms: number };
  protocols: Protocol[];
  kpis: {
    devices_online: number;
    devices_total: number;
    ingest: { protocol: string; lag_ms: number };
    stream: { tumbling: string; sliding: string };
    risk: { score: number; level: string; contributors?: { device: string; reason: string; points: number }[] };
  };
  stream_windows?: { tumbling: StreamRow[]; sliding: StreamRow[] };
  ui: {
    line_name: string;
    layout: { id: string; x: number; y: number }[];
    edges: [string, string][];
    metrics: Record<string, MetricMeta>;
    chart_series?: Record<string, { primary: string; secondary: string }>;
  };
  devices: Record<string, DeviceSnap>;
  cross_device: CrossDevice[];
  active_request: ActiveRequest | null;
  system_status: { ok: boolean; text: string; degraded_monitoring?: boolean };
};

export async function fetchSnapshot(): Promise<Snapshot> {
  const { MOCK_SNAPSHOT } = await import("./mockSnapshot");
  try {
    const r = await fetch("/ops/snapshot");
    if (!r.ok) return MOCK_SNAPSHOT;
    return (await r.json()) as Snapshot;
  } catch {
    return MOCK_SNAPSHOT;
  }
}
