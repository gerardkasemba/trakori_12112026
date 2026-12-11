"""Scan drop folder, SMB share, and the files employees open from the inbox."""
from __future__ import annotations

import re
import secrets
import socket
import string
from pathlib import Path

from .config import data_dir, is_windows, simulate
from .db import DB


def scans_root() -> Path:
    root = data_dir() / "Scans"
    root.mkdir(parents=True, exist_ok=True)
    return root


def folder_name(full_name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", (full_name or "").strip()).strip("_")
    return (cleaned or "Scan")[:80]


def unique_folder(db: DB, full_name: str) -> str:
    base = folder_name(full_name)
    name = base
    number = 2
    while db.contact_by_folder(name):
        name = f"{base}_{number}"
        number += 1
    return name


def ensure_person_folder(folder: str) -> Path:
    path = _person_path(folder)
    path.mkdir(parents=True, exist_ok=True)
    return path


SCAN_SUFFIXES = {".pdf", ".tif", ".tiff", ".jpg", ".jpeg"}


def unc_path(folder: str, host: str, share: str = "Scans") -> str:
    return f"\\\\{host}\\{share}\\{folder}"


def _person_path(folder: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_]{0,80}", folder or ""):
        raise ValueError("That scan folder is not valid.")
    root = scans_root().resolve()
    path = (root / folder).resolve()
    if path.parent != root:
        raise ValueError("That scan folder is not valid.")
    return path


def list_scans(folder: str) -> list[dict[str, object]]:
    try:
        person = _person_path(folder)
    except ValueError:
        return []
    if not person.is_dir():
        return []
    files = []
    for path in person.iterdir():
        if not path.is_file() or path.suffix.lower() not in SCAN_SUFFIXES:
            continue
        stat = path.stat()
        files.append({
            "name": path.name,
            "size": stat.st_size,
            "modified": int(stat.st_mtime),
        })
    files.sort(key=lambda item: int(item["modified"]), reverse=True)
    return files


def resolve_scan(folder: str, filename: str) -> Path:
    if not filename or "/" in filename or "\\" in filename or filename.startswith("."):
        raise ValueError("That file is not a scan.")
    if Path(filename).suffix.lower() not in SCAN_SUFFIXES:
        raise ValueError("That file is not a scan.")
    root = _person_path(folder)
    path = (root / filename).resolve()
    if root not in path.parents or not path.is_file():
        raise ValueError("That scan is not in the inbox.")
    return path


def resolve_pdf(folder: str, filename: str) -> Path:
    return resolve_scan(folder, filename)


def thumbnail(folder: str, filename: str) -> bytes | None:
    """First page of a scan, when PyMuPDF is installed."""
    try:
        import fitz
    except ImportError:
        return None
    path = resolve_scan(folder, filename)
    document = fitz.open(path)
    try:
        if document.page_count < 1:
            return None
        page = document[0]
        rect = page.rect
        scale = min(300 / max(rect.width, 1), 300 / max(rect.height, 1), 2)
        pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
        return pix.tobytes("jpeg")
    finally:
        document.close()


def _generated_secret(length: int = 16) -> str:
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))


def account_password(db: DB) -> str:
    saved = db.setting("scan_account_password")
    if saved:
        return saved
    generated = _generated_secret(24)
    db.set_setting("scan_account_password", generated)
    return generated


def _password(db: DB) -> str:
    return account_password(db)


def account_name(db: DB) -> str:
    raw = (db.setting("scan_username") or "trakori_scan").strip()
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,20}", raw):
        return "trakori_scan"
    return raw


def share_name(db: DB) -> str:
    raw = (db.setting("scan_share") or "Scans").strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,40}", raw):
        return "Scans"
    return raw


def scan_host(db: DB, fallback: str) -> str:
    raw = (db.setting("scan_host") or "").strip()
    if raw and re.fullmatch(r"[A-Za-z0-9._-]{1,80}", raw):
        return raw
    return fallback


def inbound_password(db: DB) -> str:
    saved = db.setting("scan_smtp_password")
    if saved:
        return saved
    generated = _generated_secret(16)
    db.set_setting("scan_smtp_password", generated)
    return generated


def save_scan_setup(db: DB, host: str, share: str, username: str, password: str) -> None:
    host = (host or "").strip()
    share = (share or "").strip()
    username = (username or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", host):
        raise ValueError("The scan host can use letters, numbers, dots, and hyphens.")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,40}", share):
        raise ValueError("The share name can use letters, numbers, dots, and hyphens.")
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,20}", username):
        raise ValueError("The scan username must start with a letter and stay short.")
    if password:
        if len(password) < 8 or any(ch in password for ch in "\r\n\x00"):
            raise ValueError("Use a scan password of at least 8 characters, with no line breaks.")
        db.set_setting("scan_account_password", password)
    db.set_setting("scan_host", host)
    db.set_setting("scan_share", share)
    db.set_setting("scan_username", username)


