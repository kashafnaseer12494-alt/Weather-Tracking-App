import { useEffect, useRef, useState } from "react";
import { useUnits } from "../units.jsx";
import { useRouting } from "../routing.jsx";
import PlaceInput from "./PlaceInput.jsx";
import { defaultDeparture } from "../format.js";
import { DEFAULT_VEHICLE } from "../constants.js";

const STORAGE_KEY = "haulcast.vehicle.v1";

function loadVehicle() { // always canonical imperial
  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || "null");
    if (saved && typeof saved === "object") return { ...DEFAULT_VEHICLE, ...saved };
  } catch { /* storage blocked or corrupt: use defaults */ }
  return DEFAULT_VEHICLE;
}

// kind: "w" weight (lb|kg), "l" length (ft|m), "n" plain number. min/max/step are in the canonical imperial units.
const NUMERIC = [
  ["cargo_weight_lb", "Cargo weight", "w", { min: 1, max: 150000, step: 500 }],
  ["gross_weight_lb", "Gross vehicle weight", "w", { min: 1000, max: 200000, step: 500 }],
  ["height_ft", "Height", "l", { min: 6, max: 16, step: 0.1 }],
  ["width_ft", "Width", "l", { min: 5, max: 10, step: 0.1 }],
  ["length_ft", "Length", "l", { min: 10, max: 120, step: 1 }],
  ["axle_count", "Axles", "n", { min: 2, max: 10, step: 1 }],
  ["weight_per_axle_lb", "Weight per axle (optional)", "w", { min: 500, max: 50000, step: 100 }],
  ["trailer_count", "Trailers", "n", { min: 0, max: 3, step: 1 }],
];
export default function TripForm({ loading, serverFields, onSubmit }) {
  const u = useUnits();
  const routing = useRouting();
  const unitOf = (kind) => (kind === "w" ? u.weightUnit : kind === "l" ? u.lengthUnit : "");
  const toDisplay = (kind, v) => (v === "" || v === null ? "" : kind === "w" ? u.weightToDisplay(Number(v)) : kind === "l" ? u.lengthToDisplay(Number(v)) : v);
  const toCanon = (kind, v) => (v === "" || v === null ? "" : kind === "w" ? u.weightToLb(Number(v)) : kind === "l" ? u.lengthToFt(Number(v)) : Number(v));
  const range = (kind, r) => ({ min: toDisplay(kind, r.min), max: toDisplay(kind, r.max),
    step: kind === "w" && u.metric ? Math.max(1, Math.round(r.step * 0.4536)) : kind === "l" && u.metric ? 0.01 : r.step });

  const [origin, setOrigin] = useState(null);
  const [destination, setDestination] = useState(null);
  const [departure, setDeparture] = useState(defaultDeparture());
  const [interval, setInterval] = useState(25);
  const [vehicle, setVehicle] = useState(() => {
    const v = loadVehicle();
    const out = { ...v };
    for (const [k, , kind] of NUMERIC) out[k] = toDisplay(kind, v[k]);
    return out;
  });
  // When the user switches unit system, convert what is already typed in.
  const prevSystem = useRef(u.system);
  useEffect(() => {
    if (prevSystem.current === u.system) return;
    const from = prevSystem.current;
    prevSystem.current = u.system;
    setVehicle((cur) => {
      const out = { ...cur };
      for (const [k, , kind] of NUMERIC) {
        if (cur[k] === "" || kind === "n") continue;
        const n = Number(cur[k]);
        if (!Number.isFinite(n)) continue;
        const canon = kind === "w" ? (from === "metric" ? n / 0.45359237 : n) : (from === "metric" ? n / 0.3048 : n);
        out[k] = kind === "w" ? u.weightToDisplay(canon) : u.lengthToDisplay(canon);
      }
      return out;
    });
    setLocal({});
  }, [u.system]); // eslint-disable-line react-hooks/exhaustive-deps
  const [local, setLocal] = useState({});

  const setV = (k, v) => setVehicle((prev) => ({ ...prev, [k]: v }));

  function validate() {
    const e = {};
    if (!origin) e.origin = "Pick the origin from the suggestions.";
    if (!destination) e.destination = "Pick the destination from the suggestions.";
    if (!departure || Number.isNaN(new Date(departure).getTime())) e.departure = "Enter a departure date and time.";
    for (const [k, label, kind, r] of NUMERIC) {
      if (k === "weight_per_axle_lb" && vehicle[k] === "") continue;
      const n = Number(vehicle[k]);
      const canon = toCanon(kind, n);
      const d = range(kind, r);
      const unit = unitOf(kind);
      if (vehicle[k] === "" || !Number.isFinite(n)) e[`vehicle.${k}`] = `${label} is required.`;
      else if (canon < r.min * 0.995 || canon > r.max * 1.005) e[`vehicle.${k}`] = `${label} must be ${d.min.toLocaleString()}–${d.max.toLocaleString()}${unit ? " " + unit : ""}.`;
    }
    if (Number(vehicle.cargo_weight_lb) > Number(vehicle.gross_weight_lb)) e["vehicle.cargo_weight_lb"] = "Cargo weight cannot exceed the gross vehicle weight.";
    if (vehicle.type === "tractor" && Number(vehicle.trailer_count) < 1) e["vehicle.trailer_count"] = "A tractor needs at least 1 trailer.";
    setLocal(e);
    return Object.keys(e).length === 0;
  }

  function submit(ev) {
    ev.preventDefault();
    if (!validate()) return;
    const v = { type: vehicle.type };
    for (const [k, , kind, r] of NUMERIC) v[k] = vehicle[k] === "" ? null : (kind === "n" ? Number(vehicle[k]) : Math.min(r.max, Math.max(r.min, Math.round(toCanon(kind, vehicle[k]) * 100) / 100)));
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify(v)); } catch { /* ignore */ }
    onSubmit({ origin, destination, departure: new Date(departure).toISOString(), interval_miles: interval, vehicle: v, units: u.system });
  }

  const errors = { ...serverFields, ...local };
  const vehicleErrorCount = Object.keys(errors).filter((k) => k.startsWith("vehicle")).length;

  return (
    <form className="trip-form" onSubmit={submit} noValidate>
      <PlaceInput id="origin" label="Origin" value={origin} onChange={setOrigin} error={errors.origin} />
      <PlaceInput id="destination" label="Destination" value={destination} onChange={setDestination} error={errors.destination} />
      <div className="field">
        <label htmlFor="departure">Departure (your local time)</label>
        <input id="departure" type="datetime-local" value={departure} onChange={(e) => setDeparture(e.target.value)} aria-invalid={!!errors.departure} />
        {errors.departure && <p className="field-error">{errors.departure}</p>}
      </div>

      <details className="vehicle" open={vehicleErrorCount > 0 || undefined}>
        <summary>Vehicle details{vehicleErrorCount > 0 && <span className="count">{vehicleErrorCount} to fix</span>}</summary>
        <div className="vehicle-grid">
          <div className="field wide">
            <label htmlFor="vtype">Vehicle type</label>
            <select id="vtype" value={vehicle.type} onChange={(e) => setV("type", e.target.value)}>
              <option value="tractor">Tractor-trailer (semi)</option>
              <option value="straightTruck">Straight truck</option>
            </select>
            {errors["vehicle.type"] && <p className="field-error">{errors["vehicle.type"]}</p>}
          </div>
          {NUMERIC.map(([k, label, kind, r]) => (
            <div className="field" key={k}>
              <label htmlFor={`v-${k}`}>{label}{unitOf(kind) && <span className="unit"> ({unitOf(kind)})</span>}</label>
              <input id={`v-${k}`} type="number" inputMode="decimal" {...range(kind, r)} value={vehicle[k]}
                onChange={(e) => setV(k, e.target.value)} aria-invalid={!!errors[`vehicle.${k}`]} />
              {errors[`vehicle.${k}`] && <p className="field-error">{errors[`vehicle.${k}`]}</p>}
            </div>
          ))}
        </div>
        <p className="hint">{routing.truck
          ? "Cargo weight drives the wind load rules. Height, width, length, gross weight and axles are sent to HERE truck routing, which avoids roads that do not allow this vehicle where it can. Always confirm the route before departing."
          : "Cargo weight drives the wind load rules. The other details are not used for routing: the free OSRM router does not check truck height, weight, width, length or bridge limits."}</p>
      </details>
      {errors.vehicle && <p className="field-error">{errors.vehicle}</p>}

      <fieldset className="field">
        <legend>Weather check every (distance along route)</legend>
        <div className="segmented">
          {[10, 25, 50].map((m) => (
            <label key={m} className={interval === m ? "on" : ""}>
              <input type="radio" name="interval" value={m} checked={interval === m} onChange={() => setInterval(m)} />
              {u.intervalLabel(m)}
            </label>
          ))}
        </div>
        {errors.interval_miles && <p className="field-error">{errors.interval_miles}</p>}
      </fieldset>
      <button className="primary" type="submit" disabled={loading}>{loading ? "Analyzing…" : "Find safest route"}</button>
    </form>
  );
}
