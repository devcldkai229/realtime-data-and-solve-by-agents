import { useEffect, useState } from "react";
import { postJson } from "../api";

type Option = {
  name?: string;
  action?: string;
  pros?: string[];
  cons?: string[];
  risk_level?: string;
};

type Plan = {
  device?: string;
  window?: string;
  content?: string;
  priority?: string;
  reason?: string;
};

export default function ApprovalPanel({
  visible,
  options,
  issue,
  incidentId,
  device,
  severity,
  expiresAt,
  plan,
  waiting,
  onDecide,
}: {
  visible: boolean;
  options: Option[];
  issue?: string;
  incidentId?: string;
  device?: string;
  severity?: string;
  expiresAt?: number;
  plan?: Plan | null;
  waiting?: boolean;
  onDecide: (
    decision: "APPROVED" | "REJECTED" | "DEFERRED",
    option?: Option,
    extra?: { reason?: string; window?: string },
  ) => void;
}) {
  const [picked, setPicked] = useState(0);
  const [left, setLeft] = useState(0);
  const [escalated, setEscalated] = useState(false);
  const [reason, setReason] = useState("Không dừng lúc 14:00 — thanh tra sở. Đổi sang 17:00 sau ca.");
  const [replanWindow, setReplanWindow] = useState("17:00–17:30 (sau ca)");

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
      <div className="cr-panel" style={{ padding: 10, height: "100%", minHeight: 0, overflow: "auto" }}>
        <div style={{ fontWeight: 600, fontSize: 13 }}>Phê duyệt hành động</div>
        <p className="cr-muted" style={{ fontSize: 12 }}>
          Chưa có kế hoạch chờ duyệt.
        </p>
      </div>
    );
  }

  const mm = Math.floor(left / 60);
  const ss = Math.floor(left % 60)
    .toString()
    .padStart(2, "0");
  const showOptions = options.length > 1;

  return (
    <div className="cr-panel" style={{ padding: 12, height: "100%", minHeight: 0, overflow: "auto", background: "#fff8ec" }}>
      <div style={{ fontWeight: 600, fontSize: 14, marginBottom: 8 }}>Phê duyệt hành động</div>
      {waiting ? (
        <div style={{ fontSize: 12, color: "var(--warn)", marginBottom: 8 }}>
          {showOptions
            ? "Hệ thống đóng băng. Chọn phương án A/B/C rồi phê duyệt. Chưa thực thi dừng máy / tạo phiếu."
            : "Hệ thống đang chờ quản lý ca. Chưa tạo work order."}
        </div>
      ) : null}
      <div style={{ fontSize: 13, lineHeight: 1.55, marginBottom: 10 }}>
        <div>
          <strong>Thiết bị:</strong> {plan?.device || device || "—"}
        </div>
        <div>
          <strong>Thời gian:</strong> {plan?.window || "—"}
        </div>
        <div>
          <strong>Nội dung:</strong> {plan?.content || issue || "—"}
        </div>
        <div>
          <strong>Mức độ ưu tiên:</strong> {plan?.priority || severity || "HIGH"}
          {plan?.reason ? ` — ${plan.reason}` : ""}
        </div>
      </div>
      {!showOptions ? (
      <div style={{ display: "grid", gap: 6, marginBottom: 10 }}>
        <label style={{ fontSize: 12 }}>
          Khung giờ mới (re-plan)
          <input
            value={replanWindow}
            onChange={(e) => setReplanWindow(e.target.value)}
            style={{ display: "block", width: "100%", marginTop: 4, padding: 6 }}
          />
        </label>
        <label style={{ fontSize: 12 }}>
          Lý do từ chối
          <textarea
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            rows={2}
            style={{ display: "block", width: "100%", marginTop: 4, padding: 6 }}
          />
        </label>
      </div>
      ) : (
        <p className="cr-muted" style={{ fontSize: 12, marginBottom: 8 }}>
          Chọn một phương án. Từ chối sẽ lập lại chỉ với thông gió (PA A), không đổi lịch bảo trì 17:00.
        </p>
      )}
      {showOptions ? (
        <div style={{ display: "grid", gridTemplateColumns: `repeat(${Math.min(options.length, 3)}, 1fr)`, gap: 8, marginBottom: 8 }}>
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
            </button>
          ))}
        </div>
      ) : null}
      <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
        <button
          type="button"
          disabled={escalated}
          onClick={() => onDecide("APPROVED", options[picked])}
          style={{
            background: "var(--ok)",
            color: "#fff",
            border: 0,
            borderRadius: 8,
            padding: "10px 16px",
            cursor: "pointer",
            fontWeight: 700,
          }}
        >
          ĐỒNG Ý PHÊ DUYỆT
        </button>
        <button
          type="button"
          onClick={() =>
            onDecide(
              "REJECTED",
              showOptions ? options[0] : undefined,
              showOptions
                ? { reason: "Từ chối dừng line; chỉ xét thông gió (PA A)" }
                : { reason, window: replanWindow },
            )
          }
          style={{
            background: "var(--crit)",
            color: "#fff",
            border: 0,
            borderRadius: 8,
            padding: "10px 16px",
            cursor: "pointer",
            fontWeight: 700,
          }}
        >
          TỪ CHỐI / ĐỔI PHƯƠNG ÁN
        </button>
        {expiresAt ? (
          <span className="cr-mono" style={{ marginLeft: "auto", alignSelf: "center", color: left < 30 ? "var(--crit)" : "var(--ink-2)" }}>
            {escalated ? "ĐÃ ESCALATE" : `Hết hạn: ${mm}:${ss}`}
          </span>
        ) : null}
      </div>
    </div>
  );
}
