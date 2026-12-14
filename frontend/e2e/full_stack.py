"""Full-stack browser test: real React app + real Django backend + local stand-ins for the three free services.

The stand-in server answers like OSRM (/route/v1), Photon (/api/) and Open-Meteo (/v1/forecast) are produced by a
tiny local HTTP server. The Django backend is started with OSRM_URL / PHOTON_URL / OPEN_METEO_URL pointing at it, so
the REAL provider code (requests, parsing, throttling off, caching, ranking, risk rules) runs end to end.
This does NOT test the live public servers (see README).

Run from the frontend folder:  python e2e/full_stack.py      (needs: pip install playwright && playwright install chromium)
"""
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
FRONT, BACK = ROOT / "frontend", ROOT / "backend"
sys.path.insert(0, str(BACK))
from api.tests.helpers import encode_polyline, line, meteo_block  # noqa: E402  (test-only helpers)

MOCK_PORT, API_PORT, WEB_PORT = 5055, 8000, 5173
PLACES = {  # name -> (lat, lon, state, country, code)
    "dallas": ("Dallas", 32.7767, -96.797, "Texas", "United States", "US"),
    "kansas": ("Kansas City", 39.0997, -94.5786, "Missouri", "United States", "US"),
    "lahore": ("Lahore", 31.5204, 74.3587, "Punjab", "Pakistan", "PK"),
    "islamabad": ("Islamabad", 33.6844, 73.0479, "Islamabad Capital Territory", "Pakistan", "PK"),
    "hamburg": ("Hamburg", 53.5511, 9.9937, "", "Germany", "DE"),
    "berlin": ("Berlin", 52.52, 13.405, "", "Germany", "DE"),
    "nowhere": ("Nowhere Island", -45.0, -170.0, "", "Pacific Ocean", "XX"),
}
STATE = {"wind": 10.0, "weather_outage": False}
SEEN = {"osrm": [], "photon": [], "weather": 0}


