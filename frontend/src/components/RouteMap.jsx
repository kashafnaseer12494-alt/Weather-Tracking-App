import { memo, useEffect, useMemo } from "react";
import { CircleMarker, MapContainer, Marker, Polyline, Popup, TileLayer, Tooltip, useMap } from "react-leaflet";
import L from "../leafletGlobal.js";
import HeatLayer from "./HeatLayer.jsx";
import { useReveal } from "../motion.js";
import { levelInfo } from "../constants.js";
import { fmtTime } from "../format.js";
import { useUnits } from "../units.jsx";
import { fmtDuration } from "../format.js";

function FitBounds({ routes }) {
  const map = useMap();
  useEffect(() => {
    if (!routes.length) return;
    const pts = routes.flatMap((r) => r.geometry.filter((_, i) => i % 8 === 0).map((p) => [p[0], p[1]]));
    map.invalidateSize();
    map.fitBounds(pts, { paddingTopLeft: [50, 60], paddingBottomRight: [50, 170] });
  }, [routes, map]);
  return null;
}

// Split a route into runs of the same risk level. Each geometry point carries its mile marker,
// and each checkpoint "owns" the miles around it, so a point takes the level of the nearest checkpoint.
function colouredRuns(route) {
  const cps = route.checkpoints;
  const runs = [];
  let ptr = 0;
  for (const p of route.geometry) {
    while (ptr < cps.length - 1 && Math.abs(cps[ptr + 1].mile - p[2]) < Math.abs(cps[ptr].mile - p[2])) ptr++;
    const lvl = cps[ptr].risk && cps[ptr].risk.level !== null ? cps[ptr].risk.level : -1;
    const last = runs[runs.length - 1];
    if (last && last.level === lvl) last.points.push([p[0], p[1]]);
    else {
      const start = last ? [last.points[last.points.length - 1]] : [];
      runs.push({ level: lvl, points: [...start, [p[0], p[1]]] });
    }
  }
  return runs;
}

function CheckpointPopup({ cp }) {
  const u = useUnits();
  const r = cp.risk, w = cp.weather;
  const lvlName = (l) => levelInfo(l).label;
  return (
    <div className="popup">
      <strong>{u.metric ? "Km" : "Mile"} {Math.round(u.metric ? cp.mile * 1.609344 : cp.mile)}</strong>
      <div className="muted">Truck arrives {fmtTime(cp.eta)}</div>
      <div className="badge" style={{ background: levelInfo(r ? r.level : null).color }}>{r ? r.label : "Unknown"}</div>
      {w ? (
        <table>
          <tbody>
            <tr><td>Wind</td><td>{w.wind_mph === null ? "no data" : u.speed(w.wind_mph, 0)}</td><td>{lvlName(r.wind)}</td></tr>
            <tr><td>Rain</td><td>{w.rain_in_hr === null ? "no data" : u.rain(w.rain_in_hr)}</td><td>{lvlName(r.rain)}</td></tr>
            <tr><td>Snow</td><td>{w.snow_in_hr === null ? "no data" : u.snow(w.snow_in_hr)}</td><td>{lvlName(r.snow)}</td></tr>
          </tbody>
        </table>
      ) : null}
      {(!r || r.level === null) && <div className="note"><b>No complete forecast for this time.</b> This is not treated as safe.</div>}
      {r?.load_adjusted && <div className="note">Raised because of your cargo weight.</div>}
    </div>
  );
}

