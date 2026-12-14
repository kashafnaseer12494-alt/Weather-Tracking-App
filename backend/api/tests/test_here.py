"""HERE truck routing: parsing, 3 distinct routes, restriction notices, errors, key safety. No network is used."""
from datetime import datetime, timedelta, timezone
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from api.services import flexpolyline, here, routing
from api.services.errors import ServiceError

from .helpers import DALLAS, KC, VEHICLE, FakeResp, here_answer, here_route, line

ORIGIN = {"lat": DALLAS[0], "lon": DALLAS[1]}
DEST = {"lat": KC[0], "lon": KC[1]}
DEP = datetime.now(timezone.utc) + timedelta(hours=3)
KEY = "SECRET-TEST-KEY-123"


def _get(payload, status=200):
    return mock.patch("api.services.here.requests.get", return_value=FakeResp(payload, status))


@override_settings(HERE_API_KEY=KEY, HERE_URL="https://here.test/v8/routes", HERE_ALTERNATIVES=5)
class HereRoutes(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def test_flexible_polyline_matches_here_documentation_example(self):
        pts = flexpolyline.decode("BFoz5xJ67i1B1B7PzIhaxL7Y")  # example from HERE's flexible-polyline docs
        self.assertEqual(pts[0], (50.10228, 8.69821))
        self.assertEqual(len(pts), 4)
        sample = [(50.1, 8.69), (-33.86, 151.2), (0.0, -0.00001)]
        self.assertEqual(flexpolyline.decode(flexpolyline.encode(sample)), sample)
        for bad in ("", "B", "BF!!", "BFo"):
            with self.assertRaises(ValueError):
                flexpolyline.decode(bad)

    def test_three_distinct_routes_are_returned(self):
        with _get(here_answer()):
            routes = here.get_routes(ORIGIN, DEST, VEHICLE, DEP)
        self.assertEqual(len(routes), 3)
        self.assertEqual([r["duration_s"] for r in routes], sorted(r["duration_s"] for r in routes))
        self.assertTrue(all(len(r["coords"]) > 10 and r["distance_mi"] > 100 for r in routes))
        self.assertEqual(len({round(r["distance_mi"], 1) for r in routes}), 3)

    def test_request_is_truck_aware_and_uses_metric_units(self):
        with _get(here_answer()) as g:
            here.get_routes(ORIGIN, DEST, VEHICLE, DEP)
        params = g.call_args.kwargs["params"]
        self.assertEqual(params["transportMode"], "truck")
        self.assertEqual(params["alternatives"], 5)
        self.assertEqual(params["vehicle[grossWeight]"], round(78000 * 0.45359237))
        self.assertEqual(params["vehicle[height]"], round(13.5 * 30.48))      # centimetres
        self.assertEqual(params["vehicle[width]"], round(8.5 * 30.48))
        self.assertEqual(params["vehicle[length]"], round(70 * 30.48))
        self.assertEqual(params["vehicle[axleCount]"], 5)
        self.assertEqual(params["vehicle[trailerCount]"], 1)
        self.assertEqual(params["vehicle[type]"], "tractor")
        self.assertEqual(params["vehicle[weightPerAxle]"], round(15600 * 0.45359237))
        self.assertEqual(params["apiKey"], KEY)
        self.assertRegex(params["departureTime"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")

    def test_past_departure_is_moved_to_now(self):
        with _get(here_answer()) as g:
            here.get_routes(ORIGIN, DEST, VEHICLE, datetime.now(timezone.utc) - timedelta(hours=5))
        sent = datetime.strptime(g.call_args.kwargs["params"]["departureTime"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        self.assertLess(abs((sent - datetime.now(timezone.utc)).total_seconds()), 5)

    def test_duplicate_routes_are_dropped_not_padded(self):
        same = line(DALLAS, KC)
        answer = {"routes": [here_route(same, 5.0e5, 21600, rid="a"), here_route(same, 5.0e5, 21600, rid="b"),
                             here_route(line(DALLAS, KC, bend=2.0), 5.4e5, 23000, rid="c")]}
        with _get(answer):
            routes = here.get_routes(ORIGIN, DEST, VEHICLE, DEP)
        self.assertEqual(len(routes), 2)

    def test_only_one_route_when_here_finds_one(self):
        with _get({"routes": here_answer()["routes"][:1]}):
            self.assertEqual(len(here.get_routes(ORIGIN, DEST, VEHICLE, DEP)), 1)

    def test_extra_alternatives_are_trimmed_to_three(self):
        with _get(here_answer(bends=(0, 1.0, -1.0, 2.0, -2.0))):
            self.assertEqual(len(here.get_routes(ORIGIN, DEST, VEHICLE, DEP)), 3)

    def test_critical_notice_becomes_restriction_violation(self):
        notices = [{"title": "Violated vehicle restriction", "code": "violatedVehicleRestriction", "severity": "critical"},
                   {"title": "just info", "code": "something", "severity": "info"}]
        with _get(here_answer(notices=notices)):
            routes = here.get_routes(ORIGIN, DEST, VEHICLE, DEP)
        flagged = [r for r in routes if r["violations"]]
        self.assertEqual(len(flagged), 1)
        self.assertEqual(flagged[0]["violations"], [{"code": "violatedVehicleRestriction", "title": "Violated vehicle restriction"}])
        self.assertEqual([r["violations"] for r in routes if r is not flagged[0]], [[], []])

    def test_multi_section_route_is_joined_and_summed(self):
        a, b = line(DALLAS, (36.0, -95.5), n=30), line((36.0, -95.5), KC, n=30)
        r1, r2 = here_route(a, 3e5, 10000), here_route(b, 2e5, 9000)
        route = {"id": "x", "sections": r1["sections"] + r2["sections"]}
        parsed = here.parse_route(route)
        self.assertEqual(parsed["duration_s"], 19000)
        self.assertAlmostEqual(parsed["distance_mi"], 5e5 / 1609.344, places=3)
        self.assertEqual(len(parsed["coords"]), len(a) + len(b) - 1)

    def test_no_route_and_unmatched_place_errors(self):
        with _get({"routes": [], "notices": [{"code": "couldNotMatchOrigin", "severity": "critical"}]}):
            with self.assertRaises(ServiceError) as c:
                here.get_routes(ORIGIN, DEST, VEHICLE, DEP)
        self.assertEqual(c.exception.status, 422)
        self.assertIn("road", str(c.exception))
        cache.clear()
        with _get({"routes": [], "notices": [{"code": "noRouteFound"}]}):
            with self.assertRaises(ServiceError) as c:
                here.get_routes(ORIGIN, DEST, VEHICLE, DEP)
        self.assertEqual(c.exception.status, 422)

    def test_http_errors_are_safe_and_never_contain_the_key(self):
        for status, expect in ((401, 503), (403, 503), (429, 503), (400, 422), (500, 502)):
            cache.clear()
            with _get({"title": f"secret {KEY}"}, status):
                with self.assertRaises(ServiceError) as c:
                    here.get_routes(ORIGIN, DEST, VEHICLE, DEP)
            self.assertEqual(c.exception.status, expect, status)
            self.assertNotIn(KEY, str(c.exception))

    def test_network_error_does_not_leak_url_or_key(self):
        import requests
        with mock.patch("api.services.here.requests.get", side_effect=requests.ConnectionError(f"https://x?apiKey={KEY}")):
            with self.assertRaises(ServiceError) as c:
                here.get_routes(ORIGIN, DEST, VEHICLE, DEP)
        self.assertNotIn(KEY, str(c.exception))

    def test_unreadable_answer(self):
        with _get({"routes": [{"id": "bad", "sections": [{"polyline": "!!", "summary": {"duration": 1, "length": 1}}]}]}):
            with self.assertRaises(ServiceError):
                here.get_routes(ORIGIN, DEST, VEHICLE, DEP)

    def test_results_are_cached_without_the_key(self):
        with _get(here_answer()) as g:
            here.get_routes(ORIGIN, DEST, VEHICLE, DEP)
            here.get_routes(ORIGIN, DEST, VEHICLE, DEP)
        self.assertEqual(g.call_count, 1)
        self.assertFalse(any(KEY in k for k in getattr(cache, "_cache", {})))

    def test_dispatcher_and_provider_info(self):
        with _get(here_answer()):
            self.assertEqual(len(routing.get_routes(ORIGIN, DEST, VEHICLE, DEP)), 3)
        info = routing.provider_info()
        self.assertEqual((info["provider"], info["truck_restrictions_checked"], info["uses_departure_time"]), ("here", True, True))
        self.assertNotIn(KEY, str(info))

    @override_settings(HERE_API_KEY="")
    def test_without_key_osrm_car_routing_is_reported(self):
        info = routing.provider_info()
        self.assertEqual((info["provider"], info["truck_restrictions_checked"]), ("osrm", False))


class KeyHygiene(SimpleTestCase):
    def test_here_key_is_server_only(self):
        import pathlib
        import re
        project = pathlib.Path(__file__).resolve().parents[3]
        front = project / "frontend"
        if front.exists():
            for path in list((front / "src").rglob("*")) + [front / ".env.example", front / "vite.config.js"]:
                if path.is_file():
                    self.assertNotRegex(path.read_text(encoding="utf-8", errors="ignore"), r"HERE_API_KEY|apiKey|hereapi",
                                        f"{path.name} must not mention the HERE key")
        example = (project / "backend" / ".env.example").read_text()
        self.assertRegex(example, r"(?m)^HERE_API_KEY=\s*$")  # a blank placeholder, never a real key
        self.assertEqual([q for q in project.rglob(".env") if "node_modules" not in q.parts and ".venv" not in q.parts], [])
