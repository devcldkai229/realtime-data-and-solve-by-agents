import { useEffect, useState } from "react";
import { postJson } from "../api";

type Option = {
  name?: string;
  action?: string;
  pros?: string[];
  cons?: string[];
  risk_level?: string;
};

export default function ApprovalPanel({
  visible,
  options,
  issue,
  incidentId,
  device,
  severity,
  expiresAt,
  onDecide,
}: {
  visible: boolean;
  options: Option[];
  issue?: string;
  incidentId?: string;
  device?: string;
  severity?: string;
  expiresAt?: number;
  onDecide: (decision: "APPROVED" | "REJECTED" | "DEFERRED", option?: Option) => void;
}) {
  const [picked, setPicked] = useState(1);
  const [left, setLeft] = useState(0);
  const [escalated, setEscalated] = useState(false);

  useEffect(() => {
    if (!visible || !expiresAt) return;
    const tick = () => setLeft(Math.max(0, expiresAt - Date.now() / 1000));
    tick();
    const id = window.setInterval(tick, 250);
    return () => window.clearInterval(id);
  }, [visible, expiresAt]);

  useEffect(() => {
    if (!visible || !expiresAt || escalated) return;
    if (Date.now() / 1000 < expiresAt) return;
    setEscalated(true);
    postJson("/demo/escalate", { id: incidentId, reason: "expired" }).catch(() => undefined);
  }, [left, visible, expiresAt, escalated, incidentId]);

  if (!visible) {
    return (
      <div className="cr-panel" style={{ padding: 10, height: "100%" }}>
        <div style={{ fontWeight: 600, fontSize: 13 }}>⑸ Phê duyệt</div>
        <p className="cr-muted" style={{ fontSize: 12 }}>
          Không cần phê duyệt (guardrail ALLOW).
        </p>
      </div>
    );
  }

  const mm = Math.floor(left / 60);
  const ss = Math.floor(left % 60)
    .toString()
    .padStart(2, "0");

  return (
    <div className="cr-panel" style={{ padding: 10, height: "100%", overflow: "auto", background: "#fff8ec" }}>
      <div style={{ display: "flex", justifyContent: "space-between", fontWeight: 600, fontSize: 13 }}>
        <span>⚠️ Cần quản lý ca phê duyệt</span>
        <span className="cr-mono">
          {incidentId || "INC"} · {device} · {severity || "CRITICAL"}
        </span>
      </div>
      {issue ? <div style={{ margin: "6px 0", fontSize: 12 }}>{issue}</div> : null}
      <div style={{ display: "grid", gridTemplateColumns: `repeat(${Math.min(options.length || 1, 3)}, 1fr)`, gap: 8 }}>
        {options.map((o, i) => (
          <button
            key={o.name || i}
            type="button"
            onClick={() => setPicked(i)}
            className="cr-panel"
            style={{
              padding: 8,
              textAlign: "left",
              cursor: "pointer",
              border: picked === i ? "2px solid var(--primary)" : "1px solid var(--border)",
              background: "#fff",
            }}
          >
            <strong>Phương án {String.fromCharCode(65 + i)}</strong>
            <div style={{ fontSize: 12 }}>{o.action || o.name}</div>
            <div style={{ color: "var(--ok)", fontSize: 11 }}>✅ {(o.pros || [])[0] || o.risk_level}</div>
            <div style={{ color: "var(--crit)", fontSize: 11 }}>❌ {(o.cons || [])[0] || ""}</div>
            {(o.pros || []).slice(1).map((p) => (
              <div key={p} className="cr-muted" style={{ fontSize: 11 }}>
                {p}
              </div>
            ))}
            {(o.cons || []).slice(1).map((p) => (
              <div key={p} className="cr-muted" style={{ fontSize: 11 }}>
                {p}
              </div>
            ))}
          </button>
        ))}
      </div>
      <div style={{ marginTop: 8, display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
        <button
          type="button"
          disabled={escalated}
          onClick={() => onDecide("APPROVED", options[picked])}
          style={{ background: "var(--ok)", color: "#fff", border: 0, borderRadius: 8, padding: "6px 12px", cursor: "pointer" }}
        >
          PHÊ DUYỆT PHƯƠNG ÁN {String.fromCharCode(65 + picked)}
        </button>
        <button
          type="button"
          onClick={() => onDecide("REJECTED")}
          style={{ background: "var(--crit)", color: "#fff", border: 0, borderRadius: 8, padding: "6px 12px", cursor: "pointer" }}
        >
          TỪ CHỐI TẤT CẢ
        </button>
        <button
          type="button"
          onClick={() => onDecide("DEFERRED")}
          style={{
            background: "#fff",
            border: "1px solid var(--border)",
            borderRadius: 8,
            padding: "6px 12px",
            cursor: "pointer",
          }}
        >
          HOÃN 5 PHÚT
        </button>
        <span className="cr-mono" style={{ marginLeft: "auto", color: left < 30 ? "var(--crit)" : "var(--ink-2)" }}>
          {escalated ? "ĐÃ ESCALATE" : `Hết hạn sau: ${mm}:${ss}`}
        </span>
      </div>
    </div>
  );
}
