import type { FactoryDevice } from "../useFactoryWs";

function tone(level?: string) {
  if (level === "FRESH") return "fresh";
  if (level === "AGING") return "aging";
  if (level === "STALE") return "stale";
  return "offline";
}

export default function DeviceTiles({
  devices,
  highlight,
}: {
  devices: FactoryDevice[];
  highlight: string[];
}) {
  const hi = new Set(highlight);
  return (
    <div className="cards">
      {devices.map((d) => {
        const related = highlight.length > 0 && hi.has(d.code);
        const dim = highlight.length > 0 && !hi.has(d.code);
        const metrics = Object.entries(d.metrics || {});
        return (
          <div
            key={d.code}
            className={`card ${tone(d.freshness?.level)} ${related ? "highlight" : ""} ${dim ? "dim" : ""}`}
          >
            <div className="muted">
              {d.code} · {d.name_vi || d.type}
            </div>
            <strong>{d.freshness?.level || "OFFLINE"}</strong>
            <div className="muted">{d.freshness?.age_s != null ? `${Number(d.freshness.age_s).toFixed(1)}s` : "—"}</div>
            {metrics.slice(0, 3).map(([k, v]) => (
              <div key={k} className="muted">
                {k}: {Number(v).toFixed(2)}
              </div>
            ))}
          </div>
        );
      })}
    </div>
  );
}
