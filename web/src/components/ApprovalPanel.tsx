type Option = { name?: string; action?: string; pros?: string[]; cons?: string[]; risk_level?: string };

export default function ApprovalPanel({
  options,
  onDecide,
}: {
  options: Option[];
  onDecide: (decision: "APPROVED" | "REJECTED" | "DEFERRED") => void;
}) {
  if (!options.length) {
    return <p className="muted">Không có yêu cầu phê duyệt.</p>;
  }
  return (
    <div>
      <div className="cards">
        {options.map((o) => (
          <div key={o.name || o.action} className="card">
            <strong>{o.name}</strong>
            <div>{o.action}</div>
            <div className="muted">Rủi ro: {o.risk_level}</div>
            <div className="muted">Được: {(o.pros || []).join("; ")}</div>
            <div className="muted">Mất: {(o.cons || []).join("; ")}</div>
          </div>
        ))}
      </div>
      <div style={{ marginTop: "0.6rem" }}>
        <button onClick={() => onDecide("APPROVED")}>PHÊ DUYỆT</button>
        <button className="ghost" onClick={() => onDecide("REJECTED")}>
          TỪ CHỐI
        </button>
        <button className="ghost" onClick={() => onDecide("DEFERRED")}>
          HOÃN
        </button>
      </div>
    </div>
  );
}