// The selected route is drawn from origin to destination each time a result or a different route is shown.
// Geometry points carry their mile marker (p[2]), so checkpoints appear as the line reaches them.
const SelectedRoute = memo(function SelectedRoute({ route, stamp }) {
  const progress = useReveal(`${stamp}:${route.id}`);
  const shown = useMemo(() => {
    if (progress >= 1) return route.geometry;
    return route.geometry.slice(0, Math.max(2, Math.ceil(route.geometry.length * progress)));
  }, [route, progress]);
  const runs = useMemo(() => colouredRuns({ checkpoints: route.checkpoints, geometry: shown }), [route, shown]);
  const reachedMile = shown[shown.length - 1][2];
  return (
    <>
      <Polyline positions={shown.map((p) => [p[0], p[1]])} pathOptions={{ color: "#fff", weight: 10, opacity: 0.95 }} interactive={false} />
      {runs.map((run, i) => (
        <Polyline key={i} positions={run.points}
          pathOptions={{ color: levelInfo(run.level < 0 ? null : run.level).color, weight: 6, dashArray: run.level < 0 ? "6 8" : null, opacity: 1, lineCap: "butt", lineJoin: "round" }} interactive={false} />
      ))}
      {route.checkpoints.filter((cp) => progress >= 1 || cp.mile <= reachedMile).map((cp) => (
        <CircleMarker key={cp.index} center={[cp.lat, cp.lon]} radius={cp.index === 0 || cp.index === route.checkpoints.length - 1 ? 4 : 6}
          pathOptions={{ color: "#10252c", weight: 2, fillColor: levelInfo(cp.risk ? cp.risk.level : null).color, fillOpacity: 1 }}>
          <Popup><CheckpointPopup cp={cp} /></Popup>
        </CircleMarker>
      ))}
    </>
  );
});

// Origin and destination pins: a DOM marker so CSS can animate it (the route itself is drawn on canvas).
const pinIcon = (kind) => L.divIcon({ className: "pin", html: `<span class="pin-dot ${kind}"></span>`, iconSize: [22, 22], iconAnchor: [11, 11] });
const PIN_ICONS = { origin: pinIcon("origin"), destination: pinIcon("destination") };

// OpenStreetMap standard tiles (free for light use under the OSM tile usage policy; attribution is required).
// For heavy traffic use another tile provider or your own tile server via VITE_TILE_URL / VITE_TILE_ATTRIBUTION.
const TILE_URL = import.meta.env.VITE_TILE_URL || "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
const TILE_ATTRIBUTION = import.meta.env.VITE_TILE_ATTRIBUTION
  || '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';

function RouteTip({ route }) {
  const u = useUnits();
  const s = route.summary;
  return (
    <div className="route-tip">
      <strong>{route.name}</strong> (#{route.rank}){route.tags.includes("Recommended") ? " · Recommended" : ""}<br />
      {fmtDuration(s.duration_s)} · {u.dist(s.distance_mi)}<br />
      No Travel {u.dist(s.no_travel_miles)} · Severe {u.dist(s.severe_miles)} · High {u.dist(s.high_miles)}
      {s.unknown_miles > 0 && <><br />No forecast {u.dist(s.unknown_miles)}</>}
      <br /><em>Click to view</em>
    </div>
  );
}

export default function RouteMap({ result, selectedId, onSelect, heatPoints, showHeat }) {
  const routes = result?.routes ?? [];
  const selected = routes.find((r) => r.id === selectedId);
  return (
    <MapContainer center={[39.5, -98.35]} zoom={4} preferCanvas zoomSnap={0.25} zoomControl className="map" worldCopyJump>
      <TileLayer attribution={TILE_ATTRIBUTION} url={TILE_URL} maxZoom={19} />
      <FitBounds routes={routes} />
      {showHeat && <HeatLayer points={heatPoints} />}
      {routes.filter((r) => r.id !== selectedId).map((r) => (
        <Polyline key={r.id} positions={r.geometry.map((p) => [p[0], p[1]])} eventHandlers={{ click: () => onSelect(r.id) }}
          pathOptions={{ color: "#5b6f75", weight: 5, opacity: 0.7, dashArray: "2 9", lineCap: "round" }}>
          <Tooltip sticky><RouteTip route={r} /></Tooltip>
        </Polyline>
      ))}
      {selected && <SelectedRoute route={selected} stamp={result.meta.generated_at} />}
      {result && [["Origin", "origin", result.origin], ["Destination", "destination", result.destination]].map(([t, kind, p]) => (
        <Marker key={`${kind}:${result.meta.generated_at}`} position={[p.lat, p.lon]} icon={PIN_ICONS[kind]} keyboard={false} zIndexOffset={500}>
          <Tooltip permanent direction="top" offset={[0, -12]} className="pin-label">{t}</Tooltip>
        </Marker>
      ))}
    </MapContainer>
  );
}
