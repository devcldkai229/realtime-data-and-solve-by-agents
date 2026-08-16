import type { Snapshot } from "./snapshot";

function Card({
  title,
  value,
  sub,
  tone,
  bg,
  tip,
}: {
  title: string;
  value: string;
  sub: string;
  tone?: string;
  bg?: string;
  tip?: string;
}) {
  return (
    <div className="cr-panel" style={{ padding: "10px 14px", minWidth: 0, background: bg || "var(--surface)" }} title={tip}>
      <div className="cr-muted" style={{ fontSize: 11, fontWeight: 600, letterSpacing: 0.6 }}>
        {title}
      </div>
      <div className="cr-mono" style={{ fontSize: 26, fontWeight: 600, color: tone || "var(--ink)", lineHeight: 1.2 }}>
        {value}
      </div>
      <div className="cr-muted" style={{ fontSize: 12 }}>
        {sub}
      </div>
    </div>
  );
}

const RISK_BG: Record<string, string> = {
  CRITICAL: "#fde8e8",
  WARNING: "#fff4d6",
  WATCH: "#fff9e8",
  NORMAL: "#e7f6ec",
};
const RISK_TONE: Record<string, string> = {
  CRITICAL: "var(--crit)",
  WARNING: "var(--warn)",
  WATCH: "var(--warn)",
  NORMAL: "var(--ok)",
};

export default function KpiRow({ snap }: { snap: Snapshot }) {
  const k = snap.kpis;
  const contrib = (k.risk.contributors || []).map((c) => `${c.device}: ${c.reason} (+${c.points})`).join("\n");
  return (
    <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 10 }}>
      <Card title="THIẾT BỊ IoT" value={`${k.devices_online}/${k.devices_total}`} sub="đang trực tuyến" />
      <Card title="THU THẬP" value={`${k.ingest.lag_ms} ms`} sub={k.ingest.protocol} />
      <Card title="XỬ LÝ DÒNG" value={`${k.stream.tumbling} / ${k.stream.sliding}`} sub="tumbling · sliding" />
      <Card
        title="CHỈ SỐ RỦI RO VẬN HÀNH"
        value={String(k.risk.score)}
        sub={k.risk.level}
        tone={RISK_TONE[k.risk.level] || "var(--ink)"}
        bg={RISK_BG[k.risk.level]}
        tip={contrib || k.risk.level}
      />
    </div>
  );
}
