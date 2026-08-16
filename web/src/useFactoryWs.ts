import { useEffect, useRef, useState } from "react";
import { getJson } from "../api";

export type Freshness = { age_s?: number | null; level?: string };
export type FactoryDevice = {
  code: string;
  name_vi?: string;
  type?: string;
  related_devices?: string[];
  metrics?: Record<string, number>;
  freshness?: Freshness;
  ts?: number;
};

export function useFactoryWs() {
  const [devices, setDevices] = useState<FactoryDevice[]>([]);
  const series = useRef<Record<string, { t: number; v: number }[]>>({});
  const [, bump] = useState(0);

  useEffect(() => {
    getJson<FactoryDevice[]>("/devices")
      .then(setDevices)
      .catch(() => setDevices([]));
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws/telemetry`);
    ws.onmessage = (ev) => {
      if (ws.bufferedAmount > 1_000_000) return;
      const msg = JSON.parse(ev.data);
      if (msg.type === "tick" && Array.isArray(msg.devices)) {
        const rows = msg.devices as FactoryDevice[];
        setDevices(rows);
        for (const d of rows) {
          const metric = Object.keys(d.metrics || {})[0];
          if (!metric) continue;
          const arr = series.current[d.code] || [];
          arr.push({ t: Number(d.ts || Date.now() / 1000), v: Number((d.metrics || {})[metric] ?? 0) });
          if (arr.length > 120) arr.shift();
          series.current[d.code] = arr;
        }
        bump((x) => x + 1);
      }
    };
    return () => ws.close();
  }, []);

  return { devices, series: series.current };
}
