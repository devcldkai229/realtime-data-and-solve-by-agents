export default function RequestBar({
  text,
  status,
  onChange,
  onSubmit,
}: {
  text: string;
  status?: string;
  onChange: (v: string) => void;
  onSubmit: () => void;
}) {
  return (
    <div className="cr-panel" style={{ display: "flex", alignItems: "center", gap: 10, padding: "0 12px" }}>
      <input
        value={text}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter") onSubmit();
        }}
        placeholder="Nhập yêu cầu vận hành bằng tiếng Việt…"
        style={{
          flex: 1,
          height: 36,
          border: "1px solid var(--border)",
          borderRadius: 8,
          padding: "0 12px",
          fontFamily: "inherit",
          fontSize: 14,
          color: "var(--ink)",
        }}
      />
      <button
        type="button"
        onClick={onSubmit}
        style={{
          height: 36,
          padding: "0 18px",
          background: "var(--primary)",
          color: "#fff",
          border: 0,
          borderRadius: 8,
          fontWeight: 600,
          cursor: "pointer",
        }}
      >
        GỬI
      </button>
      {status ? (
        <span className="cr-mono cr-muted" style={{ fontSize: 12, minWidth: 90 }}>
          {status}
        </span>
      ) : null}
    </div>
  );
}
