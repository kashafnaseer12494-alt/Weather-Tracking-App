"""Service tests with mocked HTTP answers shaped like the real OSRM, Photon and Open-Meteo responses."""
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from api.services import geocoding, polyline, routing, throttle, weather
from api.services.errors import ServiceError
from .helpers import (BASE_TS, DALLAS, KC, VEHICLE, FakeResp, encode_polyline, line, meteo_block, osrm_answer, osrm_route,
                      photon_feature)


class PolylineTests(SimpleTestCase):
    def test_decodes_known_polyline(self):
        # Classic example from Google's polyline documentation (precision 5).
        pts = polyline.decode("_p~iF~ps|U_ulLnnqC_mqNvxq`@", 5)
        expected = [(38.5, -120.2), (40.7, -120.95), (43.252, -126.453)]
        for (a, b), (c, d) in zip(pts, expected):
            self.assertAlmostEqual(a, c, places=5)
            self.assertAlmostEqual(b, d, places=5)

    def test_roundtrip_precision_6(self):
        coords = line(DALLAS, KC, n=30)
        out = polyline.decode(encode_polyline(coords), 6)
        self.assertEqual(len(out), len(coords))
        for (a, b), (c, d) in zip(coords, out):
            self.assertAlmostEqual(a, c, places=6)
            self.assertAlmostEqual(b, d, places=6)

    def test_bad_input_raises(self):
        for bad in ("", "\x01\x02", "_p~iF~ps|U_ulLn", None):
            with self.assertRaises(ValueError):
                polyline.decode(bad)


@override_settings(OPEN_METEO_API_KEY="")
class WeatherServiceTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    @patch("api.services.weather.requests.get")
    def test_multi_location_response_and_cache(self, get):
        get.return_value = FakeResp([meteo_block(BASE_TS, wind=12), meteo_block(BASE_TS, wind=40)])
        pts = [{"lat": 32.78, "lon": -96.80}, {"lat": 35.0, "lon": -97.0}]
        out = weather.fetch_series(pts)
        self.assertEqual(out[weather.series_key(35.0, -97.0)]["wind"][0], 40)
        weather.fetch_series(pts)
        self.assertEqual(get.call_count, 1)

    @patch("api.services.weather.requests.get")
    def test_null_values_stay_none_never_zero(self, get):
        block = meteo_block(BASE_TS, hours=3)
        block["hourly"]["wind_speed_10m"][1] = None
        block["hourly"]["rain"][2] = None
        get.return_value = FakeResp(block)
        s = weather.fetch_series([{"lat": 1.0, "lon": 2.0}])[weather.series_key(1.0, 2.0)]
        self.assertIsNone(weather.value_at(s, BASE_TS + 3600)["wind_mph"])
        self.assertIsNone(weather.value_at(s, BASE_TS + 7200)["rain_in_hr"])

    @patch("api.services.weather.requests.get")
    def test_partial_failure_leaves_points_missing(self, get):
        import requests as rq
        pts = [{"lat": i * 0.1 + 30, "lon": -90.0} for i in range(45)]  # 2 chunks of 40
        get.side_effect = [FakeResp([meteo_block(BASE_TS)] * 40), rq.ConnectionError("x")]
        out = weather.fetch_series(pts)
        self.assertEqual(len(out), 40)

    @patch("api.services.weather.requests.get")
    def test_total_failure_raises(self, get):
        import requests as rq
        get.side_effect = rq.ConnectionError("down")
        with self.assertRaises(ServiceError):
            weather.fetch_series([{"lat": 1.0, "lon": 2.0}])

    @patch("api.services.weather.requests.get")
    def test_rate_limited_upstream_is_503(self, get):
        get.return_value = FakeResp({}, 429)
        with self.assertRaises(ServiceError) as cm:
            weather.fetch_series([{"lat": 1.0, "lon": 2.0}])
        self.assertEqual(cm.exception.status, 503)

    def test_value_at_outside_forecast_is_none(self):
        s = {"times": [0, 3600], "wind": [1, 2], "rain": [0, 0], "snow": [0, 0]}
        self.assertEqual(weather.value_at(s, 3600)["wind_mph"], 2)
        self.assertIsNone(weather.value_at(s, 10 * 3600))
        self.assertIsNone(weather.value_at(None, 0))


