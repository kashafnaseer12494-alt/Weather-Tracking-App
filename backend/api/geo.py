"""Small geometry helpers: distances along a route and sampling points every N miles."""
import math

EARTH_RADIUS_MI = 3958.8


def haversine_mi(a, b):
    """Great-circle distance in miles between (lat, lon) pairs."""
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS_MI * math.asin(math.sqrt(h))


def cumulative_miles(coords):
    """Miles from the start for every vertex of a (lat, lon) polyline."""
    cum = [0.0]
    for prev, cur in zip(coords, coords[1:]):
        cum.append(cum[-1] + haversine_mi(prev, cur))
    return cum


def point_at(coords, cum, target):
    """(lat, lon) located `target` miles along the polyline."""
    if target <= 0:
        return coords[0]
    if target >= cum[-1]:
        return coords[-1]
    lo, hi = 0, len(cum) - 1
    while hi - lo > 1:  # binary search for the surrounding vertices
        mid = (lo + hi) // 2
        if cum[mid] <= target:
            lo = mid
        else:
            hi = mid
    span = cum[hi] - cum[lo] or 1e-9
    t = (target - cum[lo]) / span
    return (coords[lo][0] + (coords[hi][0] - coords[lo][0]) * t,
            coords[lo][1] + (coords[hi][1] - coords[lo][1]) * t)


def sample_checkpoints(coords, interval_mi):
    """Checkpoints at 0, interval, 2*interval ... and always the final point."""
    cum = cumulative_miles(coords)
    total = cum[-1]
    miles = []
    m = 0.0
    while m < total - 0.5:  # skip a checkpoint closer than half a mile to the end
        miles.append(m)
        m += interval_mi
    miles.append(total)
    points = []
    for m in miles:
        lat, lon = point_at(coords, cum, m)
        points.append({"mile": m, "lat": lat, "lon": lon})
    return points, cum


def thin_geometry(coords, cum, max_points=1500):
    """Reduce polyline size for the browser. Each point keeps its mile marker: [lat, lon, mile]."""
    n = len(coords)
    step = max(1, math.ceil(n / max_points))
    idx = list(range(0, n, step))
    if idx[-1] != n - 1:
        idx.append(n - 1)
    return [[round(coords[i][0], 5), round(coords[i][1], 5), round(cum[i], 2)] for i in idx]
