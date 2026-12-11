"""Which computer is asking for TraKoRi-Connect."""
from __future__ import annotations


def client_platform(user_agent: str) -> str:
    """windows, mac, mobile, or other. A phone is not offered a desktop installer."""
    text = (user_agent or "").lower()
    if any(word in text for word in ("iphone", "ipad", "android")):
        return "mobile"
    if "mac os x" in text or "macintosh" in text:
        return "mac"
    if "windows" in text:
        return "windows"
    return "other"
