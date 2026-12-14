"""Ties everything together: routes -> checkpoints -> weather at ETA -> risk -> recommendation."""
from datetime import datetime, timezone

from . import geo
from .recommend import recommend, summarize
from .risk import classify
from .services import weather as wx

FORECAST_HOURS = 48


def _iso(ts):
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def _risk(weather, load_lb):
    if weather is None:
        return None
    return classify(weather["wind_mph"], weather["rain_in_hr"], weather["snow_in_hr"], load_lb)


def _round(weather):
    return {k: (None if v is None else round(v, 2)) for k, v in weather.items()} if weather else None


def analyze(origin, destination, departure, vehicle, interval_mi, route_provider, weather_provider, units="imperial"):
    """`route_provider(origin, destination, vehicle, departure)` -> list of routes;
    `weather_provider(points, departure_ts)` -> series map.

    The load rules use the cargo weight (`vehicle["cargo_weight_lb"]`).
    """
    dep_ts = departure.timestamp()
    load_lb = vehicle["cargo_weight_lb"]
    raw_routes = route_provider(origin, destination, vehicle, departure)

    prepared = []
    for raw in raw_routes:
        points, cum = geo.sample_checkpoints(raw["coords"], interval_mi)
        prepared.append((raw, points, cum))

    # One weather download for every checkpoint of every route.
    series_map = weather_provider([p for _, pts, _ in prepared for p in pts], dep_ts)

    routes = []
    for i, (raw, points, cum) in enumerate(prepared):
        total_mi = cum[-1]
        duration_s = raw["duration_s"]
        checkpoints = []
        for j, p in enumerate(points):
            lo = (points[j - 1]["mile"] + p["mile"]) / 2 if j > 0 else 0.0
            hi = (p["mile"] + points[j + 1]["mile"]) / 2 if j < len(points) - 1 else total_mi
            eta_ts = dep_ts + duration_s * (p["mile"] / total_mi if total_mi else 0)
            series = series_map.get(wx.series_key(p["lat"], p["lon"]))
            weather = wx.value_at(series, eta_ts)
            # Forecast at this place for the heatmap slider: departure time + h hours (None = unknown).
            forecast_levels = []
            for h in range(FORECAST_HOURS + 1):
                r = _risk(wx.value_at(series, dep_ts + h * 3600), load_lb)
                forecast_levels.append(r["level"] if r else None)
            checkpoints.append({
                "index": j,
                "mile": round(p["mile"], 1),
                "lat": round(p["lat"], 5),
                "lon": round(p["lon"], 5),
                "eta": _iso(eta_ts),
                "segment_miles": round(hi - lo, 2),
                "weather": _round(weather),
                "risk": _risk(weather, load_lb),
                "forecast_levels": forecast_levels,
            })
        routes.append({
            "id": "ABC"[i],
            "name": f"Route {'ABC'[i]}",
            "distance_mi": round(total_mi, 1),
            "duration_s": round(duration_s),
            "arrival": _iso(dep_ts + duration_s),
            "geometry": geo.thin_geometry(raw["coords"], cum),
            "checkpoints": checkpoints,
            "restriction_warnings": raw.get("violations", []),
            "notices": raw.get("notices", []),
            "via": bool(raw.get("via")),
            "summary": summarize(checkpoints, total_mi, duration_s, raw.get("violations")),
        })

    fastest = min(routes, key=lambda r: r["duration_s"])
    shortest = min(routes, key=lambda r: r["distance_mi"])
    for r in routes:
        r["tags"] = [t for t, hit in (("Fastest", r is fastest), ("Shortest", r is shortest), ("Via detour", r["via"])) if hit]

    rec = recommend(routes, units)
    for r in routes:
        if r["id"] == rec["route_id"]:
            r["tags"].insert(0, "Recommended")
        if rec["do_not_depart"]:
            r["tags"].insert(0, "No Travel")
    return {"routes": routes, "recommendation": rec, "forecast_hours": FORECAST_HOURS}
