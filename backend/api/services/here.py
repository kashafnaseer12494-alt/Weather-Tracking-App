"""Truck routing with the HERE Routing API v8 (needs a free HERE API key, set as HERE_API_KEY on the SERVER only).

Why HERE: it returns several alternative routes in ONE request (`alternatives` 0-6) and it is truck-aware: the vehicle's
height, width, length, weight, axle and trailer details are sent with `transportMode=truck`, HERE avoids roads that do not
allow that vehicle, and when a restriction cannot be avoided it adds a `critical` notice to the route. Those notices become
"restriction warnings" here, and a route that has one is never recommended.

Only routes that HERE really computed are used. Near-duplicates are dropped; routes are never copied or invented. If HERE
finds fewer than 3 genuinely different routes (the geography may not allow more), fewer are shown.
The API key is never sent to the browser, and never written to logs or error messages.
"""
import hashlib
import json
import logging
from datetime import datetime, timezone

import requests
from django.conf import settings
from django.core.cache import cache

from . import flexpolyline
from .errors import ServiceError

log = logging.getLogger(__name__)

METERS_PER_MILE = 1609.344
LB_TO_KG = 0.45359237
FT_TO_CM = 30.48
ROUTE_CACHE_SECONDS = 10 * 60
MIN_NEW_SHARE = 0.10   # first choice: a route must have at least 10% of its length away from routes already chosen

TRUCK_NOTE = ("Routes come from HERE truck routing using your vehicle size, weight and axle details. HERE avoids roads that "
              "do not allow the vehicle where it can and flags routes where it cannot. Always confirm the route is legal and "
              "safe for your truck before departing.")


def _vehicle_params(vehicle):
    p = {
        "vehicle[grossWeight]": round(vehicle["gross_weight_lb"] * LB_TO_KG),
        "vehicle[height]": round(vehicle["height_ft"] * FT_TO_CM),
        "vehicle[width]": round(vehicle["width_ft"] * FT_TO_CM),
        "vehicle[length]": round(vehicle["length_ft"] * FT_TO_CM),
        "vehicle[axleCount]": vehicle["axle_count"],
        "vehicle[trailerCount]": vehicle["trailer_count"],
        "vehicle[type]": vehicle["type"],
    }
    if vehicle.get("weight_per_axle_lb"):
        p["vehicle[weightPerAxle]"] = round(vehicle["weight_per_axle_lb"] * LB_TO_KG)
    return p


def _point(p):
    return f"{p['lat']:.6f},{p['lon']:.6f}"


def _error_for(status, data):
    if status in (401, 403):
        log.error("HERE rejected the API key (HTTP %s). Check HERE_API_KEY and that Routing is enabled for it.", status)
        return ServiceError("The routing service is not set up correctly (API key problem). Please contact the site owner.", 503)
    if status == 429:
        return ServiceError("The routing service is busy (rate limit). Try again in a minute.", 503)
    if status == 400:
        log.warning("HERE rejected the request (HTTP 400, code %s)", (data or {}).get("code") if isinstance(data, dict) else None)
        return ServiceError("The routing service could not route this trip. Try different places.", 422)
    log.warning("HERE HTTP %s", status)
    return ServiceError(f"The routing service is unavailable right now (HTTP {status}).")


def _empty_error(data):
    codes = {str(n.get("code")) for n in (data.get("notices") or []) if isinstance(n, dict)}
    if codes & {"couldNotMatchOrigin", "couldNotMatchDestination"}:
        return ServiceError("One of the places is not close enough to a road the routing service can use. "
                            "Pick a town or a point on a road.", 422)
    return ServiceError("No road route was found between these two places for this vehicle. They may not be connected by road, "
                        "or every road may be restricted for this vehicle.", 422)


