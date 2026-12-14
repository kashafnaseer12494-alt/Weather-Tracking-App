"""Road routing with OSRM (Open Source Routing Machine) on OpenStreetMap data. No API key.

IMPORTANT LIMITATIONS (also shown in the UI and README):
* The public OSRM demo server (router.project-osrm.org) only has a CAR profile. Haulcast therefore gets
  car routes. Truck height, weight, width, length, axle and hazmat restrictions, low bridges and
  truck-prohibited roads are NOT taken into account. The vehicle dimensions are NOT sent to OSRM.
* OSRM does not use the departure time (no traffic or time-dependent speeds). Durations are free-flow
  car travel times, which are usually shorter than real truck times.
* Only real routes computed by OSRM are used (1-3). Nothing is invented, copied or padded. If OSRM's own alternatives give
  fewer than 3 distinct routes, a few extra OSRM requests through a side waypoint are tried (see `_via_routes`); a result
  is kept only if it is a genuinely different, reasonably short, non-backtracking road route. 3 routes are never guaranteed.

Usage policy of the public demo server: non-commercial, reasonable use, at most 1 request per second, and
a User-Agent that identifies the application. We throttle to that, cache identical requests and send a
User-Agent. For heavier use or a truck profile, host your own OSRM and set OSRM_URL.
"""
import hashlib
import logging
import math

import requests
from django.conf import settings
from django.core.cache import cache

from .. import geo
from . import polyline, throttle
from .errors import ServiceError

log = logging.getLogger(__name__)

METERS_PER_MILE = 1609.344
ROUTE_CACHE_SECONDS = 10 * 60

CAR_ONLY_NOTE = ("Routes come from OSRM's car profile. Truck height, weight, bridge and road restrictions are NOT checked.")


def user_agent():
    contact = f" ({settings.APP_CONTACT})" if settings.APP_CONTACT else ""
    return f"Haulcast/1.0{contact}"


def _coord(p):
    return f"{p['lon']:.6f},{p['lat']:.6f}"


def _error_for(resp, data):
    """Translate a failed OSRM answer into a user-safe ServiceError (never echo upstream text)."""
    code = (data or {}).get("code") if isinstance(data, dict) else None
    radius_km = settings.OSRM_SNAP_RADIUS_M / 1000
    if resp.status_code == 429:
        return ServiceError("The free routing service is busy (rate limit). Try again in a minute.", 503)
    if code == "NoRoute":
        return ServiceError("No road route was found between these two places. They may not be connected by road "
                            "(for example across water or a closed border), or the road data may be incomplete there.", 422)
    if code == "NoSegment":
        return ServiceError(f"One of the places is more than {radius_km:g} km from any road known to the routing service. "
                            "Pick a town or a point on a road.", 422)
    if code in ("InvalidQuery", "InvalidValue", "InvalidUrl", "TooBig") or resp.status_code == 400:
        log.warning("OSRM rejected the request (HTTP %s, code %s)", resp.status_code, code)
        return ServiceError("The routing service could not route this trip. Try different places.", 422)
    log.warning("OSRM HTTP %s (code %s)", resp.status_code, code)
    return ServiceError(f"The routing service is unavailable right now (HTTP {resp.status_code}).")


