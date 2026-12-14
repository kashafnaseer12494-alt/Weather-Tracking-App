"""Full-stack browser test for HERE truck routing: real React + real Django + real Leaflet, local stand-in for HERE.

Checks: 3 route cards, truck-aware request (vehicle details in metric units), a route with a critical notice is flagged and
never recommended, the UI says routing is HERE/truck, and the API key never reaches the browser.
This does NOT call the live HERE service. Run from the frontend folder:  python e2e/here_stack.py
"""
import json
import os
import re
import subprocess
import sys
import threading
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer

from playwright.sync_api import expect, sync_playwright

import full_stack as fs
from full_stack import BACK, FRONT, API_PORT, MOCK_PORT, WEB_PORT, SEEN, STATE, mock_set, plan, wait_for
from api.tests.helpers import here_route, line  # noqa: E402

KEY = "E2E-SECRET-KEY-98765"
HERE_SEEN = []


class HereMock(fs.Mock):
    def do_GET(self):
        u = urllib.parse.urlsplit(self.path)
        if u.path == "/v8/routes":
            q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
            HERE_SEEN.append(q)
            (olat, olon), (dlat, dlon) = [tuple(float(x) for x in q[k].split(",")) for k in ("origin", "destination")]
            notice = [{"title": "Violated vehicle restriction", "code": "violatedVehicleRestriction", "severity": "critical"}]
            routes = [here_route(line((olat, olon), (dlat, dlon), n=80, bend=b), (300 + 25 * i) * 1609.344, 18000 + 1800 * i,
                                 notice if i == 0 else None, f"r{i}") for i, b in enumerate((0.0, 0.8, -0.8))]
            return self._send({"routes": routes})
        return super().do_GET()


def main():
    mock = ThreadingHTTPServer(("127.0.0.1", MOCK_PORT), HereMock)
    threading.Thread(target=mock.serve_forever, daemon=True).start()
    env = {**os.environ, "DJANGO_SECRET_KEY": "x" * 60, "DJANGO_DEBUG": "1",
           "HERE_API_KEY": KEY, "HERE_URL": f"http://127.0.0.1:{MOCK_PORT}/v8/routes",
           "PHOTON_URL": f"http://127.0.0.1:{MOCK_PORT}", "OPEN_METEO_URL": f"http://127.0.0.1:{MOCK_PORT}/v1/forecast",
           "PHOTON_MIN_INTERVAL_S": "0", "RATE_LIMIT_ANALYZE_PER_MIN": "1000", "RATE_LIMIT_GEOCODE_PER_MIN": "1000",
           "ANALYZE_GLOBAL_DAILY_LIMIT": "100000", "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"}
    api = subprocess.Popen([sys.executable, "manage.py", "runserver", str(API_PORT), "--noreload"], cwd=BACK, env=env,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    web = subprocess.Popen(["npm", "run", "dev", "--", "--port", str(WEB_PORT), "--strictPort"], cwd=FRONT,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        wait_for(f"http://127.0.0.1:{API_PORT}/api/health/")
        wait_for(f"http://127.0.0.1:{WEB_PORT}/")
        health = json.load(urllib.request.urlopen(f"http://127.0.0.1:{API_PORT}/api/health/"))
        assert health["routing"] == "here" and health["truck_restrictions_checked"] is True, health
        assert KEY not in json.dumps(health)
        mock_set(wind=10)
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1400, "height": 900})
            errors, bodies = [], []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("response", lambda r: bodies.append(r.text()) if "/api/" in r.url and r.status < 400 else None)
            page.goto(f"http://127.0.0.1:{WEB_PORT}/")
            expect(page.locator(".side-foot")).to_contain_text("HERE")
            plan(page, ("Dallas", "Dallas, Texas, United States"), ("Kansas", "Kansas City, Missouri, United States"))
            expect(page.get_by_role("heading", name=re.compile("is the safest route"))).to_be_visible(timeout=15000)
            expect(page.locator(".route-card")).to_have_count(3)
            expect(page.locator(".truck-notice")).to_contain_text("HERE")
            expect(page.locator(".truck-notice")).not_to_contain_text("NOT checked")
            expect(page.locator(".route-card .rc-warn", has_text="restriction")).to_have_count(1)  # Route A flagged
            expect(page.locator(".route-card", has_text="Route A").locator(".tag.rec")).to_have_count(0)  # never recommended
            expect(page.locator(".tag.rec")).to_have_count(1)
            expect(page.locator("input[type=range]")).to_be_visible()
            html = page.content()
            assert KEY not in html and not any(KEY in b for b in bodies), "API key leaked to the browser"
            assert not errors, errors
            browser.close()
        assert HERE_SEEN, "HERE stand-in was never called"
        q = HERE_SEEN[0]
        assert q["transportMode"] == "truck" and q["apiKey"] == KEY and int(q["alternatives"]) >= 2
        assert int(q["vehicle[grossWeight]"]) > 30000 and int(q["vehicle[height]"]) > 300 and q["vehicle[type]"] == "tractor"
        print(f"OK: HERE full-stack e2e (HERE calls {len(HERE_SEEN)})")
    finally:
        for proc in (api, web):
            proc.terminate()
        mock.shutdown()


if __name__ == "__main__":
    main()
