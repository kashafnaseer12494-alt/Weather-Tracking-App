"""Live smoke test of the outside services (routing, place search, weather):  python manage.py check_providers"""
from datetime import datetime, timedelta, timezone

from django.core.management.base import BaseCommand

from api.services import geocoding, routing, weather
from api.services.errors import ServiceError


class Command(BaseCommand):
    help = "Calls routing (HERE if HERE_API_KEY is set, otherwise OSRM), Photon (place search) and Open-Meteo (weather) once each."

    def handle(self, *args, **opts):
        ok = True
        provider = "HERE truck routing" if routing.provider_info()["provider"] == "here" else "OSRM routing"
        for name, fn in (("Photon place search", self.geo), (provider, self.route), ("Open-Meteo weather", self.wx)):
            try:
                self.stdout.write(self.style.SUCCESS(f"OK    {name}: {fn()}"))
            except ServiceError as exc:
                ok = False
                self.stdout.write(self.style.ERROR(f"FAIL  {name}: {exc}"))
        self.stdout.write("Note: " + routing.provider_info()["note"])
        if not ok:
            raise SystemExit(1)

    def geo(self):
        res = geocoding.search_places("Dallas, Texas", 1)
        return res[0]["label"] if res else "no result"

    def route(self):
        o = {"lat": 32.7767, "lon": -96.7970}
        d = {"lat": 41.8781, "lon": -87.6298}  # Dallas -> Chicago: a long trip where alternatives usually exist
        vehicle = {"type": "tractor", "cargo_weight_lb": 42000, "gross_weight_lb": 78000, "height_ft": 13.5, "width_ft": 8.5,
                   "length_ft": 70, "axle_count": 5, "trailer_count": 1, "weight_per_axle_lb": 15600}
        routes = routing.get_routes(o, d, vehicle, datetime.now(timezone.utc) + timedelta(hours=2))
        note = "" if len(routes) >= 3 else "  (fewer than 3: the provider found no more distinct routes)"
        return f"{len(routes)} route(s), first {routes[0]['distance_mi']:.0f} mi{note}"

    def wx(self):
        pts = [{"lat": 32.78, "lon": -96.80}]
        series = weather.fetch_series(pts)
        w = weather.value_at(series[weather.series_key(32.78, -96.80)], datetime.now(timezone.utc).timestamp())
        return f"wind {w['wind_mph']} mph" if w else "no data for now"
