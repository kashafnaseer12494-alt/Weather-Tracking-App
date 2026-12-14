"""Weather risk rules, exactly as written in the project PDF.

Levels are integers so they can be compared and averaged:
    0 Low, 1 Moderate, 2 High, 3 Severe, 4 No Travel   (None = Unknown, i.e. no forecast data)

Boundary convention (the PDF ranges such as "25-34" leave gaps for decimals like 34.5):
each level starts at its lower bound, so wind 34.9 is Moderate and 35.0 is High.
The one exception is the top rain/snow level, which the PDF writes as ">1.00" and ">3.0":
exactly 1.00 in/hr rain is still Severe, and anything above is No Travel.
"""

LOW, MODERATE, HIGH, SEVERE, NO_TRAVEL = range(5)
LEVEL_LABELS = ["Low", "Moderate", "High", "Severe", "No Travel"]

HEAVY_LOAD_NO_TRAVEL_LB = 30_000   # wind 45-54 mph and load above this -> No Travel
HEAVY_LOAD_SEVERE_LB = 40_000      # wind 35-44 mph and load above this -> Severe


def wind_level(mph):
    if mph >= 55:
        return NO_TRAVEL
    if mph >= 45:
        return SEVERE
    if mph >= 35:
        return HIGH
    if mph >= 25:
        return MODERATE
    return LOW


def rain_level(in_per_hr):
    if in_per_hr > 1.00:
        return NO_TRAVEL
    if in_per_hr >= 0.50:
        return SEVERE
    if in_per_hr >= 0.25:
        return HIGH
    if in_per_hr >= 0.10:
        return MODERATE
    return LOW


def snow_level(in_per_hr):
    if in_per_hr > 3.0:
        return NO_TRAVEL
    if in_per_hr >= 2.0:
        return SEVERE
    if in_per_hr >= 1.0:
        return HIGH
    if in_per_hr >= 0.5:
        return MODERATE
    return LOW


def apply_load_rules(wind_mph, wind_lvl, load_lb):
    """Return (level, changed). Only ever raises the wind level, never lowers it."""
    if wind_mph >= 55:
        return NO_TRAVEL, wind_lvl != NO_TRAVEL
    if 45 <= wind_mph < 55 and load_lb > HEAVY_LOAD_NO_TRAVEL_LB:
        return NO_TRAVEL, wind_lvl != NO_TRAVEL
    if 35 <= wind_mph < 45 and load_lb > HEAVY_LOAD_SEVERE_LB:
        return max(wind_lvl, SEVERE), wind_lvl < SEVERE
    return wind_lvl, False


def classify(wind_mph, rain_in_hr, snow_in_hr, load_lb):
    """Classify one checkpoint. The overall level is the worst of wind, rain and snow.

    Any input may be None (= no forecast value). Missing data is NEVER treated as safe:
      * if the values we do have already give No Travel, the answer is No Travel;
      * otherwise the checkpoint is "Unknown" (level None). `lower_bound` records the worst level
        implied by the data we do have, so the UI can still show it.
    """
    missing = [n for n, v in (("wind", wind_mph), ("rain", rain_in_hr), ("snow", snow_in_hr)) if v is None]
    wind_lvl, load_adjusted = (None, False)
    if wind_mph is not None:
        wind_lvl, load_adjusted = apply_load_rules(wind_mph, wind_level(wind_mph), load_lb)
    rain_lvl = rain_level(rain_in_hr) if rain_in_hr is not None else None
    snow_lvl = snow_level(snow_in_hr) if snow_in_hr is not None else None
    known = [l for l in (wind_lvl, rain_lvl, snow_lvl) if l is not None]
    worst_known = max(known) if known else None

    if missing and worst_known != NO_TRAVEL:
        level, label = None, "Unknown"
    else:
        level, label = worst_known, LEVEL_LABELS[worst_known]
    drivers = ([name for name, lvl in (("wind", wind_lvl), ("rain", rain_lvl), ("snow", snow_lvl))
                if lvl is not None and lvl == level and level > LOW] if level is not None else [])
    return {
        "level": level,
        "label": label,
        "wind": wind_lvl,
        "rain": rain_lvl,
        "snow": snow_lvl,
        "drivers": drivers,
        "load_adjusted": load_adjusted,
        "missing": missing,
        "lower_bound": worst_known,
    }
