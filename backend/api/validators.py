"""Input validation. Returns clean values or raises ValidationError with a field -> message dict."""
import json
import math
from datetime import datetime, timedelta, timezone

ALLOWED_INTERVALS = (10, 25, 50)  # miles (the UI shows km equivalents in metric mode)
ALLOWED_UNITS = ("imperial", "metric")
MAX_DEPARTURE_DAYS = 7  # the weather download covers 10 days, which leaves room for a multi-day trip
VEHICLE_TYPES = ("tractor", "straightTruck")

# (min, max) inclusive. Generous but sane limits. The API always works in miles/lb/ft internally;
# the web UI converts from km/kg/m before sending.
LIMITS = {
    "cargo_weight_lb": (1, 150_000),
    "gross_weight_lb": (1_000, 200_000),
    "height_ft": (6.0, 16.0),
    "width_ft": (5.0, 10.0),
    "length_ft": (10.0, 120.0),
    "axle_count": (2, 10),
    "trailer_count": (0, 3),
    "weight_per_axle_lb": (500, 50_000),
}
LABELS = {
    "cargo_weight_lb": "Cargo weight", "gross_weight_lb": "Gross vehicle weight", "height_ft": "Height",
    "width_ft": "Width", "length_ft": "Length", "axle_count": "Axle count", "trailer_count": "Trailer count",
    "weight_per_axle_lb": "Weight per axle",
}
UNITS = {"cargo_weight_lb": "lb", "gross_weight_lb": "lb", "height_ft": "ft", "width_ft": "ft", "length_ft": "ft",
         "weight_per_axle_lb": "lb"}


class ValidationError(Exception):
    def __init__(self, errors):
        super().__init__("Invalid input")
        self.errors = errors


def _place(value, name, errors):
    try:
        lat, lon = float(value["lat"]), float(value["lon"])
        if not (math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError
        return {"label": str(value.get("label") or f"{lat:.3f}, {lon:.3f}")[:200], "lat": lat, "lon": lon}
    except (KeyError, TypeError, ValueError, AttributeError):
        errors[name] = "Choose a place from the suggestions list."
        return None


def _number(raw, key, errors, errkey, integer=False):
    lo, hi = LIMITS[key]
    unit = f" {UNITS[key]}" if key in UNITS else ""
    try:
        if isinstance(raw, bool) or raw is None or raw == "":
            raise ValueError
        val = float(raw)
        if not math.isfinite(val):
            raise ValueError
        if integer and val != int(val):
            raise ValueError
    except (TypeError, ValueError):
        errors[errkey] = f"{LABELS[key]} is required" + (" (whole number)." if integer else ".")
        return None
    if not (lo <= val <= hi):
        errors[errkey] = f"{LABELS[key]} must be between {lo:,}{unit} and {hi:,}{unit}."
        return None
    return int(val) if integer else val


def parse_vehicle(data, errors):
    """Validate the `vehicle` object. Errors are keyed as `vehicle.<field>`."""
    if not isinstance(data, dict):
        errors["vehicle"] = "Vehicle details are required."
        return None
    v = {}
    vtype = data.get("type")
    if vtype not in VEHICLE_TYPES:
        errors["vehicle.type"] = "Choose a vehicle type."
    v["type"] = vtype
    for key, integer in (("cargo_weight_lb", False), ("gross_weight_lb", False), ("height_ft", False),
                         ("width_ft", False), ("length_ft", False), ("axle_count", True), ("trailer_count", True)):
        v[key] = _number(data.get(key), key, errors, f"vehicle.{key}", integer)
    if data.get("weight_per_axle_lb") in (None, ""):
        v["weight_per_axle_lb"] = None  # derived below
    else:
        v["weight_per_axle_lb"] = _number(data.get("weight_per_axle_lb"), "weight_per_axle_lb", errors,
                                          "vehicle.weight_per_axle_lb")
    cargo, gross = v["cargo_weight_lb"], v["gross_weight_lb"]
    if cargo is not None and gross is not None and cargo > gross:
        errors["vehicle.cargo_weight_lb"] = "Cargo weight cannot be more than the gross vehicle weight."
    if v["weight_per_axle_lb"] is None and gross is not None and v["axle_count"]:
        v["weight_per_axle_lb"] = round(gross / v["axle_count"])
    if v["type"] == "tractor" and v["trailer_count"] == 0:
        errors["vehicle.trailer_count"] = "A tractor needs at least 1 trailer. Choose 'Straight truck' otherwise."
    if v["type"] == "straightTruck" and v["trailer_count"] and v["trailer_count"] > 1:
        errors["vehicle.trailer_count"] = "A straight truck can pull at most 1 trailer."
    return v


def parse_analyze_request(body_bytes):
    try:
        data = json.loads(body_bytes or b"{}")
        if not isinstance(data, dict):
            raise ValueError
    except (ValueError, UnicodeDecodeError):
        raise ValidationError({"body": "Request body must be valid JSON."})

    errors = {}
    origin = _place(data.get("origin"), "origin", errors)
    destination = _place(data.get("destination"), "destination", errors)

    departure = None
    try:
        raw = data.get("departure")
        if not isinstance(raw, str):
            raise ValueError
        departure = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if departure.tzinfo is None:
            departure = departure.replace(tzinfo=timezone.utc)
        departure = departure.astimezone(timezone.utc)
        now = datetime.now(timezone.utc)
        if departure < now - timedelta(hours=24):
            errors["departure"] = "Departure cannot be more than 24 hours in the past."
        elif departure > now + timedelta(days=MAX_DEPARTURE_DAYS):
            errors["departure"] = f"Weather is only loaded for about {MAX_DEPARTURE_DAYS} days ahead. Pick an earlier departure."
    except ValueError:
        errors["departure"] = "Enter a valid departure date and time."

    vehicle = parse_vehicle(data.get("vehicle"), errors)

    interval = data.get("interval_miles", 25)
    if isinstance(interval, bool) or interval not in ALLOWED_INTERVALS:
        errors["interval_miles"] = "Checkpoint spacing must be 10, 25 or 50 miles."

    units = data.get("units", "imperial")
    if units not in ALLOWED_UNITS:
        errors["units"] = "Units must be 'imperial' or 'metric'."

    if origin and destination and origin["lat"] == destination["lat"] and origin["lon"] == destination["lon"]:
        errors["destination"] = "Origin and destination must be different."
    if errors:
        raise ValidationError(errors)
    return {"origin": origin, "destination": destination, "departure": departure,
            "vehicle": vehicle, "interval_mi": interval, "units": units}
