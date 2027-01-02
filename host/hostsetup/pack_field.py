"""Build the Mac and Linux Field Tool download.

The technician unzips it and opens the launcher. The first launch makes a
local environment, then the browser opens on this computer.
"""
from __future__ import annotations

import io
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hostsetup.pack import application_files  # noqa: E402

_SERVER_ONLY = {
    "trakori/copierbook.py",
    "trakori/copiersmtp.py",
    "trakori/copiersync.py",
    "trakori/brandsvc.py",
    "trakori/fieldjobs.py",
}


def field_files() -> list[tuple[str, bytes]]:
    """Field Tool files. Brand parsers stay off the download."""
    return [(name, data) for name, data in application_files() if name not in _SERVER_ONLY]

OUT = ROOT / "website" / "TraKoRi-Field.zip"


def _launcher(kind: str) -> str:
    return """#!/bin/bash
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
APP="$HERE/app"
if [[ ! -x "$APP/.venv/bin/python" ]]; then
  if ! command -v python3 >/dev/null 2>&1; then
    echo "Python 3 is required. Install it, then open TraKoRi Field Tool again."
    exit 1
  fi
  python3 -m venv "$APP/.venv"
  "$APP/.venv/bin/python" -m pip install --disable-pip-version-check -r "$APP/requirements-host.txt"
fi
cd "$APP"
exec "$APP/.venv/bin/python" -m trakori --field
"""


def zip_bytes() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in field_files():
            archive.writestr(f"TraKoRi Field/app/{name}", data)
        mac = zipfile.ZipInfo("TraKoRi Field/TraKoRi-Field.command")
        mac.external_attr = 0o100755 << 16
        archive.writestr(mac, _launcher("mac").replace("\r\n", "\n"))
        linux = zipfile.ZipInfo("TraKoRi Field/TraKoRi-Field.sh")
        linux.external_attr = 0o100755 << 16
        archive.writestr(linux, _launcher("linux").replace("\r\n", "\n"))
        archive.writestr(
            "TraKoRi Field/Read me.txt",
            "TraKoRi Field Tool\n\n"
            "On a Mac, open TraKoRi Field.app. If that app is not in this folder, open TraKoRi-Field.command.\n"
            "On Linux, run bash TraKoRi-Field.sh.\n"
            "The tool opens in a browser on this computer.\n"
            "Read the agreement and accept it before you connect to a copier.\n"
            "A pull or push needs internet and a Field Tool key.\n",
        )
        eula = ROOT / "installer" / "FIELD-EULA.txt"
        if eula.is_file():
            archive.writestr("TraKoRi Field/FIELD-EULA.txt", eula.read_text(encoding="utf-8"))
    return buf.getvalue()


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_bytes(zip_bytes())
    print(OUT, OUT.stat().st_size)


if __name__ == "__main__":
    main()
