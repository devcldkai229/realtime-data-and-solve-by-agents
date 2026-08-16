function toEpochMs(ts?: number) {
  if (!ts || !Number.isFinite(ts) || ts <= 0) return 0;
  if (ts > 1e14) return ts / 1000;
  if (ts > 1e11) return ts;
  return ts * 1000;
}

function fmtTs(ts?: number) {
  const ms = toEpochMs(ts);
  if (!ms) return "—";
  const d = new Date(ms);
  return d.toLocaleString("vi-VN") + "." + String(d.getMilliseconds()).padStart(3, "0");
}

function fmtClock(ts?: number) {
  const ms = toEpochMs(ts);
  if (!ms) return "—";
  const d = new Date(ms);
  return d.toLocaleTimeString("vi-VN", { hour12: false }) + "." + String(d.getMilliseconds()).padStart(3, "0");
}

export default function EvidenceModal({
  data,
  onClose,
}: {
  data: Record<string, unknown> | null;
  onClose: () => void;
}) {
  if (!data) return null;
  const value = data.value;
  const unit = data.unit ? ` ${data.unit}` : "";
  const flags = (data.quality_flags as unknown[]) || [];
  return (
    <div
      onClick={onClose}
      style={{
        position: "fixed",
        inset: 0,
        background: "rgba(22,32,43,0.35)",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        zIndex: 40,
      }}
    >
      <div className="cr-panel" onClick={(e) => e.stopPropagation()} style={{ width: 680, maxHeight: "75vh", overflow: "auto", padding: 16 }}>
        <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 8 }}>
          <strong>🔍 Nguồn dữ liệu</strong>
          <button
            type="button"
            onClick={onClose}
            style={{ border: "1px solid var(--border)", background: "#fff", color: "var(--ink)", borderRadius: 8, cursor: "pointer" }}
          >
            Đóng
          </button>
        </div>
        <table style={{ width: "100%", fontSize: 13, borderCollapse: "collapse" }}>
          <tbody>
            <tr>
              <td className="cr-muted">Tham chiếu</td>
              <td className="cr-mono">{String(data.ref || "")}</td>
            </tr>
            <tr>
              <td className="cr-muted">Thiết bị</td>
              <td>
                {String(data.device_code || "")} · Đại lượng: {String(data.metric || "")}
              </td>
            </tr>
            <tr>
              <td className="cr-muted">Giá trị</td>
              <td className="cr-mono">
                {value != null ? `${value}${unit}` : "—"}
              </td>
            </tr>
            <tr>
              <td className="cr-muted">Thời điểm</td>
              <td>{fmtTs(Number(data.event_time || data.timestamp || 0))} (event_time)</td>
            </tr>
            <tr>
              <td className="cr-muted">Nhận lúc</td>
              <td>
                {fmtClock(Number(data.ingest_ts || 0))}
                {data.lag_ms != null ? ` (trễ ${String(data.lag_ms)}ms)` : ""}
              </td>
            </tr>
            <tr>
              <td className="cr-muted">MQTT topic</td>
              <td className="cr-mono">{String(data.topic || "")}</td>
            </tr>
            <tr>
              <td className="cr-muted">Chất lượng</td>
              <td>{data.quality_ok !== false && !flags.length ? "✅ hợp lệ · không có cờ cảnh báo" : `⚠️ ${JSON.stringify(flags)}`}</td>
            </tr>
          </tbody>
        </table>
        <div className="cr-muted" style={{ marginTop: 10, marginBottom: 4 }}>
          Payload gốc (JSON)
        </div>
        <pre className="cr-mono" style={{ fontSize: 12, whiteSpace: "pre-wrap", margin: 0, background: "#f5f7fa", padding: 8, borderRadius: 8 }}>
          {JSON.stringify(data.payload || data, null, 2)}
        </pre>
      </div>
    </div>
  );
}
