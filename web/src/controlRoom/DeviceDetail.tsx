import type { Snapshot } from "./snapshot";
import type { SeriesPt } from "./useControlRoomLive";

function fmt(n: number) {
  if (Math.abs(n) >= 100) return n.toFixed(0);
  if (Math.abs(n) >= 10) return n.toFixed(1);
  return n.toFixed(2);
}

function Sparkline({ pts }: { pts: { t: number; v: number }[] }) {
  if (!pts.length) return null;
  const w = 120;
  const h = 28;
  const ys = pts.map((p) => p.v);
  const min = Math.min(...ys);
  const max = Math.max(...ys);
  const span = max - min || 1;
  const d = pts
    .map((p, i) => {
      const x = (i / Math.max(pts.length - 1, 1)) * w;
      const y = h - ((p.v - min) / span) * (h - 4) - 2;
      return `${i ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
  const up = ys[ys.length - 1] > ys[0];
  return (
    <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} aria-hidden>
      <path d={d} fill="none" stroke={up ? "#d64545" : "#12a150"} strokeWidth="1.8" />
    </svg>
  );
}

export default function DeviceDetail({
  snap,
  selected,
  series,
}: {
  snap: Snapshot;
  selected: string;
  series?: SeriesPt[];
}) {
  const d = snap.devices[selected];
  if (!d) return <div className="cr-muted" style={{ padding: 12 }}>Chọn thiết bị</div>;
  const keys = Object.keys(d.metrics || {});
  const lv = d.freshness?.level || "";
  const stale = lv === "STALE" || lv === "OFFLINE" || Boolean(d.killed);
  const age = d.freshness?.age_s;
  const ts = d.last_seen ? new Date(d.last_seen * 1000) : null;
  const spark = (series || []).map((p) => ({ t: p.t, v: p.primary }));
  const qr = d.quality_ratio;
  const flags = d.quality_flags || [];
  const status = d.data_status || (flags.length ? "FLAGGED" : "CLEAN");

  return (
    <div style={{ padding: "0 12px 12px" }}>
      <div
        className="cr-panel"
        style={{
          padding: 12,
          marginBottom: 8,
          borderColor: d.severity === "warn" || d.severity === "crit" ? "var(--warn)" : "var(--primary)",
          boxShadow: "0 0 0 1px rgba(37,99,168,0.12)",
        }}
      >
        <div style={{ display: "flex", gap: 10, alignItems: "baseline", marginBottom: 8 }}>
          <strong style={{ fontSize: 16 }}>{selected}</strong>
          <span>{d.name_vi}</span>
          <span className="cr-mono cr-muted" style={{ fontSize: 11, marginLeft: "auto" }}>
            {ts ? ts.toLocaleTimeString() : "—"} · age {age != null ? `${Number(age).toFixed(1)}s` : "—"}
          </span>
        </div>
        <div style={{ display: "flex", gap: 10, flexWrap: "wrap", fontSize: 12, marginBottom: 8 }}>
          <span>
            Data Status: <strong>{status}</strong>
          </span>
          <span className="cr-mono">
            quality_ratio: {qr != null ? Number(qr).toFixed(2) : "—"}
          </span>
          {flags.length ? <span style={{ color: "var(--warn)" }}>flags: {flags.join(", ")}</span> : null}
        </div>
        {spark.length > 2 ? (
          <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 8 }}>
            <span className="cr-muted" style={{ fontSize: 11 }}>
              Xu hướng nhiệt độ / chỉ số chính
            </span>
            <Sparkline pts={spark} />
          </div>
        ) : null}
        <div style={{ display: "grid", gridTemplateColumns: `repeat(${Math.min(keys.length || 1, 3)}, 1fr)`, gap: 8 }}>
          {keys.map((name) => {
            const m = d.metrics[name];
            const meta = snap.ui.metrics[`${selected}.${name}`];
            const sev = m.severity || "ok";
            return (
              <div
                key={name}
                style={{
                  padding: 10,
                  position: "relative",
                  overflow: "hidden",
                  opacity: stale ? 0.55 : 1,
                  filter: stale ? "blur(1.2px)" : undefined,
                  border: `1px solid ${sev === "warn" ? "var(--warn)" : sev === "crit" ? "var(--crit)" : "var(--border)"}`,
                  borderRadius: 8,
                  background: "#fff",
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
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
