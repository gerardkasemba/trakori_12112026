"""Compile the Mac Field Tool with Nuitka. Brand parsers stay out of the app."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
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
        # The Mac window needs the Tcl and Tk script files inside the app.
        "--enable-plugin=tk-inter",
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


def smoke(app: Path, port: int = 8097) -> None:
    """Open the built app and load its page. A build that cannot stay open does not ship."""
    failure = Path.home() / "Library" / "Logs" / "trakori-field-error.txt"
    failure.unlink(missing_ok=True)
    with tempfile.TemporaryDirectory() as data:
        env = os.environ.copy()
        env.pop("TRAKORI_NO_WINDOW", None)
        env["TRAKORI_FIELD_PORT"] = str(port)
        env["TRAKORI_DATA_DIR"] = data
        process = subprocess.Popen([str(app / "Contents" / "MacOS" / "TraKoRiField")], env=env)
        try:
            deadline = time.monotonic() + 90
            while not _page_answers(port):
                _still_open(process, failure)
                if time.monotonic() > deadline:
                    raise SystemExit("The Field Tool Mac app opened, but its page did not answer.")
                time.sleep(1)
            # The window opens after the page. Give it time to fail, then look again.
            time.sleep(15)
            _still_open(process, failure)
            if not _page_answers(port):
                raise SystemExit("The Field Tool Mac page stopped answering after the window opened.")
        finally:
            process.terminate()
            try:
                process.wait(10)
            except subprocess.TimeoutExpired:
                process.kill()
    print(f"{app.name} stayed open and its page answered.", flush=True)


def _still_open(process: subprocess.Popen, failure: Path) -> None:
    if failure.is_file():
        raise SystemExit("The Field Tool Mac app failed:\n" + failure.read_text(encoding="utf-8"))
    if process.poll() is not None:
        raise SystemExit(f"The Field Tool Mac app closed with code {process.returncode}.")


def _page_answers(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as answer:
            return answer.status == 200 and b"TraKoRi" in answer.read()
    except OSError:
        return False
