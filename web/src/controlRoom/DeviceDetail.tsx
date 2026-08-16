import type { Snapshot } from "./snapshot";

function fmt(n: number) {
  if (Math.abs(n) >= 100) return n.toFixed(0);
  if (Math.abs(n) >= 10) return n.toFixed(1);
  return n.toFixed(2);
}

export default function DeviceDetail({ snap, selected }: { snap: Snapshot; selected: string }) {
  const d = snap.devices[selected];
  if (!d) return <div className="cr-muted" style={{ padding: 12 }}>Chọn thiết bị</div>;
  const keys = Object.keys(d.metrics || {});
  const lv = d.freshness?.level || "";
  const stale = lv === "STALE" || lv === "OFFLINE";
  const age = d.freshness?.age_s;
  return (
    <div style={{ padding: "0 12px 12px" }}>
      <div style={{ display: "flex", gap: 10, alignItems: "baseline", marginBottom: 8 }}>
        <strong>{selected}</strong>
        <span className="cr-muted">{d.name_vi}</span>
        <span className="cr-mono cr-muted" style={{ fontSize: 11, marginLeft: "auto" }}>
          {d.protocol} · {d.location} · {d.criticality}
        </span>
      </div>
      <div style={{ display: "grid", gridTemplateColumns: `repeat(${Math.min(keys.length || 1, 3)}, 1fr)`, gap: 8 }}>
        {keys.map((name) => {
          const m = d.metrics[name];
          const meta = snap.ui.metrics[`${selected}.${name}`];
          const sev = m.severity || "ok";
          return (
            <div
              key={name}
              className="cr-panel"
              style={{
                padding: 10,
                position: "relative",
                overflow: "hidden",
                opacity: stale ? 0.55 : 1,
                borderColor: sev === "warn" ? "var(--warn)" : sev === "crit" ? "var(--crit)" : "var(--border)",
              }}
            >
              <div className="cr-muted" style={{ fontSize: 11, fontWeight: 600, letterSpacing: 0.5 }}>
                {meta?.label || name.toUpperCase()}
              </div>
              <div className="cr-mono" style={{ fontSize: 28, fontWeight: 600, lineHeight: 1.15 }}>
                {fmt(m.value)}
                <span style={{ fontSize: 13, color: "var(--ink-2)", marginLeft: 4 }}>{meta?.unit || ""}</span>
              </div>
              <div className="cr-muted" style={{ fontSize: 12, marginTop: 4 }}>
                {m.caption || ""}
              </div>
              {stale ? (
                <div
                  style={{
                    position: "absolute",
                    inset: 0,
                    background: "rgba(245,247,250,0.55)",
                    display: "flex",
                    alignItems: "flex-end",
                    justifyContent: "flex-end",
                    padding: 8,
                    fontSize: 11,
                    fontWeight: 600,
                    color: "var(--crit)",
                  }}
                >
                  Dữ liệu cũ {age != null ? `${Number(age).toFixed(0)}s` : ""}
                </div>
              ) : null}
            </div>
          );
        })}
      </div>
    </div>
  );
}
