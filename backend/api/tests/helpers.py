"""Shared test helpers: a flexible-polyline encoder and fake provider answers shaped like the real APIs."""
import math


BASE_TS = 1_800_000_000  # a fixed hour-aligned unix time used by fake forecasts


def _enc_value(v):
    v = ~(v << 1) if v < 0 else v << 1
    out = ""
    while v >= 0x20:
        out += chr((0x20 | (v & 0x1F)) + 63)
        v >>= 5
    return out + chr(v + 63)


def encode_polyline(coords, precision=6):
    """Encoded polyline as returned by OSRM with geometries=polyline6 (test-only encoder)."""
    f = 10 ** precision
    out, last = "", [0, 0]
    for lat, lon in coords:
        cur = [round(lat * f), round(lon * f)]
        out += _enc_value(cur[0] - last[0]) + _enc_value(cur[1] - last[1])
        last = cur
    return out


def line(a, b, n=60, bend=0.0):
    """Polyline from a to b with a sideways bulge (in degrees) to make distinct routes."""
    pts = []
    for i in range(n + 1):
        t = i / n
        pts.append((a[0] + (b[0] - a[0]) * t + bend * math.sin(math.pi * t), a[1] + (b[1] - a[1]) * t))
    return pts


DALLAS, KC = (32.7767, -96.7970), (39.0997, -94.5786)


def osrm_route(coords, meters, seconds):
    return {"geometry": encode_polyline(coords), "distance": meters, "duration": seconds, "legs": [], "weight": seconds}


def osrm_answer(bends=(0.0, 1.5, -1.5)):
    """A /route/v1 answer shaped like OSRM's documented response."""
    return {"code": "Ok", "routes": [osrm_route(line(DALLAS, KC, bend=b), 5.0e5 + i * 2e4, 21600 + i * 1500)
                                     for i, b in enumerate(bends)],
            "waypoints": [{"name": "", "location": [DALLAS[1], DALLAS[0]]}, {"name": "", "location": [KC[1], KC[0]]}]}


def photon_feature(name, lat, lon, **props):
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
            "properties": {"name": name, **props}}


class FakeResp:
    def __init__(self, payload, status=200):
        self.status_code, self._p, self.text = status, payload, str(payload)[:200]

    def json(self):
        return self._p

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests
            raise requests.HTTPError(f"{self.status_code}")


def meteo_block(start_ts, hours=400, wind=10.0, rain=0.0, snow=0.0, wind_fn=None):
    times = [start_ts + 3600 * i for i in range(hours)]
    return {"hourly": {"time": times,
                       "wind_speed_10m": [wind_fn(i) if wind_fn else wind for i in range(hours)],
                       "rain": [rain] * hours, "showers": [0.0] * hours, "snowfall": [snow] * hours}}


VEHICLE = {"type": "tractor", "cargo_weight_lb": 42000, "gross_weight_lb": 78000, "height_ft": 13.5, "width_ft": 8.5,
           "length_ft": 70, "axle_count": 5, "trailer_count": 1, "weight_per_axle_lb": 15600}


def here_route(coords, meters, seconds, notices=None, rid="r"):
    """One route shaped like HERE Routing v8 (return=polyline,summary): one section with a flexible polyline."""
    from api.services import flexpolyline
    sec = {"id": f"{rid}-s1", "type": "vehicle", "transport": {"mode": "truck"},
           "summary": {"duration": seconds, "length": meters, "baseDuration": seconds},
           "polyline": flexpolyline.encode(coords)}
    if notices:
        sec["notices"] = notices
    return {"id": rid, "sections": [sec]}


def here_answer(bends=(0.0, 1.5, -1.5), notices=None):
    return {"routes": [here_route(line(DALLAS, KC, bend=b), 5.0e5 + i * 2e4, 21600 + i * 1500, notices if i == 1 else None, f"r{i}")
                       for i, b in enumerate(bends)]}
