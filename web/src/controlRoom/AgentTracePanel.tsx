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
};

const META: Record<string, { color: string; label: string; icon: string }> = {
  AG0_SUPERVISOR: { color: "#16202B", label: "AG-0 SUPERVISOR", icon: "⚫" },
  AG1_OBSERVER: { color: "#2563A8", label: "AG-1 OBSERVER", icon: "🔵" },
  AG2_MAINTENANCE: { color: "#12A150", label: "AG-2 MAINTENANCE", icon: "🟢" },
  AG3_SAFETY: { color: "#D64545", label: "AG-3 SAFETY", icon: "🔴" },
  AG4_PRODUCTION: { color: "#E8A317", label: "AG-4 PRODUCTION", icon: "🟠" },
  AG5_ACTION: { color: "#D64545", label: "AG-5 ACTION", icon: "🔴" },
  GUARDRAIL: { color: "#16202B", label: "GUARDRAIL (mã tất định)", icon: "⚫" },
};

function modelLabel(raw?: string) {
  if (!raw || raw === "heuristic") return "heuristic";
  if (raw.includes("openai") || raw.includes("gpt")) return raw.replace(/^openai\//, "");
  return raw;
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
  const rows = groupTurns(turns || []);
  const agents = new Set(rows.map((r) => r.agent).filter(Boolean));
  const elapsed = budget?.elapsed_ms != null ? budget.elapsed_ms / 1000 : startedAt ? (Date.now() / 1000 - startedAt) : 0;
  const allClaims = claims.length ? claims : rows.flatMap((r) => r.claims || []);

  return (
    <div className="cr-panel" style={{ padding: 10, height: "100%", overflow: "auto", fontSize: 12 }}>
      <div style={{ display: "flex", gap: 8, alignItems: "baseline", fontWeight: 600, fontSize: 13 }}>
        <span>⑷ Phối hợp đa tác nhân</span>
        <span className="cr-mono cr-muted" style={{ fontWeight: 500 }}>
          {requestId || "—"} · Người gõ · {elapsed.toFixed(1)}s · {agents.size} agent
        </span>
      </div>
      {text ? (
        <div className="cr-muted" style={{ margin: "6px 0 8px" }}>
          Yêu cầu: “{text}”
        </div>
      ) : null}

      {rows.map((t, i) => {
        const meta = META[t.agent || ""] || { color: "#5a6b7c", label: t.agent || t.type || "event", icon: "•" };
        const isGr = t.agent === "GUARDRAIL" || t.type === "guardrail";
        const dur = t.duration_s != null ? `${t.duration_s}s` : t.duration_ms != null ? `${t.duration_ms}ms` : "";
        const tools = [...new Set(t.tools || (t.tool ? [t.tool] : []))];
        const plan = t.task_plan;
        return (
          <div key={i} style={{ marginBottom: 10, borderLeft: `3px solid ${meta.color}`, paddingLeft: 8 }}>
            <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
              <span>{meta.icon}</span>
              <strong style={{ color: meta.color }}>{meta.label}</strong>
              {t.model ? (
                <span className="cr-mono" style={{ fontSize: 10, border: "1px solid var(--border)", borderRadius: 999, padding: "0 6px" }}>
                  {modelLabel(t.model)}
                </span>
              ) : null}
              <span className="cr-mono cr-muted" style={{ marginLeft: "auto" }}>
                {dur} {t.tokens ? `· ${t.tokens} tok` : ""}
              </span>
            </div>
            {plan?.target_devices?.length ? (
              <div className="cr-muted">
                → {plan.required_agents?.length || 0} nhiệm vụ · thiết bị: {plan.target_devices.join(", ")}
              </div>
            ) : null}
            {tools.length ? (
              <div style={{ display: "flex", flexWrap: "wrap", gap: 4, margin: "4px 0" }}>
                {tools.map((name) => (
                  <span
                    key={name}
                    className="cr-mono"
                    style={{
                      fontSize: 10,
                      background: "#eef4fb",
                      borderRadius: 999,
                      padding: "1px 7px",
                      outline: name === "list_work_orders" ? "1px solid var(--ok)" : undefined,
                    }}
                  >
                    🔧 {name}
                    {t.error === "TOOL_TIMEOUT" && t.tool === name ? " · TIMEOUT" : ""}
                  </span>
                ))}
              </div>
            ) : null}
            {isGr ? (
              <div>
                {(t.verdict || "").includes("ALLOW") || t.verdict === "ALLOW" ? "✅ APPROVE" : t.verdict} — {t.explanation || t.summary || t.rule}
              </div>
            ) : t.summary ? (
              <div>
                <EvidenceText text={t.summary} claims={t.claims?.length ? t.claims : allClaims} onRef={onRef} />
              </div>
            ) : null}
            {(t.claims || []).slice(0, 4).map((c, j) => (
              <div key={j} className="cr-muted">
                <EvidenceText text={c.statement || ""} claims={[c, ...allClaims]} onRef={onRef} />
              </div>
            ))}
          </div>
        );
      })}

      {(conflicts || []).map((c, i) => (
        <div key={i} style={{ background: "#fff6e0", border: "1px solid var(--warn)", borderRadius: 8, padding: 8, marginTop: 8 }}>
          <strong>⚠️ Mâu thuẫn {c.between?.join(" vs ")}</strong>
          <div>{c.issue}</div>
          <div style={{ display: "flex", gap: 8, marginTop: 6 }}>
            {(c.options || []).slice(0, 2).map((o) => (
              <div key={o.name} className="cr-panel" style={{ padding: 6, flex: 1 }}>
                {o.name}: {o.action}
              </div>
            ))}
          </div>
        </div>
      ))}

      <div className="cr-mono cr-muted" style={{ marginTop: 8, borderTop: "1px solid var(--border)", paddingTop: 6 }}>
        Ngân sách: {budget?.turns ?? 0}/12 lượt · {(((budget?.tokens || 0) / 1000).toFixed(1))}k/30k token · {elapsed.toFixed(1)}s/25s
        {status ? ` · ${status}` : ""}
      </div>
    </div>
  );
}
