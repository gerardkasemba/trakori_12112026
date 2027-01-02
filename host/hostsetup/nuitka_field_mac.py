"""Compile the Mac Field Tool with Nuitka. Brand parsers stay out of the app."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIELD_APP = ROOT / "dist" / "TraKoRi Field.app"


def build(arch: str, icon: Path) -> None:
    out = ROOT / "build" / f"nuitka-field-{arch}"
    if out.exists():
        shutil.rmtree(out)
    command = [
        sys.executable, "-m", "nuitka",
        "--standalone",
        "--assume-yes-for-downloads",
        "--macos-create-app-bundle",
        f"--macos-app-icon={icon}",
        "--macos-app-name=TraKoRi Field",
        "--macos-signed-app-name=com.trakori.field",
        f"--macos-target-arch={arch}",
        "--include-package=trakori",
        "--include-package=printhub",
        "--nofollow-import-to=trakori.copierbook",
        "--nofollow-import-to=trakori.copiersmtp",
        "--nofollow-import-to=trakori.copiersync",
        "--nofollow-import-to=trakori.brandsvc",
        "--nofollow-import-to=trakori.fieldjobs",
        "--include-data-dir=trakori/templates=trakori/templates",
        "--include-data-dir=trakori/static=trakori/static",
        "--include-data-file=trakori/field_eula.txt=trakori/field_eula.txt",
        f"--output-dir={out}",
        "--output-filename=TraKoRiField",
        "installer/field_launch.py",
    ]
    env = os.environ.copy()
    subprocess.run(command, cwd=ROOT, env=env, check=True)
    built = out / "TraKoRi Field.app"
    if not built.is_dir():
        built = out / "field_launch.app"
    if not built.is_dir():
        raise SystemExit("Nuitka did not produce the Field Tool Mac app.")
    if FIELD_APP.exists():
        shutil.rmtree(FIELD_APP)
    shutil.copytree(built, FIELD_APP)
