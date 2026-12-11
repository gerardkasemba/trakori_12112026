"""
Software updates the technician starts from Settings.

TrakoRi itself is fetched from an https address (a small JSON list) or from a
.tar.gz the technician uploads. The web app only downloads and checks the file.
A root helper on the Pi, started by systemd when that file appears, runs the
installer. Printers and settings live outside the app directory, so they stay.

Raspberry Pi OS updates are the same idea: the page asks, and the helper runs
apt. The preview on a computer can look up a TrakoRi update. It cannot update
a Pi that is not there.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import tarfile
import time
import urllib.request
from pathlib import Path
from typing import Any

from .config import VERSION

MAX_DOWNLOAD = 80 * 1024 * 1024
MAX_EXTRACTED = 200 * 1024 * 1024
MAX_FILES = 2000
_HELPER = Path("/usr/local/sbin/trakori-apply-update")
_SYSTEM_HELPER = Path("/usr/local/sbin/trakori-system-update")


def parse_version(value: str) -> tuple[int, ...]:
    text = value.strip()
    if text[:1].lower() == "v":
        text = text[1:]
    parts = text.split(".")
    if not parts or any(not part.isdigit() for part in parts):
        raise ValueError("A version looks like 0.2.0.")
    return tuple(int(part) for part in parts)


def is_newer(remote: str, local: str = VERSION) -> bool:
    return parse_version(remote) > parse_version(local)


def update_url(hub: Any) -> str:
    saved = hub.db.get_setting("update_url")
    if saved is not None:
        return saved.strip()
    return os.environ.get("PRINTHUB_UPDATE_URL", "").strip()


def helper_installed() -> bool:
    return _HELPER.is_file() and _SYSTEM_HELPER.is_file()


def _https_opener() -> urllib.request.OpenerDirector:
    class _HttpsOnly(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req: urllib.request.Request, fp: Any, code: int, msg: str,
                             headers: Any, newurl: str) -> urllib.request.Request | None:
            if not newurl.lower().startswith("https://"):
                raise ValueError("The update address must stay on https.")
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    return urllib.request.build_opener(_HttpsOnly)


def _read_https(url: str, timeout: float = 20) -> bytes:
    if not url.lower().startswith("https://"):
        raise ValueError("The update address must start with https://.")
    req = urllib.request.Request(url, headers={"User-Agent": f"TrakoRi/{VERSION}"})
    try:
        with _https_opener().open(req, timeout=timeout) as response:
            final = response.geturl()
            if not str(final).lower().startswith("https://"):
                raise ValueError("The update address must stay on https.")
            chunks: list[bytes] = []
            total = 0
            while True:
                block = response.read(64 * 1024)
                if not block:
                    break
                total += len(block)
                if total > MAX_DOWNLOAD:
                    raise ValueError("The update file is larger than this hub accepts.")
                chunks.append(block)
    except ValueError:
        raise
    except Exception as e:
        raise ValueError("Could not reach the update address. Check the internet connection and the address.") from e
    return b"".join(chunks)


def parse_manifest(raw: bytes) -> dict[str, str]:
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise ValueError("The update list is not a readable file.") from e
    if not isinstance(data, dict):
        raise ValueError("The update list is not a readable file.")
    version = str(data.get("version") or "").strip()
    url = str(data.get("url") or "").strip()
    sha = str(data.get("sha256") or "").strip().lower()
    notes = str(data.get("notes") or "").strip()[:500]
    parse_version(version)
    if not url.lower().startswith("https://"):
        raise ValueError("The update file must be downloaded over https.")
    if len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha):
        raise ValueError("The update list is missing the file's checksum.")
    return {"version": version, "url": url, "sha256": sha, "notes": notes}


def cached_offer(hub: Any) -> dict[str, str] | None:
    raw = hub.db.get_setting("update_available")
    if not raw:
        return None
    try:
        offer = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(offer, dict) or not offer.get("version"):
        return None
    return offer


def check_software(hub: Any) -> dict[str, str]:
    """Look up the update list. Printing does not wait on this."""
    url = update_url(hub)
    hub.db.set_setting("update_checked", str(time.time()))
    if not url:
        hub.db.set_setting("update_available", None)
        hub.db.set_setting("update_error", None)
        return {"state": "unconfigured"}
    try:
        manifest = parse_manifest(_read_https(url))
    except ValueError as e:
        hub.db.set_setting("update_error", str(e))
        raise
    hub.db.set_setting("update_error", None)
    if is_newer(manifest["version"]):
        previous = cached_offer(hub)
        hub.db.set_setting("update_available", json.dumps(manifest))
        if not previous or previous.get("version") != manifest["version"]:
            hub.db.log("update", f"TrakoRi {manifest['version']} is available.")
        return {"state": "available", **manifest}
    hub.db.set_setting("update_available", None)
    return {"state": "current", "version": manifest["version"]}


def _updates_dir(hub: Any) -> Path:
    folder = Path(hub.config.data_dir) / "updates"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def download_verified(url: str, expected: str) -> bytes:
    data = _read_https(url, timeout=120)
    if _sha256(data) != expected.lower():
        raise ValueError("The downloaded file does not match its checksum. It was not installed.")
    return data


def _safe_name(name: str) -> bool:
    if not name or name.startswith(("/", "\\")):
        return False
    return ".." not in Path(name).parts


def package_has_installer(data: bytes) -> bool:
    """True when the archive contains install.sh at the top or one folder down."""
    try:
        tf = tarfile.open(fileobj=io.BytesIO(data), mode="r:gz")
    except tarfile.TarError as e:
        raise ValueError("That file is not a .tar.gz update.") from e
    found = False
    total = 0
    files = 0
    try:
        for member in tf.getmembers():
            if not _safe_name(member.name):
                raise ValueError("The update file contains an unsafe path.")
            files += 1
            total += max(member.size, 0)
            if files > MAX_FILES or total > MAX_EXTRACTED:
                raise ValueError("The update file is too large.")
            parts = Path(member.name).parts
            if member.isfile() and parts[-1] == "install.sh" and len(parts) <= 2:
                found = True
    finally:
        tf.close()
    if not found:
        raise ValueError("The update file does not contain the TrakoRi installer.")
    return True


def _write_request(folder: Path, name: str, payload: str) -> None:
    target = folder / name
    temporary = folder / f".{name}.tmp"
    temporary.write_text(payload, encoding="utf-8")
    os.replace(temporary, target)


def stage_bytes(hub: Any, data: bytes, version: str, sha: str, message: str) -> None:
    package_has_installer(data)
    folder = _updates_dir(hub)
    package = folder / "package.tar.gz"
    temporary = folder / ".package.tar.gz.tmp"
    temporary.write_bytes(data)
    os.replace(temporary, package)
    _write_request(folder, "software.request", json.dumps({"version": version, "sha256": sha}))
    (folder / "status.json").write_text(json.dumps({"state": "ready", "message": message}), encoding="utf-8")
    hub.db.log("update", message)


def stage_from_offer(hub: Any) -> str:
    offer = cached_offer(hub)
    if not offer:
        raise ValueError("There is no TrakoRi update waiting. Check again.")
    data = download_verified(offer["url"], offer["sha256"])
    stage_bytes(hub, data, offer["version"], offer["sha256"],
                f"TrakoRi {offer['version']} is ready to install.")
    return offer["version"]


def stage_upload(hub: Any, filename: str, data: bytes) -> None:
    lower = (filename or "").lower()
    if not (lower.endswith(".tar.gz") or lower.endswith(".tgz")):
        raise ValueError("Upload the update as a .tar.gz file.")
    if len(data) > MAX_DOWNLOAD:
        raise ValueError("The update file is larger than this hub accepts.")
    stage_bytes(hub, data, "uploaded", _sha256(data), "The uploaded update is ready to install.")


def apply_notice(hub: Any) -> str:
    """What to tell the technician after a package has been staged."""
    if helper_installed() and not hub.config.simulate:
        return "Installing the update. This page will stop for a minute, then come back on the new version. Printers stay."
    if hub.config.simulate:
        return "The update is saved. On the Pi, Settings installs it and TrakoRi restarts. This preview stays as it is."
    return "The update is saved. Run the installer once on the Pi. After that, this page installs updates by itself."


def read_status(hub: Any) -> dict[str, str]:
    path = Path(hub.config.data_dir) / "updates" / "status.json"
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {"state": str(data.get("state") or ""), "message": str(data.get("message") or "")}


def request_system(hub: Any, action: str) -> None:
    if action not in ("check", "upgrade"):
        raise ValueError("Choose check or install.")
    if not helper_installed():
        if hub.config.simulate:
            raise ValueError("Pi updates run on the hub. This preview can check for a TrakoRi update, or you can upload the file.")
        raise ValueError("Run the installer once on the Pi. After that, this page can check and install Pi updates.")
    _write_request(_updates_dir(hub), "system.request", action + "\n")


def read_system(hub: Any) -> dict[str, Any] | None:
    path = Path(hub.config.data_dir) / "updates" / "system.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    packages = data.get("packages") if isinstance(data.get("packages"), list) else []
    return {
        "checked": data.get("checked") or 0,
        "count": int(data.get("count") or 0),
        "packages": [str(item) for item in packages[:8]],
        "error": str(data.get("error") or ""),
    }
