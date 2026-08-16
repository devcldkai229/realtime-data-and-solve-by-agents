import { useEffect, useState } from "react";
import { getJson, postJson } from "../api";

type Incident = {
  id: string;
  entity_id: string;
  severity: string;
  engine?: string;
  actions?: { action_id: string; guardrail?: { verdict: string; rule: string } }[];
};

type Trace = {
  turns: {
    agent?: string;
    model?: string;
    tools?: string[];
    budget?: Record<string, number>;
    flags?: string[];
    detail?: string;
  }[];
  budget?: Record<string, number>;
  depth?: string;
};

type Evidence = { explanation?: string; refs?: string[]; rca_primary?: string };

export default function Intelligence() {
  const [incs, setIncs] = useState<Incident[]>([]);
  const [sel, setSel] = useState<string>("");
  const [trace, setTrace] = useState<Trace | null>(null);
  const [ev, setEv] = useState<Evidence | null>(null);

  useEffect(() => {
    getJson<Incident[]>("/incidents").then((rows) => {
      setIncs(rows);
      if (rows[0]) setSel(rows[0].id);
    });
  }, []);

  useEffect(() => {
    if (!sel) return;
    getJson<Trace>(`/incidents/${sel}/agent-trace`).then(setTrace);
  }, [sel]);

  const loadWhy = async () => {
    if (!sel) return;
    setEv(await getJson<Evidence>(`/incidents/${sel}/evidence`));
  };

  const act = async (id: string, kind: "approve" | "reject") => {
    await postJson(`/actions/${id}/${kind}`);
  };

  const b = trace?.budget || {};
  const inc = incs.find((i) => i.id === sel);

  return (
    <div className="page">
      <h1>Intelligence</h1>
      <div className="grid">
        <div className="panel">
          <h2>Incidents</h2>
          <ul>
            {incs.map((i) => (
              <li key={i.id}>
                <button className={i.id === sel ? "" : "ghost"} onClick={() => setSel(i.id)}>
                  {i.id} · {i.severity} · {i.entity_id}
                </button>
              </li>
            ))}
          </ul>
          <h2>Action cards</h2>
          {(inc?.actions || []).map((a) => (
            <div key={a.action_id} className="card">
              <div>{a.action_id}</div>
              <div className="muted">
                {a.guardrail?.verdict} {a.guardrail?.rule}
              </div>
              <button onClick={loadWhy}>Vì sao?</button>
              <button onClick={() => act(a.action_id, "approve")}>APPROVE</button>
              <button className="ghost" onClick={() => act(a.action_id, "reject")}>
                REJECT
              </button>
            </div>
          ))}
          {ev && (
            <p className="muted">
              {ev.rca_primary}: {ev.explanation} refs={(ev.refs || []).join(", ")}
            </p>
          )}
        </div>
        <div className="panel">
          <h2>
            {sel} · Agent Trace · {trace?.depth || "—"}
          </h2>
          <div className="trace">
            {(trace?.turns || []).map((t, i) => (
              <div key={i}>
                {t.agent} {t.model ? `· ${t.model}` : ""} {t.detail || ""}
                {t.tools?.length ? `\n  tools: ${t.tools.join(" · ")}` : ""}
                {t.flags?.length ? `\n  flags: ${t.flags.join(",")}` : ""}
              </div>
            ))}
            {"\n"}Ngân sách: {b.turns ?? "—"}/{b.max_turns ?? 6} lượt · {b.tokens ?? "—"}/{b.max_tokens ?? 15000} token
          </div>
        </div>
      </div>
    </div>
  );
}
