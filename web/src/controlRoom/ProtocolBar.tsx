import type { Protocol } from "./snapshot";

export default function ProtocolBar({ protocols }: { protocols: Protocol[] }) {
  return (
    <div
      className="cr-panel"
      style={{
        display: "flex",
        alignItems: "center",
        gap: 20,
        padding: "0 16px",
        fontSize: 13,
      }}
    >
      {(protocols || []).map((p) => (
        <span key={p.id} className="cr-mono" style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <span
            style={{
              width: 8,
              height: 8,
              borderRadius: "50%",
              background: p.ok ? "var(--ok)" : "var(--crit)",
            }}
          />
          {p.label}
        </span>
      ))}
    </div>
  );
}
