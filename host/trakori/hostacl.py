"""Keep the TraKoRi data folder to Administrators and the account TraKoRi runs as."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

from .config import data_dir, is_windows, simulate


def account_name() -> str:
    domain = os.environ.get("USERDOMAIN") or ""
    user = os.environ.get("USERNAME") or ""
    if domain and user:
        return f"{domain}\\{user}"
    return user


def script_path() -> Path:
    return Path(__file__).resolve().parents[1] / "installer" / "lock_data.ps1"


def office_data() -> Path | None:
    """The real office folder. A test folder is left alone."""
    root = data_dir().resolve()
    expected = (Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "TraKoRi").resolve()
    if root != expected:
        return None
    return root


def ensure() -> bool:
    """Apply the folder lock when this process is already an administrator. Do not prompt."""
    if simulate() or not is_windows() or office_data() is None:
        return False
    from .driverstore import is_admin
    if not is_admin():
        return False
    if _already_locked(office_data()):
        return True
    return _run(prompt=False)


def _already_locked(root: Path) -> bool:
    """The service starts as an administrator. Do not walk the driver files again once the folder is closed."""
    try:
        done = subprocess.run(
            ["icacls", str(root)], capture_output=True, text=True, timeout=20,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    text = done.stdout or ""
    if "BUILTIN\\Users" in text or "Everyone:" in text:
        return False
    return "BUILTIN\\Administrators" in text and "NT AUTHORITY\\SYSTEM" in text


def _powershell() -> str:
    windir = Path(os.environ.get("WINDIR", r"C:\Windows"))
    native = windir / "Sysnative" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    if native.is_file():
        return str(native)
    return str(windir / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe")


def _run(prompt: bool) -> bool:
    root = office_data()
    script = script_path()
    if root is None or not script.is_file():
        return False
    account = account_name().replace("'", "''")
    quoted_root = str(root).replace("'", "''")
    quoted_script = str(script).replace("'", "''")
    wrapper = (
        f"$env:TRAKORI_DATA = '{quoted_root}'\r\n"
        f"$env:TRAKORI_ACCOUNT = '{account}'\r\n"
        f"& '{quoted_script}'\r\n"
    )
    body = wrapper
    if not prompt:
        done = subprocess.run(
            [_powershell(), "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", body],
            capture_output=True, text=True, timeout=300,
        )
        return done.returncode == 0
    from .driverstore import run_elevated
    ok, _message = run_elevated(
        body,
        cancelled="Windows asked for permission to lock the TraKoRi folder, and that was cancelled.",
        timeout_ms=300000,
    )
    return ok
