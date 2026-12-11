"""
Announce each hub printer by the name people already use.

Windows Settings → Add device, and the print dialog on Mac, iPhone, and iPad, list a
printer when the hub announces it. The hub holds the PostScript driver, so those
computers do not install a manufacturer driver. Queues that only forward a computer's
own driver are left out of the announcement.
"""
from __future__ import annotations

import logging
import socket
from typing import Any

log = logging.getLogger("printhub.announce")

SERVICE_TYPE = "_ipp._tcp.local."


def _label(name: str) -> str:
    """A DNS-SD instance name: the words employees see, without a dot that would split the name."""
    cleaned = "".join(ch for ch in (name or "") if ch >= " " and ch != ".").strip() or "Printer"
    raw = cleaned.encode("utf-8")
    if len(raw) <= 63:
        return cleaned
    return raw[:63].decode("utf-8", "ignore").rstrip() or "Printer"


def ipp_service(name: str, queue: str, ip: str, hostname: str):
    """The announcement Windows reads. Building it does not touch the network."""
    from zeroconf import ServiceInfo

    label = _label(name)
    host = (hostname or "trakori").split(".")[0]
    return ServiceInfo(
        SERVICE_TYPE,
        f"{label}.{SERVICE_TYPE}",
        port=631,
        parsed_addresses=[ip],
        server=f"{host}.local.",
        properties={
            "txtvers": "1",
            "qtotal": "1",
            "rp": f"printers/{queue}",
            "ty": label,
            "priority": "0",
            "product": f"({label})",
            "pdl": "application/pdf,image/pwg-raster,image/urf",
            "URF": "V1.4,W8,SRGB24,RS300-600,DM1",
            "Color": "T",
            "Duplex": "T",
            "usb_MFG": "TrakoRi",
            "usb_MDL": label[:31],
            "adminurl": f"http://{host}.local/",
        },
    )


class Announcer:
    def __init__(self, hub: Any):
        self.hub = hub
        self._zc = None
        self._registered: dict[str, Any] = {}  # queue -> ServiceInfo
        self._ip = ""

    def sync(self, printers: list[dict]) -> None:
        if self.hub.config.simulate:
            return
        try:
            from zeroconf import NonUniqueNameException, Zeroconf
        except ImportError:
            log.info("zeroconf is not installed; Windows Add device will not list these printers")
            return
        ip = ""
        try:
            from . import netinfo
            ip = netinfo.local_ip() or ""
        except Exception:
            ip = ""
        if not ip:
            return
        wanted: dict[str, dict] = {}
        for printer in printers:
            if (printer.get("client_mode") or "simple") == "full":
                continue
            if printer.get("queue") and printer.get("name"):
                wanted[printer["queue"]] = printer
        if self._zc is None:
            self._zc = Zeroconf()
            try:
                self.hub.cups.release_discovery()
            except Exception:
                log.info("CUPS is still announcing printer names; Windows may not list them")
        hostname = socket.gethostname()
        if ip != self._ip:
            for queue in list(self._registered):
                self._drop(queue)
            self._ip = ip
        for queue in list(self._registered):
            if queue not in wanted:
                self._drop(queue)
        for queue, printer in wanted.items():
            info = ipp_service(printer["name"], queue, ip, hostname)
            current = self._registered.get(queue)
            if current is not None and current.name == info.name and self._ip == ip:
                continue
            if current is not None:
                self._drop(queue)
            try:
                self._zc.register_service(info)
            except NonUniqueNameException:
                log.info("%s is already announced on the network", printer["name"])
                continue
            except Exception:
                log.exception("could not announce %s", printer["name"])
                continue
            self._registered[queue] = info
            log.info("Windows Add device can see %s", printer["name"])

    def _drop(self, queue: str) -> None:
        info = self._registered.pop(queue, None)
        if info is None or self._zc is None:
            return
        try:
            self._zc.unregister_service(info)
        except Exception:
            log.info("could not withdraw the announcement for %s", queue)

    def close(self) -> None:
        for queue in list(self._registered):
            self._drop(queue)
        if self._zc is not None:
            self._zc.close()
            self._zc = None
