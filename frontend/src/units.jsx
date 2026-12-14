import { createContext, useCallback, useContext, useMemo, useState } from "react";

const KM = 1.609344, KG = 0.45359237, M = 0.3048, MM = 25.4, CM = 2.54;
const KEY = "haulcast.units.v1";

function guessSystem() {
  try {
    const saved = localStorage.getItem(KEY);
    if (saved === "imperial" || saved === "metric") return saved;
  } catch { /* storage blocked */ }
  const region = (navigator.language || "").split("-")[1]?.toUpperCase();
  return ["US", "LR", "MM"].includes(region) ? "imperial" : "metric"; // US, Liberia, Myanmar use miles
}

const UnitsContext = createContext(null);

export function UnitsProvider({ children }) {
  const [system, setSystemState] = useState(guessSystem);
  const setSystem = useCallback((s) => {
    setSystemState(s);
    try { localStorage.setItem(KEY, s); } catch { /* ignore */ }
  }, []);
  const api = useMemo(() => {
    const metric = system === "metric";
    const group = (n, d = 0) => Number(n).toLocaleString(undefined, { maximumFractionDigits: d, minimumFractionDigits: 0 });
    return {
      system, setSystem, metric,
      distWord: metric ? "km" : "miles",
      // All backend distances are miles; speeds mph; rain in/hr; snow in/hr; weights lb; lengths ft.
      dist: (mi, d = 0) => `${group(metric ? mi * KM : mi, d)} ${metric ? "km" : "mi"}`,
      speed: (mph, d = 0) => `${group(metric ? mph * KM : mph, d)} ${metric ? "km/h" : "mph"}`,
      rain: (inhr, d = 2) => `${group(metric ? inhr * MM : inhr, metric ? 1 : d)} ${metric ? "mm/h" : "in/h"}`,
      snow: (inhr, d = 2) => `${group(metric ? inhr * CM : inhr, metric ? 1 : d)} ${metric ? "cm/h" : "in/h"}`,
      weight: (lb) => `${group(metric ? lb * KG : lb)} ${metric ? "kg" : "lb"}`,
      intervalLabel: (mi) => (metric ? `${Math.round(mi * KM)} km` : `${mi} miles`),
      weightUnit: metric ? "kg" : "lb",
      lengthUnit: metric ? "m" : "ft",
      // conversions for the vehicle form
      weightToDisplay: (lb) => (metric ? Math.round(lb * KG) : Math.round(lb)),
      weightToLb: (v) => (metric ? v / KG : v),
      lengthToDisplay: (ft) => (metric ? Math.round(ft * M * 100) / 100 : Math.round(ft * 10) / 10),
      lengthToFt: (v) => (metric ? v / M : v),
    };
  }, [system, setSystem]);
  return <UnitsContext.Provider value={api}>{children}</UnitsContext.Provider>;
}

export const useUnits = () => useContext(UnitsContext);

export function UnitToggle() {
  const u = useUnits();
  return (
    <div className="unit-toggle" role="group" aria-label="Units">
      {[["imperial", "mi · lb"], ["metric", "km · kg"]].map(([k, label]) => (
        <button key={k} type="button" className={u.system === k ? "on" : ""} aria-pressed={u.system === k} onClick={() => u.setSystem(k)}>{label}</button>
      ))}
    </div>
  );
}
