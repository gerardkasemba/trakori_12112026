"""Field Tool entry point. PyInstaller builds this into TraKoRiField.exe."""
from __future__ import annotations

import multiprocessing
import sys
import traceback
from pathlib import Path
import os


def _record(text: str) -> None:
    folders = []
    if sys.platform == "darwin":
        folders.append(Path.home() / "Library" / "Logs")
    folders.append(Path(os.environ.get("TEMP") or os.environ.get("TMPDIR") or "."))
    for folder in folders:
        try:
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "trakori-field-error.txt").write_text(text, encoding="utf-8")
            return
        except OSError:
            continue


def _alert(text: str) -> None:
    if sys.platform != "darwin":
        return
    import subprocess

    safe = text.replace("\\", "\\\\").replace('"', '\\"')[:400]
    subprocess.run(
        ["osascript", "-e", f'display dialog "{safe}" buttons {{"OK"}} with title "TraKoRi Field"'],
        check=False,
    )


if __name__ == "__main__":
    multiprocessing.freeze_support()
    if "--field" not in sys.argv:
        sys.argv.append("--field")
    try:
        from trakori.__main__ import main
        main()
    except Exception:
        detail = traceback.format_exc()
        _record(detail)
        _alert("TraKoRi Field could not stay open. The details are in Library/Logs/trakori-field-error.txt.")
        raise
