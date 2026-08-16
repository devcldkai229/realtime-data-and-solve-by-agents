import type { Snapshot } from "./snapshot";

const ICONS: Record<string, string> = {
  motor: "M",
  electrical_line: "L",
  conveyor: "C",
  press: "P",
  gas_sensor: "G",
  temperature_probe: "T",
};

function staleColor(level: string, sev?: string) {
  if (level === "STALE" || level === "OFFLINE" || sev === "stale" || sev === "offline") return "stale";
  return String(sev || "ok");
}

function sevColor(sev: string) {
  if (sev === "crit") return "var(--crit)";
  if (sev === "warn") return "var(--warn)";
  if (sev === "stale" || sev === "offline") return "var(--stale)";
  return "var(--ok)";
}

export default function LineDiagram({
  snap,
  selected,
  onSelect,
}: {
  snap: Snapshot;
  selected: string;
  onSelect: (id: string) => void;
}) {
  const layout = snap.ui.layout || [];
  const edges = snap.ui.edges || [];
  const byId = Object.fromEntries(layout.map((n) => [n.id, n]));
  const targets = snap.active_request?.target_devices || [];
  const focusing = targets.length > 0 && snap.active_request?.status === "RUNNING";

  return (
    <svg viewBox="0 0 900 200" width="100%" height="160" role="img" aria-label={snap.ui.line_name}>
      <defs>
        <pattern id="cr-hatch" width="6" height="6" patternUnits="userSpaceOnUse">
          <path d="M0 6 L6 0" stroke="#8b95a1" strokeWidth="1" />
        </pattern>
      </defs>
      {edges.map(([a, b]) => {
        const na = byId[a];
        const nb = byId[b];
        if (!na || !nb) return null;
        const da = snap.devices[a];
        const db = snap.devices[b];
        const staleEdge = ["STALE", "OFFLINE", "AGING"].includes(da?.freshness?.level || "") || ["STALE", "OFFLINE"].includes(db?.freshness?.level || "");
        return (
          <line
            key={`${a}-${b}`}
            className={staleEdge ? "cr-edge" : "cr-edge flow"}
            x1={na.x + 70}
            y1={na.y + 28}
            x2={nb.x}
            y2={nb.y + 28}
            stroke={staleEdge ? "#8b95a1" : "#2563a8"}
            strokeWidth={2}
            opacity={focusing && !targets.includes(a) && !targets.includes(b) ? 0.35 : 1}
          />
        );
      })}
      {layout.map((n) => {
        const d = snap.devices[n.id];
        const lv = d?.freshness?.level || "";
        const sev = staleColor(lv, d?.severity);
        const hl = focusing && targets.includes(n.id);
        const dim = focusing && !targets.includes(n.id);
        const age = d?.freshness?.age_s;
        const staleNode = lv === "STALE" || lv === "OFFLINE" || ["stale", "offline"].includes(String(d?.severity)) || Boolean(d?.killed);
        return (
          <g
            key={n.id}
            className={hl ? "cr-node hl" : "cr-node"}
            transform={`translate(${n.x},${n.y})`}
            opacity={dim ? 0.45 : 1}
            style={{ cursor: "pointer" }}
            onClick={() => onSelect(n.id)}
          >
            <title>
              {n.id} · {d?.name_vi || ""} · {d?.freshness?.level || ""}
              {age != null ? ` · ${Number(age).toFixed(1)}s` : ""}
            </title>
            <rect
              width={selected === n.id ? 168 : 140}
              height={selected === n.id ? 64 : 56}
              rx={10}
              fill={staleNode ? "url(#cr-hatch)" : "#fff"}
              stroke={selected === n.id ? "#2563a8" : sevColor(sev)}
              strokeWidth={selected === n.id ? 3 : 1.5}
            />
            <circle cx={16} cy={16} r={10} fill={sevColor(sev)} />
            <text x={16} y={20} textAnchor="middle" fill="#fff" fontSize={10} fontFamily="JetBrains Mono, monospace">
              {ICONS[d?.type || ""] || n.id.slice(0, 1)}
            </text>
            <text x={32} y={20} fontSize={11} fontFamily="JetBrains Mono, monospace" fill="#16202b">
              {n.id}
            </text>
            <text x={32} y={36} fontSize={10} fill="#5a6b7c">
              {(d?.name_vi || "").slice(0, 22)}
            </text>
            <circle
              cx={124}
              cy={16}
              r={5}
              fill={
                d?.freshness?.level === "FRESH"
                  ? "#12a150"
                  : d?.freshness?.level === "AGING"
                    ? "#e8a317"
                    : "#8b95a1"
              }
            />
            <text x={8} y={50} fontSize={9} fill="#5a6b7c" fontFamily="JetBrains Mono, monospace">
              {staleNode && age != null ? `Mất tín hiệu ${Number(age).toFixed(0)}s` : age != null ? `${Number(age).toFixed(1)}s` : "—"}
            </text>
            {lv === "OFFLINE" || d?.killed ? (
              <>
                <line x1={12} y1={10} x2={128} y2={46} stroke="#5a6b7c" strokeWidth={2} />
                <line x1={128} y1={10} x2={12} y2={46} stroke="#5a6b7c" strokeWidth={2} />
              </>
            ) : null}
          </g>
        );
      })}
    </svg>
  );
}
