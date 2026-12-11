"""Windows starts this file. It runs the engine from this folder, not an old setup exe."""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))
for name in ("TRAKORI_SIMULATE", "TRAKORI_NO_HEAL", "TRAKORI_NO_IPP", "TRAKORI_DATA_DIR"):
    os.environ.pop(name, None)
os.environ["TRAKORI_NO_WINDOW"] = "1"
os.environ.setdefault("TRAKORI_PORT", "8080")

from trakori.winservice import run  # noqa: E402

raise SystemExit(run())
