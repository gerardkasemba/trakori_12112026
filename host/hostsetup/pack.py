"""Build the Mac and Linux office download.

The Mac download shows the installers. The program and its packages stay
inside the Mac installer. The installer does not download packages while it runs.
"""
from __future__ import annotations

import io
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trakori.macconnect import _bom, _cpio_odc, _gzip, _xar  # noqa: E402

OUT = ROOT / "website" / "TraKoRi-Host.zip"
PKG_OUT = ROOT / "website" / "TraKoRi-Host.pkg"
LINUX_OUT = ROOT / "website" / "TraKoRi-Host.sh"
INSTALL_ROOT = "/Library/Application Support/TraKoRi"
APP_DIR = f"{INSTALL_ROOT}/Host"
DATA_DIR = f"{INSTALL_ROOT}/Data"
_WHEEL_PYTHONS = ("311", "312", "313", "314")
_WHEEL_PLATFORMS = ("macosx_11_0_arm64",)
INTEL_WHEELS = ROOT / "build" / "intel-wheels"


def _keep(path: Path) -> bool:
    if not path.is_file():
        return False
    if path.suffix == ".pyc" or "__pycache__" in path.parts:
        return False
    if path.name.startswith(".env"):
        return False
    return True


def application_files() -> list[tuple[str, bytes]]:
    found: list[tuple[str, bytes]] = []
    for folder in ("trakori", "printhub"):
        for path in (ROOT / folder).rglob("*"):
            if not _keep(path):
                continue
            found.append((path.relative_to(ROOT).as_posix(), path.read_bytes()))
    found.append(("requirements-host.txt", (ROOT / "requirements-host.txt").read_bytes()))
    launcher = ROOT / "installer" / "mac_launch"
    if launcher.is_file():
        found.append(("installer/mac_launch", launcher.read_bytes()))
    return found


def merge_intel_wheels(folder: Path, intel: Path | None = None) -> None:
    """Add the Intel wheels built on a Mac. PyPI no longer ships those native packages."""
    source = INTEL_WHEELS if intel is None else intel
    if not source.is_dir():
        return
    for path in sorted(source.glob("*.whl")):
        if "arm64" in path.name and "x86_64" not in path.name:
            raise SystemExit(f"{path.name} is not an Intel wheel.")
        (folder / path.name).write_bytes(path.read_bytes())


def _wheel_packages(names: list[str], arch: str) -> set[str]:
    found: set[str] = set()
    for name in names:
        if name.endswith(".whl") and arch in name:
            found.add(name.split("-", 1)[0].lower().replace("_", "-"))
    return found


def _intel_wheel_needs_newer_macos(name: str) -> bool:
    marker = "macosx_"
    if "x86_64" not in name or marker not in name:
        return False
    parts = name.split(marker, 1)[1].split("_")
    if len(parts) < 2 or not parts[0].isdigit() or not parts[1].isdigit():
        return False
    return (int(parts[0]), int(parts[1])) > (12, 0)


def require_mac_wheels(folder: Path, intel: bool = True) -> None:
    names = [path.name for path in folder.glob("*.whl")]
    missing: list[str] = []
    for version in _WHEEL_PYTHONS:
        if not any(name.startswith("zeroconf-") and f"cp{version}" in name and "arm64" in name for name in names):
            missing.append(f"zeroconf cp{version} arm64")
        if intel and not any(name.startswith("zeroconf-") and f"cp{version}" in name and "x86_64" in name for name in names):
            missing.append(f"zeroconf cp{version} x86_64")
    if not any(name.startswith("cryptography-") and "arm64" in name for name in names):
        missing.append("cryptography arm64")
    if intel and not any(name.startswith("cryptography-") and "x86_64" in name for name in names):
        missing.append("cryptography x86_64")
    if intel:
        missing.extend(sorted(_wheel_packages(names, "arm64") - _wheel_packages(names, "x86_64")))
        missing.extend(sorted(name for name in names if _intel_wheel_needs_newer_macos(name)))
    if missing:
        raise SystemExit("Mac wheels are missing: " + ", ".join(missing))


