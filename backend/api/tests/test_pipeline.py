import json
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from api import risk
from api.pipeline import analyze
from api.recommend import recommend, summarize
from api.services import weather as wx
from .helpers import DALLAS, KC, VEHICLE, FakeResp, line, meteo_block, osrm_answer, photon_feature


def _route(rid, levels, duration_s=3600, violations=None):
    """levels: per-10-mile checkpoint level; None = unknown."""
    cps = [{"segment_miles": 10.0, "risk": None if l is None else {"level": l}} for l in levels]
    r = {"id": rid, "name": f"Route {rid}", "tags": []}
    r["summary"] = summarize(cps, 10.0 * len(levels), duration_s, violations)
    return r


class RankingTests(SimpleTestCase):
    def test_fewest_severe_miles_wins_even_if_slower(self):
        self.assertEqual(recommend([_route("A", [3, 0, 0], 3000), _route("B", [2, 2, 2], 6000)])["route_id"], "B")

    def test_high_miles_break_severe_tie(self):
        self.assertEqual(recommend([_route("A", [2, 2, 0]), _route("B", [2, 0, 0])])["route_id"], "B")

    def test_average_risk_breaks_tie_then_time(self):
        a, b, c = _route("A", [1, 1, 1], 5000), _route("B", [0, 0, 0], 9000), _route("C", [0, 0, 0], 4000)
        self.assertEqual(recommend([a, b])["route_id"], "B")
        self.assertEqual(recommend([b, c])["route_id"], "C")

    def test_no_travel_route_never_beats_drivable_route(self):
        self.assertEqual(recommend([_route("A", [4, 0, 0]), _route("B", [3, 3, 3])])["route_id"], "B")

    def test_restriction_violation_is_never_preferred(self):
        bad = _route("A", [0, 0, 0], 1000, violations=[{"code": "violatedVehicleRestriction"}])
        ok = _route("B", [2, 2, 2], 9000)
        self.assertEqual(recommend([bad, ok])["route_id"], "B")

    def test_ranks_assigned(self):
        routes = [_route("A", [3, 0, 0]), _route("B", [0, 0, 0]), _route("C", [2, 0, 0])]
        recommend(routes)
        self.assertEqual({r["id"]: r["rank"] for r in routes}, {"A": 3, "B": 1, "C": 2})


class MissingDataRankingTests(SimpleTestCase):
    def test_unknown_miles_are_not_safe(self):
        s = _route("A", [None, None, 0])["summary"]
        self.assertEqual(s["unknown_miles"], 20.0)
        self.assertEqual(s["miles_by_level"]["Low"], 10.0)
        self.assertEqual(s["miles_by_level"]["Unknown"], 20.0)

    def test_route_with_missing_data_loses_to_fully_known_clean_route(self):
        incomplete = _route("A", [0, None, None], 3000)
        known = _route("B", [0, 0, 0], 9000)
        self.assertEqual(recommend([incomplete, known])["route_id"], "B")

    def test_route_with_missing_data_loses_to_route_with_some_high_miles(self):
        incomplete = _route("A", [None, None], 3000)
        highs = _route("B", [2, 2], 9000)
        self.assertEqual(recommend([incomplete, highs])["route_id"], "B")

    def test_incomplete_routes_never_recommended(self):
        rec = recommend([_route("A", [0, None]), _route("B", [None, None])])
        self.assertIsNone(rec["route_id"])
        self.assertTrue(rec["no_reliable"])
        self.assertEqual(rec["headline"], "No reliable safe recommendation available.")
        self.assertFalse(rec["do_not_depart"])

    def test_all_unknown_is_never_called_safe(self):
        rec = recommend([_route("A", [None, None])])
        self.assertIsNone(rec["route_id"])
        self.assertEqual(rec["headline"], "No reliable safe recommendation available.")

    def test_restricted_only_route_not_recommended(self):
        bad = _route("A", [0, 0], 1000, violations=[{"code": "x"}])
        rec = recommend([bad])
        self.assertIsNone(rec["route_id"])
        self.assertEqual(rec["headline"], "No reliable safe recommendation available.")

    def test_exact_ranking_order(self):
        # severe beats everything, then high, then avg risk, then time
        a = _route("A", [3, 0, 0], 1000)
        b = _route("B", [2, 2, 2], 9000)
        self.assertEqual(recommend([a, b])["route_id"], "B")
        c = _route("C", [2, 1, 1], 9000)
        d = _route("D", [2, 2, 0], 1000)
        self.assertEqual(recommend([c, d])["route_id"], "C")


