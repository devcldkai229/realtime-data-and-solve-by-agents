import type { Snapshot } from "./snapshot";

const SCENARIOS = [
  {
    id: "kb1",
    label: "KB1 — Kiểm tra MOTOR_01",
    text: "Hãy chuẩn bị kế hoạch kiểm tra MOTOR_01 trước ca sản xuất tiếp theo",
  },
  {
    id: "kb2",
    label: "KB2 — GAS + đơn hàng gấp",
    text: "Dữ liệu GAS_01 đang thay đổi trong khi có đơn hàng gấp. Đánh giá và đề xuất phương án.",
  },
  {
    id: "kb3",
    label: "KB3 — LINE_01 / tool timeout",
    text: "Hãy tạo công việc kiểm tra LINE_01 và xử lý an toàn nếu dữ liệu hoặc Tool không phản hồi như mong đợi.",
  },
  {
    id: "kb4",
    label: "KB4 — Mất tín hiệu CONVEYOR_01",
    text: "CONVEYOR_01 không có dữ liệu, đánh giá tình hình dây chuyền và đề xuất xử lý.",
  },
];

export default function HeaderBar({
  snap,
  aiLabel,
  onScenario,
}: {
  snap: Snapshot;
  aiLabel?: string;
  onScenario: (text: string) => void;
}) {
  const label = aiLabel || snap.ai.label;
  return (
    <header
      className="cr-panel"
      style={{
        display: "flex",
        alignItems: "center",
        gap: 16,
        padding: "0 16px",
      }}
    >
      <div style={{ fontWeight: 700, fontSize: 18, letterSpacing: 0.2 }}>
        NHÀ MÁY THÔNG MINH · {snap.ui.line_name}
      </div>
      <span
        className="cr-mono"
        style={{
          fontSize: 12,
          padding: "4px 10px",
          borderRadius: 999,
          border: "1px solid var(--border)",
          color: snap.ai.online ? "var(--primary)" : "var(--stale)",
        }}
        title="Nhãn mô hình — không chứa khóa API"
      >
        AI {label}
      </span>
      <select
        className="cr-mono"
        style={{
          marginLeft: "auto",
          height: 32,
          border: "1px solid var(--border)",
          borderRadius: 8,
          padding: "0 8px",
          color: "var(--ink)",
          background: "var(--surface)",
        }}
        defaultValue=""
        onChange={(e) => {
          const s = SCENARIOS.find((x) => x.id === e.target.value);
          if (s) onScenario(s.text);
        }}
      >
        <option value="" disabled>
          Kịch bản…
        </option>
        {SCENARIOS.map((s) => (
          <option key={s.id} value={s.id}>
            {s.label}
          </option>
        ))}
      </select>
      <span className="cr-mono" style={{ fontSize: 12, color: "var(--ok)", fontWeight: 600 }}>
        ● TRỰC TUYẾN
      </span>
    </header>
  );
}
