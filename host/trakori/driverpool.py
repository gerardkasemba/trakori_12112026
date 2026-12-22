"""Fetch the TraKoRi driver for a brand. A copier's own file is never replaced."""
from __future__ import annotations

import json
import logging
import ssl
import urllib.error
import urllib.parse
import urllib.request

from . import cloud
from .config import simulate
from .driverstore import cache_root, stage_pool

log = logging.getLogger("trakori.driverpool")

_CATALOG_TIMEOUT = 4
_FILE_TIMEOUT = 180


def available_brands() -> set[str]:
    """Brand names in the TraKoRi pool. Empty when this process does not talk to TraKoRi."""
    if simulate():
        return set()
    try:
        status, body = _get("/api/drivers", _CATALOG_TIMEOUT)
    except cloud.CloudError:
        return set()
    if status != 200 or not isinstance(body.get("drivers"), list):
        return set()
    return {
        " ".join(str(row.get("brand") or "").split()).casefold()
        for row in body["drivers"]
        if isinstance(row, dict) and str(row.get("brand") or "").strip()
    }


def lookup(brand: str) -> str:
    """available, missing, or offline. Empty when this process does not talk to TraKoRi."""
    if simulate() or not str(brand or "").strip():
        return ""
    try:
        status, body = _get("/api/drivers", _CATALOG_TIMEOUT)
    except cloud.CloudError:
        return "offline"
    if status != 200:
        return "offline"
    return "available" if _row(body.get("drivers"), brand) else "missing"


def ensure(brand: str) -> str:
    """Download the TraKoRi driver when this PC does not have the current one.

    Returns ready, missing, or offline. A file uploaded for one copier is not touched.
    """
    if simulate() or not str(brand or "").strip():
        return ""
    try:
        status, body = _get("/api/drivers?" + urllib.parse.urlencode({"brand": brand}), _FILE_TIMEOUT)
    except cloud.CloudError:
        return "offline"
    if status == 404:
        return "missing"
    if status != 200:
        return "offline"
    updated = str(body.get("updated") or "")
    url = str(body.get("url") or "")
    if not updated or not url:
        return "missing"
    folder = _pool_dir(brand)
    mark = folder / ".revision"
    if mark.is_file() and mark.read_text(encoding="utf-8").strip() == updated and any(folder.rglob("*.inf")):
        return "ready"
    try:
        payload = _bytes(url)
    except cloud.CloudError:
        return "offline"
    if not payload:
        return "offline"
    filename = str(body.get("filename") or "driver.zip")
    try:
        stage_pool(brand, filename, payload)
    except Exception:
        log.exception("The TraKoRi driver for %s could not be saved", brand)
        return "failed"
    mark = _pool_dir(brand) / ".revision"
    mark.write_text(updated, encoding="utf-8")
    return "ready"


def _pool_dir(brand: str):
    key = (brand or "").replace("/", "-").replace(" ", "")
    return cache_root() / key / "trakori"


def _row(rows: object, brand: str) -> dict | None:
    if not isinstance(rows, list):
        return None
    wanted = " ".join(str(brand).split()).casefold()
    for row in rows:
        if isinstance(row, dict) and " ".join(str(row.get("brand") or "").split()).casefold() == wanted:
            return row
    return None


def _get(path: str, timeout: float) -> tuple[int, dict]:
    request = urllib.request.Request(
        cloud.base_url() + path,
        method="GET",
        headers={"Accept": "application/json", "User-Agent": "TraKoRi"},
    )
    context = ssl.create_default_context()
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=context) as answer:
            return answer.status, _json(answer.read())
    except urllib.error.HTTPError as exc:
        return exc.code, _json(exc.read())
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise cloud.CloudError(f"TraKoRi could not be reached ({reason}).") from exc


def _bytes(url: str) -> bytes:
    request = urllib.request.Request(url, method="GET", headers={"User-Agent": "TraKoRi"})
    context = ssl.create_default_context()
    try:
        with urllib.request.urlopen(request, timeout=_FILE_TIMEOUT, context=context) as answer:
            return answer.read()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise cloud.CloudError(f"TraKoRi could not be reached ({reason}).") from exc


def _json(raw: bytes) -> dict:
    try:
        value = json.loads(raw.decode("utf-8") or "{}")
    except (UnicodeDecodeError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}
