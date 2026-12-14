"""Small fixed-window rate limiter on top of Django's cache (no database needed).

* Per-client limits protect the server from abuse.
* A global daily cap (counted only for valid requests) keeps use of the free public servers (OSRM, Photon, Open-Meteo) light.

The default cache is in-process memory, so each server process counts separately. For several
workers/instances, point CACHES at Redis (see README) and the limits become shared.
"""
import functools
import time

from django.conf import settings
from django.core.cache import cache
from django.http import JsonResponse


def client_ip(request):
    """Client address. Behind a proxy (Render, Vercel...) set NUM_PROXIES so X-Forwarded-For can be trusted."""
    n = settings.NUM_PROXIES
    if n > 0:
        parts = [p.strip() for p in request.META.get("HTTP_X_FORWARDED_FOR", "").split(",") if p.strip()]
        if len(parts) >= n:
            return parts[-n]
    return request.META.get("REMOTE_ADDR", "unknown")


def _hit(key, window):
    """Increment a counter that expires `window` seconds after its first hit. Returns (count, seconds_left)."""
    now = int(time.time())
    bucket = now // window
    full_key = f"rl:{key}:{bucket}"
    cache.add(full_key, 0, window + 1)
    try:
        count = cache.incr(full_key)
    except ValueError:  # expired between add and incr
        cache.set(full_key, 1, window + 1)
        count = 1
    return count, window - (now % window)


def rate_limit(scope, limit_setting, window=60):
    """Decorator: per-client limit. `limit_setting` is the name of a Django setting (int per window)."""
    def deco(view):
        @functools.wraps(view)
        def wrapped(request, *args, **kwargs):
            count, left = _hit(f"{scope}:{client_ip(request)}", window)
            if count > getattr(settings, limit_setting):
                return _too_many("You are sending requests too quickly. Please wait a moment and try again.", left)
            return view(request, *args, **kwargs)
        return wrapped
    return deco


def global_daily_cap(scope, limit_setting):
    """Call only for requests that will really use the free servers. Returns a 429 response or None."""
    count, left = _hit(f"{scope}:global", 86400)
    if count > getattr(settings, limit_setting):
        return _too_many("Daily capacity for this service has been reached. Please try again tomorrow.", left)
    return None


def _too_many(message, retry_after):
    resp = JsonResponse({"error": message, "retry_after": retry_after}, status=429)
    resp["Retry-After"] = str(max(1, retry_after))
    return resp
