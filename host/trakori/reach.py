"""Whether a copier is on this computer's network, and what it is doing."""
from __future__ import annotations

import ipaddress
import socket
import time

from .config import simulate


def on_network(ip: str, nets: list[ipaddress.IPv4Network]) -> bool:
    try:
        addr = ipaddress.IPv4Address(ip)
    except ValueError:
        return False
    return any(addr in net for net in nets)


def usable_adapter(name: str) -> bool:
    """VPN tunnels and virtual adapters are not the office network."""
    text = name.lower()
    skipped = ("vpn", "tap-", "tunnel", "nordlynx", "wireguard", "wintun", "virtual",
               "bluetooth", "loopback", "wi-fi direct", "wifi direct")
    return not any(word in text for word in skipped)


def local_endpoints() -> list[tuple[str, ipaddress.IPv4Network]]:
    """Each office address on this PC, with the network that address belongs to."""
    found: list[tuple[str, ipaddress.IPv4Network]] = []
    try:
        import ifaddr
        for adapter in ifaddr.get_adapters():
            if not usable_adapter(adapter.nice_name or adapter.name or ""):
                continue
            for ip in adapter.ips:
                if not isinstance(ip.ip, str) or ":" in ip.ip:
                    continue
                addr = ipaddress.IPv4Address(ip.ip)
                if addr.is_loopback or addr.is_link_local:
                    continue
                prefix = int(ip.network_prefix)
                if prefix < 1 or prefix > 30:
                    continue
                found.append((ip.ip, ipaddress.IPv4Network(f"{ip.ip}/{prefix}", strict=False)))
    except (OSError, ValueError, TypeError):
        found = []
    return found


def local_networks() -> list[ipaddress.IPv4Network]:
    return [net for _ip, net in local_endpoints()]


def answers(ip: str, port: int, timeout: float = 0.6) -> bool:
    """True when that address accepts a connection or refuses it. A timeout means it is not here."""
    try:
        with socket.create_connection((ip, int(port or 9100)), timeout):
            return True
    except ConnectionRefusedError:
        return True
    except OSError:
        return False


_PRINTER = "1.3.6.1.2.1.25.3.5.1.1.1"       # hrPrinterStatus: idle, printing, warmup
_DEVICE = "1.3.6.1.2.1.25.3.2.1.5.1"        # hrDeviceStatus: running, warning, down
_PANEL = "1.3.6.1.2.1.43.16.5.1.2.1.1"      # the first line on the copier panel
_PANEL_COLUMN = "1.3.6.1.2.1.43.16.5.1.2.1"
_ALERT_COLUMN = "1.3.6.1.2.1.43.18.1.1.8.1"  # prtAlertDescription
_QUIET = {"", "none", "null", "ready", "online", "idle", "sleeping", "sleep", "normal"}
_cached: dict[str, tuple[float, str]] = {}


_SLEEP = ("sleep", "power save", "powersave", "deep sleep", "standby", "energy saver", "low power")
_READY = {"ready", "idle", "online", "on line"}


def _asleep(text: str) -> bool:
    low = text.strip().lower()
    if not low:
        return False
    if low in _SLEEP or low.startswith("sleep") or low.startswith("low power"):
        return True
    return any(word in low for word in ("sleep", "standby", "power save", "low power", "energy saver"))


def describe(panel: str, printer: int | None, device: int | None, power: str = "") -> str:
    """ONLINE, SLEEPING, OFFLINE, or the words on the copier. Nothing is filled in."""
    text = " ".join(str(panel or "").replace("...", " ").split()).strip(" .")
    low = text.lower()
    if _asleep(low):
        return "SLEEPING"
    if low == "warming up" or low.startswith("warming"):
        return "Warming up"
    if low == "printing" or low.startswith("printing"):
        return "Printing"
    if low in _READY:
        return "ONLINE"
    if text:
        return text
    mode = " ".join(str(power or "").split()).strip().lower()
    if _asleep(mode):
        return "SLEEPING"
    if mode in {"running", "ready", "wake", "active", "online"}:
        return "ONLINE"
    if printer == 4:
        return "Printing"
    if printer == 5:
        return "Warming up"
    if printer == 3 or device == 2:
        return "ONLINE"
    if device == 5:
        return "OFFLINE"
    return ""


