import EvidenceText from "./EvidenceText";

type Action = Record<string, unknown>;

function verBadge(v: { status?: string; checked_fields?: number; mismatches?: { field?: string }[] } | undefined) {
  if (!v?.status) return null;
  if (v.status === "VERIFIED") {
    const n = v.checked_fields || 5;
    return <span style={{ color: "var(--ok)" }}>✅ VERIFIED ({n}/{n} trường)</span>;
  }
  if (v.status === "MISMATCH") {
    const fields = (v.mismatches || []).map((m) => m.field).filter(Boolean).join(", ");
    return <span style={{ color: "var(--warn)" }}>⚠️ MISMATCH {fields ? `(${fields})` : ""}</span>;
  }
  return <span style={{ color: "var(--crit)" }}>❌ NOT_FOUND</span>;
}

export default function WorkOrderPanel({ actions, onRef }: { actions: Action[]; onRef: (ref: string) => void }) {
  const list = actions || [];
  return (
    <div className="cr-panel" style={{ padding: 10, height: "100%", overflow: "auto" }}>
      <div style={{ fontWeight: 600, fontSize: 13, marginBottom: 8 }}>⑹ Công việc & sự cố</div>
      {!list.length ? (
        <p className="cr-muted" style={{ fontSize: 12 }}>
          Chưa có lệnh.
        </p>
      ) : (
        list.map((a, i) => {
          const typ = String(a.type || a.kind || "");
          const isInc = typ.includes("APPROVAL") || typ.includes("INCIDENT") || Boolean(a.incident);
          const wo = (a.wo as Record<string, unknown>) || a;
          const id = String(a.id || wo.id || a.incident_id || "—");
          const device = String(a.device || wo.device_code || "");
          const pri = String(wo.priority || a.severity || (isInc ? "CRITICAL" : "HIGH"));
          const ver = a.verification as { status?: string; checked_fields?: number; mismatches?: { field?: string }[] } | undefined;
          const title = String(wo.title || a.note || (isInc ? "Cần phê duyệt an toàn" : "Work order"));
          const status = String(a.status || wo.status || "OPEN");
          const evidence = (wo.evidence as string[]) || [];
          return (
            <div key={i} className="cr-panel" style={{ padding: 8, marginBottom: 8 }}>
              <div style={{ display: "flex", justifyContent: "space-between" }}>
                <strong>{isInc ? "⚠️ An toàn" : "🔧 Bảo trì cơ khí"}</strong>
                <span
                  className="cr-mono"
                  style={{
                    fontSize: 11,
                    background: pri === "CRITICAL" ? "#fde8e8" : "#fff4d6",
                    color: pri === "CRITICAL" ? "var(--crit)" : "var(--warn)",
                    borderRadius: 999,
                    padding: "1px 8px",
                  }}
                >
                  {pri}
                </span>
              </div>
              <div className="cr-mono" style={{ fontSize: 12, marginTop: 4 }}>
                {id} · {title}
              </div>
              {evidence.length ? (
                <div className="cr-muted" style={{ fontSize: 11 }}>
                  Evidence:{" "}
                  {evidence.slice(0, 3).map((ref) => (
                    <a
                      key={ref}
                      href={`#ev/${encodeURIComponent(ref)}`}
                      className="evidence-link"
                      data-ref={ref}
                      onClick={(e) => {
                        e.preventDefault();
                        onRef(ref);
                      }}
                    >
                      {ref}
                    </a>
                  ))}
                </div>
              ) : a.note ? (
                <div style={{ fontSize: 12 }}>
                  <EvidenceText text={String(a.note)} onRef={onRef} />
                </div>
              ) : null}
              <div className="cr-mono" style={{ fontSize: 11, marginTop: 6, display: "flex", justifyContent: "space-between" }}>
                <span>
                  &gt;_ {id} · {device} · {status}
                </span>
                {status.includes("PENDING") || status.includes("APPROVAL") ? (
                  <span style={{ color: "var(--warn)" }}>⏳ Chờ phê duyệt</span>
                ) : (
                  verBadge(ver)
                )}
              </div>
            </div>
          );
        })
      )}
    </div>
  );
}
