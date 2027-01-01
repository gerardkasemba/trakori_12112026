"""Build the Intel Mac wheels and Field Tool app.

PyPI no longer publishes Intel Mac wheels for every office package, so this
runs on an Intel Mac runner. The Apple Silicon signing job then combines them.
"""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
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
    print(INTEL_WHEELS, len(built))


def build_field() -> None:
    require_intel_mac()
    env = intel_env()
    env["TRAKORI_MAC_ARCH"] = "x86_64"
    run([sys.executable, "-m", "PyInstaller", "--noconfirm", "TraKoRiFieldMac.spec"], cwd=ROOT, env=env)
    if not FIELD_APP.is_dir():
        raise SystemExit("The Intel Field Tool Mac app was not built.")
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
