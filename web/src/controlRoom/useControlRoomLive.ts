import { useEffect, useMemo, useRef, useState } from "react";
import { fetchSnapshot, type ActiveRequest, type DeviceSnap, type Snapshot } from "./snapshot";

export type SeriesPt = {
  t: number;
  primary: number;
  secondary: number;
  sliding: number | null;
  tumbling: number | null;
};

function toEpochSec(ts?: number | null): number | null {
  if (ts == null || !Number.isFinite(ts) || ts <= 0) return null;
  if (ts > 1e14) return ts / 1_000_000;
  if (ts > 1e11) return ts / 1000;
  return ts;
}

export function classifyAge(ageS: number, intervalS = 1): string {
  const interval = intervalS > 0 ? intervalS : 1;
  if (!Number.isFinite(ageS) || ageS > 60 * interval) return "OFFLINE";
  if (ageS <= 3 * interval) return "FRESH";
  if (ageS <= 10 * interval) return "AGING";
  return "STALE";
}

type TelTick = {
  type?: string;
  ts?: number;
  device?: {
    code: string;
    metrics?: DeviceSnap["metrics"];
    freshness?: DeviceSnap["freshness"];
    severity?: string;
    last_seen?: number | null;
    expected_interval_s?: number;
    killed?: boolean;
    name_vi?: string;
    type?: string;
    primary?: string;
    secondary?: string;
    sliding_5m?: number | null;
    tumbling_1m?: number | null;
    history?: Record<string, { t: number; v: number }[]>;
    derived_secondary?: number | null;
  };
  others?: {
    code: string;
    severity?: string;
    freshness?: DeviceSnap["freshness"];
    last_seen?: number | null;
    expected_interval_s?: number;
    killed?: boolean;
  }[];
  kpis?: Snapshot["kpis"];
};

function proto() {
  return location.protocol === "https:" ? "wss" : "ws";
}

function openLiveSocket(
  path: string,
  handlers: {
    onOpen?: (ws: WebSocket) => void;
    onMessage: (ev: MessageEvent) => void;
  },
) {
  let cancelled = false;
  let ws: WebSocket | null = null;
  let retry = 0;
  const connect = () => {
    if (cancelled) return;
    const sock = new WebSocket(`${proto()}://${location.host}${path}`);
    ws = sock;
    sock.onopen = () => {
      if (cancelled) {
        sock.close();
        return;
      }
      handlers.onOpen?.(sock);
    };
    sock.onmessage = (ev) => {
      if (sock.bufferedAmount > 1_000_000) return;
      handlers.onMessage(ev);
    };
    sock.onclose = () => {
      if (cancelled) return;
      retry = window.setTimeout(connect, 1500);
    };
    sock.onerror = () => {
      /* onclose follows; avoid uncaught console noise */
    };
  };
  connect();
  return {
    get current() {
      return ws;
    },
    close() {
      cancelled = true;
      window.clearTimeout(retry);
      if (ws && ws.readyState < 2) ws.close();
      ws = null;
    },
  };
}

