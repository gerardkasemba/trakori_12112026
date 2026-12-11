"""Run a console program without flashing a command window.

A desktop click has no console of its own. Windows otherwise opens one for
PowerShell, sc.exe, and arp.exe, then closes it as soon as the command ends.
"""
from __future__ import annotations

import subprocess
import sys
from typing import Any


def run(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[Any]:
    if sys.platform == "win32":
        kwargs["creationflags"] = int(kwargs.get("creationflags", 0)) | subprocess.CREATE_NO_WINDOW
        if "startupinfo" not in kwargs:
            info = subprocess.STARTUPINFO()
            info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            info.wShowWindow = subprocess.SW_HIDE
            kwargs["startupinfo"] = info
    return subprocess.run(args, **kwargs)