class DoNotDepartTests(SimpleTestCase):
    def test_all_routes_with_no_travel_triggers_do_not_depart(self):
        rec = recommend([_route("A", [4, 4, 0]), _route("B", [4, 0, 0]), _route("C", [4, 4, 4])])
        self.assertTrue(rec["do_not_depart"])
        self.assertTrue(rec["headline"].startswith("DO NOT DEPART"))
        self.assertIsNone(rec["route_id"])          # nothing is "recommended"
        self.assertEqual(rec["least_bad_route_id"], "B")

    def test_one_clear_route_means_no_warning(self):
        rec = recommend([_route("A", [4, 0, 0]), _route("B", [0, 0, 0])])
        self.assertFalse(rec["do_not_depart"])
        self.assertEqual(rec["route_id"], "B")

    def test_unknown_route_does_not_count_as_no_travel(self):
        self.assertFalse(recommend([_route("A", [4]), _route("B", [None])])["do_not_depart"])


class LeastBadOrderingTests(SimpleTestCase):
    """Routes that are not eligible still need an honest order: unknown weather counts as Severe, not as safe."""

    def test_unknown_miles_count_as_severe_when_ordering_ineligible_routes(self):
        all_unknown = _route("A", [None, None, None])            # 30 mi unknown  -> counts as 30 mi Severe
        some_unknown = _route("B", [None, 3, 0, 0, 0])           # 10 unknown + 10 Severe -> 20
        rec = recommend([all_unknown, some_unknown])
        self.assertIsNone(rec["route_id"])
        self.assertEqual(rec["least_bad_route_id"], "B")

    def test_confirmed_no_travel_ranks_below_unknown_but_never_recommended(self):
        rec = recommend([_route("A", [4, 0, 0]), _route("B", [None, None, None])])
        self.assertIsNone(rec["route_id"])
        self.assertTrue(rec["no_reliable"])

    def test_do_not_depart_least_bad_has_fewest_no_travel_miles(self):
        many_nt = _route("A", [4, 4, 4, 4, 4, 0])      # 50 No Travel miles, 0 Severe
        few_nt = _route("B", [4, 3, 3, 3, 3, 3])       # 10 No Travel miles, but more Severe
        rec = recommend([many_nt, few_nt])
        self.assertTrue(rec["do_not_depart"])
        self.assertEqual(rec["least_bad_route_id"], "B")
        self.assertIn("fewest No Travel miles (10.0 mi)", rec["reasons"][0])


# ---------- full pipeline with fake providers ----------
DEP = datetime(2027, 1, 15, 12, 0, tzinfo=timezone.utc)


def _routes(origin, destination, vehicle, departure):
    out = []
    for i, bend in enumerate((0.0, 1.5, -1.5)):
        coords = line(DALLAS, KC, bend=bend)
        out.append({"coords": coords, "distance_mi": 300 + i * 20, "duration_s": 21600 + i * 1500, "violations": [], "notices": []})
    return out


def _weather(wind_fn=None, wind=10.0, rain=0.0, hours=400):
    start = int(DEP.timestamp()) - 24 * 3600

    def provider(points, dep_ts):
        return {wx.series_key(p["lat"], p["lon"]): wx._normalise(meteo_block(start, hours, wind=wind, rain=rain, wind_fn=wind_fn))
                for p in points}
    return provider


