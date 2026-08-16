export type Claim = { statement?: string; evidence?: { ref?: string; value?: number; ts?: number } };

export default function EvidenceText({
  text,
  claims,
  onRef,
}: {
  text: string;
  claims?: Claim[];
  onRef: (ref: string) => void;
}) {
  const claimByVal = new Map<string, Claim>();
  for (const c of claims || []) {
    if (c.evidence?.value != null && c.evidence.ref) claimByVal.set(String(c.evidence.value), c);
  }
  let src = text || "";
  for (const c of claims || []) {
    const v = c.evidence?.value;
    if (v == null) continue;
    const s = String(v);
    if (src.includes(s) && !src.includes(`[${s}`)) src = src.replace(s, `[${s}]`);
  }
  const parts = src.split(/(\[[^\]]+\])/g);
  return (
    <span>
      {parts.map((p, i) => {
        const m = p.match(/^\[(.+)\]$/);
        if (!m) return <span key={i}>{p}</span>;
        const inner = m[1];
        const num = inner.match(/-?\d+(?:\.\d+)?/);
        const c = num ? claimByVal.get(num[0]) || claims?.find((x) => String(x.evidence?.value) === num[0]) : undefined;
        const ref = c?.evidence?.ref;
        if (!ref) return <span key={i}>{p}</span>;
        return (
          <a
            key={i}
            href={`#evidence/${encodeURIComponent(ref)}`}
            className="evidence-link"
            data-ref={ref}
            onClick={(e) => {
              e.preventDefault();
              onRef(ref);
            }}
          >
            [{inner}]
          </a>
        );
      })}
    </span>
  );
}