def parse_response(data):
    """Turn an OSRM /route JSON answer into our internal route dicts (no violations: OSRM has none)."""
    routes = []
    for r in data.get("routes", []) or []:
        try:
            coords = polyline.decode(r["geometry"], 6)
            duration, distance = float(r["duration"]), float(r["distance"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ServiceError("The routing service returned an unreadable route.") from exc
        if len(coords) < 2 or duration <= 0 or distance <= 0:
            continue
        routes.append({"coords": coords, "distance_mi": distance / METERS_PER_MILE, "duration_s": duration,
                       "violations": [], "notices": []})
    return routes


SAME_PATH_MILES = 0.5      # a point this close to the other route's line counts as "on the same road"
SAME_PATH_SHARE = 0.97     # share of a route that must lie on the other one to call the two the same route
MAX_COMPARE_POINTS = 150


def _sample(coords, n=MAX_COMPARE_POINTS):
    step = max(1, len(coords) // n)
    pts = coords[::step]
    return pts if pts[-1] == coords[-1] else pts + [coords[-1]]


def _near_segment(p, q1, q2):
    """True when point p is within SAME_PATH_MILES of the segment q1-q2 (flat-earth maths, fine for sub-mile checks)."""
    k = math.cos(math.radians(p[0]))
    px, py = (p[1] - q1[1]) * k * 69.17, (p[0] - q1[0]) * 69.05
    dx, dy = (q2[1] - q1[1]) * k * 69.17, (q2[0] - q1[0]) * 69.05
    seg = dx * dx + dy * dy
    t = 0.0 if seg == 0 else max(0.0, min(1.0, (px * dx + py * dy) / seg))
    return (px - t * dx) ** 2 + (py - t * dy) ** 2 <= SAME_PATH_MILES ** 2


def _share_on(a_coords, b_coords):
    """Share (0-1) of route a's sampled points that lie within SAME_PATH_MILES of route b's line."""
    b = _sample(b_coords, 1500)
    a = _sample(a_coords)
    hits = 0
    for p in a:
        for q1, q2 in zip(b, b[1:]):
            if abs(p[0] - q1[0]) > 0.5 and abs(p[0] - q2[0]) > 0.5:
                continue  # cheap pre-filter: far away in latitude
            if _near_segment(p, q1, q2):
                hits += 1
                break
    return hits / len(a)


def _is_duplicate(a, b):
    """Two routes are duplicates when they have the same distance (within 0.5%) and duration (within 1 min),
    or when (almost) all of the shorter one runs along the other one, so they are the same road with tiny differences."""
    if abs(a["distance_mi"] - b["distance_mi"]) < max(0.1, a["distance_mi"] * 0.005) \
            and abs(a["duration_s"] - b["duration_s"]) < 60:
        return True
    shorter, longer = (a, b) if a["distance_mi"] <= b["distance_mi"] else (b, a)
    return _share_on(shorter["coords"], longer["coords"]) >= SAME_PATH_SHARE \
        and _share_on(longer["coords"], shorter["coords"]) >= SAME_PATH_SHARE


def _fetch(url, params):
    throttle.wait("osrm", settings.OSRM_MIN_INTERVAL_S)
    try:
        resp = requests.get(url, params=params, headers={"User-Agent": user_agent()}, timeout=30)
    except requests.RequestException as exc:
        raise ServiceError(f"The routing service is unavailable right now ({exc.__class__.__name__}).") from exc
    try:
        data = resp.json()
    except ValueError:
        data = None
    return resp, data


# ---- extra routes through a side waypoint -------------------------------------------------------------------------
VIA_MAX_STRETCH = 1.5        # a via route may be at most 50% longer (distance and time) than the fastest route
VIA_MIN_NEW_SHARE = 0.15     # at least this share of a via route must lie away from every route already kept
VIA_MAX_BACKTRACK = 0.3      # reject a route whose second half retraces its first half (an out-and-back spur)
VIA_PLAN = ((0.5, 0.12), (0.5, -0.12), (0.5, 0.22), (0.5, -0.22), (0.35, 0.15), (0.65, -0.15))  # (position, side offset)


def _via_points(coords):
    """Candidate waypoints beside the route: a point `position` along it, pushed sideways by offset x route length."""
    cum = geo.cumulative_miles(coords)
    total = cum[-1]
    out = []
    for position, offset in VIA_PLAN:
        p = geo.point_at(coords, cum, total * position)
        a = geo.point_at(coords, cum, total * max(0.0, position - 0.03))
        b = geo.point_at(coords, cum, total * min(1.0, position + 0.03))
        k = math.cos(math.radians(p[0]))
        dx, dy = (b[1] - a[1]) * k * 69.17, (b[0] - a[0]) * 69.05          # local direction in miles (east, north)
        norm = math.hypot(dx, dy)
        if norm == 0:
            continue
        miles = max(8.0, min(60.0, total * abs(offset))) * (1 if offset > 0 else -1)
        px, py = -dy / norm * miles, dx / norm * miles                       # perpendicular, in miles
        out.append({"lat": p[0] + py / 69.05, "lon": p[1] + px / (69.17 * k)})
    return out


def _backtracks(coords, via):
    """True when the route goes out to `via` and comes back along (nearly) the same road."""
    i = min(range(len(coords)), key=lambda n: (coords[n][0] - via["lat"]) ** 2 + (coords[n][1] - via["lon"]) ** 2)
    if i < 2 or i > len(coords) - 3:
        return True
    return _share_on(coords[:i + 1], coords[i:]) > VIA_MAX_BACKTRACK


def _via_routes(origin, destination, kept, count):
    """Ask OSRM for extra routes through a side waypoint until `count` distinct routes exist or attempts run out.

    Every accepted route was computed by OSRM; nothing is synthesised. A failed or rejected attempt is simply skipped,
    so this can never make a trip fail. Returns only the NEW routes (marked `via`)."""
    attempts = int(getattr(settings, "OSRM_MAX_VIA_ATTEMPTS", 4))
    if attempts <= 0 or len(kept) >= count:
        return []
    fastest = min(kept, key=lambda r: r["duration_s"])
    radius = int(getattr(settings, "OSRM_VIA_SNAP_RADIUS_M", 10000))
    base = f"{settings.OSRM_URL.rstrip('/')}/route/v1/{settings.OSRM_PROFILE}/"
    found = []
    for via in _via_points(fastest["coords"])[:attempts]:
        if len(kept) + len(found) >= count:
            break
        url = f"{base}{_coord(origin)};{_coord(via)};{_coord(destination)}"
        params = {"overview": "full", "geometries": "polyline6", "alternatives": "false", "steps": "false",
                  "annotations": "false", "radiuses": f"{settings.OSRM_SNAP_RADIUS_M};{radius};{settings.OSRM_SNAP_RADIUS_M}"}
        try:
            resp, data = _fetch(url, params)
            if resp.status_code == 429 or resp.status_code >= 500:
                break                                   # provider is busy or down: stop asking
            if resp.status_code != 200 or not isinstance(data, dict) or data.get("code") != "Ok":
                continue                                # e.g. the side point is nowhere near a road
            cands = parse_response(data)
        except ServiceError:
            break
        if not cands:
            continue
        cand = cands[0]
        wps = data.get("waypoints") or []
        snapped = via
        if len(wps) == 3 and isinstance(wps[1].get("location"), list) and len(wps[1]["location"]) == 2:
            snapped = {"lat": wps[1]["location"][1], "lon": wps[1]["location"][0]}
        everyone = kept + found
        if cand["duration_s"] > fastest["duration_s"] * VIA_MAX_STRETCH \
                or cand["distance_mi"] > fastest["distance_mi"] * VIA_MAX_STRETCH:
            continue
        if any(_is_duplicate(cand, k) for k in everyone):
            continue
        if any(1 - _share_on(cand["coords"], k["coords"]) < VIA_MIN_NEW_SHARE for k in everyone):
            continue
        if _backtracks(cand["coords"], snapped):
            continue
        cand["via"] = True
        cand["notices"] = ["Alternative found by routing through an extra waypoint beside the main route."]
        found.append(cand)
    return found


def provider_info():
    """What the current routing provider can and cannot do (sent to the browser; contains no secrets)."""
    if settings.HERE_API_KEY:
        from . import here
        return {"provider": "here", "profile": "truck", "truck_restrictions_checked": True,
                "uses_departure_time": True, "note": here.TRUCK_NOTE}
    return {"provider": "osrm", "profile": "car", "truck_restrictions_checked": False,
            "uses_departure_time": False, "note": CAR_ONLY_NOTE}


def get_routes(origin, destination, vehicle, departure, count=3):
    """Return up to `count` routes, fastest first. Uses HERE truck routing when HERE_API_KEY is set, otherwise OSRM.

    OSRM (below) ignores `vehicle` and `departure` (see module docstring).
    """
    if settings.HERE_API_KEY:
        from . import here
        return here.get_routes(origin, destination, vehicle, departure, count)
    cache_key = "route:" + hashlib.sha1(f"{_coord(origin)};{_coord(destination)};{count}".encode()).hexdigest()
    cached = cache.get(cache_key)
    if cached:
        return cached
    url = f"{settings.OSRM_URL.rstrip('/')}/route/v1/{settings.OSRM_PROFILE}/{_coord(origin)};{_coord(destination)}"
    params = {
        "overview": "full",
        "geometries": "polyline6",
        "alternatives": max(1, count),
        "steps": "false",
        "annotations": "false",
        "radiuses": f"{settings.OSRM_SNAP_RADIUS_M};{settings.OSRM_SNAP_RADIUS_M}",
    }
    resp, data = _fetch(url, params)
    if resp.status_code == 400 and isinstance(data, dict) and data.get("code") in ("InvalidValue", "InvalidQuery") \
            and params["alternatives"] != "true":
        # Older OSRM servers only accept alternatives=true|false, not a number. Retry once with the boolean form.
        params = {**params, "alternatives": "true"}
        resp, data = _fetch(url, params)
    if resp.status_code != 200 or not isinstance(data, dict) or data.get("code") != "Ok":
        raise _error_for(resp, data)
    routes = parse_response(data)
    if not routes:
        raise ServiceError("No usable route was found between these two places.", 422)
    unique = []
    for r in routes:
        if not any(_is_duplicate(r, u) for u in unique):
            unique.append(r)
    unique.sort(key=lambda r: r["duration_s"])
    unique = unique[:count]
    if len(unique) < count:
        unique = unique + _via_routes(origin, destination, unique, count)
        unique.sort(key=lambda r: r["duration_s"])
        unique = unique[:count]
    cache.set(cache_key, unique, ROUTE_CACHE_SECONDS)
    return unique
