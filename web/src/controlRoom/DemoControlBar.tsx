import { postJson } from "../api";

const SCENARIOS: { id: string; label: string; text: string }[] = [
  { id: "normal", label: "normal", text: "Hãy chuẩn bị kế hoạch kiểm tra MOTOR_01 trước ca sản xuất tiếp theo" },
  {
    id: "motor_degradation",
    label: "motor_degradation",
    text: "Rung động MOTOR_01 tăng. Chuẩn bị kế hoạch kiểm tra MOTOR_01 trước ca tiếp theo",
  },
  {
    id: "gas_leak",
    label: "gas_leak",
    text: "Dữ liệu GAS_01 đang thay đổi trong khi có đơn hàng gấp. Đánh giá và đề xuất phương án.",
  },
  {
    id: "line_overload",
    label: "line_overload",
    text: "LINE_01 có dấu hiệu quá tải. Hãy đánh giá và đề xuất phương án.",
  },
  {
    id: "sensor_stuck",
    label: "sensor_stuck",
    text: "Hãy tạo công việc kiểm tra LINE_01 và xử lý an toàn nếu dữ liệu hoặc Tool không phản hồi như mong đợi.",
  },
];

export default function DemoControlBar({
  onScenario,
  onSubmitText,
}: {
  onScenario: (text: string) => void;
  onSubmitText: (text: string) => void;
}) {
  return (
    <div
      style={{
        position: "fixed",
        right: 16,
        bottom: 16,
        zIndex: 30,
        display: "flex",
        gap: 8,
        background: "#fff",
        border: "1px solid var(--border)",
        borderRadius: 12,
        padding: 8,
        boxShadow: "0 4px 16px rgba(22,32,43,0.12)",
      }}
    >
      <label className="cr-muted" style={{ fontSize: 12, display: "flex", alignItems: "center", gap: 6 }}>
        🔧 Kịch bản
        <select
          className="cr-mono"
          defaultValue="normal"
          onChange={(e) => {
            const s = SCENARIOS.find((x) => x.id === e.target.value);
            if (s) onScenario(s.text);
          }}
          style={{ height: 28, border: "1px solid var(--border)", borderRadius: 8 }}
        >
          {SCENARIOS.map((s) => (
            <option key={s.id} value={s.id}>
              {s.label}
            </option>
          ))}
        </select>
      </label>
      <button
        type="button"
        onClick={async () => {
          try {
            await postJson("/demo/chaos", { target: "create_work_order", mode: "timeout", duration_s: 15 });
          } catch {
            /* factory API may be down */
          }
          onSubmitText(SCENARIOS.find((s) => s.id === "sensor_stuck")!.text);
        }}
        style={{ background: "var(--crit)", color: "#fff", border: 0, borderRadius: 8, padding: "0 10px", cursor: "pointer", fontSize: 12 }}
      >
        Mô phỏng Tool timeout
      </button>
      <button
        type="button"
        onClick={() => postJson("/demo/load", { rate: 500, duration_s: 8 }).catch(() => undefined)}
        style={{ background: "var(--primary)", color: "#fff", border: 0, borderRadius: 8, padding: "0 10px", cursor: "pointer", fontSize: 12 }}
      >
        Bơm tải 500 msg/s
      </button>
    </div>
  );
}
