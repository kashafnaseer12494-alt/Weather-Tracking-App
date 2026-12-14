"""Hourly forecasts from Open-Meteo.

For every location we download an hourly series of wind (mph), rain (in/hr) and snowfall (in/hr)
and cache it, so one download serves both the "weather at the truck's ETA" lookup and the
0-48 hour heatmap.

IMPORTANT: a missing value is kept as ``None`` all the way through. It is never replaced by 0,
because "no data" must never look like "calm weather".
"""
import logging

import requests
from django.conf import settings
from django.core.cache import cache

from .errors import ServiceError

log = logging.getLogger(__name__)

CHUNK = 40               # locations per HTTP request
CACHE_SECONDS = 30 * 60  # forecasts change slowly; 30 minutes is plenty


def _key(lat, lon):
    return f"wx:{lat:.2f}:{lon:.2f}"  # ~0.7 mile grid


def series_key(lat, lon):
    return _key(lat, lon)


def _num(x):
    return None if x is None else float(x)


def _normalise(block):
    h = block["hourly"]
    rain = []
    for r, s in zip(h["rain"], h["showers"]):
        rain.append(None if r is None or s is None else float(r) + float(s))
    return {
        "times": h["time"],  # unix seconds (UTC)
        "wind": [_num(w) for w in h["wind_speed_10m"]],
        "rain": rain,
        "snow": [_num(s) for s in h["snowfall"]],
    }


def fetch_series(points, departure_ts=None):
    """Return {series_key: series} for the given {lat, lon} points.

    A location whose download failed is simply absent from the result (callers treat it as
    "unknown"). If nothing at all could be downloaded a ServiceError is raised.
    """
    result, missing = {}, {}
    for p in points:
        k = _key(p["lat"], p["lon"])
        if k in result or k in missing:
            continue
        cached = cache.get(k)
        if cached:
            result[k] = cached
        else:
            missing[k] = p
    items = list(missing.items())
    failures = 0
    for i in range(0, len(items), CHUNK):
        chunk = items[i:i + CHUNK]
        params = {
            "latitude": ",".join(f"{p['lat']:.2f}" for _, p in chunk),
            "longitude": ",".join(f"{p['lon']:.2f}" for _, p in chunk),
            "hourly": "wind_speed_10m,rain,showers,snowfall",
            "wind_speed_unit": "mph",
            "precipitation_unit": "inch",
            "timeformat": "unixtime",
            "past_days": 1,
            "forecast_days": 10,  # 1 past + 10 = 11 days (<= 14) keeps each request cheap for the free-tier limit
        }
        if settings.OPEN_METEO_API_KEY:
            params["apikey"] = settings.OPEN_METEO_API_KEY
        try:
            resp = requests.get(settings.OPEN_METEO_URL, params=params, timeout=30)
            if resp.status_code == 429:
                raise ServiceError("The weather service is busy (rate limit). Try again in a minute.", 503)
            resp.raise_for_status()
            data = resp.json()
            blocks = data if isinstance(data, list) else [data]
            if len(blocks) != len(chunk):
                raise ValueError("unexpected number of locations")
            parsed = [_normalise(b) for b in blocks]
        except ServiceError:
            raise
        except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
            log.warning("Open-Meteo chunk failed: %s", exc.__class__.__name__)
            failures += 1
            continue
        for (k, _), series in zip(chunk, parsed):
            cache.set(k, series, CACHE_SECONDS)
            result[k] = series
    if not result and items:
        raise ServiceError("The weather service is unavailable right now. Weather data is required, so no route can be rated.")
    if failures:
        log.warning("Weather missing for %d request chunk(s); those checkpoints are reported as unknown.", failures)
    return result


def value_at(series, ts):
    """Weather at unix time `ts` (nearest hour).

    Returns None when the forecast does not cover that time. Otherwise a dict whose values may
    individually be None when Open-Meteo had no value for that hour.
    """
    if not series:
        return None
    times = series["times"]
    if not times:
        return None
    idx = round((ts - times[0]) / 3600)
    if idx < 0 or idx >= len(times) or abs(times[idx] - ts) > 5400:
        return None
    return {"wind_mph": series["wind"][idx], "rain_in_hr": series["rain"][idx], "snow_in_hr": series["snow"][idx]}