class PipelineTests(SimpleTestCase):
    def test_structure_and_invariants(self):
        out = analyze({}, {}, DEP, VEHICLE, 25, _routes, _weather())
        self.assertEqual(len(out["routes"]), 3)
        for r in out["routes"]:
            cps = r["checkpoints"]
            self.assertEqual(cps[0]["mile"], 0)
            self.assertAlmostEqual(cps[-1]["mile"], r["distance_mi"], delta=40)  # geometry miles vs provider miles
            self.assertAlmostEqual(sum(c["segment_miles"] for c in cps), cps[-1]["mile"], delta=0.5)
            etas = [c["eta"] for c in cps]
            self.assertEqual(etas, sorted(etas))
            self.assertEqual(len(cps[0]["forecast_levels"]), 49)
            self.assertEqual(r["summary"]["unknown_miles"], 0)
        self.assertFalse(out["recommendation"]["do_not_depart"])
        json.dumps(out)

    def test_interval_controls_checkpoint_count(self):
        n = {i: len(analyze({}, {}, DEP, VEHICLE, i, _routes, _weather())["routes"][0]["checkpoints"]) for i in (10, 25, 50)}
        self.assertGreater(n[10], n[25])
        self.assertGreater(n[25], n[50])

    def test_weather_is_read_at_arrival_time_not_departure(self):
        # Storm starts 3 h after departure; the truck reaches the middle of the trip after ~3 h.
        start = int(DEP.timestamp()) - 24 * 3600
        storm_from = 24 + 3

        def provider(points, dep_ts):
            return {wx.series_key(p["lat"], p["lon"]): wx._normalise(meteo_block(start, 400, wind_fn=lambda i: 60 if i >= storm_from else 5))
                    for p in points}
        out = analyze({}, {}, DEP, VEHICLE, 25, _routes, provider)
        cps = out["routes"][0]["checkpoints"]
        self.assertEqual(cps[0]["risk"]["level"], risk.LOW)
        self.assertEqual(cps[-1]["risk"]["level"], risk.NO_TRAVEL)
        self.assertEqual(out["routes"][0]["forecast_levels" if False else "checkpoints"][0]["forecast_levels"][0], risk.LOW)
        self.assertEqual(cps[0]["forecast_levels"][10], risk.NO_TRAVEL)

    def test_all_routes_no_travel_gives_do_not_depart(self):
        out = analyze({}, {}, DEP, VEHICLE, 25, _routes, _weather(wind=70))
        self.assertTrue(out["recommendation"]["do_not_depart"])
        self.assertFalse(any("Recommended" in r["tags"] for r in out["routes"]))

    def test_heavy_cargo_rule_uses_cargo_weight(self):
        v = {**VEHICLE, "cargo_weight_lb": 31000}
        out = analyze({}, {}, DEP, v, 50, _routes, _weather(wind=50))
        self.assertTrue(out["recommendation"]["do_not_depart"])           # 45-54 mph + cargo > 30,000 lb
        v = {**VEHICLE, "cargo_weight_lb": 29000}
        out = analyze({}, {}, DEP, v, 50, _routes, _weather(wind=50))
        self.assertFalse(out["recommendation"]["do_not_depart"])          # Severe only

    def test_missing_series_makes_checkpoints_unknown_not_low(self):
        def provider(points, dep_ts):
            return {}  # nothing downloaded
        out = analyze({}, {}, DEP, VEHICLE, 25, _routes, provider)
        for r in out["routes"]:
            self.assertTrue(all(c["risk"] is None for c in r["checkpoints"]))
            self.assertEqual(r["summary"]["miles_by_level"]["Low"], 0)
            self.assertAlmostEqual(r["summary"]["unknown_miles"], r["checkpoints"][-1]["mile"], delta=0.6)
            self.assertTrue(all(l is None for c in r["checkpoints"] for l in c["forecast_levels"]))

    def test_forecast_beyond_horizon_is_unknown(self):
        out = analyze({}, {}, DEP, VEHICLE, 50, _routes, _weather(hours=24 + 2))  # data ends 2 h after departure
        cps = out["routes"][0]["checkpoints"]
        self.assertIsNotNone(cps[0]["risk"])
        self.assertIsNone(cps[-1]["risk"])
        self.assertGreater(out["routes"][0]["summary"]["unknown_miles"], 0)


