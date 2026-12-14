import { useCallback, useDeferredValue, useEffect, useMemo, useRef, useState } from "react";
import { analyzeTrip, getHealth } from "./api.js";
import { RoutingContext } from "./routing.jsx";
import { FORECAST_HOURS, LEVELS, UNKNOWN } from "./constants.js";
import TripForm from "./components/TripForm.jsx";
import RulesPanel from "./components/RulesPanel.jsx";
import Summary from "./components/Summary.jsx";
import RouteCard from "./components/RouteCard.jsx";
import RouteMap from "./components/RouteMap.jsx";
import ForecastSlider from "./components/ForecastSlider.jsx";
import DoNotDepart from "./components/DoNotDepart.jsx";
import Details from "./components/Details.jsx";
import { UnitToggle } from "./units.jsx";

const HEAT_WEIGHT = [0.12, 0.4, 0.65, 0.88, 1];

export default function App() {
  const [tab, setTab] = useState("plan");
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [selectedId, setSelectedId] = useState(null);
  const [hour, setHour] = useState(0);
  const [showHeat, setShowHeat] = useState(true);
  const abortRef = useRef(null);
  const [routing, setRouting] = useState({ provider: "osrm", truck: false });

  useEffect(() => {
    const ctrl = new AbortController();
    getHealth(ctrl.signal)
      .then((h) => setRouting({ provider: h.routing, truck: h.truck_restrictions_checked === true }))
      .catch(() => { /* keep the cautious default; analysis errors are shown when the user searches */ });
    return () => ctrl.abort();
  }, []);

  useEffect(() => () => abortRef.current?.abort(), []);

  async function run(payload) {
    abortRef.current?.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    setLoading(true); setError(null);
    try {
      const data = await analyzeTrip(payload, ctrl.signal);
      setResult(data);
      setSelectedId(data.recommendation.route_id ?? data.recommendation.least_bad_route_id);
      setHour(0);
      if (window.matchMedia("(max-width: 980px)").matches) {
        setTimeout(() => document.querySelector(".main")?.scrollIntoView({ behavior: "smooth" }), 50);
      }
    } catch (e) {
      if (e.name !== "AbortError") setError(e);
    } finally {
      if (abortRef.current === ctrl) setLoading(false);
    }
  }

  const route = result?.routes.find((r) => r.id === selectedId);

  // Worst known level on the whole corridor for each forecast hour, plus how many checkpoints have no data.
  const hourWorst = useMemo(() => {
    if (!result) return [];
    return Array.from({ length: FORECAST_HOURS + 1 }, (_, h) => {
      let level = null, unknown = 0;
      for (const r of result.routes) for (const cp of r.checkpoints) {
        const l = cp.forecast_levels[h];
        if (l === null || l === undefined) unknown++;
        else if (level === null || l > level) level = l;
      }
      return { level, unknown };
    });
  }, [result]);

  // Heat points for the chosen hour. useDeferredValue keeps dragging the slider responsive.
  const deferredHour = useDeferredValue(hour);
  const heatPoints = useMemo(() => {
    if (!result) return [];
    const pts = [];
    for (const r of result.routes) for (const cp of r.checkpoints) {
      const l = cp.forecast_levels[deferredHour];
      if (l !== null && l !== undefined) pts.push([cp.lat, cp.lon, HEAT_WEIGHT[l]]);
    }
    return pts;
  }, [result, deferredHour]);

  const toggleHeat = useCallback(() => setShowHeat((v) => !v), []);
  const dnd = result?.recommendation.do_not_depart;

  return (
    <RoutingContext.Provider value={routing}>
    <div className="app">
      <aside className="sidebar">
        <div className="brand">
          <svg width="26" height="26" viewBox="0 0 26 26" aria-hidden="true"><path d="M3 18c4 0 4-9 8-9s4 9 8 9 2-4 4-4" fill="none" stroke="#7fd1c7" strokeWidth="2.4" strokeLinecap="round" /></svg>
          <span>Haulcast</span>
          <UnitToggle />
        </div>
        <nav className="tabs" role="tablist" aria-label="Sidebar sections">
          <button role="tab" aria-selected={tab === "plan"} className={tab === "plan" ? "on" : ""} onClick={() => setTab("plan")}>Plan trip</button>
          <button role="tab" aria-selected={tab === "rules"} className={tab === "rules" ? "on" : ""} onClick={() => setTab("rules")}>Risk rules</button>
        </nav>
        <div className="side-body">
          {/* The form stays mounted so typed values survive a visit to the rules tab. */}
          <div hidden={tab !== "plan"}><TripForm loading={loading} serverFields={error?.fields} onSubmit={run} /></div>
          {tab === "rules" && <RulesPanel />}
        </div>
        <footer className="side-foot">
          Routes: {routing.truck
            ? <a href="https://www.here.com/platform/routing" target="_blank" rel="noreferrer">HERE</a>
            : <a href="http://project-osrm.org/" target="_blank" rel="noreferrer">OSRM</a>} ({routing.truck ? "truck" : "car"} profile) ·
          Places: <a href="https://photon.komoot.io/" target="_blank" rel="noreferrer">Photon</a> ·
          Weather: <a href="https://open-meteo.com/" target="_blank" rel="noreferrer">Open-Meteo</a><br />
          Map and place data &copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">OpenStreetMap contributors</a>
        </footer>
      </aside>

      <main className={`main ${result ? "has-result" : ""}`}>
        {dnd && <DoNotDepart recommendation={result.recommendation} />}
        {error && (
          <div className="banner error" role="alert">
            <span>{error.message}{error.status === 429 && error.retryAfter ? ` Try again in ${error.retryAfter}s.` : ""}</span>
            <button className="link small" onClick={() => setError(null)}>Dismiss</button>
          </div>
        )}

        {route ? <Summary key={result.meta.generated_at} result={result} route={route} /> : (
          <section className="summary empty">
            <div><h2>Compare up to three routes by weather risk</h2>
              <p>Enter your trip and vehicle on the left. Haulcast asks {routing.truck ? "HERE truck routing" : "OSRM (OpenStreetMap, car profile)"} for up to three routes, then checks wind, rain and snow at the time your truck reaches each checkpoint and recommends the one with the least weather risk. {routing.truck ? "Your vehicle size, weight and axle details are sent to HERE, which avoids roads that do not allow your vehicle where it can." : "Truck height, weight and bridge restrictions are not checked."}</p></div>
          </section>
        )}

        <div className="map-wrap">
          <RouteMap result={result} selectedId={selectedId} onSelect={setSelectedId} heatPoints={heatPoints} showHeat={showHeat} />
          {loading && (
            <div className="loading" role="status"><div className="spinner" /><p>Finding routes and checking forecasts…<br /><small>This usually takes 5–20 seconds.</small></p></div>
          )}
          <div className="legend" aria-label="Risk legend">
            {[...LEVELS, UNKNOWN].map((l) => <span key={l.label}><i style={{ background: l.color }} />{l.label}</span>)}
          </div>
          {result && (
            <ForecastSlider hour={hour} onHour={setHour} departure={result.meta.departure} hourWorst={hourWorst}
              showHeat={showHeat} onToggleHeat={toggleHeat} />
          )}
        </div>

        {result && (
          <>
            <section className="cards" aria-label="Route options">
              {result.routes.map((r, i) => <RouteCard key={`${result.meta.generated_at}:${r.id}`} index={i} route={r} selected={r.id === selectedId} onSelect={() => setSelectedId(r.id)} />)}
            </section>
            <Details result={result} route={route} onSelect={setSelectedId} />
          </>
        )}
      </main>
    </div>
    </RoutingContext.Provider>
  );
}
