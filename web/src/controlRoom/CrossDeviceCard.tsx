import type { CrossDevice } from "./snapshot";

export default function CrossDeviceCard({ items }: { items: CrossDevice[] }) {
  return (
    <div className="cr-panel" style={{ margin: "0 12px 12px", padding: 10 }}>
      <div style={{ fontWeight: 600, fontSize: 13, marginBottom: 8 }}>🔗 Chỉ số liên thiết bị</div>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 8 }}>
        {(items || []).map((x) => (
          <div key={x.id} title={x.tooltip || x.label}>
            <div className="cr-muted" style={{ fontSize: 11 }}>
              {x.label}
            </div>
            <div className="cr-mono" style={{ fontSize: 18, fontWeight: 600, color: x.warn ? "var(--warn)" : "var(--ink)" }}>
              {typeof x.value === "number" ? x.value : "—"}
              {x.unit ? <span style={{ fontSize: 11, marginLeft: 4, color: "var(--ink-2)" }}>{x.unit}</span> : null}
            </div>
            <div className="cr-muted" style={{ fontSize: 11 }}>
              {x.note || ""}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
