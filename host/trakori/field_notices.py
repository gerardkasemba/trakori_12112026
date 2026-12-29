"""Field Tool update notices posted by the TraKoRi admin."""
from __future__ import annotations

import json
import logging
import ssl
import urllib.error
import urllib.request
from typing import Any

from . import cloud

log = logging.getLogger("trakori.field")
_TIMEOUT = 4


def field_notices() -> list[dict[str, str]]:
    """Active notices from TraKoRi Cloud. An unreachable site leaves the dashboard empty."""
    try:
        url = cloud.base_url() + "/api/field/notices"
    except Exception:
        return []
    request = urllib.request.Request(url, method="GET", headers={"Accept": "application/json"})
    context = ssl.create_default_context()
    try:
        with urllib.request.urlopen(request, timeout=_TIMEOUT, context=context) as answer:
            raw = answer.read()
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        log.info("Field notices were not loaded: %s", exc)
        return []
    try:
        payload = json.loads(raw.decode("utf-8") or "{}")
    except (UnicodeDecodeError, json.JSONDecodeError):
        return []
    rows = payload.get("notices") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return []
    notices: list[dict[str, str]] = []
    for row in rows[:20]:
        if not isinstance(row, dict):
            continue
        title = str(row.get("title") or "").strip()
        body = str(row.get("body") or "").strip()
        if not title or not body:
            continue
        notices.append({
            "id": str(row.get("id") or ""),
            "title": title[:120],
            "body": body[:2000],
            "created_at": str(row.get("created_at") or ""),
        })
    return notices
