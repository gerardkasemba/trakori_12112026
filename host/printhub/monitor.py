"""
Background work: printer health checks every minute, and an optional outbound
heartbeat to a future cloud dashboard.

Cloud design rules (from the TrakoRi concept):
  * Printing never depends on the internet. If the cloud is unreachable, nothing changes locally.
  * The hub only makes OUTBOUND HTTPS requests. No inbound firewall ports on the customer network.
  * Only status metadata leaves the building, never document contents.
"""
from __future__ import annotations

import json
import logging
import threading
import time
import urllib.request

from .config import VERSION
from .hub import Hub

log = logging.getLogger("printhub.monitor")

HEARTBEAT_EVERY_S = 300
UPDATE_EVERY_S = 6 * 3600
SYSTEM_CHECK_EVERY_S = 24 * 3600


def heartbeat_payload(hub: Hub) -> dict:
    st = hub.hub_status()
    return {
        "hub_id": st["hub_id"],
        "version": VERSION,
        "hostname": st["hostname"],
        "ip": st["ip"],
        "internet": st["internet"],
        "health": st["health"],
        "sent_at": time.time(),
        "printers": [
            {
                "name": p["name"],
                "queue": p["queue"],
                "make_model": p["make_model"],
                "host": p["host"],
                "health": p["health"],
                "problems": p["problems"],
                "supplies": (p.get("status") or {}).get("supplies", []),
                "pages": p.get("pages"),
                "last_seen": p["last_seen"],
            }
            for p in hub.printers()
        ],
    }


def send_heartbeat(hub: Hub) -> bool:
    url = hub.db.get_setting("cloud_url")
    token = hub.db.get_setting("cloud_token")
    if not url or not token:
        return False
    body = json.dumps(heartbeat_payload(hub)).encode()
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": "application/json",
        "Authorization": f"Bearer {token}",
        "User-Agent": f"TrakoRi/{VERSION}",
    })
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            ok = 200 <= r.status < 300
    except Exception as e:  # cloud trouble must never affect printing
        log.info("heartbeat failed: %s", e)
        ok = False
    hub.db.set_setting("cloud_last_ok" if ok else "cloud_last_fail", str(time.time()))
    return ok


class Monitor(threading.Thread):
    def __init__(self, hub: Hub):
        super().__init__(daemon=True, name="printhub-monitor")
        self.hub = hub
        self._stop = threading.Event()
        self._last_heartbeat = 0.0
        self._last_update = 0.0
        self._last_system = 0.0

    def run(self) -> None:
        time.sleep(3)  # let the web server come up first
        try:
            self.hub.cups.ensure_sharing()
        except Exception as e:
            self.hub.db.log("hub", f"Could not enable printer sharing: {e}", level="error")
        try:
            self.hub.ensure_queue_policies()
        except Exception:
            log.exception("could not apply queue limits")
        while not self._stop.is_set():
            started = time.time()
            try:
                self.hub.guard_disk()
                self.hub.check_all()
            except Exception:
                log.exception("monitor cycle failed")
            if time.time() - self._last_heartbeat > HEARTBEAT_EVERY_S:
                self._last_heartbeat = time.time()
                send_heartbeat(self.hub)
            if time.time() - self._last_update > UPDATE_EVERY_S:
                self._last_update = time.time()
                self._check_software()
            if time.time() - self._last_system > SYSTEM_CHECK_EVERY_S:
                self._last_system = time.time()
                self._check_system()
            self._stop.wait(max(5.0, self.hub.config.monitor_interval - (time.time() - started)))

    def stop(self) -> None:
        self._stop.set()

    def _check_software(self) -> None:
        from .updates import check_software, update_url
        if not update_url(self.hub):
            return
        try:
            check_software(self.hub)
        except Exception as e:  # a missed update must never stop printing
            log.info("update check failed: %s", e)

    def _check_system(self) -> None:
        from .updates import helper_installed, request_system
        if not helper_installed():
            return
        try:
            request_system(self.hub, "check")
        except Exception as e:
            log.info("could not ask for Pi updates: %s", e)
