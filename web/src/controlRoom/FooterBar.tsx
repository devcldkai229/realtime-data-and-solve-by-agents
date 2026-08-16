import type { Snapshot } from "./snapshot";

export default function FooterBar({ snap }: { snap: Snapshot }) {
  const ts = snap.ts ? new Date(snap.ts * 1000).toLocaleTimeString() : "—";
  return (
    <footer
      className="cr-panel cr-muted cr-mono"
      style={{
        display: "flex",
        alignItems: "center",
        padding: "0 16px",
        fontSize: 12,
        gap: 16,
      }}
    >
      <span>Ingest {snap.kpis.ingest.protocol} · lag {snap.mqtt.lag_ms} ms · QoS {snap.mqtt.qos}</span>
      <span style={{ marginLeft: "auto", color: snap.system_status.ok ? "var(--ok)" : "var(--crit)" }}>
        {snap.system_status.text}
      </span>
      <span>{ts}</span>
    </footer>
  );
}
