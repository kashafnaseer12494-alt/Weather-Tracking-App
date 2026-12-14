import { LEVELS, UNKNOWN } from "../constants.js";
import { fmtDateTime, fmtDuration } from "../format.js";
import { useUnits } from "../units.jsx";

const SEGMENTS = [...LEVELS, UNKNOWN];

export default function RouteCard({ route, selected, onSelect, index = 0 }) {
  const u = useUnits();
  const s = route.summary;
  const total = SEGMENTS.reduce((sum, l) => sum + (s.miles_by_level[l.label] || 0), 0) || 1;
  return (
    <button className={`route-card ${selected ? "selected" : ""}`} style={{ "--i": index }} onClick={onSelect} aria-pressed={selected}>
      <span className="rc-head">
        <strong>{route.name} <small className="rank">#{route.rank}</small></strong>
        <span className="tags">{route.tags.map((t) => <span key={t} className={`tag ${t === "Recommended" ? "rec" : ""} ${t === "No Travel" ? "nt" : ""}`}>{t}</span>)}</span>
      </span>
      <span className="rc-main">{fmtDuration(s.duration_s)}<small>{u.dist(s.distance_mi)} · arrives {fmtDateTime(route.arrival)}</small></span>
      <span className="riskbar" role="img" aria-label={SEGMENTS.map((l) => `${l.label} ${u.dist(s.miles_by_level[l.label])}`).join(", ")}>
        {SEGMENTS.map((l) => s.miles_by_level[l.label] > 0 && (
          <span key={l.label} title={`${l.label}: ${u.dist(s.miles_by_level[l.label])}`} style={{ width: `${(s.miles_by_level[l.label] / total) * 100}%`, background: l.color }} />
        ))}
      </span>
      <span className="rc-nums">
        <span><b>{u.dist(s.no_travel_miles)}</b> no travel</span>
        <span><b>{u.dist(s.severe_miles)}</b> severe</span>
        <span><b>{u.dist(s.high_miles)}</b> high</span>
        <span>avg risk <b>{s.avg_risk === null ? "–" : s.avg_risk.toFixed(2)}</b></span>
      </span>
      {s.unknown_miles > 0 && <span className="rc-warn">⚠ No forecast for {u.dist(s.unknown_miles)} (not treated as safe)</span>}
      {route.restriction_warnings?.length > 0 && <span className="rc-warn">⚠ Vehicle restriction warning from routing provider</span>}
    </button>
  );
}