def _share_present(name: str) -> bool:
    try:
        _run_elevated_script(
            "if (-not (Get-SmbShare -Name $env:TRAKORI_SCAN_SHARE -ErrorAction SilentlyContinue)) { exit 2 }",
            {"TRAKORI_SCAN_SHARE": name},
        )
    except Exception:
        return False
    return True


def _run_elevated_script(script: str, extra_env: dict[str, str]) -> None:
    """Run PowerShell with secrets in the environment, not on the command line."""
    import os
    import subprocess

    from .hidden import run as hidden_run
    from .spooler import SpoolerError

    env = os.environ.copy()
    env.update(extra_env)
    try:
        done = hidden_run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", "-"],
            input=script, capture_output=True, text=True, timeout=90, env=env,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise SpoolerError(str(exc)) from exc
    if done.returncode != 0:
        detail = (done.stderr or done.stdout or "").strip()
        raise SpoolerError(detail or f"PowerShell failed ({done.returncode})")


def provision_share(db: DB) -> str:
    """Create the scan share. On Windows, keep the copier account password in sync."""
    root = scans_root()
    if simulate() or not is_windows():
        db.set_setting("scan_share_error", "")
        return f"Scans are kept in {root}"
    from .config import db_path
    from .spooler import SpoolerError
    if not _is_admin() and _share_present(share_name(db)):
        db.set_setting("scan_share_error", "")
        return _ready_message(db)
    password = account_password(db)
    if any(ch in password for ch in "\r\n\x00"):
        text = "The scan password contains a character Windows cannot use. Choose another password."
        db.set_setting("scan_share_error", text)
        return text
    import os
    owner = os.environ.get("USERNAME") or ""
    script = r"""
$ErrorActionPreference = 'Stop'
$pw = $env:TRAKORI_SCAN_PW
$name = $env:TRAKORI_SCAN_USER
$share = $env:TRAKORI_SCAN_SHARE
$owner = $env:TRAKORI_SCAN_OWNER
$path = $env:TRAKORI_SCAN_PATH
$db = $env:TRAKORI_CONFIG_DB
$secure = ConvertTo-SecureString -String $pw -AsPlainText -Force
if (-not (Get-LocalUser -Name $name -ErrorAction SilentlyContinue)) {
  New-LocalUser -Name $name -Password $secure -PasswordNeverExpires -UserMayNotChangePassword -AccountNeverExpires | Out-Null
} else {
  Set-LocalUser -Name $name -Password $secure -PasswordNeverExpires $true
}
$usersGroup = (Get-LocalGroup -SID 'S-1-5-32-545').Name
Remove-LocalGroupMember -Group $usersGroup -Member $name -ErrorAction SilentlyContinue
icacls $path /inheritance:d | Out-Null
icacls $path /grant '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' "${name}:(OI)(CI)M" | Out-Null
if ($owner) { icacls $path /grant "${owner}:(OI)(CI)M" | Out-Null }
icacls $path /remove:g '*S-1-5-32-545' | Out-Null
if (-not (Get-SmbShare -Name $share -ErrorAction SilentlyContinue)) {
  if ($owner) {
    New-SmbShare -Name $share -Path $path -FullAccess 'SYSTEM','Administrators' -ChangeAccess $name,$owner | Out-Null
  } else {
    New-SmbShare -Name $share -Path $path -FullAccess 'SYSTEM','Administrators' -ChangeAccess $name | Out-Null
  }
} else {
  Grant-SmbShareAccess -Name $share -AccountName $name -AccessRight Change -Force | Out-Null
  if ($owner) { Grant-SmbShareAccess -Name $share -AccountName $owner -AccessRight Change -Force | Out-Null }
  Revoke-SmbShareAccess -Name $share -AccountName 'Everyone' -Force -ErrorAction SilentlyContinue | Out-Null
  Revoke-SmbShareAccess -Name $share -AccountName 'Users' -Force -ErrorAction SilentlyContinue | Out-Null
}
if ($db -and (Test-Path -LiteralPath $db)) {
  icacls $db /inheritance:d | Out-Null
  icacls $db /grant '*S-1-5-18:F' '*S-1-5-32-544:F' | Out-Null
  if ($owner) { icacls $db /grant "${owner}:M" | Out-Null }
  icacls $db /remove:g '*S-1-5-32-545' | Out-Null
}
netsh advfirewall firewall delete rule name="TraKoRi Scan SMTP" | Out-Null
netsh advfirewall firewall add rule name="TraKoRi Scan SMTP" dir=in action=allow protocol=TCP localport=2525 profile=private | Out-Null
"""
    try:
        _run_elevated_script(script, {
            "TRAKORI_SCAN_PW": password,
            "TRAKORI_SCAN_USER": account_name(db),
            "TRAKORI_SCAN_SHARE": share_name(db),
            "TRAKORI_SCAN_OWNER": owner,
            "TRAKORI_SCAN_PATH": str(root),
            "TRAKORI_CONFIG_DB": str(db_path()),
        })
    except SpoolerError as exc:
        text = str(exc)
        if "denied" in text.lower() or "administrator" in text.lower():
            text = "Copiers cannot save scans to this PC yet. Choose Allow copiers to save scans, then choose Yes on the Windows prompt."
        db.set_setting("scan_share_error", text)
        return text
    db.set_setting("scan_share_error", "")
    return _ready_message(db)


