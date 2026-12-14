"""Route summaries and ranking.

Eligibility for a safe recommendation (all required):
  - no vehicle-restriction warnings from the routing provider
  - complete weather coverage (zero miles without forecast data)
  - no No Travel miles

Eligible routes are ranked, first difference decides:
  1. Fewest Severe-risk miles
  2. Fewest High-risk miles
  3. Lowest average risk (mile-weighted, 0 = Low ... 4 = No Travel)
  4. Shortest travel time
Ineligible routes always rank after eligible ones. Among themselves they are ordered by No Travel miles first, then the same
four criteria, with miles that have no forecast counted as Severe (never as safe).
If no route is eligible: "No reliable safe recommendation available."
If every route has No Travel conditions: DO NOT DEPART.
"""
from .risk import LEVEL_LABELS, SEVERE

UNKNOWN_RANK_LEVEL = SEVERE
KM_PER_MILE = 1.609344


def summarize(checkpoints, total_miles, duration_s, violations=None):
    """Mile-weighted risk numbers for one route. Each checkpoint covers the miles around it."""
    miles = {label: 0.0 for label in LEVEL_LABELS}
    unknown = 0.0
    weighted_known = known = 0.0
    max_level = 0
    for cp in checkpoints:
        seg = cp["segment_miles"]
        lvl = cp["risk"]["level"] if cp["risk"] else None
        if lvl is None:
            unknown += seg
            continue
        miles[LEVEL_LABELS[lvl]] += seg
        weighted_known += lvl * seg
        known += seg
        max_level = max(max_level, lvl)
    total = known + unknown
    rank_weighted = weighted_known + UNKNOWN_RANK_LEVEL * unknown
    return {
        "miles_by_level": {**{k: round(v, 1) for k, v in miles.items()}, "Unknown": round(unknown, 1)},
        "no_travel_miles": round(miles["No Travel"], 1),
        "severe_miles": round(miles["Severe"], 1),
        "high_miles": round(miles["High"], 1),
        "unknown_miles": round(unknown, 1),
        "avg_risk": round(weighted_known / known, 3) if known else None,          # known miles only (display)
        "avg_risk_ranking": round(rank_weighted / total, 3) if total else None,  # unknown counted as Severe
        "max_level": max_level,
        "max_label": LEVEL_LABELS[max_level] if known else "Unknown",
        "has_no_travel": miles["No Travel"] > 0,
        "distance_mi": round(total_miles, 1),
        "duration_s": round(duration_s),
        "restriction_violations": len(violations or []),
    }


CRITERIA = [
    ("severe_miles", "Severe miles"),
    ("high_miles", "High miles"),
    ("avg_risk", "average risk"),
    ("duration_s", "travel time"),
]
NO_RELIABLE = "No reliable safe recommendation available."


def eligible(summary):
    return (not summary["restriction_violations"] and summary["unknown_miles"] == 0
            and summary["no_travel_miles"] == 0 and summary["avg_risk"] is not None)


def _vals(summary):
    """Numbers used for ordering. Unknown miles count as Severe so missing weather can never look better than known weather.
    For eligible routes unknown miles are 0, so these equal the displayed numbers."""
    ranking_risk = summary["avg_risk_ranking"]
    return {
        "severe_miles": round(summary["severe_miles"] + summary["unknown_miles"], 1),
        "high_miles": round(summary["high_miles"], 1),
        "avg_risk": round(ranking_risk if ranking_risk is not None else 4, 2),
        "duration_s": round(summary["duration_s"] / 60),  # whole minutes
    }


def _key(summary):
    v = _vals(summary)
    # No Travel miles only differ from 0 for ineligible routes (the "least bad" order, e.g. for DO NOT DEPART).
    return (0 if eligible(summary) else 1, round(summary["no_travel_miles"], 1)) + tuple(v[c[0]] for c in CRITERIA)


