type Claim = { statement?: string; evidence?: { ref?: string; value?: number } };
type Turn = { agent?: string; tool?: string; model?: string; detail?: string; out?: { claims?: Claim[] } };

export default function AgentTrace({
  turns,
  claims,
  onRef,
}: {
  turns: Turn[];
  claims: Claim[];
  onRef: (ref: string) => void;
}) {
  const rows = claims.length
    ? claims
    : turns.flatMap((t) => (t.out?.claims || []).map((c) => ({ ...c, agent: t.agent })));
  return (
    <div className="trace">
      {(turns || []).slice(-12).map((t, i) => (
        <div key={i}>
          {t.agent || "agent"} {t.tool ? `· ${t.tool}` : ""} {t.model ? `· ${t.model}` : ""} {t.detail || ""}
        </div>
      ))}
      <h3>Claims</h3>
      {rows.map((c, i) => {
        const ref = c.evidence?.ref;
        const val = c.evidence?.value;
        return (
          <div key={i}>
            {c.statement}{" "}
            {ref ? (
              <a
                href={`#evidence/${encodeURIComponent(ref)}`}
                onClick={(e) => {
                  e.preventDefault();
                  onRef(ref);
                }}
              >
                {val != null ? String(val) : ref}
              </a>
            ) : null}
          </div>
        );
      })}
    </div>
  );
}
