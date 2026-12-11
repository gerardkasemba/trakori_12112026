"""Windows ARP table and the address of this host."""
from __future__ import annotations

import re
import subprocess

from printhub.netinfo import local_ip, scan_hosts

from .hidden import run as hidden_run


def mac_for(ip: str) -> str | None:
    """MAC address from the Windows ARP cache. Empty when the host has not been contacted."""
    try:
        out = hidden_run(["arp", "-a", ip], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.search(r"([0-9a-fA-F]{2}[:-]){5}[0-9a-fA-F]{2}", out or "")
    if not match:
        return None
    mac = match.group(0).replace("-", ":").lower()
    if mac == "00:00:00:00:00:00":
        return None
    return mac


def arp_table() -> dict[str, str]:
    """Map IPv4 address to MAC from `arp -a`."""
    found: dict[str, str] = {}
    try:
        out = hidden_run(["arp", "-a"], capture_output=True, text=True, timeout=8).stdout
    except (OSError, subprocess.SubprocessError):
        return found
    for line in (out or "").splitlines():
        unix = re.search(
            r"\((\d+\.\d+\.\d+\.\d+)\)\s+at\s+((?:[0-9a-fA-F]{2}[:-]){5}[0-9a-fA-F]{2})",
            line,
        )
        if unix:
            mac = unix.group(2).replace("-", ":").lower()
            if mac != "00:00:00:00:00:00":
                found[unix.group(1)] = mac
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        ip, mac = parts[0], parts[1]
        if re.fullmatch(r"\d+\.\d+\.\d+\.\d+", ip) and re.fullmatch(r"([0-9a-fA-F]{2}[:-]){5}[0-9a-fA-F]{2}", mac):
            found[ip] = mac.replace("-", ":").lower()
    return found


def subnet_hosts(cidr: str | None = None) -> list[str]:
    if not cidr:
        return scan_hosts()
    from printhub.netinfo import hosts_for_subnets
    return hosts_for_subnets(cidr)
