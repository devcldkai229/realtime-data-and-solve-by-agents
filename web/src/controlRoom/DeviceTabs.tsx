import type { Snapshot } from "./snapshot";

export default function DeviceTabs({
  snap,
  selected,
  onSelect,
}: {
  snap: Snapshot;
  selected: string;
  onSelect: (id: string) => void;
}) {
  const order = (snap.ui.layout || []).map((n) => n.id);
  const targets = snap.active_request?.status === "RUNNING" ? snap.active_request?.target_devices || [] : [];
  return (
    <div style={{ display: "flex", gap: 6, flexWrap: "wrap", padding: "0 8px 8px" }}>
      {order.map((id) => {
        const d = snap.devices[id];
        const on = selected === id;
        const hl = targets.includes(id);
        const lv = d?.freshness?.level || "OFFLINE";
        const age = d?.freshness?.age_s;
        return (
          <button
            key={id}
            type="button"
            onClick={() => onSelect(id)}
            className="cr-mono"
            style={{
              border: `1px solid ${on ? "var(--primary)" : "var(--border)"}`,
              background: on ? "#eef4fb" : "#fff",
              color: "var(--ink)",
              borderRadius: 8,
              padding: "6px 10px",
              cursor: "pointer",
              fontSize: 12,
              fontWeight: on ? 700 : 500,
              boxShadow: hl || on ? "0 0 0 1px var(--primary)" : undefined,
              opacity: 1,
              whiteSpace: "nowrap",
            }}
          >
            <span
              style={{
                display: "inline-block",
                width: 7,
                height: 7,
                borderRadius: "50%",
                marginRight: 6,
                background: lv === "FRESH" ? "var(--ok)" : lv === "AGING" ? "var(--warn)" : "var(--stale)",
              }}
            />
            {id} {age != null ? `${Number(age).toFixed(1)}s` : ""}
          </button>
        );
      })}
    </div>
  );
}
