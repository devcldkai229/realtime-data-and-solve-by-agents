import { useState } from "react";
import { getJson } from "../api";
import EvidenceText from "./EvidenceText";

type Action = Record<string, unknown>;
type ChecklistItem = { step?: string; text?: string; expected?: string; source?: string };

function verBadge(v: { status?: string; checked_fields?: number; mismatches?: { field?: string }[] } | undefined) {
  if (!v?.status) return null;
  if (v.status === "VERIFIED") {
    const n = v.checked_fields || 5;
    return <span style={{ color: "var(--ok)" }}>VERIFIED ({n}/{n} trường)</span>;
  }
  if (v.status === "MISMATCH") {
    const fields = (v.mismatches || []).map((m) => m.field).filter(Boolean).join(", ");
    return <span style={{ color: "var(--warn)" }}>MISMATCH {fields ? `(${fields})` : ""}</span>;
  }
  return <span style={{ color: "var(--crit)" }}>NOT_FOUND</span>;
}

function asChecklist(raw: unknown): ChecklistItem[] {
  if (!Array.isArray(raw)) return [];
  return raw.map((x) => (typeof x === "string" ? { text: x } : (x as ChecklistItem)));
}

function WorkOrderCard({
  a,
  plan,
  onRef,
}: {
  a: Action;
  plan?: Record<string, unknown> | null;
  onRef: (ref: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [fetched, setFetched] = useState<Record<string, unknown> | null>(null);
  const [loading, setLoading] = useState(false);
  const typ = String(a.type || a.kind || "");
  const isInc = typ.includes("INCIDENT") || Boolean(a.incident);
  const isReport = typ.includes("REPORT") || String(a.id || "").startsWith("RPT");
  const wo = {
    ...((a.wo as Record<string, unknown>) || {}),
    ...((a.report as Record<string, unknown>) || {}),
    ...((a.plan as Record<string, unknown>) || {}),
    ...(plan || {}),
  };
  const id = String(a.id || wo.id || a.incident_id || "—");
  const device = String(a.device || wo.device_code || wo.device || "");
  const pri = String(wo.priority || a.severity || (isInc ? "CRITICAL" : "HIGH"));
  const ver = a.verification as { status?: string; checked_fields?: number; mismatches?: { field?: string }[] } | undefined;
  const title = String(wo.title || a.note || (isReport ? "Báo cáo quyết định" : isInc ? "Cần phê duyệt an toàn" : "Work order"));
  const status = String(wo.status || a.status || "OPEN");
  const evidence = (wo.evidence as string[]) || [];
  const body = { ...wo, ...(fetched || {}) };
  const content = String(body.description || body.content || wo.content || "");
  const windowLabel = String(body.window || wo.window || "");
  const checklist = asChecklist(body.checklist);
  const parts = (body.required_parts as unknown[]) || [];
  const duration = body.estimated_duration_min;
  const isWo = id.startsWith("WO") || typ.includes("WORK_ORDER");
  const canDetail = isWo || isReport;

  const toggle = async () => {
    const next = !open;
    setOpen(next);
    if (!next || fetched) return;
    if (checklist.length) return;
    if (!canDetail || id === "—") return;
    setLoading(true);
    try {
      const ref = isReport ? `api:${id}` : `wo:${id}`;
      const ev = await getJson<{ payload?: Record<string, unknown> }>(`/evidence/${encodeURIComponent(ref)}`);
      if (ev?.payload && typeof ev.payload === "object") setFetched(ev.payload);
    } catch {
      setFetched(null);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="cr-panel" style={{ padding: 8, marginBottom: 8 }}>
      <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
        <strong>{isReport ? "Báo cáo quyết định" : isInc ? "An toàn" : "Bảo trì cơ khí"}</strong>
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
      {content && !open ? (
        <div style={{ fontSize: 12, marginTop: 4 }}>{content}</div>
      ) : a.note && !open ? (
        <div style={{ fontSize: 12 }}>
          <EvidenceText text={String(a.note)} onRef={onRef} />
        </div>
      ) : null}
      <div className="cr-mono" style={{ fontSize: 11, marginTop: 6, display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
        <span>
          {id} · {device} · {status}
        </span>
        {status.includes("PENDING") || status.includes("APPROVAL") ? (
          <span style={{ color: "var(--warn)" }}>Chờ phê duyệt</span>
        ) : (
          verBadge(ver)
        )}
      </div>
      {canDetail ? (
        <button
          type="button"
          onClick={() => void toggle()}
          style={{
            marginTop: 8,
            border: "1px solid var(--primary)",
            background: "var(--primary)",
            color: "#fff",
            borderRadius: 8,
            padding: "6px 12px",
            cursor: "pointer",
            fontWeight: 600,
            fontSize: 12,
          }}
        >
          {open ? "Thu gọn" : "Xem chi tiết"}
        </button>
      ) : null}
      {open ? (
        <div style={{ marginTop: 10, fontSize: 13, lineHeight: 1.5 }}>
          {loading ? <div className="cr-muted">Đang tải phiếu…</div> : null}
          <div>
            <strong>Thiết bị:</strong> {String(body.device_code || device || "—")}
          </div>
          <div>
            <strong>Thời gian:</strong> {windowLabel || "—"}
          </div>
          <div>
            <strong>Nội dung cần làm:</strong> {content || String(body.body || "—")}
          </div>
          {isReport && a.option ? (
            <div>
              <strong>Phương án đã chọn:</strong> {String(a.option)}
            </div>
          ) : null}
          {duration != null ? (
            <div>
              <strong>Thời lượng ước tính:</strong> {String(duration)} phút
            </div>
          ) : null}
          {parts.length ? (
            <div>
              <strong>Phụ tùng:</strong> {parts.map((p) => (typeof p === "string" ? p : JSON.stringify(p))).join(", ")}
            </div>
          ) : null}
          <div style={{ marginTop: 8, fontWeight: 600 }}>Checklist</div>
          {checklist.length ? (
            <ol style={{ margin: "4px 0 0", paddingLeft: 18 }}>
              {checklist.map((c, i) => (
                <li key={i} style={{ marginBottom: 6 }}>
                  <div>{c.step || c.text}</div>
                  {c.text && c.step ? <div className="cr-muted">{c.text}</div> : null}
                  {c.expected ? (
                    <div className="cr-muted" style={{ fontSize: 12 }}>
                      Kỳ vọng: {c.expected}
                    </div>
                  ) : null}
                </li>
              ))}
            </ol>
          ) : (
            <p className="cr-muted" style={{ fontSize: 12 }}>
              Chưa có checklist trên phiếu.
            </p>
          )}
          {evidence.length ? (
            <div className="cr-muted" style={{ fontSize: 11, marginTop: 8 }}>
              Evidence:{" "}
              {evidence.slice(0, 5).map((ref) => (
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
                  {ref}{" "}
                </a>
              ))}
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

export default function WorkOrderPanel({
  actions,
  plan,
  onRef,
}: {
  actions: Action[];
  plan?: Record<string, unknown> | null;
  onRef: (ref: string) => void;
}) {
  const list = (actions || []).filter((a) => !String(a.type || a.kind || "").includes("APPROVAL"));
  const seen = new Set<string>();
  const uniq = list.filter((a) => {
    const id = String(a.id || (a.wo as { id?: string } | undefined)?.id || "");
    if (!id) return true;
    if (seen.has(id)) return false;
    seen.add(id);
    return true;
  });
  return (
    <div className="cr-panel" style={{ padding: 10 }}>
      <div style={{ fontWeight: 600, fontSize: 13, marginBottom: 8, flex: "0 0 auto" }}>⑹ Công việc & sự cố</div>
      <div className="cr-scroll-body">
        {!uniq.length ? (
          <p className="cr-muted" style={{ fontSize: 12 }}>
            Chưa có lệnh.
          </p>
        ) : (
          uniq.map((a, i) => <WorkOrderCard key={String(a.id || i)} a={a} plan={plan} onRef={onRef} />)
        )}
      </div>
    </div>
  );
}
