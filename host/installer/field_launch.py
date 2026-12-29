"""Field Tool entry point. PyInstaller builds this into TraKoRiField.exe."""
from __future__ import annotations

import multiprocessing
import sys
import traceback
from pathlib import Path
import os


def _record(text: str) -> None:
    folder = Path(os.environ.get("TEMP", "."))
    try:
        (folder / "trakori-field-error.txt").write_text(text, encoding="utf-8")
    except OSError:
        pass


if __name__ == "__main__":
    multiprocessing.freeze_support()
    if "--field" not in sys.argv:
        sys.argv.append("--field")
    try:
        from trakori.__main__ import main
        main()
    except Exception:
        _record(traceback.format_exc())
        raise