def mac_wheels(require_intel: bool = False) -> bytes:
    """macOS wheels for the office packages. The installer uses these and does not call the network."""
    with tempfile.TemporaryDirectory() as raw:
        folder = Path(raw)
        for version in _WHEEL_PYTHONS:
            for platform in _WHEEL_PLATFORMS:
                subprocess.run(
                    [
                        sys.executable, "-m", "pip", "download",
                        "-r", str(ROOT / "requirements-host.txt"),
                        "-d", str(folder),
                        "--only-binary=:all:",
                        "--python-version", version,
                        "--platform", platform,
                        "--implementation", "cp",
                    ],
                    check=True,
                    capture_output=True,
                    text=True,
                )
        merge_intel_wheels(folder)
        if require_intel or INTEL_WHEELS.is_dir():
            require_mac_wheels(folder, intel=True)
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz", format=tarfile.GNU_FORMAT) as archive:
            for path in sorted(folder.iterdir()):
                if path.is_file():
                    archive.add(path, arcname=path.name)
        return buf.getvalue()


def application_archive() -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", format=tarfile.GNU_FORMAT) as archive:
        for name, data in application_files():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o755 if name == "installer/mac_launch" else 0o644
            archive.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def _host_pkg(archive: bytes, wheels: bytes, python_arm: bytes = b"", python_intel: bytes = b"") -> bytes:
    """An installer whose payload is the program, its packages, and its own Python."""
    payload = _gzip(_cpio_odc([
        ("./Host.tgz", archive, 0o100644),
        ("./Wheels.tgz", wheels, 0o100644),
        ("./Python-arm64.tgz", python_arm, 0o100644),
        ("./Python-x86_64.tgz", python_intel, 0o100644),
    ]))
    post = _postinstall().encode("utf-8")
    scripts = _gzip(_cpio_odc([("./postinstall", post, 0o100755)]))
    chain = [
        (".", 0o040755, 0, 0),
        ("Host.tgz", 0o100644, len(archive), 1),
        ("Wheels.tgz", 0o100644, len(wheels), 2),
        ("Python-arm64.tgz", 0o100644, len(python_arm), 3),
        ("Python-x86_64.tgz", 0o100644, len(python_intel), 4),
    ]
    packed = len(archive) + len(wheels) + len(python_arm) + len(python_intel)
    info = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<pkg-info format-version="2" identifier="com.trakori.host" version="1.0" '
        f'install-location="{INSTALL_ROOT}" auth="root">\n'
        f'  <payload installKBytes="{max(1, (packed + 1023) // 1024)}" numberOfFiles="{len(chain)}"/>\n'
        "  <scripts><postinstall file=\"./postinstall\"/></scripts>\n"
        "</pkg-info>\n"
    ).encode("utf-8")
    return _xar([
        ("PackageInfo", info),
        ("Bom", _bom(chain)),
        ("Payload", payload),
        ("Scripts", scripts),
    ])


