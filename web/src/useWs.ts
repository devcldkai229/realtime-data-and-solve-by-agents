import { useEffect, useRef, useState } from "react";

export type TickState = {
  entity_id?: string;
  value?: number;
  ts?: number;
  severity?: string;
  offline?: boolean;
  lat?: number;
  lon?: number;
  name?: string;
  quality?: number;
};

export function useWs(ids: string[]) {
  const [states, setStates] = useState<Record<string, TickState>>({});
  const series = useRef<Record<string, { t: number; v: number }[]>>({});
  const [, bump] = useState(0);

  useEffect(() => {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws`);
    ws.onopen = () => ws.send(JSON.stringify({ subscribe: ids }));
    ws.onmessage = (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.type === "tick" && Array.isArray(msg.states)) {
        setStates((prev) => {
          const next = { ...prev };
          for (const s of msg.states as TickState[]) {
            const id = String(s.entity_id || "");
            if (!id) continue;
            next[id] = { ...next[id], ...s };
            const arr = series.current[id] || [];
            arr.push({ t: Number(s.ts || Date.now() / 1000), v: Number(s.value ?? 0) });
            if (arr.length > 120) arr.shift();
            series.current[id] = arr;
          }
          return next;
        });
        bump((x) => x + 1);
      }
    };
    return () => ws.close();
  }, [ids.join(",")]);

  return { states, series: series.current };
}
