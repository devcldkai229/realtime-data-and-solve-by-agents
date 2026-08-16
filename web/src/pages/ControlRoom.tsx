import { useEffect, useState } from "react";
import { getJson, postJson } from "../api";
import "../controlRoom/tokens.css";
import HeaderBar from "../controlRoom/HeaderBar";
import ProtocolBar from "../controlRoom/ProtocolBar";
import FreshnessBar from "../controlRoom/FreshnessBar";
import KpiRow from "../controlRoom/KpiRow";
import RequestBar from "../controlRoom/RequestBar";
import LineDiagram from "../controlRoom/LineDiagram";
import DeviceTabs from "../controlRoom/DeviceTabs";
import DeviceDetail from "../controlRoom/DeviceDetail";
import CrossDeviceCard from "../controlRoom/CrossDeviceCard";
import StreamPanel from "../controlRoom/StreamPanel";
import AgentTracePanel from "../controlRoom/AgentTracePanel";
import ApprovalPanel from "../controlRoom/ApprovalPanel";
import WorkOrderPanel from "../controlRoom/WorkOrderPanel";
import EvidenceModal from "../controlRoom/EvidenceModal";
import FooterBar from "../controlRoom/FooterBar";
import DemoControlBar from "../controlRoom/DemoControlBar";
import { useControlRoomLive } from "../controlRoom/useControlRoomLive";
import type { ActiveRequest } from "../controlRoom/snapshot";

export default function ControlRoomPage() {
  const [selected, setSelected] = useState("MOTOR_01");
  const { snap, series } = useControlRoomLive(selected);
  const [text, setText] = useState("Hãy chuẩn bị kế hoạch kiểm tra MOTOR_01 trước ca sản xuất tiếp theo");
  const [aiLabel, setAiLabel] = useState<string>();
  const [evidence, setEvidence] = useState<Record<string, unknown> | null>(null);

  useEffect(() => {
    getJson<{ ag2?: string; llm?: string; engine?: string }>("/ai/status")
      .then((s) => setAiLabel(s.engine || s.llm || s.ag2))
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    const t = snap?.active_request?.target_devices?.[0];
    if (t) setSelected(t);
  }, [snap?.active_request?.id, snap?.active_request?.target_devices?.[0]]);

  if (!snap) {
    return <div className="cr-root">Đang tải Control Room…</div>;
  }

  const ar = snap.active_request;
  const conflict = ar?.conflicts?.[0];
  const options = (conflict?.options || (ar?.actions || []).find((a) => Array.isArray(a.options))?.options || []) as {
    name?: string;
    action?: string;
    pros?: string[];
    cons?: string[];
    risk_level?: string;
  }[];
  const woCreated = (ar?.actions || []).some((a) => String(a.type || "").includes("WORK_ORDER") && a.id);
  const approvalAction = (ar?.actions || []).find((a) => a.approval || String(a.type || "").includes("APPROVAL"));
  const plan = (ar?.pending_plan || (approvalAction?.plan as ActiveRequest["pending_plan"])) as ActiveRequest["pending_plan"];
  const needHuman = ar?.status === "PENDING_APPROVAL" || Boolean(ar?.needs_approval && !woCreated && ar?.status !== "DONE");
  const expiresAt = Number(approvalAction?.expires_at || 0) || undefined;

  const submitText = async (t: string) => {
    setText(t);
    await postJson("/requests", { text: t });
  };

  const openRef = async (ref: string) => {
    setEvidence(await getJson(`/evidence/${encodeURIComponent(ref)}`));
  };

  const decide = async (
    decision: "APPROVED" | "REJECTED" | "DEFERRED",
    option?: { name?: string },
    extra?: { reason?: string; window?: string },
  ) => {
    const rid = ar?.id;
    if (rid) {
      await postJson(`/requests/${encodeURIComponent(rid)}/decide`, {
        decision,
        by: "shift_manager",
        option: option?.name,
        reason: extra?.reason,
        window: extra?.window,
      });
      return;
    }
    const ap = approvalAction?.approval as { id?: string } | undefined;
    const aid = ap?.id;
    if (!aid) return;
    await fetch(`http://127.0.0.1:8100/approvals/${aid}/decide`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ decision, by: "shift_manager", option: options }),
    });
  };

  return (
    <div className="cr-root">
      <HeaderBar snap={snap} aiLabel={aiLabel} onScenario={setText} />
      <ProtocolBar protocols={snap.protocols} />
      {snap.system_status?.degraded_monitoring || (snap.kpis.devices_online < snap.kpis.devices_total) ? (
        <div
          style={{
            margin: "0 12px",
            padding: "8px 12px",
            background: "#fff4d6",
            border: "1px solid var(--warn)",
            borderRadius: 8,
            fontSize: 13,
            fontWeight: 600,
            color: "#16202b",
          }}
        >
          Chế độ giám sát suy giảm — {snap.kpis.devices_online}/{snap.kpis.devices_total} cảm biến khả dụng
        </div>
      ) : null}
      <FreshnessBar snap={snap} />
      <KpiRow snap={snap} />
      <RequestBar text={text} status={ar?.status} onChange={setText} onSubmit={() => submitText(text)} />
      <div className="cr-main-split">
        <div className="cr-panel" style={{ display: "flex", flexDirection: "column", minHeight: 0, minWidth: 0, overflow: "auto" }}>
          <div style={{ fontWeight: 600, fontSize: 13, padding: "10px 12px 0" }}>⑴ {snap.ui.line_name}</div>
          <LineDiagram snap={snap} selected={selected} onSelect={setSelected} />
          <DeviceTabs snap={snap} selected={selected} onSelect={setSelected} />
          <div style={{ fontWeight: 600, fontSize: 13, padding: "0 12px 6px" }}>⑵ Chi tiết thiết bị</div>
          <DeviceDetail snap={snap} selected={selected} series={series} />
          <CrossDeviceCard items={snap.cross_device} />
        </div>
        <div className="cr-right-col">
          <StreamPanel snap={snap} selected={selected} series={series} />
          <AgentTracePanel
            turns={(ar?.trace?.turns || []) as never}
            claims={(ar?.trace?.claims || []) as never}
            requestId={ar?.id}
            status={ar?.status}
            text={ar?.text || text}
            budget={ar?.budget}
            conflicts={ar?.conflicts}
            onRef={openRef}
          />
          <ApprovalPanel
            visible={needHuman}
            options={options}
            issue={conflict?.issue || String(approvalAction?.note || "")}
            incidentId={String(approvalAction?.incident_id || (approvalAction?.approval as { id?: string } | undefined)?.id || "")}
            device={String(plan?.device || approvalAction?.device || ar?.target_devices?.[0] || "")}
            severity={String(plan?.priority || approvalAction?.severity || "HIGH")}
            expiresAt={expiresAt}
            plan={plan}
            waiting={needHuman && !woCreated}
            onDecide={decide}
          />
          <WorkOrderPanel actions={ar?.actions || []} plan={plan} onRef={openRef} />
        </div>
      </div>
      <FooterBar snap={snap} />
      <div className="cr-float">
        <DemoControlBar onScenario={setText} onSubmitText={submitText} />
        <EvidenceModal data={evidence} onClose={() => setEvidence(null)} />
      </div>
    </div>
  );
}
