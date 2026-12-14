import { useState } from "react";
import { levelInfo } from "../constants.js";
import { fmtDateTime, fmtDuration } from "../format.js";
import { useUnits } from "../units.jsx";

function Badge({ lvl, label }) {
  const info = levelInfo(lvl);
  return <span className="badge-sm" style={{ background: info.color }}>{label || info.label}</span>;
}

function CheckpointTable({ route }) {
  const u = useUnits();
  return (
    <div className="table-wrap">
      <table className="data">
        <thead><tr><th>{u.metric ? "Km" : "Mile"}</th><th>Truck arrives</th><th>Wind</th><th>Rain</th><th>Snow</th><th>Risk</th></tr></thead>
        <tbody>
          {route.checkpoints.map((cp) => {
            const w = cp.weather, r = cp.risk;
            return (
              <tr key={cp.index}>
                <td>{Math.round(u.metric ? cp.mile * 1.609344 : cp.mile)}</td>
                <td>{fmtDateTime(cp.eta)}</td>
                <td>{w ? (w.wind_mph === null ? "no data" : u.speed(w.wind_mph, 0)) : "–"}</td>
                <td>{w ? (w.rain_in_hr === null ? "no data" : u.rain(w.rain_in_hr)) : "–"}</td>
                <td>{w ? (w.snow_in_hr === null ? "no data" : u.snow(w.snow_in_hr)) : "–"}</td>
                <td>{r ? <Badge lvl={r.level} label={r.level === null && r.lower_bound !== null ? "Unknown" : undefined} /> : <Badge lvl={null} />}
                  {r?.load_adjusted && <span className="mini-note" title="Raised because of your cargo weight"> load</span>}
                  {(!r || r.level === null) && <span className="mini-note"> no forecast</span>}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function CompareTable({ result, selectedId, onSelect }) {
  const u = useUnits();
  const rows = [
    ["Rank", (r) => `#${r.rank}`],
    ["Drive time", (r) => fmtDuration(r.summary.duration_s)],
    ["Distance", (r) => u.dist(r.summary.distance_mi)],
    ["Arrival", (r) => fmtDateTime(r.arrival)],
    [`No Travel ${u.distWord}`, (r) => u.dist(r.summary.no_travel_miles)],
    [`Severe ${u.distWord}`, (r) => u.dist(r.summary.severe_miles)],
    [`High ${u.distWord}`, (r) => u.dist(r.summary.high_miles)],
    [`No forecast ${u.distWord}`, (r) => u.dist(r.summary.unknown_miles)],
    ["Average risk (known stretches)", (r) => (r.summary.avg_risk === null ? "–" : r.summary.avg_risk.toFixed(2))],
    ["Worst checkpoint", (r) => r.summary.max_label],
  ];
  return (
    <div className="table-wrap">
      <table className="data compare">
        <thead><tr><th></th>{result.routes.map((r) => (
          <th key={r.id}><button className={`link small ${r.id === selectedId ? "on" : ""}`} onClick={() => onSelect(r.id)}>{r.name}</button></th>))}</tr></thead>
        <tbody>{rows.map(([label, fn]) => (
          <tr key={label}><th scope="row">{label}</th>{result.routes.map((r) => <td key={r.id}>{fn(r)}</td>)}</tr>))}</tbody>
      </table>
    </div>
  );
}

export default function Details({ result, route, onSelect }) {
  const [tab, setTab] = useState("checkpoints");
  return (
    <section className="details" aria-label="Route details">
      <div className="detail-tabs" role="tablist">
        <button role="tab" aria-selected={tab === "checkpoints"} className={tab === "checkpoints" ? "on" : ""} onClick={() => setTab("checkpoints")}>
          Checkpoints · {route.name}</button>
        <button role="tab" aria-selected={tab === "compare"} className={tab === "compare" ? "on" : ""} onClick={() => setTab("compare")}>Compare routes</button>
      </div>
      {tab === "checkpoints" ? <CheckpointTable key={route.id} route={route} /> : <CompareTable result={result} selectedId={route.id} onSelect={onSelect} />}
    </section>
  );
}
