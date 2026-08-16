import { useEffect, useState } from "react";
import { getJson } from "../api";

type Status = {
  kafka_lag: { topic: string; partition: string; group: string; lag: number }[];
  latency: { p50: number; p95: number; p99: number };
  quality_ratio: number;
  degradation_mode: string;
  critic_rejection_rate: number;
  throughput_msg_s: number;
  router_depth: Record<string, number>;
};

export default function OpsSlo() {
  const [st, setSt] = useState<Status | null>(null);
  useEffect(() => {
    getJson<Status>("/ops/status").then(setSt);
  }, []);
  if (!st) return <div className="page">Loading…</div>;
  return (
    <div className="page">
      <h1>Ops / SLO</h1>
      <div className="cards">
        <div className="card">
          <div className="muted">Throughput</div>
          <strong>{st.throughput_msg_s} msg/s (WS tick)</strong>
        </div>
        <div className="card">
          <div className="muted">Quality</div>
          <strong>{st.quality_ratio}</strong>
        </div>
        <div className="card">
          <div className="muted">Degradation</div>
          <strong>{st.degradation_mode}</strong>
        </div>
        <div className="card">
          <div className="muted">Critic reject</div>
          <strong>{(st.critic_rejection_rate * 100).toFixed(0)}%</strong>
        </div>
      </div>
      <div className="panel">
        <h2>Latency</h2>
        <p>
          p50 {st.latency.p50}s · p95 {st.latency.p95}s · p99 {st.latency.p99}s
        </p>
      </div>
      <div className="panel">
        <h2>Lag by partition</h2>
        <table>
          <thead>
            <tr>
              <th>topic</th>
              <th>partition</th>
              <th>group</th>
              <th>lag</th>
            </tr>
          </thead>
          <tbody>
            {st.kafka_lag.map((r, i) => (
              <tr key={i}>
                <td>{r.topic}</td>
                <td>{r.partition}</td>
                <td>{r.group}</td>
                <td>{r.lag}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="panel">
        <h2>Router depth</h2>
        <pre className="trace">{JSON.stringify(st.router_depth, null, 2)}</pre>
      </div>
    </div>
  );
}