def _ready_message(db: DB) -> str:
    root = scans_root()
    try:
        from printhub.netinfo import local_ip
        fallback = local_ip() or socket.gethostname()
    except Exception:
        fallback = socket.gethostname()
    host = scan_host(db, fallback)
    return (
        f"Scans are saved on this PC in {root}. "
        f"A copier uses \\\\{host}\\{share_name(db)} with username {account_name(db)}. "
        "The password is on this page."
    )


def allow_copiers(db: DB) -> str:
    """Create the Scans share. Windows shows its own Yes prompt when this app is not allowed to yet."""
    if simulate() or not is_windows():
        db.set_setting("scan_share_error", "")
        return provision_share(db)
    if _is_admin():
        return provision_share(db)
    code = _elevate_share_setup()
    if code == 1223:
        return "The Windows prompt was closed. Choose Allow copiers to save scans, then Yes."
    error = db.setting("scan_share_error") or ""
    if error:
        return error
    if code != 0:
        return "Windows did not finish sharing the Scans folder. Choose Allow copiers to save scans and try again."
    return _ready_message(db)


def _is_admin() -> bool:
    import ctypes
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except OSError:
        return False


def _share_command() -> tuple[str, str, str]:
    import sys
    root = str(Path(__file__).resolve().parents[1])
    exe = Path(sys.executable)
    if exe.name.lower() == "python.exe":
        quiet = exe.with_name("pythonw.exe")
        if quiet.is_file():
            exe = quiet
    if getattr(sys, "frozen", False):
        return str(exe), "--share-scans", root
    return str(exe), "-m trakori.shareonce", root


def _elevate_share_setup() -> int:
    """Ask Windows for permission and wait until that setup finishes. 1223 means the person chose No."""
    import ctypes
    from ctypes import wintypes

    class ShellExecuteInfo(ctypes.Structure):
        _fields_ = (
            ("cbSize", wintypes.DWORD),
            ("fMask", ctypes.c_ulong),
            ("hwnd", wintypes.HWND),
            ("lpVerb", wintypes.LPCWSTR),
            ("lpFile", wintypes.LPCWSTR),
            ("lpParameters", wintypes.LPCWSTR),
            ("lpDirectory", wintypes.LPCWSTR),
            ("nShow", ctypes.c_int),
            ("hInstApp", wintypes.HINSTANCE),
            ("lpIDList", ctypes.c_void_p),
            ("lpClass", wintypes.LPCWSTR),
            ("hkeyClass", wintypes.HKEY),
            ("dwHotKey", wintypes.DWORD),
            ("hMonitor", wintypes.HANDLE),
            ("hProcess", wintypes.HANDLE),
        )

    exe, args, workdir = _share_command()
    info = ShellExecuteInfo()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x00000040  # SEE_MASK_NOCLOSEPROCESS
    info.lpVerb = "runas"
    info.lpFile = exe
    info.lpParameters = args
    info.lpDirectory = workdir
    info.nShow = 0
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    if not shell32.ShellExecuteExW(ctypes.byref(info)):
        error = ctypes.get_last_error()
        return 1223 if error in (0, 1223) else error or 1
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    try:
        waited = kernel32.WaitForSingleObject(info.hProcess, 300000)
        if waited != 0:
            return 1
        code = wintypes.DWORD()
        kernel32.GetExitCodeProcess(info.hProcess, ctypes.byref(code))
        return int(code.value)
    finally:
        kernel32.CloseHandle(info.hProcess)


def note_new_files(db: DB) -> None:
    """Record PDFs that arrived in a person folder since the last look."""
    seen = set((db.setting("scan_seen") or "").split("|"))
    fresh: list[str] = []
    for person in db.contacts():
        folder = str(person["smb_folder_name"])
        for item in list_scans(folder):
            key = f"{folder}/{item['name']}"
            fresh.append(key)
            if key in seen:
                continue
            db.add_scan_log(
                printer_id="",
                recipient_name=str(person["full_name"]),
                delivery_method="SMB",
                file_path=str(scans_root() / folder / str(item["name"])),
                file_size_bytes=int(item["size"]),
                status="SUCCESS",
            )
    db.set_setting("scan_seen", "|".join(fresh))