def tone(word: str) -> str:
    low = word.lower()
    if low == "offline":
        return "offline"
    if low == "sleeping":
        return "sleeping"
    if low in {"ready", "online"}:
        return "online"
    if low == "printing":
        return "printing"
    if low.startswith("warming"):
        return "warming"
    if low in {"online", "provisioned"}:
        return "online"
    if low in {"error", "discovered"}:
        return "error" if low == "error" else ""
    return "error"


def condition(ip: str, port: int = 9100, brand: str = "", nets: list[ipaddress.IPv4Network] | None = None,
               fresh: bool = False, community: str = "public") -> str:
    """ONLINE, SLEEPING, the copier's own message, or OFFLINE. Empty in a test run."""
    if simulate() or not ip:
        return ""
    found = local_networks() if nets is None else nets
    if not on_network(ip, found):
        return "OFFLINE"
    now = time.monotonic()
    cached = _cached.get(ip)
    if cached and not fresh and now - cached[0] < 8:
        return cached[1]
    word = _read_condition(ip, int(port or 9100), brand, community or "public")
    _cached[ip] = (now, word)
    return word


def _line(value: object) -> str:
    return " ".join(str(value or "").replace("...", " ").split()).strip(" .")


def _column_text(ip: str, root: str, community: str, limit: int) -> str:
    from printhub import snmp

    try:
        rows = snmp.walk(ip, root, community=community or "public", limit=limit, timeout=0.7)
    except (OSError, TimeoutError, ValueError, IndexError):
        return ""
    for _oid, value in rows:
        text = _line(value)
        if text and text.lower() not in _QUIET:
            return text
    return ""


def _ipp_word(ip: str) -> str:
    """The sentence the copier sends over IPP. Empty when IPP does not answer."""
    from printhub import ipp

    attrs = None
    for port, tls, path in ((631, False, "ipp/print"), (443, True, "ipp/print")):
        try:
            attrs = ipp.get_printer_attributes(
                ip, port=port, path=path, tls=tls, timeout=0.8,
                attrs=["printer-state", "printer-state-reasons", "printer-state-message"],
            )
            break
        except (OSError, TimeoutError, ipp.IPPError):
            continue
    if not attrs:
        return ""
    message = _line(attrs.get("printer-state-message"))
    word = describe(message, None, None)
    if word:
        return word
    state = attrs.get("printer-state")
    if state == 3:
        return "ONLINE"
    if state == 4:
        return "Printing"
    if state == 5:
        reasons = [
            str(item).strip()
            for item in (attrs.get("printer-state-reasons") or [])
            if str(item).strip() and str(item).strip().lower() != "none"
        ]
        return ", ".join(reasons)
    return ""


def _read_condition(ip: str, port: int, brand: str, community: str = "public") -> str:
    from printhub import snmp

    raw: dict = {}
    try:
        raw = snmp.get(ip, [_PRINTER, _DEVICE, _PANEL], community=community or "public", timeout=0.8, retries=0)
    except (OSError, TimeoutError, ValueError, IndexError):
        raw = {}
    if raw:
        panel = _line(raw.get(_PANEL))
        if not panel:
            panel = _column_text(ip, _PANEL_COLUMN, community, 4)
        if not panel:
            panel = _column_text(ip, _ALERT_COLUMN, community, 6)
        printer = raw.get(_PRINTER)
        device = raw.get(_DEVICE)
        word = describe(
            panel,
            printer if isinstance(printer, int) else None,
            device if isinstance(device, int) else None,
        )
        return word or "ONLINE"
    if brand.strip().lower() == "canon":
        from . import canonslp
        heard = canonslp.facts(ip, timeout=0.8)
        word = describe("", None, None, heard.get("power", ""))
        if word:
            return word
        if heard.get("model"):
            return "ONLINE"
    heard = _ipp_word(ip)
    if heard:
        return heard
    return "OFFLINE"


def present(ip: str, port: int = 9100) -> bool:
    if simulate():
        return True
    return condition(ip, port) != "OFFLINE"
