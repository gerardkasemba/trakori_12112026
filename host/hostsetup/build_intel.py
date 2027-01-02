"""Build the Intel Mac wheels and Field Tool app.

PyPI no longer publishes Intel Mac wheels for every office package, so this
runs on an Intel Mac runner. The Apple Silicon signing job then combines them.
"""
from __future__ import annotations

import os
import platform
import re
import shutil
import struct
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

INTEL_WHEELS = ROOT / "build" / "intel-wheels"
INTEL_FIELD = ROOT / "build" / "intel-field"
FIELD_APP = ROOT / "dist" / "TraKoRi Field.app"


def run(command: list[str], **kwargs) -> None:
    subprocess.run(command, check=True, **kwargs)


def intel_env() -> dict[str, str]:
    env = os.environ.copy()
    env.setdefault("MACOSX_DEPLOYMENT_TARGET", "12.0")
    env.setdefault("OPENSSL_STATIC", "1")
    if not env.get("OPENSSL_DIR"):
        for prefix in ("/usr/local/opt/openssl@3", "/usr/local/opt/openssl", "/opt/homebrew/opt/openssl@3"):
            if Path(prefix).exists():
                env["OPENSSL_DIR"] = prefix
                break
    return env


def require_intel_mac() -> None:
    if sys.platform != "darwin" or platform.machine() != "x86_64":
        raise SystemExit("Intel Mac builds run on an Intel Mac.")
    if shutil.which("rustc") is None:
        raise SystemExit("Rust is required to build the Intel Mac packages.")


def _thin_minos(data: bytes) -> tuple[int, int] | None:
    if data[:4] == b"\xcf\xfa\xed\xfe":
        endian, header = "<", 32
    elif data[:4] == b"\xfe\xed\xfa\xcf":
        endian, header = ">", 32
    elif data[:4] == b"\xce\xfa\xed\xfe":
        endian, header = "<", 28
    elif data[:4] == b"\xfe\xed\xfa\xce":
        endian, header = ">", 28
    else:
        return None
    ncmds = struct.unpack(endian + "I", data[16:20])[0]
    offset = header
    found: tuple[int, int] | None = None
    for _ in range(ncmds):
        cmd, cmdsize = struct.unpack(endian + "II", data[offset:offset + 8])
        if cmd == 0x32:
            minos = struct.unpack(endian + "I", data[offset + 12:offset + 16])[0]
            found = (minos >> 16, (minos >> 8) & 0xFF)
        elif cmd == 0x24:
            version = struct.unpack(endian + "I", data[offset + 8:offset + 12])[0]
            found = (version >> 16, (version >> 8) & 0xFF)
        offset += cmdsize
    return found


def macho_minos(data: bytes) -> tuple[int, int] | None:
    if data[:4] in {b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca"}:
        endian = ">" if data[:4] == b"\xca\xfe\xba\xbe" else "<"
        nfat = struct.unpack(endian + "I", data[4:8])[0]
        highest: tuple[int, int] | None = None
        for index in range(nfat):
            start = 8 + index * 20
            _cputype, _cpusub, offset, size, _align = struct.unpack(endian + "IIIII", data[start:start + 20])
            version = _thin_minos(data[offset:offset + size])
            if version and (highest is None or version > highest):
                highest = version
        return highest
    return _thin_minos(data)


def wheel_minos(path: Path) -> tuple[int, int] | None:
    highest: tuple[int, int] | None = None
    with zipfile.ZipFile(path) as packed:
        for name in packed.namelist():
            if name.endswith((".so", ".dylib")):
                version = macho_minos(packed.read(name))
                if version and (highest is None or version > highest):
                    highest = version
    return highest


def platform_version(name: str) -> tuple[int, int] | None:
    match = re.search(r"macosx_(\d+)_(\d+)_", name)
    if not match:
        return None
    return int(match.group(1)), int(match.group(2))


def retag_intel_wheels() -> None:
    """Keep Intel wheels installable on macOS 12 when the binaries already support it."""
    for path in sorted(INTEL_WHEELS.glob("*x86_64*.whl")):
        tag = platform_version(path.name)
        if tag is None or tag <= (12, 0):
            continue
        minos = wheel_minos(path)
        if minos and minos > (12, 0):
            raise SystemExit(f"{path.name} needs macOS {minos[0]}.{minos[1]}.")
        run([
            sys.executable, "-m", "wheel", "tags",
            "--remove",
            "--platform-tag", "macosx_12_0_x86_64",
            str(path),
        ])
    leftover = [path.name for path in INTEL_WHEELS.glob("*.whl") if (platform_version(path.name) or (0, 0)) > (12, 0)]
    if leftover:
        raise SystemExit("Intel wheels still require a newer macOS: " + ", ".join(leftover))


def build_wheels() -> None:
    require_intel_mac()
    INTEL_WHEELS.mkdir(parents=True, exist_ok=True)
    run([
        sys.executable, "-m", "pip", "wheel",
        "-r", str(ROOT / "requirements-host.txt"),
        "-w", str(INTEL_WHEELS),
    ], env=intel_env())
    built = sorted(path.name for path in INTEL_WHEELS.glob("*.whl"))
    tag = f"cp{sys.version_info.major}{sys.version_info.minor}"
    if not any(name.startswith("cryptography-") and "x86_64" in name for name in built):
        raise SystemExit("The Intel cryptography wheel was not built.")
    if not any(name.startswith("zeroconf-") and tag in name and "x86_64" in name for name in built):
        raise SystemExit(f"The Intel zeroconf wheel for {tag} was not built.")
    retag_intel_wheels()
    print(INTEL_WHEELS, len(list(INTEL_WHEELS.glob("*.whl"))))


def build_field() -> None:
    require_intel_mac()
    from hostsetup.mac_bundle import prepare_field_icon

    icon = prepare_field_icon()
    env = intel_env()
    env["TRAKORI_MAC_ARCH"] = "x86_64"
    env["TRAKORI_MAC_ICON"] = str(icon)
    from hostsetup.nuitka_field_mac import build as build_field_mac, smoke
    build_field_mac("x86_64", icon)
    if not FIELD_APP.is_dir():
        raise SystemExit("The Intel Field Tool Mac app was not built.")
    smoke(FIELD_APP)
    if INTEL_FIELD.exists():
        shutil.rmtree(INTEL_FIELD)
    INTEL_FIELD.mkdir(parents=True)
    run(["ditto", str(FIELD_APP), str(INTEL_FIELD / "TraKoRi Field.app")])
    print(INTEL_FIELD / "TraKoRi Field.app")


def main() -> None:
    if len(sys.argv) != 2 or sys.argv[1] not in {"wheels", "field"}:
        raise SystemExit("Use: python hostsetup/build_intel.py wheels|field")
    if sys.argv[1] == "wheels":
        build_wheels()
    else:
        build_field()


if __name__ == "__main__":
    main()