class RouteCountTests(SimpleTestCase):
    """Whatever number of routes the provider returns (1-3) is analysed per route, never padded."""

    @staticmethod
    def _provider(n):
        def p(origin, destination, vehicle, departure):
            return _routes(origin, destination, vehicle, departure)[:n]
        return p

    def test_one_two_and_three_routes_work_without_padding(self):
        for n in (1, 2, 3):
            out = analyze({}, {}, DEP, VEHICLE, 25, self._provider(n), _weather())
            self.assertEqual(len(out["routes"]), n)
            self.assertEqual([r["id"] for r in out["routes"]], list("ABC")[:n])
            self.assertEqual(len(out["recommendation"]["ranking"]), n)

    def test_each_route_has_its_own_checkpoints_etas_and_summary(self):
        out = analyze({}, {}, DEP, VEHICLE, 25, self._provider(3), _weather())
        durations = {r["duration_s"] for r in out["routes"]}
        self.assertEqual(len(durations), 3)
        etas = {r["checkpoints"][-1]["eta"] for r in out["routes"]}
        self.assertEqual(len(etas), 3)                       # ETA at the last checkpoint follows each route's own duration
        for r in out["routes"]:
            self.assertEqual(r["checkpoints"][-1]["eta"], r["arrival"])
            self.assertEqual(r["summary"]["duration_s"], r["duration_s"])
            self.assertTrue(r["geometry"])
        self.assertEqual(len({id(r["checkpoints"]) for r in out["routes"]}), 3)

    def test_recommendation_ignores_which_route_the_user_views(self):
        a = analyze({}, {}, DEP, VEHICLE, 25, self._provider(3), _weather())
        b = analyze({}, {}, DEP, VEHICLE, 25, self._provider(3), _weather())
        self.assertEqual(a["recommendation"], b["recommendation"])   # no selection input exists; result is deterministic

    def test_via_route_is_tagged_and_other_routes_are_not(self):
        def provider(origin, destination, vehicle, departure):
            routes = _routes(origin, destination, vehicle, departure)
            routes[2]["via"] = True
            return routes
        out = analyze({}, {}, DEP, VEHICLE, 25, provider, _weather())
        self.assertEqual([("Via detour" in r["tags"]) for r in out["routes"]], [False, False, True])
        self.assertEqual([r["via"] for r in out["routes"]], [False, False, True])

    def test_no_travel_route_is_never_recommended_among_three(self):
        def provider(origin, destination, vehicle, departure):
            routes = _routes(origin, destination, vehicle, departure)
            return routes
        # wind 60 mph everywhere = No Travel for every route: DO NOT DEPART, no recommended route
        out = analyze({}, {}, DEP, VEHICLE, 25, provider, _weather(wind=60.0))
        rec = out["recommendation"]
        self.assertTrue(rec["do_not_depart"])
        self.assertIsNone(rec["route_id"])
        self.assertTrue(all("Recommended" not in r["tags"] for r in out["routes"]))