def _dist(miles, units, decimals=1):
    """Format a distance for the user's unit system. Internally everything is in miles."""
    if units == "metric":
        return f"{miles * KM_PER_MILE:.{decimals}f} km"
    return f"{miles:.{decimals}f} mi"


def _fmt(field, value, units="imperial"):
    if field == "duration_s":
        h, m = divmod(int(value), 60)
        return f"{h}h {m:02d}m"
    if field == "avg_risk":
        return f"{value:.2f}"
    return _dist(value, units)


def recommend(routes, units="imperial"):
    """Return the recommendation block and set `rank` on each route. `routes` already contain `summary`."""
    ranked = sorted(routes, key=lambda r: _key(r["summary"]))
    best = ranked[0]
    bs = best["summary"]
    vals = {r["id"]: _vals(r["summary"]) for r in ranked}
    reasons = []
    ok = [r for r in ranked if eligible(r["summary"])]

    do_not_depart = all(r["summary"]["has_no_travel"] for r in routes)
    rec_route = None
    if do_not_depart:
        headline = "DO NOT DEPART: every available route has No Travel weather conditions."
        reasons.append(f"All {len(routes)} route(s) reach No Travel conditions for this vehicle and departure time. "
                       f"{best['name']} has the fewest No Travel miles ({_dist(bs['no_travel_miles'], units)}), "
                       f"but it is still not safe to drive.")
        reasons.append("Change the departure time (use the 0-48 h forecast slider to see when conditions ease) or postpone the trip.")
    elif not ok:
        headline = NO_RELIABLE
        for r in routes:
            s_ = r["summary"]
            why = []
            if s_["restriction_violations"]:
                why.append("vehicle restriction warning")
            if s_["unknown_miles"] > 0:
                why.append(f"no forecast data for {_dist(s_['unknown_miles'], units, 0)}")
            if s_["no_travel_miles"] > 0:
                why.append("No Travel conditions")
            reasons.append(f"{r['name']} is not eligible: {', '.join(why)}.")
        reasons.append("Try a different departure time or verify conditions and restrictions before departing.")
    else:
        rec_route = ok[0]
        best, bs = rec_route, rec_route["summary"]
        headline = f"{best['name']} is the safest route for this trip."
        for other in ranked:
            if other is best:
                continue
            if not eligible(other["summary"]):
                why = []
                if other["summary"]["restriction_violations"]:
                    why.append("has a vehicle restriction warning")
                if other["summary"]["unknown_miles"] > 0:
                    why.append("has incomplete weather data")
                if other["summary"]["no_travel_miles"] > 0:
                    why.append("has No Travel conditions")
                reasons.append(f"{other['name']} is not eligible: it {' and '.join(why)}.")
                continue
            for field, label in CRITERIA:
                a, b = vals[best["id"]][field], vals[other["id"]][field]
                if a != b:
                    if field == "duration_s":
                        reasons.append(f"Compared with {other['name']}, all weather-risk measures tie, and {best['name']} is faster "
                                       f"({_fmt(field, a, units)} vs {_fmt(field, b, units)}).")
                    else:
                        unit_word = "km" if units == "metric" else "miles"
                        reasons.append(f"Compared with {other['name']}: fewer {label.replace('miles', unit_word)} ({_fmt(field, a, units)} vs {_fmt(field, b, units)}).")
                    break
            else:
                reasons.append(f"{other['name']} scores the same as {best['name']} on every measure.")

    ranking = [{"id": r["id"], "rank": i + 1} for i, r in enumerate(ranked)]
    for item in ranking:
        next(r for r in routes if r["id"] == item["id"])["rank"] = item["rank"]
    return {
        "route_id": rec_route["id"] if rec_route else None,
        "least_bad_route_id": ranked[0]["id"],
        "do_not_depart": do_not_depart,
        "no_reliable": (not do_not_depart) and not ok,
        "headline": headline,
        "reasons": reasons,
        "ranking": ranking,
    }
