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


def local_networks() -> list[ipaddress.IPv4Network]:
    nets: list[ipaddress.IPv4Network] = []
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
                nets.append(ipaddress.IPv4Network(f"{ip.ip}/{prefix}", strict=False))
    except (OSError, ValueError, TypeError):
        nets = []
    return nets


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
_DEVICE = "1.3.6.1.2.1.25.3.2.1.5.1"        # hrDeviceStatus: running, down
_PANEL = "1.3.6.1.2.1.43.16.5.1.2.1.1"      # the first line on the copier panel
_cached: dict[str, tuple[float, str]] = {}


def describe(panel: str, printer: int | None, device: int | None, power: str = "") -> str:
    """The copier's own words. Sleep is not the same as being gone."""
    text = " ".join(str(panel or "").replace("...", " ").split()).strip(" .")
    low = text.lower()
    if low.startswith("sleep") or low in {"power save", "powersave", "deep sleep", "standby"}:
        return "Sleeping"
    if "warm" in low:
        return "Warming up"
    if low.startswith("print"):
        return "Printing"
    if low in {"ready", "idle", "online"}:
        return "Ready"
    if text:
        return text
    mode = power.strip().lower()
    if any(word in mode for word in ("sleep", "standby", "suspend")) or mode in {"power save", "powersave"}:
        return "Sleeping"
    if mode in {"running", "ready", "wake", "active"}:
        return "Ready"
    if printer == 4:
        return "Printing"
    if printer == 5:
        return "Warming up"
    if printer == 3 or device == 2:
        return "Ready"
    if device == 5:
        return "Sleeping"
    return ""


def tone(word: str) -> str:
    low = word.lower()
    if low == "offline":
        return "offline"
    if low == "sleeping":
        return "sleeping"
    if low == "ready":
        return "ready"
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
    """Ready, Sleeping, Printing, a panel message, or OFFLINE. Empty in a test run."""
    if simulate() or not ip:
        return ""
    found = local_networks() if nets is None else nets
    if not on_network(ip, found):
        return "OFFLINE"
    now = time.monotonic()
    cached = _cached.get(ip)
    if cached and not fresh and now - cached[0] < 25:
        return cached[1]
    word = _read_condition(ip, int(port or 9100), brand, community or "public")
    _cached[ip] = (now, word)
    return word


def _read_condition(ip: str, port: int, brand: str, community: str = "public") -> str:
    from printhub import snmp

    raw: dict = {}
    try:
        raw = snmp.get(ip, [_PRINTER, _DEVICE, _PANEL], community=community or "public", timeout=0.7, retries=0)
    except (OSError, TimeoutError, ValueError, IndexError):
        raw = {}
    if raw:
        printer = raw.get(_PRINTER)
        device = raw.get(_DEVICE)
        word = describe(
            str(raw.get(_PANEL) or ""),
            printer if isinstance(printer, int) else None,
            device if isinstance(device, int) else None,
        )
        return word or "Ready"
    if brand.strip().lower() == "canon":
        from . import canonslp
        heard = canonslp.facts(ip, timeout=0.8)
        word = describe("", None, None, heard.get("power", ""))
        if word:
            return word
        if heard.get("model"):
            return "Ready"
    if answers(ip, port, 0.25) or answers(ip, 80, 0.25):
        return "Ready"
    return "OFFLINE"


def present(ip: str, port: int = 9100) -> bool:
    if simulate():
        return True
    return condition(ip, port) != "OFFLINE"
