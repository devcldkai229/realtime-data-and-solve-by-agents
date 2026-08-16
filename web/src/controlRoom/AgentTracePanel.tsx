import EvidenceText, { type Claim } from "./EvidenceText";

export type TraceTurn = {
  type?: string;
  agent?: string;
  tool?: string;
  tools?: string[];
  model?: string;
  duration_s?: number;
  duration_ms?: number;
  tokens?: number;
  summary?: string;
  claims?: Claim[];
  task_plan?: { target_devices?: string[]; required_agents?: string[] };
  verdict?: string;
  rule?: string;
  explanation?: string;
  error?: string;
  id?: string;
  ref?: string;
  ts?: number;
  request_id?: string;
};

const META: Record<string, { color: string; label: string; icon: string }> = {
  AG0_SUPERVISOR: { color: "#16202B", label: "Supervisor Agent", icon: "🤵" },
  AG1_OBSERVER: { color: "#2563A8", label: "IoT Observation Agent", icon: "🔍" },
  AG2_MAINTENANCE: { color: "#12A150", label: "Maintenance Agent", icon: "🛠️" },
  AG3_SAFETY: { color: "#D64545", label: "Safety Agent", icon: "🛡️" },
  AG4_PRODUCTION: { color: "#E8A317", label: "Production Agent", icon: "📦" },
  AG5_ACTION: { color: "#D64545", label: "Action Agent", icon: "⚙️" },
  GUARDRAIL: { color: "#16202B", label: "Guardrail", icon: "⬛" },
};

function clock(ts?: number) {
  const d = ts ? new Date(ts * 1000) : new Date();
  return d.toLocaleTimeString();
}

function groupTurns(turns: TraceTurn[]) {
  const rows: TraceTurn[] = [];
  const toolsByAgent: Record<string, string[]> = {};
  for (const t of turns) {
    if (t.tool && (t.type === "agent.tool" || !t.summary)) {
      const a = t.agent || "agent";
      toolsByAgent[a] = [...(toolsByAgent[a] || []), t.tool];
      if (t.error === "TOOL_TIMEOUT" || t.tool === "list_work_orders") {
        rows.push({ ...t, tools: [t.tool] });
      }
      continue;
    }
    const a = t.agent || "";
    const extra = toolsByAgent[a] || [];
    rows.push({ ...t, tools: [...extra, ...(t.tools || [])].filter(Boolean) });
    toolsByAgent[a] = [];
  }
  return rows;
}

export default function AgentTracePanel({
  turns,
  claims,
  requestId,
  status,
  text,
  budget,
  conflicts,
  startedAt,
  onRef,
}: {
  turns: TraceTurn[];
  claims: Claim[];
  requestId?: string;
  status?: string;
  text?: string;
  budget?: { turns?: number; tokens?: number; elapsed_ms?: number };
  conflicts?: { between?: string[]; issue?: string; options?: { name?: string; action?: string }[] }[];
  startedAt?: number;
  onRef: (ref: string) => void;
}) {
  const scoped = (turns || []).filter((t) => {
    if (!requestId) return true;
    return String(t.request_id || "") === requestId;
  });
  const rows = groupTurns(scoped);
  const agents = new Set(rows.map((r) => r.agent).filter(Boolean));
  const elapsed = budget?.elapsed_ms != null ? budget.elapsed_ms / 1000 : startedAt ? Date.now() / 1000 - startedAt : 0;
  const allClaims = claims.length ? claims : rows.flatMap((r) => r.claims || []);

  return (
    <div className="cr-panel" style={{ padding: 10, height: "100%", minHeight: 0, overflow: "auto", fontSize: 12 }}>
      <div style={{ fontWeight: 600, fontSize: 13, marginBottom: 6 }}>Luồng suy nghĩ AI</div>
      {text ? (
        <div style={{ margin: "0 0 10px", borderLeft: "3px solid #2563a8", paddingLeft: 8 }}>
          <span className="cr-mono cr-muted">{clock(startedAt || rows[0]?.ts)}</span> 💻 User: “{text}”
        </div>
      ) : null}

      {rows.map((t, i) => {
        const meta = META[t.agent || ""] || { color: "#5a6b7c", label: t.agent || t.type || "event", icon: "•" };
        const isGr = t.agent === "GUARDRAIL" || t.type === "guardrail";
        const tools = [...new Set(t.tools || (t.tool ? [t.tool] : []))];
        return (
          <div key={i} style={{ marginBottom: 10, borderLeft: `3px solid ${meta.color}`, paddingLeft: 8 }}>
            <div>
              <span className="cr-mono cr-muted">{clock(t.ts)}</span> {meta.icon}{" "}
              <strong style={{ color: meta.color }}>{meta.label}</strong>
            </div>
            {isGr ? (
              <div>{t.explanation || t.summary || t.rule}</div>
            ) : t.summary ? (
              <div>
                <EvidenceText text={t.summary} claims={t.claims?.length ? t.claims : allClaims} onRef={onRef} />
              </div>
            ) : tools.length ? (
              <div className="cr-muted">Đã gọi tool: {tools.join(", ")}</div>
            ) : null}
          </div>
        );
      })}

      {(conflicts || []).map((c, i) => (
        <div key={i} style={{ background: "#fff6e0", border: "1px solid var(--warn)", borderRadius: 8, padding: 8, marginTop: 8 }}>
          <strong>Mâu thuẫn {c.between?.join(" vs ")}</strong>
          <div>{c.issue}</div>
        </div>
      ))}

      <div className="cr-mono cr-muted" style={{ marginTop: 8, borderTop: "1px solid var(--border)", paddingTop: 6 }}>
        {requestId || "—"} · {agents.size} agent · {elapsed.toFixed(1)}s
        {status ? ` · ${status}` : ""}
      </div>
    </div>
  );
}
