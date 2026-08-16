import { useEffect, useMemo, useState } from "react";
import { MapContainer, Marker, Popup, TileLayer } from "react-leaflet";
import { Line, LineChart, ResponsiveContainer, XAxis, YAxis } from "recharts";
import L from "leaflet";
import { getJson } from "../api";
import { useWs } from "../useWs";

const icon = L.icon({
  iconUrl: "https://unpkg.com/leaflet@1.9.4/dist/images/marker-icon.png",
  shadowUrl: "https://unpkg.com/leaflet@1.9.4/dist/images/marker-shadow.png",
  iconSize: [25, 41],
  iconAnchor: [12, 41],
});

type Status = {
  labels: Record<string, string>;
  units: Record<string, string>;
  icons: Record<string, string>;
  thresholds: Record<string, { warn: number; crit: number }>;
  entities: { id: string; name: string; lat: number; lon: number }[];
};

function tone(v: number, thr?: { warn: number; crit: number }) {
  if (!thr) return "";
  if (v >= thr.crit) return "crit";
  if (v >= thr.warn) return "warn";
  return "";
}

export default function Operations() {
  const [st, setSt] = useState<Status | null>(null);
  useEffect(() => {
    getJson<Status>("/ops/status").then(setSt).catch(() => setSt(null));
  }, []);
  const ids = useMemo(() => (st?.entities || []).map((e) => e.id), [st]);
  const { states, series } = useWs(ids.length ? ids : ["STN_0000"]);
  const primary = ids[0] || "STN_0000";
  const chart = (series[primary] || []).map((p) => ({ t: p.t, v: p.v }));
  const unit = st?.units?.temp_c || "°C";
  const label = st?.labels?.temp_c || "Temperature";

  return (
    <div className="page">
      <h1>Operations</h1>
      <div className="cards">
        {(st?.entities || []).map((e) => {
          const s = states[e.id];
          const v = Number(s?.value ?? 0);
          const cls = s?.offline ? "offline" : tone(v, st?.thresholds?.temp_c);
          return (
            <div key={e.id} className={`card ${cls}`}>
              <div className="muted">
                {st?.icons?.temp_c} {e.name}
              </div>
              <strong>
                {v.toFixed(1)} {unit}
              </strong>
              <div className="muted">{s?.offline ? "OFFLINE" : s?.severity || "OK"}</div>
            </div>
          );
        })}
      </div>
      <div className="grid">
        <div className="panel">
          <h2>Map</h2>
          <div className="map">
            <MapContainer center={[10.78, 106.68]} zoom={12} style={{ height: "100%" }}>
              <TileLayer url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" />
              {(st?.entities || []).map((e) => (
                <Marker key={e.id} position={[e.lat, e.lon]} icon={icon}>
                  <Popup>
                    {e.name}: {(states[e.id]?.value ?? 0).toFixed(1)} {unit}
                  </Popup>
                </Marker>
              ))}
            </MapContainer>
          </div>
        </div>
        <div className="panel">
          <h2>
            {label} ({unit})
          </h2>
          <ResponsiveContainer width="100%" height={320}>
            <LineChart data={chart}>
              <XAxis dataKey="t" hide />
              <YAxis domain={["auto", "auto"]} />
              <Line type="monotone" dataKey="v" stroke="#3d8bfd" dot={false} isAnimationActive={false} />
            </LineChart>
          </ResponsiveContainer>
        </div>
      </div>
    </div>
  );
}