class ScenarioTests(SimpleTestCase):
    """Whole pipeline (checkpoints, ETA lookup, risk, ranking) for each risk level and for missing weather."""
    LIGHT = {**VEHICLE, "cargo_weight_lb": 20000}

    def _worst(self, **wx_kw):
        out = analyze({}, {}, DEP, self.LIGHT, 25, _routes, _weather(**wx_kw))
        return out, {c["risk"]["label"] for c in out["routes"][0]["checkpoints"]}

    def test_each_risk_level_end_to_end(self):
        cases = [({"wind": 10}, "Low"), ({"wind": 30}, "Moderate"), ({"wind": 40}, "High"),
                 ({"wind": 50}, "Severe"), ({"wind": 60}, "No Travel"),
                 ({"rain": 0.15}, "Moderate"), ({"rain": 0.3}, "High"), ({"rain": 0.7}, "Severe"), ({"rain": 1.5}, "No Travel")]
        for kw, label in cases:
            out, labels = self._worst(**kw)
            self.assertEqual(labels, {label}, kw)
        low, _ = self._worst(wind=10)
        self.assertEqual(low["recommendation"]["route_id"], "A")          # fastest wins a full tie
        sev, _ = self._worst(wind=50)
        self.assertIsNotNone(sev["recommendation"]["route_id"])           # Severe is bad but not No Travel
        self.assertFalse(sev["recommendation"]["do_not_depart"])
        nt, _ = self._worst(wind=60)
        self.assertTrue(nt["recommendation"]["do_not_depart"])
        self.assertIsNone(nt["recommendation"]["route_id"])

    def test_safest_route_is_chosen_by_weather_not_speed(self):
        # Route A (the fastest, a straight line) runs through wind; B and C bend away from it into calm air.
        def provider(points, dep_ts):
            start = int(DEP.timestamp()) - 24 * 3600
            out = {}
            for p in points:
                t = (p["lat"] - DALLAS[0]) / (KC[0] - DALLAS[0])
                straight_lon = DALLAS[1] + (KC[1] - DALLAS[1]) * t
                on_straight_line = abs(p["lon"] - straight_lon) < 0.05 and 0.2 < t < 0.8
                out[wx.series_key(p["lat"], p["lon"])] = wx._normalise(meteo_block(start, 400, wind=40 if on_straight_line else 5))
            return out
        out = analyze({}, {}, DEP, self.LIGHT, 10, _routes, provider)
        by_id = {r["id"]: r for r in out["routes"]}
        self.assertGreater(by_id["A"]["summary"]["high_miles"], 0)
        self.assertEqual(by_id["B"]["summary"]["high_miles"], 0)
        self.assertLess(by_id["A"]["duration_s"], by_id["B"]["duration_s"])      # A is faster ...
        self.assertEqual(out["recommendation"]["route_id"], "B")                  # ... but B is safer and B is faster than C
        self.assertEqual([x["id"] for x in sorted(out["recommendation"]["ranking"], key=lambda x: x["rank"])], ["B", "C", "A"])

    def test_missing_weather_is_never_recommended_end_to_end(self):
        out = analyze({}, {}, DEP, self.LIGHT, 25, _routes, lambda pts, ts: {})
        rec = out["recommendation"]
        self.assertTrue(rec["no_reliable"])
        self.assertIsNone(rec["route_id"])
        self.assertFalse(rec["do_not_depart"])
        self.assertFalse(any("Recommended" in r["tags"] for r in out["routes"]))

    @patch("api.services.weather.requests.get")
    def test_null_values_from_open_meteo_make_route_unrecommendable(self, get):
        cache.clear()
        start = int(DEP.timestamp()) - 24 * 3600

        def answer(url, params=None, **kw):
            n = len(params["latitude"].split(","))
            blocks = []
            for _ in range(n):
                b = meteo_block(start, 400, wind=5)
                b["hourly"]["wind_speed_10m"] = [None] * 400     # wind missing everywhere
                blocks.append(b)
            return FakeResp(blocks if n > 1 else blocks[0])
        get.side_effect = answer
        out = analyze({}, {}, DEP, self.LIGHT, 50, _routes, wx.fetch_series)
        for r in out["routes"]:
            self.assertTrue(all(c["risk"]["label"] == "Unknown" for c in r["checkpoints"]))
        self.assertIsNone(out["recommendation"]["route_id"])
        cache.clear()