def _postinstall() -> str:
    return f"""#!/bin/bash
set -euo pipefail
export PATH="/usr/bin:/bin:/usr/sbin:/sbin"
umask 022
ROOT={_sh(INSTALL_ROOT)}
APP={_sh(APP_DIR)}
DATA={_sh(DATA_DIR)}
PLIST="/Library/LaunchDaemons/com.trakori.host.plist"
cleanup() {{
  rm -rf "$ROOT/Wheels"
  rm -f "$ROOT/Host.tgz" "$ROOT/Wheels.tgz" "$ROOT/Python-arm64.tgz" "$ROOT/Python-x86_64.tgz"
}}
trap cleanup EXIT
launchctl bootout system "$PLIST" 2>/dev/null || true
# uname -m reports x86_64 when the installer script is running under Rosetta.
hw_arm64="$(/usr/sbin/sysctl -in hw.optional.arm64 2>/dev/null || true)"
translated="$(/usr/sbin/sysctl -in sysctl.proc_translated 2>/dev/null || true)"
machine="$(uname -m)"
if [[ "$hw_arm64" == "1" || "$translated" == "1" || "$machine" == "arm64" ]]; then
  NATIVE=arm64
elif [[ "$machine" == "x86_64" ]]; then
  NATIVE=x86_64
else
  osascript -e 'display dialog "This TraKoRi installer needs a 64-bit Intel Mac or an Apple Silicon Mac." buttons {{"OK"}} with title "TraKoRi"' || true
  exit 1
fi
if [[ "$translated" == "1" || "$machine" != "$NATIVE" ]]; then
  exec /usr/bin/arch -"$NATIVE" /bin/bash "$0" "$@"
fi
mkdir -p "$APP" "$DATA" "$ROOT/Wheels"
tar -xzf "$ROOT/Host.tgz" -C "$APP"
tar -xzf "$ROOT/Wheels.tgz" -C "$ROOT/Wheels"
if [[ ! -f "$ROOT/Python-$NATIVE.tgz" ]]; then
  osascript -e 'display dialog "TraKoRi could not finish installing on this Mac." buttons {{"OK"}} with title "TraKoRi"' || true
  exit 1
fi
rm -rf "$APP/runtime"
mkdir -p "$APP/runtime"
tar -xzf "$ROOT/Python-$NATIVE.tgz" -C "$APP/runtime" --strip-components 1
PYTHON="$APP/runtime/bin/python3"
if [[ ! -x "$PYTHON" ]] || ! /usr/bin/arch -"$NATIVE" "$PYTHON" -c 'import platform, sys, tkinter, venv; raise SystemExit(0 if platform.machine() == "'"$NATIVE"'" and sys.version_info[:2] == (3, 12) else 1)'; then
  osascript -e 'display dialog "TraKoRi could not finish installing on this Mac." buttons {{"OK"}} with title "TraKoRi"' || true
  exit 1
fi
/usr/bin/arch -"$NATIVE" "$PYTHON" -m venv "$APP/.venv"
"$APP/.venv/bin/python" -m pip install --disable-pip-version-check --no-cache-dir --no-index --find-links "$ROOT/Wheels" -r "$APP/requirements-host.txt"
"$APP/.venv/bin/python" -c 'import cryptography, fastapi, zeroconf, tkinter'
chown -R root:wheel "$APP"
chmod -R go-w "$APP"
chown -R root:wheel "$DATA"
chmod 700 "$DATA"
cat > "$PLIST" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.trakori.host</string>
  <key>WorkingDirectory</key><string>{APP_DIR}</string>
  <key>ProgramArguments</key>
  <array>
    <string>{APP_DIR}/.venv/bin/python</string>
    <string>-m</string>
    <string>trakori</string>
  </array>
  <key>EnvironmentVariables</key>
  <dict>
    <key>TRAKORI_DATA_DIR</key><string>{DATA_DIR}</string>
    <key>TRAKORI_NO_WINDOW</key><string>1</string>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
</dict></plist>
EOF
chown root:wheel "$PLIST"
chmod 644 "$PLIST"
launchctl bootstrap system "$PLIST" 2>/dev/null || launchctl load -w "$PLIST"
BUNDLE="/Applications/TraKoRi.app"
rm -rf "$BUNDLE"
mkdir -p "$BUNDLE/Contents/MacOS" "$BUNDLE/Contents/Resources"
if [[ -f "$APP/trakori/static/trakori.icns" ]]; then
  cp "$APP/trakori/static/trakori.icns" "$BUNDLE/Contents/Resources/TraKoRi.icns"
fi
if [[ -f "$APP/installer/mac_launch" ]]; then
  cp "$APP/installer/mac_launch" "$BUNDLE/Contents/MacOS/TraKoRi"
else
  cat > "$BUNDLE/Contents/MacOS/TraKoRi" <<'LAUNCH'
#!/bin/bash
unset TRAKORI_DATA_DIR
cd "/Library/Application Support/TraKoRi/Host"
exec ./.venv/bin/python -m trakori --window
LAUNCH
fi
chmod 755 "$BUNDLE/Contents/MacOS/TraKoRi"
cat > "$BUNDLE/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>TraKoRi</string>
  <key>CFBundleDisplayName</key><string>TraKoRi</string>
  <key>CFBundleIdentifier</key><string>com.trakori.host.window</string>
  <key>CFBundleVersion</key><string>1.0.0</string>
  <key>CFBundleShortVersionString</key><string>1.0.0</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleExecutable</key><string>TraKoRi</string>
  <key>CFBundleIconFile</key><string>TraKoRi</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>NSHighResolutionCapable</key><true/>
</dict></plist>
PLIST
chown -R root:wheel "$BUNDLE"
chmod -R go-w "$BUNDLE"
AGENT="/Library/LaunchAgents/com.trakori.host.window.plist"
launchctl bootout "gui/$(stat -f %u /dev/console 2>/dev/null || echo 0)" "$AGENT" 2>/dev/null || true
cat > "$AGENT" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.trakori.host.window</string>
  <key>WorkingDirectory</key><string>{APP_DIR}</string>
  <key>ProgramArguments</key>
  <array>
    <string>/Applications/TraKoRi.app/Contents/MacOS/TraKoRi</string>
  </array>
  <key>RunAtLoad</key><true/>
  <key>LimitLoadToSessionType</key><string>Aqua</string>
</dict></plist>
EOF
chown root:wheel "$AGENT"
chmod 644 "$AGENT"
uid=$(stat -f %u /dev/console 2>/dev/null || true)
if [[ -n "$uid" && "$uid" != "0" ]]; then
  if ! launchctl bootstrap "gui/$uid" "$AGENT" 2>/dev/null; then
    launchctl asuser "$uid" /usr/bin/open "/Applications/TraKoRi.app" 2>/dev/null || true
  fi
fi
osascript -e 'display dialog "TraKoRi is installed. Open TraKoRi from Applications, or open http://localhost:8080" buttons {{"OK"}} with title "TraKoRi"' || true
"""


