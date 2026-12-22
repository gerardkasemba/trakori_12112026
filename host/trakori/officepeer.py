"""One TraKoRi office host on the local network.

Each office PC announces itself. A second one sees that announcement and does
not share printers. TraKoRi-Connect is not an office host, so it is ignored.
When the office PC is off, nothing answers, and this PC can become the host.
"""
from __future__ import annotations

import logging
import re
import socket
import threading
import time
import uuid
from dataclasses import dataclass

log = logging.getLogger("trakori.officepeer")

SERVICE = "_trakori._tcp.local."
SINCE = "office_host_since"
IDENT = "office_host_id"
HOSTING = "office_hosting"
_LOOK_SECONDS = 1.5


@dataclass(frozen=True)
class Peer:
    name: str
    since: float
    ident: str
    address: str


def held_message(name: str) -> str:
    office = str(name or "").strip() or "another computer"
    return (
        f"TraKoRi is already running on {office}. This PC will not be an office host. "
        "Add a printer with TraKoRi-Connect from that computer."
    )


def host_id(db) -> str:
    current = str(db.setting(IDENT, "") or "").strip()
    if current:
        return current
    fresh = uuid.uuid4().hex
    db.set_setting(IDENT, fresh)
    return fresh


def host_since(db) -> float:
    try:
        return float(str(db.setting(SINCE, "") or "").strip() or "0")
    except ValueError:
        return 0.0


def remember_since(db) -> float:
    current = host_since(db)
    if current > 0:
        return current
    text = f"{time.time():.3f}"
    db.set_setting(SINCE, text)
    return float(text)


def rival_name(mine_name: str, mine_since: float, mine_ident: str, peers: list[Peer], now: float | None = None) -> str:
    """The other PC that should stay the office host. Empty when this PC should."""
    moment = time.time() if now is None else now
    mine = str(mine_name or "").strip() or "OFFICE-PC"
    others = [peer for peer in peers if peer.ident and peer.ident != mine_ident and peer.name]
    best: Peer | None = None
    for peer in others:
        if not _preferred(peer.since, peer.name, peer.ident, mine_since, mine, mine_ident, moment):
            continue
        if best is None or _preferred(peer.since, peer.name, peer.ident, best.since, best.name, best.ident, moment):
            best = peer
    return best.name if best else ""


def _preferred(a_since: float, a_name: str, a_ident: str, b_since: float, b_name: str, b_ident: str, now: float) -> bool:
    """True when a should be the office host instead of b.

    The older start wins. A PC that has never been the host counts as starting now,
    so it does not outrank one that is already running. Starts within one second
    are the same age: the lower computer name wins, then the lower id.
    """
    left = a_since if a_since > 0 else now
    right = b_since if b_since > 0 else now
    if abs(left - right) > 1:
        return left < right
    an = str(a_name or "").lower()
    bn = str(b_name or "").lower()
    if an != bn:
        return an < bn
    return str(a_ident or "") < str(b_ident or "")