# ---------- HTTP API end to end (providers mocked at the HTTP layer) ----------
GOOD_BODY = {
    "origin": {"label": "Dallas, TX", "lat": 32.7767, "lon": -96.797},
    "destination": {"label": "Kansas City, MO", "lat": 39.0997, "lon": -94.5786},
    "departure": (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat(),
    "interval_miles": 25,
    "vehicle": VEHICLE,
}


def _post(client, body, **kw):
    return client.post("/api/analyze/", json.dumps(body), content_type="application/json", **kw)


def _fake_get(url, params=None, **kw):
    if "osrm.test" in url:
        return FakeResp(osrm_answer())
    n = len(str(params["latitude"]).split(","))
    start = (int(datetime.now(timezone.utc).timestamp()) // 3600) * 3600 - 24 * 3600
    blocks = [meteo_block(start, 24 * 17, wind=12) for _ in range(n)]
    return FakeResp(blocks if n > 1 else blocks[0])


@override_settings(OSRM_URL="https://osrm.test", RATE_LIMIT_ANALYZE_PER_MIN=100,
                   ANALYZE_GLOBAL_DAILY_LIMIT=1000)
class ApiTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    @patch("api.services.weather.requests.get", side_effect=_fake_get)
    @patch("api.services.routing.requests.get", side_effect=_fake_get)
    def test_analyze_end_to_end(self, *_):
        resp = _post(self.client, GOOD_BODY)
        self.assertEqual(resp.status_code, 200, resp.content[:300])
        data = resp.json()
        self.assertEqual(len(data["routes"]), 3)
        self.assertNotIn("demo", data["meta"])
        self.assertEqual(data["recommendation"]["route_id"] in "ABC", True)
        self.assertEqual(data["meta"]["vehicle"]["axle_count"], 5)
        self.assertEqual(data["meta"]["routing"]["profile"], "car")
        self.assertIs(data["meta"]["routing"]["truck_restrictions_checked"], False)
        self.assertNotIn("HERE", json.dumps(data["meta"]["sources"]))

    def test_validation_errors_are_field_keyed(self):
        bad = {**GOOD_BODY, "departure": "nope", "interval_miles": 7,
               "vehicle": {**VEHICLE, "cargo_weight_lb": 90000, "gross_weight_lb": 50000, "axle_count": 1, "height_ft": 30}}
        resp = _post(self.client, bad)
        self.assertEqual(resp.status_code, 400)
        f = resp.json()["fields"]
        for k in ("departure", "interval_miles", "vehicle.cargo_weight_lb", "vehicle.axle_count", "vehicle.height_ft"):
            self.assertIn(k, f)

    def test_departure_window(self):
        far = (datetime.now(timezone.utc) + timedelta(days=9)).isoformat()
        resp = _post(self.client, {**GOOD_BODY, "departure": far})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("departure", resp.json()["fields"])
        past = (datetime.now(timezone.utc) - timedelta(days=3)).isoformat()
        self.assertIn("departure", _post(self.client, {**GOOD_BODY, "departure": past}).json()["fields"])

    def test_missing_vehicle_and_places(self):
        resp = _post(self.client, {"departure": GOOD_BODY["departure"]})
        self.assertEqual(resp.status_code, 400)
        self.assertEqual({"origin", "destination", "vehicle"} <= set(resp.json()["fields"]), True)

    def test_rejects_non_json_and_garbage(self):
        self.assertEqual(self.client.post("/api/analyze/", "x=1", content_type="text/plain").status_code, 415)
        self.assertEqual(self.client.post("/api/analyze/", "{bad", content_type="application/json").status_code, 400)
        self.assertEqual(self.client.post("/api/analyze/", "[1,2]", content_type="application/json").status_code, 400)
        self.assertEqual(self.client.get("/api/analyze/").status_code, 405)

    def test_oversized_body_rejected(self):
        resp = _post(self.client, {**GOOD_BODY, "junk": "x" * 20000})
        self.assertEqual(resp.status_code, 413)

    @patch("api.services.weather.requests.get", side_effect=_fake_get)
    @patch("api.services.routing.requests.get", side_effect=_fake_get)
    def test_demo_endpoint_is_gone(self, *_):
        self.assertEqual(_post(self.client, GOOD_BODY).status_code, 200)
        self.assertEqual(self.client.post("/api/demo/", "{}", content_type="application/json").status_code, 404)

    @patch("api.services.routing.requests.get", return_value=FakeResp({}, 429))
    def test_provider_busy_is_503_and_generic(self, _):
        resp = _post(self.client, GOOD_BODY)
        self.assertEqual(resp.status_code, 503)
        self.assertNotIn("traceback", resp.content.decode().lower())

    @patch("api.views.run_analysis", side_effect=RuntimeError("boom secret"))
    def test_unexpected_error_is_hidden(self, _):
        resp = _post(self.client, GOOD_BODY)
        self.assertEqual(resp.status_code, 500)
        self.assertNotIn("boom", resp.content.decode())

    @override_settings(RATE_LIMIT_ANALYZE_PER_MIN=3)
    def test_per_client_rate_limit(self):
        codes = [_post(self.client, {}).status_code for _ in range(5)]
        self.assertEqual(codes[:3], [400, 400, 400])
        self.assertEqual(codes[3:], [429, 429])
        self.assertIn("Retry-After", _post(self.client, {}))

    @override_settings(RATE_LIMIT_ANALYZE_PER_MIN=1, NUM_PROXIES=1)
    def test_limit_is_per_client_ip_behind_proxy(self):
        a = _post(self.client, {}, HTTP_X_FORWARDED_FOR="1.1.1.1")
        b = _post(self.client, {}, HTTP_X_FORWARDED_FOR="2.2.2.2")
        a2 = _post(self.client, {}, HTTP_X_FORWARDED_FOR="1.1.1.1")
        self.assertEqual((a.status_code, b.status_code, a2.status_code), (400, 400, 429))
        # a spoofed leftmost entry must not dodge the limit: only the proxy-appended entry counts
        spoof = _post(self.client, {}, HTTP_X_FORWARDED_FOR="9.9.9.9, 1.1.1.1")
        self.assertEqual(spoof.status_code, 429)

    @override_settings(ANALYZE_GLOBAL_DAILY_LIMIT=1)
    @patch("api.services.weather.requests.get", side_effect=_fake_get)
    @patch("api.services.routing.requests.get", side_effect=_fake_get)
    def test_global_daily_cap_only_counts_valid_requests(self, *_):
        for _i in range(3):
            self.assertEqual(_post(self.client, {}).status_code, 400)   # invalid: not counted
        self.assertEqual(_post(self.client, GOOD_BODY).status_code, 200)
        self.assertEqual(_post(self.client, GOOD_BODY).status_code, 429)

    @override_settings(RATE_LIMIT_GEOCODE_PER_MIN=2)
    @patch("api.services.geocoding.requests.get", return_value=FakeResp({"features": []}))
    def test_geocode_limit_and_short_query(self, _):
        self.assertEqual(self.client.get("/api/geocode/?q=ab").json(), {"results": []})
        self.assertEqual(self.client.get("/api/geocode/?q=dallas").status_code, 200)
        self.assertEqual(self.client.get("/api/geocode/?q=dallas").status_code, 429)

    def test_health(self):
        body = self.client.get("/api/health/").json()
        self.assertEqual(body["status"], "ok")
        self.assertIs(body["truck_restrictions_checked"], False)

    @patch("requests.get")
    def test_unavailable_route_is_422_not_fake_data(self, get):
        get.side_effect = lambda url, **kw: FakeResp({"code": "NoRoute"}, 400) if "osrm.test" in url else _fake_get(url, **kw)
        resp = _post(self.client, GOOD_BODY)
        self.assertEqual(resp.status_code, 422)
        self.assertNotIn("routes", resp.json())

    @patch("requests.get")
    def test_weather_outage_is_an_error_never_treated_as_safe(self, get):
        import requests as rq

        def fake(url, **kw):
            if "osrm.test" in url:
                return FakeResp(osrm_answer())
            raise rq.ConnectionError("down")   # Open-Meteo unreachable
        get.side_effect = fake
        resp = _post(self.client, GOOD_BODY)
        self.assertEqual(resp.status_code, 502)
        self.assertNotIn("recommendation", resp.json())

    @patch("api.services.geocoding.requests.get")
    def test_geocode_endpoint_returns_photon_results(self, get):
        get.return_value = FakeResp({"features": [photon_feature("Dallas", 32.78, -96.8, state="Texas", country="United States")]})
        self.assertEqual(self.client.get("/api/geocode/?q=dallas").json()["results"][0]["label"], "Dallas, Texas, United States")