export function useControlRoomLive(selected: string) {
  const [snap, setSnap] = useState<Snapshot | null>(null);
  const [nowMs, setNowMs] = useState(() => Date.now());
  const [seriesTick, setSeriesTick] = useState(0);
  const seriesRef = useRef<Record<string, SeriesPt[]>>({});
  const lastSeenRef = useRef<Record<string, { ts: number; interval: number }>>({});
  const pendingTel = useRef<TelTick | null>(null);
  const pendingEv = useRef<Record<string, unknown>[]>([]);
  const raf = useRef(0);
  const telWs = useRef<WebSocket | null>(null);
  const selectedRef = useRef(selected);
  selectedRef.current = selected;

  useEffect(() => {
    fetchSnapshot().then(setSnap);
  }, []);

  useEffect(() => {
    const id = window.setInterval(() => setNowMs(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, []);

  const flush = () => {
    raf.current = 0;
    const tick = pendingTel.current;
    pendingTel.current = null;
    const evs = pendingEv.current;
    pendingEv.current = [];
    if (tick) {
      const code = tick.device?.code;
      if (code && tick.device) {
        const d = tick.device;
        const prim = d.primary || Object.keys(d.metrics || {})[0];
        const sec = d.secondary || prim;
        let arr = seriesRef.current[code] || [];
        if (!arr.length && d.history && prim) {
          const hp = d.history[prim] || [];
          const hs = d.history[sec] || [];
          arr = hp.map((p, i) => ({
            t: p.t,
            primary: p.v,
            secondary: hs[i]?.v ?? (d.derived_secondary ?? p.v),
            sliding: d.sliding_5m ?? null,
            tumbling: d.tumbling_1m ?? null,
          }));
        }
        const pv = prim ? Number((d.metrics || {})[prim]?.value ?? NaN) : NaN;
        const sv =
          d.derived_secondary != null
            ? Number(d.derived_secondary)
            : Number((d.metrics || {})[sec]?.value ?? pv);
        if (Number.isFinite(pv) && !d.killed) {
          arr.push({
            t: tick.ts || Date.now() / 1000,
            primary: pv,
            secondary: Number.isFinite(sv) ? sv : pv,
            sliding: d.sliding_5m ?? null,
            tumbling: d.tumbling_1m ?? null,
          });
        }
        while (arr.length > 120) arr.shift();
        seriesRef.current[code] = arr;
        if (d.last_seen) lastSeenRef.current[code] = { ts: d.last_seen, interval: d.expected_interval_s || 1 };
      }
      for (const o of tick.others || []) {
        if (o.last_seen) lastSeenRef.current[o.code] = { ts: o.last_seen, interval: o.expected_interval_s || 1 };
      }
      setSnap((prev) => {
        if (!prev) return prev;
        const devices = { ...prev.devices };
        const apply = (code: string, patch: Partial<DeviceSnap>) => {
          devices[code] = { ...(devices[code] || { name_vi: code, type: "", freshness: { level: "OFFLINE" }, severity: "offline", metrics: {} }), ...patch } as DeviceSnap;
        };
        if (tick.device?.code) {
          apply(tick.device.code, {
            metrics: tick.device.metrics || devices[tick.device.code]?.metrics,
            freshness: tick.device.freshness || devices[tick.device.code]?.freshness,
            severity: tick.device.severity || devices[tick.device.code]?.severity,
            last_seen: tick.device.last_seen,
            expected_interval_s: tick.device.expected_interval_s,
            killed: Boolean(tick.device.killed),
          });
        }
        for (const o of tick.others || []) {
          apply(o.code, {
            freshness: o.freshness || devices[o.code]?.freshness,
            severity: o.severity || devices[o.code]?.severity,
            last_seen: o.last_seen,
            expected_interval_s: o.expected_interval_s,
            killed: Boolean(o.killed),
          });
        }
        const kpis = tick.kpis ? { ...prev.kpis, ...tick.kpis, risk: tick.kpis.risk || prev.kpis.risk } : prev.kpis;
        return { ...prev, devices, kpis, ts: tick.ts || prev.ts };
      });
      setSeriesTick((x) => x + 1);
    }
    if (evs.length) {
      setSnap((prev) => {
        if (!prev) return prev;
        let ar = { ...(prev.active_request || {}) };
        let turns = [...((ar.trace?.turns as unknown[]) || [])];
        let actions = [...(ar.actions || [])];
        for (const ev of evs) {
          const typ = String(ev.type || "");
          if (typ === "agent.request.start") {
            ar = {
              id: String(ev.id || ""),
              status: "RUNNING",
              text: String(ev.text || ar.text || ""),
              target_devices: [],
              trace: { turns: [], claims: [] },
              conflicts: [],
              actions: [],
            };
            turns = [];
            actions = [];
            continue;
          }
          if (typ === "agent.turn" || typ === "agent.tool" || typ === "guardrail") {
            const evRid = String(ev.request_id || "");
            if (evRid && ar.id && evRid !== ar.id) continue;
            turns.push({ ...ev, type: typ });
          }
          if (typ === "approval" || typ === "work_order") {
            actions.push(((ev.action as Record<string, unknown>) || ev) as Record<string, unknown>);
          }
          if (typ === "agent.request.done") {
            const result = (ev.result || {}) as Record<string, unknown>;
            ar.status = String(ev.status || (result.needs_approval ? "PENDING_APPROVAL" : "DONE"));
            ar.id = String(ev.id || ar.id || "");
            ar.conflicts = (result.conflicts as ActiveRequest["conflicts"]) || ar.conflicts;
            ar.actions = (result.actions as Record<string, unknown>[]) || actions;
            ar.agent_results = result.agent_results as ActiveRequest["agent_results"];
            ar.budget = result.budget as ActiveRequest["budget"];
            ar.needs_approval = Boolean(result.needs_approval || (result.final_plan as { needs_approval?: boolean } | undefined)?.needs_approval);
            const plan = result.task_plan as { target_devices?: string[] } | undefined;
            if (plan?.target_devices) ar.target_devices = plan.target_devices;
            ar.pending_plan = (result.pending_plan as ActiveRequest["pending_plan"]) || ar.pending_plan;
            ar.trace = { turns, claims: (result.claims as unknown[]) || ar.trace?.claims || [] };
            if (ar.status === "PENDING_APPROVAL") {
              actions = (ar.actions || []) as Record<string, unknown>[];
            }
            continue;
          }
        }
        ar.trace = { turns, claims: ar.trace?.claims || [] };
        if (!ar.actions?.length) ar.actions = actions;
        return { ...prev, active_request: ar };
      });
    }
  };

  const flushRef = useRef(flush);
  flushRef.current = flush;

  const schedule = () => {
    if (!raf.current) raf.current = requestAnimationFrame(() => flushRef.current());
  };

  useEffect(() => {
    const live = openLiveSocket("/ws/telemetry", {
      onOpen: (ws) => {
        telWs.current = ws;
        ws.send(JSON.stringify({ subscribe: [selectedRef.current] }));
      },
      onMessage: (ev) => {
        try {
          pendingTel.current = JSON.parse(ev.data) as TelTick;
        } catch {
          return;
        }
        schedule();
      },
    });
    return () => {
      live.close();
      telWs.current = null;
    };
  }, []);

  useEffect(() => {
    const ws = telWs.current;
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ subscribe: [selected] }));
    }
  }, [selected]);

  useEffect(() => {
    const live = openLiveSocket("/ws/events", {
      onMessage: (ev) => {
        try {
          pendingEv.current.push(JSON.parse(ev.data));
        } catch {
          return;
        }
        schedule();
      },
    });
    return () => live.close();
  }, []);

  const liveSnap = useMemo(() => {
    if (!snap) return null;
    const now = nowMs / 1000;
    const devices = { ...snap.devices };
    for (const code of Object.keys(devices)) {
      const seen = lastSeenRef.current[code];
      const last = toEpochSec(seen?.ts || devices[code].last_seen);
      const interval = seen?.interval || devices[code].expected_interval_s || 1;
      if (last) {
        const age = Math.max(0, now - last);
        const level = classifyAge(age, interval);
        devices[code] = {
          ...devices[code],
          last_seen: last,
          expected_interval_s: interval,
          freshness: { level, age_s: age },
          severity:
            level === "STALE" || level === "OFFLINE"
              ? level.toLowerCase()
              : devices[code].severity,
        };
      }
    }
    return { ...snap, devices };
  }, [snap, nowMs]);

  const series = seriesRef.current[selected] || [];
  void seriesTick;

  return { snap: liveSnap, series };
}
