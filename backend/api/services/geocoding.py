"""Place search with Photon (https://photon.komoot.io), a free geocoder on OpenStreetMap data. No API key.

Usage rules we follow: the public instance is "fair use" (heavy use is throttled), so we debounce in the
browser, cache every answer for 24 h, throttle server-side and send an identifying User-Agent. Results are
OpenStreetMap data (ODbL): the UI shows "Data (c) OpenStreetMap contributors" and credits Photon.
For heavier use run your own Photon and set PHOTON_URL.
"""
import hashlib
import logging

import requests
from django.conf import settings
from django.core.cache import cache

from . import throttle
from .errors import ServiceError
from .routing import user_agent

log = logging.getLogger(__name__)

PHOTON_LANGS = {"default", "en", "de", "fr"}  # languages the public Photon instance accepts
RESULTS = 5
CACHE_SECONDS = 24 * 3600


def _label(props):
    first = props.get("name") or " ".join(x for x in (props.get("street"), props.get("housenumber")) if x)
    parts = [first, props.get("city") or props.get("town") or props.get("village") or props.get("county"),
             props.get("state"), props.get("country")]
    out = []
    for p in parts:
        if p and (not out or p != out[-1]) and p not in out:
            out.append(str(p))
    return ", ".join(out)[:200]


def _countries():
    return {c.strip().upper() for c in settings.GEOCODER_COUNTRIES.split(",") if c.strip()}


def search_places(query, limit=RESULTS):
    countries = _countries()
    lang = settings.GEOCODER_LANG if settings.GEOCODER_LANG in PHOTON_LANGS else None
    key = "geo:" + hashlib.sha1(f"{lang}|{sorted(countries)}|{limit}|{query.lower()}".encode()).hexdigest()
    cached = cache.get(key)
    if cached is not None:
        return cached
    params = {"q": query, "limit": limit * 3 if countries else limit}  # fetch extra when filtering by country
    if lang:
        params["lang"] = lang
    throttle.wait("photon", settings.PHOTON_MIN_INTERVAL_S)
    try:
        resp = requests.get(f"{settings.PHOTON_URL.rstrip('/')}/api/", params=params,
                            headers={"User-Agent": user_agent()}, timeout=10)
        if resp.status_code == 429:
            raise ServiceError("Place search is busy. Wait a moment and try again.", 503)
        resp.raise_for_status()
        features = resp.json().get("features", [])
    except ServiceError:
        raise
    except (requests.RequestException, ValueError, AttributeError) as exc:
        raise ServiceError(f"Place search is unavailable right now ({exc.__class__.__name__}).") from exc
    out, seen = [], set()
    for f in features:
        try:
            lon, lat = (float(v) for v in f["geometry"]["coordinates"][:2])
            props = f.get("properties") or {}
        except (KeyError, TypeError, ValueError):
            continue
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            continue
        if countries and str(props.get("countrycode", "")).upper() not in countries:
            continue
        label = _label(props)
        if not label or (label, round(lat, 3), round(lon, 3)) in seen:
            continue
        seen.add((label, round(lat, 3), round(lon, 3)))
        out.append({"label": label, "lat": lat, "lon": lon})
        if len(out) >= limit:
            break
    cache.set(key, out, CACHE_SECONDS)
    return out
