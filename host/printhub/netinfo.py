"""Information about the hub itself: its address, subnet, internet reachability, and health."""
from __future__ import annotations

import ipaddress
import os
import shutil
import socket
import subprocess
import time

_internet_cache: tuple[float, bool] = (0.0, False)


def local_ip() -> str | None:
    """The IP address this hub uses on the LAN (no packets are actually sent)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


def local_networks() -> list[ipaddress.IPv4Network]:
    """IPv4 networks on non-loopback interfaces, e.g. [192.168.1.0/24]."""
    nets: list[ipaddress.IPv4Network] = []
    try:
        out = subprocess.run(["ip", "-o", "-4", "addr", "show"], capture_output=True, text=True, timeout=3).stdout
        for line in out.splitlines():
            parts = line.split()
            if len(parts) < 4 or parts[1] == "lo":
                continue
            iface = ipaddress.IPv4Interface(parts[3])
            if not iface.ip.is_loopback and not iface.ip.is_link_local:
                nets.append(iface.network)
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    if not nets:
        ip = local_ip()
        if ip:
            nets.append(ipaddress.IPv4Network(f"{ip}/24", strict=False))
    return nets


def hosts_for_subnets(text: str, max_hosts: int = 1024) -> list[str]:
    """Expand a comma-separated list of CIDR networks into host addresses.

    Each network must be /22 or smaller so a typo cannot make the hub scan the internet.
    """
    hosts: list[str] = []
    for part in (text or "").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            net = ipaddress.IPv4Network(part, strict=False)
        except (ipaddress.AddressValueError, ValueError) as e:
            raise ValueError(f"{part} is not an IPv4 network. Use one address, or something like 192.168.2.0/24.") from e
        if net.prefixlen < 22:
            raise ValueError(f"{part} is too large. Use a /22 or smaller (at most 1,024 addresses).")
        if net.prefixlen >= 32:
            hosts.append(str(net.network_address))
        else:
            hosts.extend(str(host) for host in net.hosts())
        if len(hosts) > max_hosts:
            raise ValueError("Those extra networks include more than 1,024 addresses.")
    return hosts


def scan_hosts(max_hosts: int = 1024) -> list[str]:
    """Host addresses to sweep. Large subnets are clipped to the /22 around the hub."""
    ip = local_ip()
    hosts: list[str] = []
    for net in local_networks():
        if net.num_addresses > max_hosts and ip:
            net = ipaddress.IPv4Network(f"{ip}/22", strict=False)
        hosts.extend(str(h) for h in net.hosts() if str(h) != ip)
    return hosts


def gateway() -> str | None:
    try:
        with open("/proc/net/route") as f:
            for line in f.readlines()[1:]:
                fields = line.split()
                if fields[1] == "00000000" and int(fields[3], 16) & 2:
                    return socket.inet_ntoa(bytes.fromhex(fields[2])[::-1])
    except (OSError, ValueError, IndexError):
        pass
    return None


def internet_ok(max_age: float = 60.0) -> bool:
    """Cached check. Printing never depends on this; it's shown for the technician."""
    global _internet_cache
    ts, ok = _internet_cache
    if time.time() - ts < max_age:
        return ok
    ok = False
    for host in ("1.1.1.1", "8.8.8.8"):
        try:
            with socket.create_connection((host, 443), timeout=2):
                ok = True
                break
        except OSError:
            continue
    _internet_cache = (time.time(), ok)
    return ok


def mac_for(ip: str) -> str | None:
    """MAC address from the kernel ARP table (populated after we've talked to the device)."""
    try:
        with open("/proc/net/arp") as f:
            for line in f.readlines()[1:]:
                fields = line.split()
                if fields[0] == ip and fields[3] != "00:00:00:00:00:00":
                    return fields[3].lower()
    except (OSError, IndexError):
        pass
    return None


def hostname() -> str:
    return socket.gethostname()


def health() -> dict:
    info: dict = {"hostname": hostname()}
    try:
        with open("/proc/uptime") as f:
            info["uptime_s"] = int(float(f.read().split()[0]))
    except OSError:
        pass
    try:
        with open("/sys/class/thermal/thermal_zone0/temp") as f:
            info["cpu_temp_c"] = round(int(f.read().strip()) / 1000, 1)
    except (OSError, ValueError):
        pass
    try:
        du = shutil.disk_usage("/")
        info["disk_free_pct"] = round(100 * du.free / du.total)
    except OSError:
        pass
    try:
        info["load"] = round(os.getloadavg()[0], 2)
    except (OSError, AttributeError):  # Windows has no load average
        pass
    return info
