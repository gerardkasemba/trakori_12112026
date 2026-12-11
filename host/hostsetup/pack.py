"""Build website/TraKoRi-Host.zip for macOS and Linux offices."""
from __future__ import annotations

import stat
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "website" / "TraKoRi-Host.zip"
SKIP = {"__pycache__", ".pyc"}


def _keep(path: Path) -> bool:
    return path.suffix != ".pyc" and "__pycache__" not in path.parts


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(OUT, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for folder in ("trakori", "printhub"):
            for path in (ROOT / folder).rglob("*"):
                if not path.is_file() or not _keep(path):
                    continue
                archive.write(path, Path("TraKoRi-Host") / path.relative_to(ROOT))
        archive.write(ROOT / "requirements-host.txt", "TraKoRi-Host/requirements-host.txt")
        script = (ROOT / "hostsetup" / "TraKoRi-Host.command").read_bytes().replace(b"\r\n", b"\n")
        for name in ("TraKoRi-Host.command", "TraKoRi-Host.sh"):
            info = zipfile.ZipInfo(f"TraKoRi-Host/{name}")
            info.external_attr = (stat.S_IFREG | 0o755) << 16
            archive.writestr(info, script)
    print(OUT, OUT.stat().st_size)


if __name__ == "__main__":
    main()
