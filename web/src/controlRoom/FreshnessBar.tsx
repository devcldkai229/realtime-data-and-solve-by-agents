import type { Snapshot } from "./snapshot";

const ORDER = ["MOTOR_01", "LINE_01", "CONVEYOR_01", "PRESS_01", "GAS_01", "PROBE_01"];

function dot(level: string) {
  if (level === "FRESH") return "var(--ok)";
  if (level === "AGING") return "var(--warn)";
  if (level === "STALE") return "var(--crit)";
  return "var(--stale)";
}

export default function FreshnessBar({ snap }: { snap: Snapshot }) {
  const codes = ORDER.filter((c) => snap.devices[c]).concat(Object.keys(snap.devices).filter((c) => !ORDER.includes(c)));
  return (
    <div
      className="cr-panel"
      style={{
        display: "grid",
        gridTemplateColumns: "repeat(6, 1fr)",
        gap: 8,
        padding: "6px 12px",
        alignItems: "center",
        fontSize: 12,
      }}
    >
      {codes.map((code) => {
        const d = snap.devices[code];
        const lv = d?.freshness?.level || "OFFLINE";
        const age = d?.freshness?.age_s;
        const stale = lv === "STALE" || lv === "OFFLINE" || Boolean(d?.killed);
        return (
          <div key={code} className="cr-mono" style={{ display: "flex", alignItems: "center", gap: 6, minWidth: 0 }}>
            <span style={{ width: 8, height: 8, borderRadius: "50%", background: dot(lv), flexShrink: 0 }} />
            <span style={{ fontWeight: 600 }}>{code}</span>
            <span style={{ color: dot(lv) }}>{d?.killed ? "KILLED" : lv}</span>
            <span className="cr-muted">{age != null ? `${Number(age).toFixed(1)}s` : "—"}</span>
            {stale ? (
              <span style={{ color: "var(--crit)", fontSize: 10 }} title="Không dùng cho quyết định tự động">
                Không dùng cho quyết định tự động
              </span>
            ) : null}
          </div>
        );
      })}
    </div>
  );
}
