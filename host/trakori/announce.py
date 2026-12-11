"""Advertise shared queues as AirPrint (_ipp._tcp) on the LAN."""
from __future__ import annotations

import logging
import socket
from typing import Any

log = logging.getLogger("trakori.announce")


class Advertiser:
    def __init__(self, host_ip: str) -> None:
        self.host_ip = host_ip
        self._zc: Any = None
        self._names: set[str] = set()

    def start(self) -> None:
        try:
            from zeroconf import Zeroconf
        except ImportError:
            log.info("zeroconf is not installed; AirPrint advertisement is off")
            return
        if self._zc is None:
            self._zc = Zeroconf()

    def withdraw(self, share: str) -> None:
        if self._zc is None or not share:
            return
        from zeroconf import ServiceInfo
        name = f"{share}._ipp._tcp.local."
        if name not in self._names:
            return
        try:
            self._zc.unregister_service(ServiceInfo("_ipp._tcp.local.", name, port=631, properties={}))
        except Exception:
            log.exception("mDNS unregister failed for %s", share)
        self._names.discard(name)

    def close(self) -> None:
        if self._zc is not None:
            self._zc.close()
            self._zc = None
            self._names.clear()

    def publish(self, printer: dict[str, Any]) -> bool:
        self.start()
        if self._zc is None:
            return False
        from zeroconf import ServiceInfo
        from .config import host_name, port
        share = printer["shared_name"]
        office = host_name()
        name = f"{share}._ipp._tcp.local."
        finishers = [str(item).lower() for item in printer.get("finisher_capabilities") or []]
        color = str(printer.get("default_color_mode") or "")
        duplex = str(printer.get("default_duplex") or "")
        props = {
            b"txtvers": b"1",
            b"qtotal": b"1",
            b"rp": f"printers/{share}".encode(),
            b"ty": f"{printer['brand']} {printer['model']}".encode(),
            b"adminurl": f"http://{office}:{port()}".encode(),
            b"note": f"{printer['brand']} {printer['model']}".encode(),
            b"pdl": b"application/pdf,image/urf,image/jpeg",
            b"Color": b"F" if color == "MONOCHROME" else b"T",
            b"Duplex": b"F" if duplex == "SIMPLEX" else b"T",
            b"Staple": b"T" if any("staple" in item or "booklet" in item for item in finishers) else b"F",
            b"Punch": b"T" if any("punch" in item for item in finishers) else b"F",
        }
        try:
            addresses = [socket.inet_aton(self.host_ip)] if self.host_ip else []
        except OSError:
            addresses = []
        info = ServiceInfo("_ipp._tcp.local.", name, addresses=addresses, port=631,
                           properties=props, server=f"{office}.local.")
        try:
            if name in self._names:
                self._zc.update_service(info)
            else:
                self._zc.register_service(info)
                self._names.add(name)
            return True
        except Exception:
            log.exception("mDNS register failed for %s", share)
            return False
