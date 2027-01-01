"""Prepare the Mac app icon and the office launcher.

The signed Mac build runs this on a Mac. The office installer then places
TraKoRi.app in Applications with the TraKoRi icon.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PNG = ROOT / "trakori" / "static" / "trakori-mac.png"
ICNS = ROOT / "trakori" / "static" / "trakori.icns"
LAUNCHER = ROOT / "installer" / "mac_launch"
LAUNCHER_SRC = ROOT / "installer" / "mac_launch.c"
OFFICE_APP = ROOT / "dist" / "TraKoRi.app"


def run(command: list[str]) -> None:
    subprocess.run(command, check=True)


def ensure_icns() -> Path:
    if sys.platform != "darwin":
        raise SystemExit("The Mac icon is built on macOS.")
    if not PNG.is_file():
        raise SystemExit("The TraKoRi Mac icon image is missing.")
    if ICNS.is_file() and ICNS.stat().st_mtime >= PNG.stat().st_mtime:
        return ICNS
    iconset = ROOT / "build" / "TraKoRi.iconset"
    if iconset.exists():
        shutil.rmtree(iconset)
    iconset.mkdir(parents=True)
    for size, name in (
        (16, "icon_16x16.png"),
        (32, "diana.k@example.org"),
        (32, "icon_32x32.png"),
        (64, "ivan.p@example.net"),
        (128, "icon_128x128.png"),
        (256, "wendy.h@example.net"),
        (256, "icon_256x256.png"),
        (512, "wendy.h@example.net"),
        (512, "icon_512x512.png"),
        (1024, "walt.e@example.net"),
    ):
        run(["sips", "-z", str(size), str(size), str(PNG), "--out", str(iconset / name)])
    run(["iconutil", "-c", "icns", str(iconset), "-o", str(ICNS)])
    if not ICNS.is_file():
        raise SystemExit("The TraKoRi Mac icon was not built.")
    return ICNS


def ensure_launcher() -> Path:
    if sys.platform != "darwin":
        raise SystemExit("The Mac launcher is built on macOS.")
    if not LAUNCHER_SRC.is_file():
        raise SystemExit("The Mac launcher source is missing.")
    build = ROOT / "build"
    build.mkdir(parents=True, exist_ok=True)
    arm = build / "mac_launch_arm64"
    intel = build / "mac_launch_x86_64"
    target = os.environ.get("MACOSX_DEPLOYMENT_TARGET", "12.0")
    run(["clang", "-arch", "arm64", f"-mmacosx-version-min={target}", "-O2", "-o", str(arm), str(LAUNCHER_SRC)])
    run(["clang", "-arch", "x86_64", f"-mmacosx-version-min={target}", "-O2", "-o", str(intel), str(LAUNCHER_SRC)])
    run(["lipo", "-create", str(arm), str(intel), "-output", str(LAUNCHER)])
    LAUNCHER.chmod(0o755)
    arches = subprocess.run(["lipo", "-archs", str(LAUNCHER)], check=True, capture_output=True, text=True).stdout
    if "arm64" not in arches or "x86_64" not in arches:
        raise SystemExit("The Mac launcher is not universal.")
    return LAUNCHER


def prepare_office_bundle() -> None:
    ensure_icns()
    ensure_launcher()


def prepare_office_app() -> Path:
    """Build TraKoRi.app on the Mac so the installer can copy a signed app."""
    if sys.platform != "darwin":
        raise SystemExit("The Mac office app is built on macOS.")
    ensure_icns()
    if not LAUNCHER.is_file():
        raise SystemExit("The Mac launcher is missing.")
    if OFFICE_APP.exists():
        shutil.rmtree(OFFICE_APP)
    macos = OFFICE_APP / "Contents" / "MacOS"
    resources = OFFICE_APP / "Contents" / "Resources"
    macos.mkdir(parents=True)
    resources.mkdir(parents=True)
    shutil.copy2(ICNS, resources / "TraKoRi.icns")
    shutil.copy2(LAUNCHER, macos / "TraKoRi")
    (macos / "TraKoRi").chmod(0o755)
    (OFFICE_APP / "Contents" / "Info.plist").write_text(
        """<?xml version="1.0" encoding="UTF-8"?>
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
""",
        encoding="utf-8",
    )
    return OFFICE_APP


def prepare_field_icon() -> Path:
    return ensure_icns()