class Presence:
    """Announce this PC, and notice when another office host is already here."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._zc = None
        self._info = None

    def claim(self, db) -> str:
        """Become the office host, or return the name of the PC that already is."""
        with self._lock:
            other = self._other(db)
            if other:
                self._withdraw()
                return other
            remember_since(db)
            # A name clash here is this PC announcing again after a restart, not
            # another office. Only a different computer found above steps aside.
            self._announce(db)
            return ""

    def look(self, db) -> str:
        """The other office host, if one should keep this PC from hosting."""
        with self._lock:
            other = self._other(db)
            if other:
                self._withdraw()
            return other

    def close(self) -> None:
        with self._lock:
            self._withdraw()
            if self._zc is not None:
                try:
                    self._zc.close()
                except Exception:
                    log.exception("The office announcement could not be closed")
                self._zc = None

    def _other(self, db) -> str:
        from .config import host_name
        try:
            peers = self._browse()
        except Exception:
            log.exception("Could not listen for another TraKoRi")
            return ""
        return rival_name(host_name(), host_since(db), host_id(db), peers)

    def _announce(self, db) -> bool:
        try:
            from zeroconf import NonUniqueNameException, ServiceInfo
        except ImportError:
            log.info("zeroconf is not installed; this PC cannot see another office host")
            return True

        from .config import host_name, port
        office = host_name()
        ident = host_id(db)
        since = host_since(db)
        self._ensure()
        info = ServiceInfo(
            SERVICE,
            _instance(office, ident),
            addresses=_addresses(),
            port=port(),
            properties={
                b"id": ident.encode(),
                b"name": office.encode(),
                b"since": f"{since:.3f}".encode(),
            },
            server=f"{_label(office)}.local.",
            host_ttl=30,
        )
        try:
            if self._info is not None:
                self._zc.update_service(info)
            else:
                # The previous start of this PC can still hold the name for a
                # short time. Rename this announcement instead of stepping aside.
                self._zc.register_service(info, allow_name_change=True)
            self._info = info
            return True
        except NonUniqueNameException:
            log.warning("This PC's office name was already on the network. TraKoRi stays the office host.")
            return True
        except Exception:
            log.exception("This PC could not announce itself as the office host")
            return True

    def _withdraw(self) -> None:
        if self._zc is None or self._info is None:
            return
        try:
            self._zc.unregister_service(self._info)
        except Exception:
            log.exception("This PC could not withdraw its office announcement")
        self._info = None

    def _ensure(self) -> None:
        if self._zc is None:
            from zeroconf import Zeroconf
            self._zc = Zeroconf()

    def _browse(self) -> list[Peer]:
        from zeroconf import ServiceBrowser, ServiceStateChange

        from .reach import local_networks, on_network
        self._ensure()
        pending: list[str] = []

        def on_change(_zc, service_type, name, state_change) -> None:
            if state_change is ServiceStateChange.Added and service_type == SERVICE:
                pending.append(name)

        browser = ServiceBrowser(self._zc, SERVICE, handlers=[on_change])
        try:
            time.sleep(_LOOK_SECONDS)
            peers: list[Peer] = []
            nets = local_networks()
            from printhub.netinfo import local_ip
            mine = local_ip() or ""
            for name in list(pending):
                info = self._zc.get_service_info(SERVICE, name, timeout=1000)
                peer = _peer(info)
                if peer is None:
                    continue
                if mine and peer.address == mine:
                    continue
                if nets and (not peer.address or not on_network(peer.address, nets)):
                    continue
                peers.append(peer)
            return peers
        finally:
            browser.cancel()


def _peer(info) -> Peer | None:
    if info is None:
        return None
    props = info.properties or {}
    name = _prop(props, "name")
    ident = _prop(props, "id")
    if not name or not ident:
        return None
    try:
        since = float(_prop(props, "since") or "0")
    except ValueError:
        since = 0.0
    address = ""
    for item in info.parsed_addresses():
        if ":" in item or item.startswith("127."):
            continue
        address = item
        break
    return Peer(name=name, since=since, ident=ident, address=address)


def _prop(props: dict, key: str) -> str:
    raw = props.get(key.encode())
    if raw is None:
        raw = props.get(key)
    if isinstance(raw, bytes):
        return raw.decode("utf-8", "replace").strip()
    return str(raw or "").strip()


def _label(office: str) -> str:
    label = re.sub(r"[^A-Za-z0-9-]", "-", office).strip("-")
    return (label or "office")[:40]


def _instance(office: str, ident: str) -> str:
    return f"{_label(office)}-{ident[:8]}.{SERVICE}"


def _addresses() -> list[bytes]:
    from printhub.netinfo import local_ip
    ip = local_ip() or ""
    try:
        return [socket.inet_aton(ip)] if ip else []
    except OSError:
        return []
