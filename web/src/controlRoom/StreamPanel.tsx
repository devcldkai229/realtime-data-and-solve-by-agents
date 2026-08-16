import { useEffect, useMemo, useRef, useState } from "react";
import {
  Chart as ChartJS,
  CategoryScale,
  LinearScale,
  PointElement,
  LineElement,
  Tooltip,
  Legend,
  Filler,
} from "chart.js";
import annotationPlugin from "chartjs-plugin-annotation";
import { Chart } from "react-chartjs-2";
import type { Snapshot } from "./snapshot";
import type { SeriesPt } from "./useControlRoomLive";

ChartJS.register(CategoryScale, LinearScale, PointElement, LineElement, Tooltip, Legend, Filler, annotationPlugin);

function hhmmss(t: number) {
  const d = new Date(t * 1000);
  return d.toLocaleTimeString("en-GB", { hour12: false });
}

export default function StreamPanel({
  snap,
  selected,
  series,
}: {
  snap: Snapshot;
  selected: string;
  series: SeriesPt[];
}) {
  const [overlay, setOverlay] = useState(true);
  const chartRef = useRef<ChartJS | null>(null);
  const pair = snap.ui.chart_series?.[selected] || { primary: "value", secondary: "value" };
  const pMeta = snap.ui.metrics[`${selected}.${pair.primary}`];
  const sMeta = snap.ui.metrics[`${selected}.${pair.secondary}`];
  const pts = series.slice(-60);
  const labels = pts.map((p) => hhmmss(p.t));
  const warn = pMeta?.warn;
  const crit = pMeta?.crit;

  const data = useMemo(
    () => ({
      labels,
      datasets: [
        {
          label: `${pMeta?.label || pair.primary} (${pMeta?.unit || ""})`.trim(),
          data: pts.map((p) => p.primary),
          borderColor: "#2563A8",
          backgroundColor: "#2563A8",
          yAxisID: "y",
          pointRadius: 3,
          tension: 0,
          borderWidth: 2,
        },
        {
          label: `Cửa sổ trượt 5m TB`,
          data: pts.map((p) => p.sliding),
          borderColor: "#E8A317",
          yAxisID: "y",
          borderDash: [6, 4],
          pointRadius: 0,
          borderWidth: 2,
        },
        {
          label: `${sMeta?.label || pair.secondary} (${sMeta?.unit || ""})`.trim(),
          data: pts.map((p) => p.secondary),
          borderColor: "#7BA3D0",
          yAxisID: "y1",
          pointRadius: 0,
          borderWidth: 2,
        },
        ...(overlay
          ? [
              {
                label: `Tumbling ${snap.kpis.stream.tumbling}`,
                data: pts.map((p) => p.tumbling),
                borderColor: "#12A150",
                yAxisID: "y",
                stepped: true as const,
                pointRadius: 0,
                borderWidth: 1.5,
                borderDash: [2, 2],
              },
            ]
          : []),
      ],
    }),
    [labels, overlay, pMeta, sMeta, pair, pts, snap.kpis.stream.tumbling],
  );

  const options = useMemo(
    () => ({
      animation: false as const,
      responsive: true,
      maintainAspectRatio: false,
      interaction: { mode: "index" as const, intersect: false },
      plugins: {
        legend: { display: true, position: "top" as const, labels: { boxWidth: 10, font: { size: 10 } } },
        annotation: {
          annotations: {
            ...(warn != null
              ? {
                  warnLine: {
                    type: "line" as const,
                    yMin: warn,
                    yMax: warn,
                    yScaleID: "y",
                    borderColor: "#E8A317",
                    borderDash: [6, 4],
                    borderWidth: 1,
                    label: { display: true, content: `warn ${warn}`, position: "end" as const, font: { size: 9 } },
                  },
                }
              : {}),
            ...(crit != null
              ? {
                  critLine: {
                    type: "line" as const,
                    yMin: crit,
                    yMax: crit,
                    yScaleID: "y",
                    borderColor: "#D64545",
                    borderDash: [6, 4],
                    borderWidth: 1,
                    label: { display: true, content: `crit ${crit}`, position: "start" as const, font: { size: 9 } },
                  },
                }
              : {}),
          },
        },
      },
      scales: {
        x: { ticks: { maxTicksLimit: 8, font: { size: 9 } } },
        y: { position: "left" as const, ticks: { font: { size: 9 } } },
        y1: { position: "right" as const, grid: { drawOnChartArea: false }, ticks: { font: { size: 9 } } },
      },
    }),
    [warn, crit],
  );

  useEffect(() => {
    const ch = chartRef.current;
    if (ch) ch.update("none");
  }, [data]);

  return (
    <div className="cr-panel" style={{ padding: 10, height: "100%", minHeight: 0, overflow: "auto", display: "flex", flexDirection: "column" }}>
      <div style={{ display: "flex", alignItems: "center", marginBottom: 4 }}>
        <div style={{ fontWeight: 600, fontSize: 13 }}>⑶ Xử lý dòng dữ liệu</div>
        <button
          type="button"
          onClick={() => setOverlay((v) => !v)}
          style={{
            marginLeft: "auto",
            fontSize: 11,
            border: "1px solid var(--border)",
            borderRadius: 999,
            padding: "2px 8px",
            background: overlay ? "#eef6ff" : "#fff",
            cursor: "pointer",
            color: "var(--primary)",
          }}
        >
          Dữ liệu Tổng Hợp Thực
        </button>
      </div>
      <div style={{ flex: "1 1 auto", minHeight: 120, maxHeight: 200, height: 160 }}>
        <Chart ref={chartRef as never} type="line" data={data} options={options} />
      </div>
    </div>
  );
}
