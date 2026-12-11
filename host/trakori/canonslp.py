"""Read the model a Canon publishes on its own discovery port.

Some Canons answer port 9100 and nothing else. They still answer a Service
Location request for service:printer.canon, which carries the product name.
"""
from __future__ import annotations

import re
import socket

from . import config

_ATTRS = re.compile(r"\(([^=()]+)=([^()]*)\)")


def facts(host: str, timeout: float = 1.5) -> dict[str, str]:
    """Product name and page count. Empty when this copier does not answer."""
    if config.simulate() or not host:
        return {}
    url = f"service:printer.canon://{host}"
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(timeout)
            sock.sendto(_request(url), (host, 427))
            packet, _ = sock.recvfrom(16000)
    except (OSError, TimeoutError):
        return {}
    attrs = _attributes(packet)
    model = attrs.get("x-can-PdInfoProductName") or attrs.get("x-can-PdInfoMachineName") or ""
    model = model.strip()
    power = attrs.get("x-can-PowerState", "").strip()
    if not model and not power:
        return {}
    found = {"power": power}
    if model:
        found["model"] = model
        found["pages"] = attrs.get("x-can-MarkerLifeCount", "").strip()
    return found


def _attributes(packet: bytes) -> dict[str, str]:
    text = packet.decode("latin1", "replace")
    return {key: value for key, value in _ATTRS.findall(text)}


def _request(url: str) -> bytes:
    """SLP attribute request. An empty tag list asks the copier for every attribute it publishes."""
    language = b"en"
    scope = b"DEFAULT"
    raw = url.encode()
    body = (
        (0).to_bytes(2, "big")
        + len(raw).to_bytes(2, "big") + raw
        + len(scope).to_bytes(2, "big") + scope
        + (0).to_bytes(2, "big")
        + (0).to_bytes(2, "big")
    )
    rest = (0).to_bytes(2, "big") + (0).to_bytes(3, "big") + (9).to_bytes(2, "big") + len(language).to_bytes(2, "big") + language + body
    return bytes([2, 6]) + (5 + len(rest)).to_bytes(3, "big") + rest
