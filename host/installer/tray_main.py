"""The taskbar window. It does not run the site and it does not stop the service."""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))
for name in ("TRAKORI_SIMULATE", "TRAKORI_NO_WINDOW", "TRAKORI_NO_HEAL", "TRAKORI_NO_IPP", "TRAKORI_DATA_DIR"):
    os.environ.pop(name, None)
os.environ.setdefault("TRAKORI_PORT", "8080")

from trakori.__main__ import _url  # noqa: E402
from trakori.window import agent_window  # noqa: E402

agent_window(_url(), tray=True)
