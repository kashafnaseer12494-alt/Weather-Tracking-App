import { useState } from "react";
import { fmtDateTime, fmtDuration } from "../format.js";
import { useUnits } from "../units.jsx";
import { LEVELS, UNKNOWN } from "../constants.js";

function Stat({ label, value, tone }) {
  return (
    <div className="stat">
      <dt>{label}</dt>
      <dd style={tone ? { color: tone } : undefined}>{value}</dd>
    </div>
  );
}

export default function Summary({ result, route }) {
  const u = useUnits();
  const [more, setMore] = useState(false);
  const rec = result.recommendation;
  const s = route.summary;
  const dnd = rec.do_not_depart;
  const noRel = rec.no_reliable;
  const reasons = more ? rec.reasons : rec.reasons.slice(0, 2);
  const isRec = route.id === rec.route_id;
  return (
    <section className={`summary ${dnd ? "dnd-summary" : ""}`} aria-live="polite">
      <div className="why">
        {!dnd && <h2>{rec.headline}</h2>}
        {noRel && <p className="warn-line">Showing {result.routes.find((r) => r.id === rec.least_bad_route_id).name} for reference only. It is not a safe recommendation.</p>}
        {dnd && <h2>Least bad option: {route.id === rec.least_bad_route_id ? route.name : result.routes.find((r) => r.id === rec.least_bad_route_id).name} (still not safe)</h2>}
        <ul>{reasons.map((r) => <li key={r}>{r}</li>)}</ul>
        {rec.reasons.length > 2 && (
          <button className="link small" onClick={() => setMore(!more)}>{more ? "Show less" : "Show full reasoning"}</button>
        )}
        {route.restriction_warnings?.length > 0 && (
          <p className="warn-line">⚠ Routing provider warning for {route.name}: {route.restriction_warnings.map((w) => w.title || w.code).join("; ")}</p>
        )}
      </div>
      {!dnd && s.no_travel_miles > 0 && (
        <p className="warn-line no-travel-warn" role="alert">
          ⛔ {route.name} has No Travel weather on {u.dist(s.no_travel_miles)}. Do not drive this route in these conditions.
        </p>
      )}
      {result.meta?.routing && result.meta.routing.truck_restrictions_checked === false && (
        <p className="warn-line truck-notice" role="note">
          ⚠ Routes are car routes from OSRM. Truck height, weight, bridge and road restrictions are NOT checked, so confirm any route is legal and safe for your truck before departing.
        </p>
      )}
      {result.meta?.routing?.truck_restrictions_checked === true && (
        <p className="muted truck-notice" role="note">
          Truck routing by HERE uses your vehicle details. Routes where a restriction could not be avoided show a warning and are never recommended. Still confirm the route is legal and safe for your truck.
        </p>
      )}
      <dl className="stats" key={route.id}>
        <Stat label={isRec ? "Viewing (recommended)" : "Viewing"} value={route.name} />
        <Stat label="Distance" value={u.dist(s.distance_mi)} />
        <Stat label="Drive time" value={fmtDuration(s.duration_s)} />
        <Stat label="Arrival" value={fmtDateTime(route.arrival)} />
        <Stat label={`No Travel ${u.distWord}`} value={u.dist(s.no_travel_miles)} tone={s.no_travel_miles ? LEVELS[4].color : undefined} />
        <Stat label={`Severe ${u.distWord}`} value={u.dist(s.severe_miles)} tone={s.severe_miles ? LEVELS[3].color : undefined} />
        <Stat label={`High ${u.distWord}`} value={u.dist(s.high_miles)} tone={s.high_miles ? LEVELS[2].color : undefined} />
        <Stat label="No forecast" value={u.dist(s.unknown_miles)} tone={s.unknown_miles ? UNKNOWN.color : undefined} />
      </dl>
    </section>
  );
}
