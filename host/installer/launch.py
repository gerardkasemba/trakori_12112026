"""Installed host entry point. PyInstaller builds this into TraKoRiEngine.exe."""
from __future__ import annotations

import multiprocessing
import os
import traceback
from pathlib import Path


def _record(text: str) -> None:
    folder = Path(os.environ.get("TEMP", "."))
    try:
        (folder / "trakori-engine-error.txt").write_text(text, encoding="utf-8")
    except OSError:
        pass


if __name__ == "__main__":
    multiprocessing.freeze_support()
    try:
        from trakori.__main__ import main
        main()
    except Exception:
        _record(traceback.format_exc())
        raise
