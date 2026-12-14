import logging
from datetime import datetime, timezone

from django.http import JsonResponse
from django.views.decorators.http import require_GET, require_POST

from .pipeline import analyze as run_analysis
from .ratelimit import global_daily_cap, rate_limit
from .services import geocoding, routing, weather
from .services.errors import ServiceError
from .validators import ValidationError, parse_analyze_request

log = logging.getLogger(__name__)
MAX_BODY_BYTES = 16 * 1024


def _error(message, status, **extra):
    return JsonResponse({"error": message, **extra}, status=status)


def _meta(params):
    return {
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "departure": params["departure"].isoformat().replace("+00:00", "Z"),
        "vehicle": params["vehicle"],
        "interval_miles": params["interval_mi"],
        "units": params["units"],
        "sources": {"routing": ("HERE Routing API v8 (truck profile)" if routing.provider_info()["provider"] == "here"
                                else "OSRM (car profile, OpenStreetMap data)"),
                    "weather": "Open-Meteo", "geocoding": "Photon (OpenStreetMap data)"},
        "routing": routing.provider_info(),
    }


@require_GET
def health(request):
    info = routing.provider_info()
    return JsonResponse({"status": "ok", "routing": info["provider"], "truck_restrictions_checked": info["truck_restrictions_checked"]})


@require_GET
@rate_limit("geocode", "RATE_LIMIT_GEOCODE_PER_MIN")
def geocode(request):
    q = request.GET.get("q", "").strip()[:200]
    if len(q) < 3:
        return JsonResponse({"results": []})
    try:
        return JsonResponse({"results": geocoding.search_places(q)})
    except ServiceError as exc:
        return _error(str(exc), exc.status)


@require_POST
@rate_limit("analyze", "RATE_LIMIT_ANALYZE_PER_MIN")
def analyze(request):
    if request.content_type != "application/json":
        return _error("Send the request as application/json.", 415)
    try:
        length = int(request.META.get("CONTENT_LENGTH") or 0)
    except ValueError:
        length = 0
    if length > MAX_BODY_BYTES:
        return _error("Request is too large.", 413)
    try:
        params = parse_analyze_request(request.body)
    except ValidationError as exc:
        return _error("Please fix the highlighted fields.", 400, fields=exc.errors)
    capped = global_daily_cap("analyze", "ANALYZE_GLOBAL_DAILY_LIMIT")
    if capped:
        return capped
    try:
        result = run_analysis(params["origin"], params["destination"], params["departure"], params["vehicle"],
                              params["interval_mi"], routing.get_routes, weather.fetch_series, units=params["units"])
    except ServiceError as exc:
        return _error(str(exc), exc.status)
    except Exception:  # never leak internals to the browser
        log.exception("Unexpected error while analysing a trip")
        return _error("Something went wrong on the server. Please try again.", 500)
    result.update(meta=_meta(params), origin=params["origin"], destination=params["destination"])
    return JsonResponse(result)
