import type { CrossDevice } from "./snapshot";

export default function CrossDeviceCard({ items }: { items: CrossDevice[] }) {
  return (
    <div className="cr-panel" style={{ margin: "0 12px 12px", padding: 10 }}>
      <div style={{ fontWeight: 600, fontSize: 13, marginBottom: 8 }}>Chỉ số liên thiết bị</div>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 8 }}>
        {(items || []).map((x) => {
          const unavailable = x.status === "UNAVAILABLE" || x.value == null;
          const estimated = x.status === "ESTIMATED";
          return (
            <div key={x.id} title={x.tooltip || x.label}>
              <div className="cr-muted" style={{ fontSize: 11 }}>
                {x.label}
              </div>
              <div
                className="cr-mono"
                style={{
                  fontSize: unavailable ? 13 : 18,
                  fontWeight: 600,
                  color: unavailable ? "var(--stale)" : estimated ? "#6b7280" : x.warn ? "var(--warn)" : "var(--ink)",
                }}
              >
                {unavailable ? "— KHÔNG KHẢ DỤNG" : x.value}
                {!unavailable && x.unit ? (
                  <span style={{ fontSize: 11, marginLeft: 4, color: "var(--ink-2)" }}>{x.unit}</span>
                ) : null}
              </div>
              <div className="cr-muted" style={{ fontSize: 11 }}>
                {x.note || ""}
              </div>
              {estimated ? (
                <span
                  className="cr-mono"
                  style={{
                    fontSize: 10,
                    background: "#e8eaed",
                    color: "#5a6b7c",
                    borderRadius: 999,
                    padding: "1px 6px",
                  }}
                >
                  ESTIMATED
                </span>
              ) : null}
            </div>
          );
        })}
      </div>
    </div>
  );
}
