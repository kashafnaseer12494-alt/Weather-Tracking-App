"""Tiny in-process throttle so the free public servers (OSRM demo, Photon) are never hit faster than allowed.

`wait(name, min_interval, max_wait)` reserves the next free time slot for `name` and sleeps until it.
If that slot is further away than `max_wait` seconds the caller gets a ServiceError ("busy") instead of
queueing forever. Each server process throttles separately, so run ONE worker against a public server
(the default for `gunicorn config.wsgi`) or host your own OSRM/Photon.
"""
import threading
import time

from .errors import ServiceError

_lock = threading.Lock()
_next_slot = {}


def wait(name, min_interval, max_wait=4.0):
    if min_interval <= 0:
        return
    with _lock:
        now = time.monotonic()
        slot = max(now, _next_slot.get(name, 0.0))
        delay = slot - now
        if delay > max_wait:
            raise ServiceError("The free map service is busy right now. Wait a few seconds and try again.", 503)
        _next_slot[name] = slot + min_interval
    if delay > 0:
        time.sleep(delay)


def reset():
    """For tests."""
    with _lock:
        _next_slot.clear()