@override_settings(OSRM_URL="https://osrm.test", OSRM_PROFILE="driving", OSRM_SNAP_RADIUS_M=5000, APP_CONTACT="")
class RoutingServiceTests(SimpleTestCase):
    dep = datetime.now(timezone.utc) + timedelta(hours=3)
    o, d = {"lat": DALLAS[0], "lon": DALLAS[1]}, {"lat": KC[0], "lon": KC[1]}

    def setUp(self):
        cache.clear()

    @patch("api.services.routing.requests.get")
    def test_three_alternatives_parsed(self, get):
        get.return_value = FakeResp(osrm_answer())
        out = routing.get_routes(self.o, self.d, VEHICLE, self.dep)
        self.assertEqual(len(out), 3)
        self.assertLessEqual(out[0]["duration_s"], out[1]["duration_s"])
        self.assertAlmostEqual(out[0]["distance_mi"], 5.0e5 / 1609.344, places=3)
        self.assertAlmostEqual(out[0]["coords"][0][0], DALLAS[0], places=5)
        self.assertEqual(out[0]["violations"], [])           # OSRM cannot report truck restrictions

    @patch("api.services.routing.requests.get")
    def test_request_shape_has_no_key_and_no_vehicle_data(self, get):
        get.return_value = FakeResp(osrm_answer())
        routing.get_routes(self.o, self.d, VEHICLE, self.dep)
        url = get.call_args.args[0]
        params = get.call_args.kwargs["params"]
        self.assertEqual(url, f"https://osrm.test/route/v1/driving/{DALLAS[1]:.6f},{DALLAS[0]:.6f};{KC[1]:.6f},{KC[0]:.6f}")
        self.assertEqual((params["geometries"], params["overview"], params["alternatives"]), ("polyline6", "full", 3))
        self.assertEqual(params["radiuses"], "5000;5000")
        self.assertFalse(any("key" in k.lower() or "vehicle" in k.lower() for k in params))
        self.assertTrue(get.call_args.kwargs["headers"]["User-Agent"].startswith("Haulcast/"))

    @override_settings(APP_CONTACT="ops@example.test")
    @patch("api.services.routing.requests.get")
    def test_user_agent_includes_contact(self, get):
        get.return_value = FakeResp(osrm_answer())
        routing.get_routes(self.o, self.d, VEHICLE, self.dep)
        self.assertIn("ops@example.test", get.call_args.kwargs["headers"]["User-Agent"])

    @patch("api.services.routing.requests.get")
    def test_identical_requests_are_cached(self, get):
        get.return_value = FakeResp(osrm_answer())
        routing.get_routes(self.o, self.d, VEHICLE, self.dep)
        routing.get_routes(self.o, self.d, {**VEHICLE, "cargo_weight_lb": 1}, self.dep + timedelta(hours=5))
        self.assertEqual(get.call_count, 1)

    @patch("api.services.routing.requests.get")
    def test_failures_are_not_cached(self, get):
        get.return_value = FakeResp({"code": "NoRoute"}, 400)
        with self.assertRaises(ServiceError):
            routing.get_routes(self.o, self.d, VEHICLE, self.dep)
        get.return_value = FakeResp(osrm_answer())
        self.assertEqual(len(routing.get_routes(self.o, self.d, VEHICLE, self.dep)), 3)

    @patch("api.services.routing.requests.get")
    def test_fewer_routes_are_not_padded(self, get):
        get.return_value = FakeResp(osrm_answer(bends=(0.0,)))
        self.assertEqual(len(routing.get_routes(self.o, self.d, VEHICLE, self.dep)), 1)

    @patch("api.services.routing.requests.get")
    def test_duplicate_routes_are_merged(self, get):
        ans = osrm_answer(bends=(0.0, 0.0))
        for r in ans["routes"]:
            r["duration"], r["distance"] = 21600, 500000
        get.return_value = FakeResp(ans)
        self.assertEqual(len(routing.get_routes(self.o, self.d, VEHICLE, self.dep)), 1)

    @patch("api.services.routing.requests.get")
    def test_same_road_with_tiny_differences_is_merged(self, get):
        # Different distance/duration numbers but the geometry runs along the same road: not a distinct route.
        ans = osrm_answer(bends=(0.0, 0.0, 1.5))
        ans["routes"][1] = osrm_route(line(DALLAS, KC, bend=0.0, n=80), 5.0e5 + 4000, 21600 + 200)
        get.return_value = FakeResp(ans)
        out = routing.get_routes(self.o, self.d, VEHICLE, self.dep)
        self.assertEqual(len(out), 2)  # the bend=0.0 pair is merged, the bend=1.5 route stays

    @patch("api.services.routing.requests.get")
    def test_distinct_routes_are_all_kept_and_sorted(self, get):
        get.return_value = FakeResp(osrm_answer(bends=(1.5, -1.5, 0.0)))
        out = routing.get_routes(self.o, self.d, VEHICLE, self.dep)
        self.assertEqual(len(out), 3)
        self.assertEqual([r["duration_s"] for r in out], sorted(r["duration_s"] for r in out))

    @patch("api.services.routing.requests.get")
    def test_more_than_three_routes_are_capped_at_three(self, get):
        get.return_value = FakeResp(osrm_answer(bends=(0.0, 1.0, 2.0, 3.0, -1.0)))
        self.assertEqual(len(routing.get_routes(self.o, self.d, VEHICLE, self.dep)), 3)

    @patch("api.services.routing.requests.get")
    def test_numeric_alternatives_rejected_falls_back_to_boolean(self, get):
        calls = []

        def fake(url, params=None, **kw):
            calls.append(params["alternatives"])
            if len(calls) == 1:
                return FakeResp({"code": "InvalidValue", "message": "x"}, 400)
            return FakeResp(osrm_answer(bends=(0.0, 1.5, -1.5)))
        get.side_effect = fake
        out = routing.get_routes(self.o, self.d, VEHICLE, self.dep)
        self.assertEqual(len(out), 3)
        self.assertEqual(calls, [3, "true"])

    @patch("api.services.routing.requests.get")
    def test_no_route_and_no_segment_are_friendly_422(self, get):
        for code, text in (("NoRoute", "No road route"), ("NoSegment", "from any road")):
            cache.clear()
            get.return_value = FakeResp({"code": code, "message": "secret upstream text"}, 400)
            with self.assertRaises(ServiceError) as cm:
                routing.get_routes(self.o, self.d, VEHICLE, self.dep)
            self.assertEqual(cm.exception.status, 422)
            self.assertIn(text, str(cm.exception))
            self.assertNotIn("secret", str(cm.exception))

    @patch("api.services.routing.requests.get")
    def test_http_errors_are_translated_safely(self, get):
        for code, expect in ((429, 503), (400, 422), (500, 502), (503, 502)):
            cache.clear()
            get.return_value = FakeResp({"error": "secret upstream details"}, code)
            with self.assertRaises(ServiceError) as cm:
                routing.get_routes(self.o, self.d, VEHICLE, self.dep)
            self.assertEqual(cm.exception.status, expect, code)
            self.assertNotIn("secret", str(cm.exception))

    @patch("api.services.routing.requests.get")
    def test_network_error_does_not_leak_url(self, get):
        import requests as rq
        get.side_effect = rq.ConnectionError("https://osrm.test/route/v1/secret-path")
        with self.assertRaises(ServiceError) as cm:
            routing.get_routes(self.o, self.d, VEHICLE, self.dep)
        self.assertNotIn("secret-path", str(cm.exception))
        self.assertNotIn("osrm.test", str(cm.exception))

    @patch("api.services.routing.requests.get")
    def test_unreadable_answers_are_errors_not_empty_routes(self, get):
        bad = osrm_answer()
        bad["routes"][0]["geometry"] = "\x01\x01"
        for answer in (FakeResp(bad), FakeResp(None), FakeResp({"code": "Ok", "routes": []})):
            cache.clear()
            get.return_value = answer
            with self.assertRaises(ServiceError):
                routing.get_routes(self.o, self.d, VEHICLE, self.dep)