class Mock(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, body, status=200):
        raw = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        u = urllib.parse.urlsplit(self.path)
        q = urllib.parse.parse_qs(u.query)
        if u.path == "/__set":
            STATE["wind"] = float(q.get("wind", [STATE["wind"]])[0])
            STATE["weather_outage"] = q.get("outage", ["0"])[0] == "1"
            return self._send({"ok": True})
        if u.path == "/__seen":
            return self._send(SEEN)
        if u.path.startswith("/route/v1/"):
            SEEN["osrm"].append({"ua": self.headers.get("User-Agent", ""), "query": u.query, "path": u.path})
            pts = [tuple(float(x) for x in p.split(",")) for p in u.path.split("/")[-1].split(";")]
            (olon, olat), (dlon, dlat) = pts
            if dlat < -40:  # an island with no road connection
                return self._send({"code": "NoRoute", "message": "Impossible route between points"}, 400)
            routes = []
            for i, bend in enumerate((0.0, 0.8, -0.8)):
                coords = line((olat, olon), (dlat, dlon), n=80, bend=bend)
                miles = 300 + 20 * i
                routes.append({"geometry": encode_polyline(coords), "distance": miles * 1609.344, "duration": 18000 + 1500 * i,
                               "legs": [], "weight": 1})
            return self._send({"code": "Ok", "routes": routes, "waypoints": []})
        if u.path == "/api/":
            SEEN["photon"].append({"ua": self.headers.get("User-Agent", ""), "q": q.get("q", [""])[0]})
            text = q.get("q", [""])[0].lower()
            feats = []
            for key, (name, lat, lon, state, country, code) in PLACES.items():
                if key in text or text in key:
                    props = {"name": name, "country": country, "countrycode": code, **({"state": state} if state else {})}
                    feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]}, "properties": props})
            return self._send({"type": "FeatureCollection", "features": feats})
        if u.path == "/v1/forecast":
            SEEN["weather"] += 1
            if STATE["weather_outage"]:
                return self._send({"error": True}, 500)
            n = len(q["latitude"][0].split(","))
            start = (int(time.time()) // 3600) * 3600 - 24 * 3600
            blocks = [meteo_block(start, 24 * 17, wind=STATE["wind"]) for _ in range(n)]
            return self._send(blocks if n > 1 else blocks[0])
        self._send({}, 404)


def wait_for(url, tries=100):
    for _ in range(tries):
        try:
            urllib.request.urlopen(url, timeout=1)
            return
        except Exception as exc:  # noqa: BLE001
            if getattr(exc, "code", None):  # got an HTTP answer (even 4xx): the server is up
                return
            time.sleep(0.3)
    raise RuntimeError(f"server did not start: {url}")


def mock_set(**kw):
    urllib.request.urlopen(f"http://127.0.0.1:{MOCK_PORT}/__set?" + urllib.parse.urlencode(kw), timeout=5).read()


def pick(page, field, query, label):
    box = page.get_by_label(field, exact=False).first
    box.fill("")
    box.fill(query)
    page.get_by_role("option", name=label).click()


def plan(page, origin, dest):
    pick(page, "Origin", *origin)
    pick(page, "Destination", *dest)
    page.get_by_role("button", name="Find safest route").click()


def main():
    mock = ThreadingHTTPServer(("127.0.0.1", MOCK_PORT), Mock)
    threading.Thread(target=mock.serve_forever, daemon=True).start()
    env = {**os.environ, "DJANGO_SECRET_KEY": "x" * 60, "DJANGO_DEBUG": "1", "RUNNING_E2E": "1",
           "OSRM_URL": f"http://127.0.0.1:{MOCK_PORT}", "PHOTON_URL": f"http://127.0.0.1:{MOCK_PORT}",
           "OPEN_METEO_URL": f"http://127.0.0.1:{MOCK_PORT}/v1/forecast", "OSRM_MIN_INTERVAL_S": "0", "PHOTON_MIN_INTERVAL_S": "0",
           "RATE_LIMIT_ANALYZE_PER_MIN": "1000", "RATE_LIMIT_GEOCODE_PER_MIN": "1000", "ANALYZE_GLOBAL_DAILY_LIMIT": "100000",
           "APP_CONTACT": "e2e@example.test", "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"}
    api = subprocess.Popen([sys.executable, "manage.py", "runserver", str(API_PORT), "--noreload"], cwd=BACK, env=env,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    npm = "npm.cmd" if os.name == "nt" else "npm"
    web = subprocess.Popen([npm, "run", "dev", "--", "--port", str(WEB_PORT), "--strictPort"], cwd=FRONT,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        wait_for(f"http://127.0.0.1:{API_PORT}/api/health/")
        wait_for(f"http://127.0.0.1:{WEB_PORT}/")
        health = json.load(urllib.request.urlopen(f"http://127.0.0.1:{API_PORT}/api/health/"))
        assert health["truck_restrictions_checked"] is False and "routing_configured" not in health
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1400, "height": 900})
            errors, tile_urls, posts = [], [], []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("request", lambda r: tile_urls.append(r.url) if "tile.openstreetmap.org" in r.url else None)
            page.on("request", lambda r: posts.append(r.post_data) if r.method == "POST" and "/api/analyze" in r.url else None)
            page.goto(f"http://127.0.0.1:{WEB_PORT}/")

            # 1. clear weather, Dallas -> Kansas City (international-style search labels come from Photon)
            mock_set(wind=10)
            plan(page, ("Dallas", "Dallas, Texas, United States"), ("Kansas", "Kansas City, Missouri, United States"))
            expect(page.get_by_role("heading", name=re.compile("is the safest route"))).to_be_visible(timeout=15000)
            expect(page.locator(".route-card")).to_have_count(3)
            expect(page.locator(".truck-notice")).to_contain_text("NOT checked")
            expect(page.get_by_text("DO NOT DEPART")).to_have_count(0)
            expect(page.locator("input[type=range]")).to_be_visible()                      # forecast slider
            expect(page.locator(".leaflet-control-attribution")).to_contain_text("OpenStreetMap")
            expect(page.locator(".side-foot")).to_contain_text("OSRM")
            expect(page.locator(".side-foot")).to_contain_text("Photon")
            expect(page.locator(".side-foot")).to_contain_text("Open-Meteo")
            page.wait_for_timeout(500)
            assert any(u.startswith("https://tile.openstreetmap.org/") for u in tile_urls), "OSM tiles not requested"
            assert not any("cartocdn" in u for u in tile_urls)
            body = json.loads(posts[-1])
            assert body["interval_miles"] == 25 and body["vehicle"]["cargo_weight_lb"] > 0

            # 2. units: miles/lb <-> km/kg
            expect(page.locator(".summary")).to_contain_text(" mi")
            page.get_by_role("button", name=re.compile("km")).first.click()
            expect(page.locator(".route-card").first).to_contain_text("km")
            page.get_by_role("button", name=re.compile("mi")).first.click()

            # 3. weather check every 10 miles is sent to the API
            page.get_by_text(re.compile(r"^10 mi")).first.click()
            page.get_by_role("button", name="Find safest route").click()
            expect(page.locator(".route-card")).to_have_count(3)
            assert json.loads(posts[-1])["interval_miles"] == 10

            # 4. international trip with a storm on every route: DO NOT DEPART
            mock_set(wind=70)
            page.reload()
            plan(page, ("Lahore", "Lahore, Punjab, Pakistan"), ("Islamabad", "Islamabad, Islamabad Capital Territory, Pakistan"))
            expect(page.get_by_role("heading", name="DO NOT DEPART")).to_be_visible(timeout=15000)
            expect(page.locator(".tag.rec")).to_have_count(0)

            # 5. no road route (island): clear error, no routes shown
            mock_set(wind=10)
            page.reload()
            plan(page, ("Dallas", "Dallas, Texas, United States"), ("Nowhere", "Nowhere Island, Pacific Ocean"))
            expect(page.locator(".banner.error")).to_contain_text("No road route", timeout=15000)
            expect(page.locator(".route-card")).to_have_count(0)

            # 6. weather service down: error, never a "safe" recommendation
            mock_set(wind=10, outage=1)
            page.reload()
            plan(page, ("Hamburg", "Hamburg, Germany"), ("Berlin", "Berlin, Germany"))
            expect(page.locator(".banner.error")).to_contain_text("weather", timeout=15000)
            expect(page.locator(".route-card")).to_have_count(0)
            expect(page.get_by_role("heading", name=re.compile("safest"))).to_have_count(0)
            assert not errors, errors
            browser.close()

        seen = json.load(urllib.request.urlopen(f"http://127.0.0.1:{MOCK_PORT}/__seen"))
        assert seen["osrm"] and all(s["ua"].startswith("Haulcast/") and "e2e@example.test" in s["ua"] for s in seen["osrm"])
        assert all("apikey" not in s["query"].lower() and "key" not in s["query"].lower() for s in seen["osrm"])
        assert "polyline6" in seen["osrm"][0]["query"]
        assert seen["photon"] and all(s["ua"].startswith("Haulcast/") for s in seen["photon"])
        print(f"OK: full-stack e2e (OSRM calls {len(seen['osrm'])}, Photon calls {len(seen['photon'])}, Open-Meteo calls {seen['weather']})")
    finally:
        for proc in (api, web):
            proc.terminate()
        mock.shutdown()


if __name__ == "__main__":
    main()
