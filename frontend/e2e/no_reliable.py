"""Browser test: the "No reliable safe recommendation available." screen.

Run from the frontend folder (needs: pip install playwright && playwright install chromium; npm run build first):
    DJANGO_SECRET_KEY=<any long string> python e2e/no_reliable.py

The API is mocked in the browser. The /api/analyze/ answer is produced by the real backend pipeline
with every weather lookup failing, so no route has complete weather data.
"""
import json
import os
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
FRONT = ROOT / "frontend"
BACK = ROOT / "backend"
PORT = 4173
MSG = "No reliable safe recommendation available."


def build_fixture():
    code = r'''
import json, os, sys
sys.path.insert(0, ".")
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
import django; django.setup()
from datetime import datetime, timezone
from api.pipeline import analyze
from api.tests.helpers import DALLAS, KC, VEHICLE, line
dep = datetime(2027, 1, 15, 12, 0, tzinfo=timezone.utc)
def routes(o, d, v, t):
    return [{"coords": line(DALLAS, KC, bend=b), "distance_mi": 300 + i * 20, "duration_s": 21600 + i * 1500,
             "violations": [], "notices": []} for i, b in enumerate((0.0, 1.5, -1.5))]
out = analyze({}, {}, dep, VEHICLE, 25, routes, lambda points, ts: {})
out["meta"] = {"generated_at": dep.isoformat(), "departure": dep.isoformat(), "vehicle": VEHICLE, "interval_miles": 25,
               "units": "imperial", "sources": {"routing": "mock", "weather": "mock", "geocoding": "mock"}}
out["origin"] = {"label": "Dallas, TX, USA", "lat": DALLAS[0], "lon": DALLAS[1]}
out["destination"] = {"label": "Kansas City, MO, USA", "lat": KC[0], "lon": KC[1]}
print(json.dumps(out))
'''
    env = {**os.environ, "DJANGO_SECRET_KEY": os.environ.get("DJANGO_SECRET_KEY", "x" * 60), "DJANGO_DEBUG": "1"}
    res = subprocess.run([sys.executable, "-c", code], cwd=BACK, env=env, capture_output=True, text=True, check=True)
    return json.loads(res.stdout.strip().splitlines()[-1])


def main():
    fixture = build_fixture()
    assert fixture["recommendation"]["route_id"] is None and fixture["recommendation"]["headline"] == MSG
    npm = "npm.cmd" if os.name == "nt" else "npm"
    server = subprocess.Popen([npm, "run", "preview", "--", "--port", str(PORT), "--strictPort"], cwd=FRONT,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{PORT}/", timeout=1); break
            except Exception:
                time.sleep(0.3)
        places = {
            "dal": {"label": "Dallas, TX, USA", "lat": 32.7767, "lon": -96.797},
            "kc": {"label": "Kansas City, MO, USA", "lat": 39.0997, "lon": -94.5786},
        }
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "ERR_NAME_NOT_RESOLVED" not in m.text else None)  # map tiles need internet; ignore
            page.route("**/api/geocode/**", lambda r: r.fulfill(
                status=200, content_type="application/json",
                body=json.dumps({"results": [places["dal"] if "dal" in r.request.url.lower() else places["kc"]]})))
            page.route("**/api/analyze/", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(fixture)))
            page.goto(f"http://127.0.0.1:{PORT}/")

            for field, query, label in (("Origin", "Dallas", places["dal"]["label"]), ("Destination", "Kansas", places["kc"]["label"])):
                page.get_by_label(field, exact=False).first.fill(query)
                page.get_by_role("option", name=label).click()
            page.get_by_role("button", name="Find safest route").click()

            expect(page.get_by_role("heading", name=MSG)).to_be_visible(timeout=10000)
            expect(page.get_by_text("DO NOT DEPART")).to_have_count(0)
            expect(page.locator(".tag.rec")).to_have_count(0)           # no route is tagged Recommended
            expect(page.get_by_text("reference only")).to_be_visible()
            expect(page.get_by_text("is not eligible").first).to_be_visible()
            assert not errors, errors
            browser.close()
        print("OK: no-reliable-recommendation screen")
    finally:
        server.terminate()


if __name__ == "__main__":
    main()
