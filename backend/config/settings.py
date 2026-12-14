"""Django settings. Everything secret or environment-specific comes from environment variables."""
import os
import sys
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def env_list(name, default=""):
    return [v.strip() for v in os.getenv(name, default).split(",") if v.strip()]


def env_hosts(name, default=""):
    """Hosts only: drop a pasted https:// prefix, path or port so ALLOWED_HOSTS cannot be broken by a typo."""
    out = []
    for v in env_list(name, default):
        v = v.split("://", 1)[-1].split("/", 1)[0]
        if v:
            out.append(v)
    return out


def env_origins(name, default=""):
    """CORS origins: remove a trailing slash (a common typo that makes the browser block every request)."""
    return [v.rstrip("/") for v in env_list(name, default)]


def env_bool(name, default):
    return os.getenv(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


DEBUG = env_bool("DJANGO_DEBUG", False)
SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "")
if not SECRET_KEY or SECRET_KEY.startswith("change-me"):
    if DEBUG:
        SECRET_KEY = "dev-only-insecure-key-do-not-use-in-production"
    else:
        raise ImproperlyConfigured("Set DJANGO_SECRET_KEY to a long random string (see README).")
ALLOWED_HOSTS = env_hosts("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")
if os.getenv("RENDER_EXTERNAL_HOSTNAME"):  # set automatically by Render
    ALLOWED_HOSTS.append(os.environ["RENDER_EXTERNAL_HOSTNAME"])

INSTALLED_APPS = ["corsheaders", "api"]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

# This app stores nothing, so no database is needed.
DATABASES = {}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
USE_TZ = True
TIME_ZONE = "UTC"
DATA_UPLOAD_MAX_MEMORY_SIZE = 32 * 1024

# ---- security ----
CORS_ALLOWED_ORIGINS = env_origins("CORS_ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
CORS_ALLOW_METHODS = ["GET", "POST", "OPTIONS"]
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
if not DEBUG:
    SECURE_SSL_REDIRECT = env_bool("DJANGO_SSL_REDIRECT", True)
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")  # Render terminates TLS in front of Django
    SECURE_REDIRECT_EXEMPT = [r"^api/health/$"]  # platform health checks may arrive without the https header
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True

# ---- caching and rate limiting ----
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
if os.getenv("REDIS_URL"):  # optional: share rate limits and forecasts between several workers
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": os.environ["REDIS_URL"]}}
NUM_PROXIES = int(os.getenv("NUM_PROXIES", "0"))  # 1 on Render (one proxy in front of Django)
RATE_LIMIT_ANALYZE_PER_MIN = int(os.getenv("RATE_LIMIT_ANALYZE_PER_MIN", "6"))
RATE_LIMIT_GEOCODE_PER_MIN = int(os.getenv("RATE_LIMIT_GEOCODE_PER_MIN", "40"))
# Keeps your use of the free public OSRM server light (it is for reasonable, non-commercial use).
ANALYZE_GLOBAL_DAILY_LIMIT = int(os.getenv("ANALYZE_GLOBAL_DAILY_LIMIT", "150"))

# ---- providers (all free, no API keys) ----
RUNNING_TESTS = "test" in sys.argv[:2]
# Routing: OSRM on OpenStreetMap data. The public demo server has a CAR profile only (no truck restrictions).
OSRM_URL = os.getenv("OSRM_URL", "https://router.project-osrm.org")
OSRM_PROFILE = os.getenv("OSRM_PROFILE", "driving")
OSRM_SNAP_RADIUS_M = int(os.getenv("OSRM_SNAP_RADIUS_M", "5000"))  # max distance from a place to the nearest road
# Extra routes: when OSRM's own alternatives give fewer than 3 distinct routes, Haulcast makes at most this many extra
# requests that route through a side waypoint. Each is accepted only if it is a real, distinct, non-backtracking route.
OSRM_MAX_VIA_ATTEMPTS = int(os.getenv("OSRM_MAX_VIA_ATTEMPTS", "4"))  # 0 turns the extra requests off
OSRM_VIA_SNAP_RADIUS_M = int(os.getenv("OSRM_VIA_SNAP_RADIUS_M", "10000"))
# Truck routing with HERE (recommended: truck-aware, several alternatives in one request). Needs a free HERE API key.
# Leave HERE_API_KEY empty to fall back to the key-free OSRM car routing above. Set it on the SERVER only.
HERE_API_KEY = "" if RUNNING_TESTS else os.getenv("HERE_API_KEY", "").strip()
HERE_URL = os.getenv("HERE_URL", "https://router.hereapi.com/v8/routes")
HERE_ALTERNATIVES = max(2, min(6, int(os.getenv("HERE_ALTERNATIVES", "5"))))  # ask for extra so 3 distinct ones remain after duplicates are dropped
# Place search: Photon on OpenStreetMap data.
PHOTON_URL = os.getenv("PHOTON_URL", "https://photon.komoot.io")
# Public servers allow about 1 request per second. Set these to 0 only for your own servers.
OSRM_MIN_INTERVAL_S = 0.0 if RUNNING_TESTS else float(os.getenv("OSRM_MIN_INTERVAL_S", "1.1"))
PHOTON_MIN_INTERVAL_S = 0.0 if RUNNING_TESTS else float(os.getenv("PHOTON_MIN_INTERVAL_S", "1.0"))
# Identifies this app to the free servers (their usage policies ask for it), e.g. an email or your site URL.
APP_CONTACT = os.getenv("APP_CONTACT", "").strip()
# Place search is worldwide by default. Optionally restrict to ISO 3166-1 alpha-2 country codes, e.g. "DE,FR,PL".
GEOCODER_COUNTRIES = os.getenv("GEOCODER_COUNTRIES", "").strip()
GEOCODER_LANG = os.getenv("GEOCODER_LANG", "en")  # Photon public instance: default, en, de or fr
OPEN_METEO_URL = os.getenv("OPEN_METEO_URL", "https://api.open-meteo.com/v1/forecast")
OPEN_METEO_API_KEY = os.getenv("OPEN_METEO_API_KEY", "").strip()  # only for a paid commercial Open-Meteo plan

LOGGING = {
    "version": 1, "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": os.getenv("LOG_LEVEL", "INFO")},
}