def _sh(value: str) -> str:
    return "'" + value.replace("'", "'\\''") + "'"


def _linux_installer(archive: bytes) -> bytes:
    import base64
    script = """#!/bin/bash
set -euo pipefail
if [[ "$(uname)" == "Darwin" ]]; then
  echo "On a Mac, open TraKoRi-Host.pkg."
  exit 1
fi
if [[ "$(id -u)" -ne 0 ]]; then
  echo "Run with sudo: sudo bash TraKoRi-Host.sh"
  exit 1
fi
if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 is not installed. Install it, then run TraKoRi again."
  exit 1
fi
APP=/opt/trakori
mkdir -p "$APP"
sed -n '/^TRAKORI_PAYLOAD_BELOW$/,$p' "$0" | tail -n +2 | base64 -d | tar -xzf - -C "$APP"
find "$APP" -type f -name '*.py' -exec chmod a-w {} +
python3 -m venv "$APP/.venv"
"$APP/.venv/bin/python" -m pip install --upgrade pip
"$APP/.venv/bin/python" -m pip install -r "$APP/requirements-host.txt"
install -d /etc/systemd/system
cat > /etc/systemd/system/trakori.service <<'EOF'
[Unit]
Description=TraKoRi office host
After=network.target

[Service]
WorkingDirectory=/opt/trakori
Environment=TRAKORI_DATA_DIR=/var/lib/trakori
Environment=TRAKORI_NO_WINDOW=1
ExecStart=/opt/trakori/.venv/bin/python -m trakori
Restart=on-failure

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable --now trakori.service
echo "TraKoRi is installed. On this computer open http://localhost:8080"
exit 0
TRAKORI_PAYLOAD_BELOW
"""
    return script.replace("\r\n", "\n").encode("utf-8") + base64.b64encode(archive) + b"\n"


def mac_pkg() -> bytes:
    from hostsetup.mac_python import cached_office_python

    python = cached_office_python()
    return _host_pkg(application_archive(), mac_wheels(), python["arm64"], python["x86_64"])


def zip_bytes(pkg: bytes | None = None, linux: bytes | None = None) -> bytes:
    """The Mac and Linux download. Opening it shows the installers."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("TraKoRi-Host.pkg", pkg if pkg is not None else mac_pkg())
        info = zipfile.ZipInfo("TraKoRi-Host.sh")
        info.external_attr = 0o100755 << 16
        archive.writestr(info, linux if linux is not None else _linux_installer(application_archive()))
    return buf.getvalue()


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    pkg = mac_pkg()
    linux = _linux_installer(application_archive())
    PKG_OUT.write_bytes(pkg)
    OUT.write_bytes(zip_bytes(pkg, linux))
    LINUX_OUT.write_bytes(linux)
    print(PKG_OUT, PKG_OUT.stat().st_size)
    print(OUT, OUT.stat().st_size)
    print(LINUX_OUT, LINUX_OUT.stat().st_size)


if __name__ == "__main__":
    main()