@override_settings(OSRM_URL="https://osrm.test", OSRM_PROFILE="driving", OSRM_SNAP_RADIUS_M=5000, APP_CONTACT="",
                   OSRM_MAX_VIA_ATTEMPTS=4, OSRM_VIA_SNAP_RADIUS_M=10000)
class ViaRouteTests(SimpleTestCase):
    """Extra routes through a side waypoint: only genuinely distinct, real, non-backtracking OSRM routes are kept."""
    dep = datetime.now(timezone.utc) + timedelta(hours=3)
    o, d = {"lat": DALLAS[0], "lon": DALLAS[1]}, {"lat": KC[0], "lon": KC[1]}

    def setUp(self):
        cache.clear()

    @staticmethod
    def _is_via(url):
        return url.rsplit("/", 1)[1].count(";") == 2

    def _provider(self, native_bends, via_answers):
        """Fake OSRM: first request = native alternatives; later (3-waypoint) requests pop `via_answers`
        (a FakeResp, or None for a NoRoute error)."""
        queue, seen = list(via_answers), []

        def fake(url, params=None, **kw):
            seen.append((url, params))
            if not self._is_via(url):
                return FakeResp(osrm_answer(bends=native_bends))
            nxt = queue.pop(0) if queue else None
            return nxt if nxt is not None else FakeResp({"code": "NoRoute"}, 400)
        return fake, seen

    @staticmethod
    def _via_ok(bend, meters=5.2e5, seconds=23000):
        ans = osrm_answer(bends=(bend,))
        ans["routes"][0]["distance"], ans["routes"][0]["duration"] = meters, seconds
        ans["waypoints"] = [ans["waypoints"][0], {"name": "", "location": [DALLAS[1], DALLAS[0] + 3]}, ans["waypoints"][1]]
        return FakeResp(ans)

    @patch("api.services.routing.requests.get")
    def test_three_native_routes_need_no_extra_requests(self, get):
        fake, seen = self._provider((0.0, 1.5, -1.5), [])
        get.side_effect = fake
        self.assertEqual(len(routing.get_routes(self.o, self.d, VEHICLE, self.dep)), 3)
        self.assertEqual(len(seen), 1)

    @patch("api.services.routing.requests.get")
    def test_one_route_when_no_extra_route_exists(self, get):
        fake, seen = self._provider((0.0,), [])            # every via request fails with NoRoute
        get.side_effect = fake
        out = routing.get_routes(self.o, self.d, VEHICLE, self.dep)
        self.assertEqual(len(out), 1)
        self.assertFalse(out[0].get("via"))
        self.assertLessEqual(len(seen), 1 + 4)               # bounded number of extra requests

    @patch("api.services.routing.requests.get")
    def test_two_routes_native_plus_one_via_makes_three(self, get):
        fake, seen = self._provider((0.0, 1.5), [self._via_ok(-1.5)])
        get.side_effect = fake
        out = routing.get_routes(self.o, self.d, VEHICLE, self.dep)
        self.assertEqual(len(out), 3)
        self.assertEqual(sum(1 for r in out if r.get("via")), 1)
        self.assertEqual(len(seen), 2)
        via_url, via_params = seen[1]
        self.assertEqual(via_url.rsplit("/", 1)[1].count(";"), 2)       # origin ; side waypoint ; destination
        self.assertEqual(via_params["alternatives"], "false")
        self.assertEqual(via_params["radiuses"], "5000;10000;5000")

    @patch("api.services.routing.requests.get")
    def test_one_native_route_plus_two_via_routes_makes_three(self, get):
        fake, seen = self._provider((0.0,), [self._via_ok(1.5), self._via_ok(-1.5, 5.3e5, 23500)])
        get.side_effect = fake
        out = routing.get_routes(self.o, self.d, VEHICLE, self.dep)
        self.assertEqual(len(out), 3)
        self.assertEqual(len({round(r["coords"][len(r["coords"]) // 2][0], 2) for r in out}), 3)   # three different paths

    @patch("api.services.routing.requests.get")
    def test_via_route_identical_to_existing_route_is_rejected(self, get):
        fake, _ = self._provider((0.0,), [self._via_ok(0.0)] * 4)
        get.side_effect = fake
        self.assertEqual(len(routing.get_routes(self.o, self.d, VEHICLE, self.dep)), 1)

    @patch("api.services.routing.requests.get")
    def test_via_route_that_is_far_too_long_is_rejected(self, get):
        fake, _ = self._provider((0.0,), [self._via_ok(1.5, 5.0e5 * 2, 21600 * 2)] * 4)
        get.side_effect = fake
        self.assertEqual(len(routing.get_routes(self.o, self.d, VEHICLE, self.dep)), 1)

    @patch("api.services.routing.requests.get")
    def test_out_and_back_spur_is_rejected(self, get):
        mid, side = line(DALLAS, KC, n=2)[1], (line(DALLAS, KC, n=2)[1][0] + 1.5, line(DALLAS, KC, n=2)[1][1])
        out_and_back = line(DALLAS, mid, 40) + line(mid, side, 20)[1:] + line(side, mid, 20)[1:] + line(mid, KC, 40)[1:]
        ans = osrm_answer(bends=(0.0,))
        ans["routes"] = [osrm_route(out_and_back, 5.4e5, 23000)]
        ans["waypoints"] = [ans["waypoints"][0], {"name": "", "location": [side[1], side[0]]}, ans["waypoints"][1]]
        fake, _ = self._provider((0.0,), [FakeResp(ans)] * 4)
        get.side_effect = fake
        self.assertEqual(len(routing.get_routes(self.o, self.d, VEHICLE, self.dep)), 1)

    @patch("api.services.routing.requests.get")
    def test_busy_provider_stops_extra_requests_and_never_fails_the_trip(self, get):
        fake, seen = self._provider((0.0,), [FakeResp({}, 429)])
        get.side_effect = fake
        self.assertEqual(len(routing.get_routes(self.o, self.d, VEHICLE, self.dep)), 1)
        self.assertEqual(len(seen), 2)                        # native + one via, then it stopped

    @patch("api.services.routing.requests.get")
    def test_network_error_on_extra_request_keeps_the_native_routes(self, get):
        import requests as rq
        native = FakeResp(osrm_answer(bends=(0.0, 1.5)))
        get.side_effect = [native, rq.ConnectionError("boom")]
        self.assertEqual(len(routing.get_routes(self.o, self.d, VEHICLE, self.dep)), 2)

    @override_settings(OSRM_MAX_VIA_ATTEMPTS=0)
    @patch("api.services.routing.requests.get")
    def test_extra_requests_can_be_turned_off(self, get):
        fake, seen = self._provider((0.0, 1.5), [self._via_ok(-1.5)])
        get.side_effect = fake
        self.assertEqual(len(routing.get_routes(self.o, self.d, VEHICLE, self.dep)), 2)
        self.assertEqual(len(seen), 1)

    @patch("api.services.routing.requests.get")
    def test_result_with_extra_routes_is_cached(self, get):
        fake, seen = self._provider((0.0, 1.5), [self._via_ok(-1.5)])
        get.side_effect = fake
        routing.get_routes(self.o, self.d, VEHICLE, self.dep)
        routing.get_routes(self.o, self.d, VEHICLE, self.dep)
        self.assertEqual(len(seen), 2)



class ThrottleTests(SimpleTestCase):
    def setUp(self):
        throttle.reset()

    @patch("api.services.throttle.time.sleep")
    def test_second_call_waits_for_the_next_slot(self, sleep):
        throttle.wait("t", 1.0)
        self.assertFalse(sleep.called)
        throttle.wait("t", 1.0)
        self.assertTrue(sleep.called)
        self.assertGreater(sleep.call_args.args[0], 0.5)

    @patch("api.services.throttle.time.sleep")
    def test_too_busy_raises_instead_of_queueing_forever(self, sleep):
        with self.assertRaises(ServiceError) as cm:
            for _ in range(10):
                throttle.wait("t", 1.0, max_wait=2.0)
        self.assertEqual(cm.exception.status, 503)

    def test_interval_zero_disables(self):
        for _ in range(5):
            throttle.wait("t", 0)


@override_settings(PHOTON_URL="https://photon.test", GEOCODER_COUNTRIES="", GEOCODER_LANG="en", APP_CONTACT="")
class GeocodingTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    @patch("api.services.geocoding.requests.get")
    def test_parses_photon_features(self, get):
        get.return_value = FakeResp({"type": "FeatureCollection", "features": [
            photon_feature("Dallas", 32.78, -96.8, state="Texas", country="United States", countrycode="US"),
            {"type": "Feature", "properties": {"name": "no geometry"}}]})
        out = geocoding.search_places("dallas")
        self.assertEqual(out, [{"label": "Dallas, Texas, United States", "lat": 32.78, "lon": -96.8}])
        self.assertEqual(get.call_args.args[0], "https://photon.test/api/")
        self.assertEqual(get.call_args.kwargs["params"]["lang"], "en")
        self.assertTrue(get.call_args.kwargs["headers"]["User-Agent"].startswith("Haulcast/"))

    @patch("api.services.geocoding.requests.get")
    def test_results_are_cached_for_repeat_searches(self, get):
        get.return_value = FakeResp({"features": [photon_feature("Dallas", 32.78, -96.8, country="United States")]})
        geocoding.search_places("Dallas")
        geocoding.search_places("dallas")
        self.assertEqual(get.call_count, 1)

    @override_settings(GEOCODER_LANG="ur")
    @patch("api.services.geocoding.requests.get")
    def test_unsupported_language_is_not_sent(self, get):
        get.return_value = FakeResp({"features": []})
        geocoding.search_places("lahore")
        self.assertNotIn("lang", get.call_args.kwargs["params"])

    @patch("api.services.geocoding.requests.get")
    def test_error_handling(self, get):
        import requests as rq
        get.return_value = FakeResp({}, 429)
        with self.assertRaises(ServiceError) as cm:
            geocoding.search_places("one")
        self.assertEqual(cm.exception.status, 503)
        get.return_value = FakeResp({}, 500)
        with self.assertRaises(ServiceError):
            geocoding.search_places("two")
        get.side_effect = rq.ConnectionError("https://photon.test/secret")
        with self.assertRaises(ServiceError) as cm:
            geocoding.search_places("three")
        self.assertNotIn("secret", str(cm.exception))


class ValidatorTests(SimpleTestCase):
    def test_vehicle_rules(self):
        from api.validators import parse_vehicle
        e = {}
        v = parse_vehicle({**VEHICLE, "weight_per_axle_lb": ""}, e)
        self.assertEqual(e, {})
        self.assertEqual(v["weight_per_axle_lb"], round(78000 / 5))            # derived when left blank
        e = {}
        parse_vehicle({**VEHICLE, "type": "tractor", "trailer_count": 0}, e)
        self.assertIn("vehicle.trailer_count", e)
        e = {}
        parse_vehicle({**VEHICLE, "axle_count": 4.5, "width_ft": "abc", "length_ft": True}, e)
        self.assertEqual({"vehicle.axle_count", "vehicle.width_ft", "vehicle.length_ft"}, set(e))
        e = {}
        parse_vehicle("nope", e)
        self.assertIn("vehicle", e)


class InternationalTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    @override_settings(PHOTON_URL="https://photon.test", GEOCODER_COUNTRIES="", GEOCODER_LANG="en")
    @patch("api.services.geocoding.requests.get")
    def test_geocoding_is_worldwide_by_default(self, get):
        get.return_value = FakeResp({"features": [
            photon_feature("Lahore", 31.5, 74.3, state="Punjab", country="Pakistan", countrycode="PK"),
            photon_feature("Hamburg", 53.5, 10.0, country="Germany", countrycode="DE"),
            photon_feature("\u6771\u4eac\u90fd", 35.68, 139.69, country="\u65e5\u672c", countrycode="JP")]})
        out = geocoding.search_places("a city")
        self.assertEqual(len(out), 3)
        self.assertEqual(out[0]["label"], "Lahore, Punjab, Pakistan")
        self.assertEqual(get.call_args.kwargs["params"]["limit"], 5)   # no country filter -> no extra fetching

    @override_settings(PHOTON_URL="https://photon.test", GEOCODER_COUNTRIES="DE,fr")
    @patch("api.services.geocoding.requests.get")
    def test_optional_country_restriction_filters_results(self, get):
        get.return_value = FakeResp({"features": [
            photon_feature("Berlin", 52.5, 13.4, country="Germany", countrycode="DE"),
            photon_feature("Berlin", 44.5, -71.2, state="New Hampshire", country="United States", countrycode="US"),
            photon_feature("Paris", 48.85, 2.35, country="France", countrycode="FR")]})
        out = geocoding.search_places("berlin")
        self.assertEqual([o["label"] for o in out], ["Berlin, Germany", "Paris, France"])

    @override_settings(OSRM_URL="https://osrm.test")
    @patch("api.services.routing.requests.get")
    def test_unreachable_place_gives_clear_error(self, get):
        get.return_value = FakeResp({"code": "NoRoute"}, 400)
        with self.assertRaises(ServiceError) as cm:
            routing.get_routes({"lat": 1, "lon": 1}, {"lat": 2, "lon": 2}, VEHICLE, datetime.now(timezone.utc))
        self.assertEqual(cm.exception.status, 422)
        self.assertIn("No road route", str(cm.exception))


class UnitsTests(SimpleTestCase):
    def test_units_validated_and_reasons_use_km(self):
        from api.recommend import recommend, summarize
        from api.validators import ValidationError, parse_analyze_request
        import json as j
        with self.assertRaises(ValidationError) as cm:
            parse_analyze_request(j.dumps({"units": "furlongs"}).encode())
        self.assertIn("units", cm.exception.errors)

        def route(rid, levels):
            cps = [{"segment_miles": 10.0, "risk": {"level": l}} for l in levels]
            return {"id": rid, "name": f"Route {rid}", "tags": [], "summary": summarize(cps, 30, 3600)}
        rec = recommend([route("A", [3, 0, 0]), route("B", [0, 0, 0])], "metric")
        text = " ".join(rec["reasons"])
        self.assertIn("km", text)
        self.assertNotIn(" mi", text)