def parse_route(route):
    """One HERE route (possibly several sections) -> our internal route dict."""
    coords, duration, length, violations, seen = [], 0.0, 0.0, [], set()
    sections = route.get("sections") or []
    if not sections:
        raise ValueError("route without sections")
    for sec in sections:
        pts = flexpolyline.decode(sec["polyline"])
        if coords and pts and coords[-1] == pts[0]:
            pts = pts[1:]
        coords.extend(pts)
        summary = sec["summary"]
        duration += float(summary["duration"])
        length += float(summary["length"])
        for n in sec.get("notices") or []:
            if isinstance(n, dict) and n.get("severity") == "critical":
                code = str(n.get("code") or "")
                title = str(n.get("title") or code)[:200]
                if (code, title) not in seen:
                    seen.add((code, title))
                    violations.append({"code": code, "title": title})
    if len(coords) < 2 or duration <= 0 or length <= 0:
        raise ValueError("empty route")
    return {"coords": coords, "distance_mi": length / METERS_PER_MILE, "duration_s": duration,
            "violations": violations, "notices": []}


def parse_response(data):
    if not isinstance(data, dict):
        raise ServiceError("The routing service returned an unreadable answer.")
    routes = []
    for r in data.get("routes") or []:
        try:
            routes.append(parse_route(r))
        except (KeyError, TypeError, ValueError) as exc:
            log.warning("Skipped an unreadable HERE route: %s", exc.__class__.__name__)
    if not routes:
        if data.get("routes"):
            raise ServiceError("The routing service returned an unreadable route.")
        raise _empty_error(data)
    return routes


def choose_routes(routes, count):
    """Pick up to `count` genuinely different routes, fastest first. Never invents or copies a route."""
    from .routing import _is_duplicate, _share_on  # imported here: routing imports this module lazily

    unique = []
    for r in sorted(routes, key=lambda r: r["duration_s"]):
        if not any(_is_duplicate(r, u) for u in unique):
            unique.append(r)
    chosen = []
    for r in unique:  # first choice: clearly different roads
        if len(chosen) < count and all(1 - _share_on(r["coords"], c["coords"]) >= MIN_NEW_SHARE for c in chosen):
            chosen.append(r)
    for r in unique:  # then fill up with any other non-duplicate route HERE computed
        if len(chosen) < count and r not in chosen:
            chosen.append(r)
    chosen.sort(key=lambda r: r["duration_s"])
    return chosen


def get_routes(origin, destination, vehicle, departure, count=3):
    now = datetime.now(timezone.utc)
    dep = (departure if departure > now else now).replace(microsecond=0)  # HERE needs a current or future time
    params = {
        "transportMode": "truck",
        "origin": _point(origin),
        "destination": _point(destination),
        "alternatives": settings.HERE_ALTERNATIVES,
        "return": "polyline,summary",
        "departureTime": dep.strftime("%Y-%m-%dT%H:%M:%SZ"),
        **_vehicle_params(vehicle),
    }
    # Cache per departure HOUR. The key is built before the API key is added, so the secret is never part of it.
    key_parts = {**params, "departureTime": dep.strftime("%Y-%m-%dT%H")}
    cache_key = "here:" + hashlib.sha1(json.dumps(key_parts, sort_keys=True).encode()).hexdigest()
    cached = cache.get(cache_key)
    if cached:
        return cached
    params["apiKey"] = settings.HERE_API_KEY
    try:
        resp = requests.get(settings.HERE_URL, params=params, headers={"User-Agent": _ua()}, timeout=30)
    except requests.RequestException as exc:  # the message can contain the URL (and key): only the class name is used
        raise ServiceError(f"The routing service is unavailable right now ({exc.__class__.__name__}).") from exc
    try:
        data = resp.json()
    except ValueError:
        data = None
    if resp.status_code != 200:
        raise _error_for(resp.status_code, data)
    routes = choose_routes(parse_response(data), count)
    cache.set(cache_key, routes, ROUTE_CACHE_SECONDS)
    return routes


def _ua():
    contact = f" ({settings.APP_CONTACT})" if settings.APP_CONTACT else ""
    return f"Haulcast/1.0{contact}"
