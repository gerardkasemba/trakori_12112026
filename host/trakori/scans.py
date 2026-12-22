"""Scan drop folder, SMB share, and the files employees open from the inbox."""
from __future__ import annotations

import re
import secrets
import socket
import string
import time
from datetime import datetime, timezone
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
    if not simulate() and not is_windows():
        from . import macoffice
        macoffice.own_scan_tree(scans_root())
    return path


def folder_label(name: str) -> str:
    """A folder name taken from a person's display name."""
    cleaned = re.sub(r'[<>:"/\\|?*]', " ", name or "")
    cleaned = " ".join(cleaned.split()).strip(" .")
    return cleaned[:80]


def _ps_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _office_computer(host: str) -> str:
    computer = " ".join((host or "").split())
    if not computer or any(char in computer for char in '\\/"\''):
        raise ValueError("Choose a user on the network, or type a name.")
    return computer


def _drive_letter(value: str) -> str:
    letter = (value or "").strip().rstrip(":\\").upper()
    if len(letter) != 1 or not letter.isalpha():
        raise ValueError("Choose the drive on that computer.")
    return letter


def _office_powershell(script: str, timeout: int):
    """Run one office script as the person signed in here. The service account cannot open other PCs."""
    import subprocess
    args = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script]
    from .computers import _run_as_signed_in
    done = _run_as_signed_in(args, timeout)
    if done is None:
        done = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False)
    return done


def _office_error(done, fallback: str) -> str:
    lines = [line.strip() for line in f"{done.stderr}\n{done.stdout}".splitlines() if line.strip()]
    message = lines[-1] if lines else fallback
    if message.lower().startswith("at ") or message.upper().startswith("ERR\t"):
        message = message.split("\t", 1)[-1] if "\t" in message else fallback
    return message[:240]


def drives_on(host: str) -> list[dict[str, str]]:
    """Fixed drives on that computer, such as C: and D:."""
    computer = _office_computer(host)
    if simulate():
        return [{"letter": "C", "label": "Local Disk"}, {"letter": "D", "label": "Data"}]
    if not is_windows():
        from . import macoffice
        return macoffice.drives_on(computer)
    script = """
$pc = @PC@
$ErrorActionPreference = 'Stop'
try {
  $disks = Get-CimInstance -ClassName Win32_LogicalDisk -ComputerName $pc -Filter "DriveType=3"
  foreach ($disk in $disks) {
    $letter = [string]$disk.DeviceID
    if ($letter.Length -ge 1) { $letter = $letter.Substring(0, 1) }
    Write-Output ($letter + "`t" + [string]$disk.VolumeName)
  }
} catch {
  Write-Output ("ERR`t" + $_.Exception.Message)
  exit 1
}
""".replace("@PC@", _ps_literal(computer))
    import subprocess
    try:
        done = _office_powershell(script, 20)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError("The drives on that computer could not be listed.") from exc
    if done.returncode != 0:
        raise ValueError(_office_error(done, "The drives on that computer could not be listed."))
    rows = []
    for line in (done.stdout or "").splitlines():
        letter, _, label = line.strip().partition("\t")
        letter = letter[:1].upper()
        if len(letter) != 1 or not letter.isalpha():
            continue
        rows.append({"letter": letter, "label": label.strip() or "Local Disk"})
    return rows


def test_share(host: str, path: str, username: str, password: str) -> str:
    """Open that folder with the sign-in the copier will use, then drop the connection."""
    from .copiersync import normalize_share
    share_host, share_path = normalize_share(host, path)
    account = (username or "").strip()
    if not account:
        raise ValueError("Enter the user name for that computer.")
    if not password:
        raise ValueError("Enter the password for that computer.")
    if simulate():
        return f"Connected to \\\\{share_host}\\{share_path} as {account}."
    if not is_windows():
        from . import macoffice
        try:
            return macoffice.test_share(share_host, share_path, account, password)
        except macoffice.MacOfficeError as exc:
            raise ValueError(str(exc) or "That folder could not be opened.") from exc
    return _test_share_windows(share_host, share_path, account, password)


def _test_share_windows(host: str, path: str, username: str, password: str) -> str:
    if _is_this_computer(host):
        return _test_local_share(host, path, username, password)
    parts = [part for part in path.split("\\") if part]
    share = f"\\\\{host}\\{parts[0]}"
    target = share if len(parts) == 1 else share + "\\" + "\\".join(parts[1:])
    accounts = _share_accounts(username, host)
    if not accounts:
        raise ValueError("Type that computer's name. An address alone cannot sign in to its account.")
    code = _share_probe(share, target, accounts, password)
    if code == 0:
        return f"Connected to \\\\{host}\\{path} as {username}."
    if code in (2, 3):
        raise ValueError("The sign-in worked, but that folder was not found.")
    raise ValueError(_share_problem(code))


def _is_this_computer(host: str) -> bool:
    """True when the folder is on the office PC. Windows rejects that sign-in over the network."""
    return (host or "").strip().rstrip(".").lower() in _local_names()


def _local_names() -> set[str]:
    names = {"localhost", "127.0.0.1", "::1"}
    full = socket.gethostname()
    names.add(full.lower())
    names.add(full.split(".")[0].lower())
    try:
        _label, _aliases, ips = socket.gethostbyname_ex(full)
        names.update(ip.lower() for ip in ips)
    except OSError:
        pass
    return names


def _test_local_share(host: str, path: str, username: str, password: str) -> str:
    """Check a share on this PC, and the password, without a network sign-in to itself."""
    parts = [part for part in path.split("\\") if part]
    root = _local_share_path(parts[0])
    folder = root
    for part in parts[1:]:
        if part in {".", ".."}:
            raise ValueError("That folder could not be opened.")
        folder = folder / part
    code = _open_local_folder(folder, parts[0], username, password)
    if code == 0:
        return f"Connected to \\\\{host}\\{path} as {username}."
    if code in (2, 3):
        raise ValueError("The sign-in worked, but that folder was not found.")
    if code == 5:
        raise ValueError("That user cannot open that folder.")
    if code in (1907, 1330):
        raise ValueError("Windows wants that account to set a new password before it can open a folder. Clear User must change password at next logon, then test again.")
    if code in (86, 1326, 1327, 1331):
        raise ValueError("That user name or password was not accepted.")
    raise ValueError(_share_problem(code))


def _local_share_path(name: str):
    """The folder on this PC behind that share name."""
    import ctypes
    from ctypes import wintypes
    from pathlib import Path

    class ShareInfo(ctypes.Structure):
        _fields_ = [
            ("shi2_netname", wintypes.LPWSTR),
            ("shi2_type", wintypes.DWORD),
            ("shi2_remark", wintypes.LPWSTR),
            ("shi2_permissions", wintypes.DWORD),
            ("shi2_max_uses", wintypes.DWORD),
            ("shi2_current_uses", wintypes.DWORD),
            ("shi2_path", wintypes.LPWSTR),
            ("shi2_passwd", wintypes.LPWSTR),
        ]

    net = ctypes.WinDLL("netapi32", use_last_error=True)
    net.NetShareGetInfo.argtypes = [
        wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p),
    ]
    net.NetShareGetInfo.restype = wintypes.DWORD
    net.NetApiBufferFree.argtypes = [ctypes.c_void_p]
    buf = ctypes.c_void_p()
    status = int(net.NetShareGetInfo(None, name, 2, ctypes.byref(buf)))
    if status != 0 or not buf:
        raise ValueError("That share is not on this PC. The first part of the path is the share name, such as Scans.")
    try:
        info = ctypes.cast(buf, ctypes.POINTER(ShareInfo)).contents
        if int(info.shi2_type) & 0xFF == 1 or not info.shi2_path:
            raise ValueError("That share is not a folder.")
        return Path(info.shi2_path)
    finally:
        net.NetApiBufferFree(buf)


def _local_logon(username: str, password: str) -> int:
    """0 when this PC accepts the account. The password is not kept."""
    last = 1326
    for domain, user, kind in _logon_forms(username):
        token, code = _logon_token(domain, user, password, kind)
        if token is not None:
            _close_handle(token)
            return 0
        last = code
    return last


def _open_local_folder(folder, share: str, username: str, password: str) -> int:
    """0 when that account may read the folder. The password is not kept."""
    last = 1326
    for domain, _user, kind in _logon_forms(username):
        token, code = _logon_token(domain, _user, password, kind)
        if token is None:
            last = code
            continue
        try:
            allowed = _folder_allowed(str(folder), token)
            if allowed != 0:
                return allowed
            return _share_allowed(share, token)
        finally:
            _close_handle(token)
    return last


def _logon_token(domain: str, username: str, password: str, kind: int):
    import ctypes
    from ctypes import wintypes
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    adv.LogonUserW.argtypes = [
        wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR,
        wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE),
    ]
    adv.LogonUserW.restype = wintypes.BOOL
    token = wintypes.HANDLE()
    domain_arg = domain if domain else None
    if adv.LogonUserW(username, domain_arg, password, kind, 3, ctypes.byref(token)):
        return token, 0
    return None, int(ctypes.get_last_error() or 1326)


def _close_handle(handle) -> None:
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    kernel.CloseHandle(handle)


def _folder_allowed(path: str, token) -> int:
    """0 when that sign-in may read the folder. 5 when the folder refuses that account."""
    import ctypes
    from ctypes import wintypes
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    adv.GetNamedSecurityInfoW.argtypes = [
        wintypes.LPCWSTR, ctypes.c_int, wintypes.DWORD,
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    adv.GetNamedSecurityInfoW.restype = wintypes.DWORD
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    sd = ctypes.c_void_p()
    status = int(adv.GetNamedSecurityInfoW(path, 1, 0x7, None, None, None, None, ctypes.byref(sd)))
    if status != 0 or not sd:
        return status or 2
    try:
        return _descriptor_allows(sd, token)
    finally:
        kernel.LocalFree(sd)


def _share_allowed(name: str, token) -> int:
    """0 when the share lets that account in. A share with no list lets everyone in."""
    import ctypes
    from ctypes import wintypes

    class ShareInfo(ctypes.Structure):
        _fields_ = [
            ("shi502_netname", wintypes.LPWSTR),
            ("shi502_type", wintypes.DWORD),
            ("shi502_remark", wintypes.LPWSTR),
            ("shi502_permissions", wintypes.DWORD),
            ("shi502_max_uses", wintypes.DWORD),
            ("shi502_current_uses", wintypes.DWORD),
            ("shi502_path", wintypes.LPWSTR),
            ("shi502_passwd", wintypes.LPWSTR),
            ("shi502_reserved", wintypes.DWORD),
            ("shi502_security_descriptor", ctypes.c_void_p),
        ]

    net = ctypes.WinDLL("netapi32", use_last_error=True)
    net.NetShareGetInfo.argtypes = [
        wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p),
    ]
    net.NetShareGetInfo.restype = wintypes.DWORD
    net.NetApiBufferFree.argtypes = [ctypes.c_void_p]
    buf = ctypes.c_void_p()
    status = int(net.NetShareGetInfo(None, name, 502, ctypes.byref(buf)))
    if status != 0 or not buf:
        return 0
    try:
        info = ctypes.cast(buf, ctypes.POINTER(ShareInfo)).contents
        if not info.shi502_security_descriptor:
            return 0
        return _descriptor_allows(info.shi502_security_descriptor, token)
    finally:
        net.NetApiBufferFree(buf)


def _descriptor_allows(sd, token) -> int:
    import ctypes
    from ctypes import wintypes
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)

    class Mapping(ctypes.Structure):
        _fields_ = [
            ("GenericRead", wintypes.DWORD),
            ("GenericWrite", wintypes.DWORD),
            ("GenericExecute", wintypes.DWORD),
            ("GenericAll", wintypes.DWORD),
        ]

    class Luid(ctypes.Structure):
        _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]

    class LuidAttr(ctypes.Structure):
        _fields_ = [("Luid", Luid), ("Attributes", wintypes.DWORD)]

    class PrivSet(ctypes.Structure):
        _fields_ = [
            ("PrivilegeCount", wintypes.DWORD),
            ("Control", wintypes.DWORD),
            ("Privileges", LuidAttr * 8),
        ]

    adv.DuplicateToken.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.POINTER(wintypes.HANDLE)]
    adv.DuplicateToken.restype = wintypes.BOOL
    adv.AccessCheck.argtypes = [
        ctypes.c_void_p, wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(Mapping),
        ctypes.POINTER(PrivSet), ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.BOOL),
    ]
    adv.AccessCheck.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    imp = wintypes.HANDLE()
    if not adv.DuplicateToken(token, 2, ctypes.byref(imp)):
        return int(ctypes.get_last_error() or 5)
    try:
        mapping = Mapping(0x120089, 0x120116, 0x1200A0, 0x1F01FF)
        priv = PrivSet()
        size = wintypes.DWORD(ctypes.sizeof(priv))
        granted = wintypes.DWORD()
        allowed = wintypes.BOOL()
        if not adv.AccessCheck(
            sd, imp, 0x120089, ctypes.byref(mapping), ctypes.byref(priv),
            ctypes.byref(size), ctypes.byref(granted), ctypes.byref(allowed),
        ):
            return int(ctypes.get_last_error() or 5)
        return 0 if allowed.value else 5
    finally:
        kernel.CloseHandle(imp)


def _logon_forms(username: str) -> list[tuple[str, str, int]]:
    account = username.strip()
    forms: list[tuple[str, str, int]] = []
    if "@" in account and "\\" not in account:
        forms.append(("", account, 3))
        return forms
    if "\\" in account:
        domain, _, user = account.partition("\\")
        forms.append((domain, user, 3))
        forms.append((domain, user, 2))
        return forms
    computer = socket.gethostname().split(".")[0]
    forms.append((computer, account, 3))
    forms.append((".", account, 3))
    forms.append((computer, account, 2))
    return forms


def _share_accounts(username: str, host: str) -> list[str]:
    """Account forms for that computer. A bare name is that computer's account, not this PC's."""
    account = username.strip()
    if "@" in account and "\\" not in account:
        return ["@" + account]
    if "\\" in account:
        return [account]
    computer = _netbios_name(host)
    accounts: list[str] = []
    seen: set[str] = set()

    def add(domain: str) -> None:
        label = domain.strip().split(".")[0]
        if not label:
            return
        key = label.upper()
        if key in seen:
            return
        seen.add(key)
        accounts.append(f"{label}\\{account}")

    add(computer)
    add(_joined_domain())
    if not _is_ip(host):
        add(host)
    accounts.append(account)
    return accounts


def _is_ip(host: str) -> bool:
    import ipaddress
    try:
        ipaddress.ip_address((host or "").strip())
    except ValueError:
        return False
    return True


def _netbios_name(host: str) -> str:
    label = (host or "").strip()
    if not label:
        return ""
    if _is_ip(label):
        try:
            found = socket.gethostbyaddr(label)[0]
        except OSError:
            return ""
        if not found or _is_ip(found):
            return ""
        return found.split(".")[0]
    return label.split(".")[0]


def _joined_domain() -> str:
    """The office domain, when this PC is joined to one. A workgroup returns nothing."""
    import ctypes
    from ctypes import wintypes
    try:
        net = ctypes.WinDLL("netapi32", use_last_error=True)
    except OSError:
        return ""
    net.NetGetJoinInformation.argtypes = [
        wintypes.LPCWSTR, ctypes.POINTER(wintypes.LPWSTR), ctypes.POINTER(wintypes.DWORD),
    ]
    net.NetGetJoinInformation.restype = wintypes.DWORD
    net.NetApiBufferFree.argtypes = [ctypes.c_void_p]
    name = wintypes.LPWSTR()
    status = wintypes.DWORD()
    if net.NetGetJoinInformation(None, ctypes.byref(name), ctypes.byref(status)) != 0:
        return ""
    try:
        if int(status.value) != 3:
            return ""
        return str(name.value or "").split(".")[0]
    finally:
        if name:
            net.NetApiBufferFree(name)


_SHARE_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$utf8 = New-Object System.Text.UTF8Encoding $false
$reader = New-Object System.IO.StreamReader ([Console]::OpenStandardInput()), $utf8
$password = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($reader.ReadLine()))
$share = $reader.ReadLine()
$target = $reader.ReadLine()
$accounts = New-Object System.Collections.Generic.List[string]
while (($line = $reader.ReadLine()) -ne $null) { if ($line) { [void]$accounts.Add($line) } }
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class TrakoriShare {
  [DllImport("kernel32.dll", SetLastError=true, CharSet=CharSet.Unicode)]
  static extern uint GetFileAttributes(string path);
  [DllImport("mpr.dll", CharSet=CharSet.Unicode)]
  static extern int WNetAddConnection2(ref NETRESOURCE nr, string password, string user, int flags);
  [DllImport("mpr.dll", CharSet=CharSet.Unicode)]
  static extern int WNetCancelConnection2(string name, int flags, bool force);
  [StructLayout(LayoutKind.Sequential, CharSet=CharSet.Unicode)]
  struct NETRESOURCE {
    public int dwScope; public int dwType; public int dwDisplayType; public int dwUsage;
    public string lpLocalName; public string lpRemoteName; public string lpComment; public string lpProvider;
  }
  static int Folder(string path) {
    uint attrs = GetFileAttributes(path);
    if (attrs != 0xFFFFFFFF && (attrs & 16) != 0) return 0;
    int err = Marshal.GetLastWin32Error();
    return err == 0 ? 2 : err;
  }
  public static int Try(string domain, string user, string password, string share, string target) {
    NETRESOURCE nr = new NETRESOURCE();
    nr.dwType = 1;
    nr.lpRemoteName = share;
    string qualified = string.IsNullOrEmpty(domain) ? user : domain + "\\" + user;
    int added = WNetAddConnection2(ref nr, password, qualified, 4);
    if (added == 0) {
      int opened = Folder(target);
      WNetCancelConnection2(share, 0, true);
      return opened;
    }
    return added;
  }
}
'@
$last = 1326
foreach ($account in $accounts) {
  $domain = ''
  $user = $account
  if ($account.StartsWith('@')) { $user = $account.Substring(1); $domain = '' }
  elseif ($account.Contains('\')) {
    $split = $account.Split('\', 2)
    $domain = $split[0]
    $user = $split[1]
  }
  $last = [TrakoriShare]::Try($domain, $user, $password, $share, $target)
  if ($last -eq 0 -or $last -eq 2 -or $last -eq 3 -or $last -eq 5 -or $last -eq 1219) { break }
}
if ($last -eq 0) { Write-Output 'OK' } else { Write-Output ("ERR " + $last) }
"""


def _share_probe(share: str, target: str, accounts: list[str], password: str) -> int:
    """Ask Windows, as the person signed in here, whether that account can open the folder."""
    import base64
    import subprocess
    secret = base64.b64encode(password.encode("utf-8")).decode("ascii")
    payload = secret + "\n" + share + "\n" + target + "\n" + "\n".join(accounts) + "\n"
    encoded = base64.b64encode(_SHARE_SCRIPT.encode("utf-16le")).decode("ascii")
    windir = __import__("os").environ.get("SystemRoot", r"C:\Windows")
    program = str(__import__("pathlib").Path(windir) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe")
    args = [program, "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded]
    try:
        done = _launch_signed_in(args, payload.encode("utf-8"), 25)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError("That computer did not answer.") from exc
    if done is None:
        raise ValueError("That folder could not be opened.")
    text = done.stdout if isinstance(done.stdout, str) else (done.stdout or b"").decode("utf-8", "replace")
    line = next((item.strip() for item in text.splitlines() if item.strip()), "")
    if line == "OK":
        return 0
    if line.startswith("ERR "):
        number = line.split(" ", 2)[1]
        if number.isdigit():
            return int(number)
    if getattr(done, "returncode", 0) not in (0, None) and not line:
        raise ValueError("That computer did not answer.")
    raise ValueError("That folder could not be opened.")


def _launch_signed_in(args: list[str], payload: bytes, timeout: int):
    import subprocess
    from .computers import _run_as_signed_in
    done = _run_as_signed_in(args, timeout, payload)
    if done is not None:
        return done
    return subprocess.run(args, input=payload, capture_output=True, timeout=timeout, check=False)


def _share_problem(code: int) -> str:
    if code in (1907, 1330):
        return "Windows wants that account to set a new password before it can open a folder. Clear User must change password at next logon, then test again."
    if code == 1909:
        return "That account is locked. Wait a few minutes, then test again."
    if code in (86, 1326, 1327, 1331):
        return "That user name or password was not accepted. The first part of the path is the share name, such as Scans."
    if code in (53, 67, 1203, 1231, 2250):
        return "That computer or folder could not be found."
    if code in (64, 59):
        return "That computer did not answer."
    if code == 5:
        return "That user cannot open that folder."
    if code == 1219:
        return "This PC is already connected to that computer with a different sign-in."
    if code == 1222:
        return "This PC is not on the network."
    return "That folder could not be opened."


def place_desktop_folder(host: str, username: str, folder_name: str, drive: str, password: str = "") -> None:
    """Create the folder on that drive and a shortcut on that user's desktop.

    The folder is also shared so the copier can open it. The Windows account signed
    in on this PC has to be an administrator on that computer. A test run does not
    touch another PC.
    """
    if simulate():
        return
    if not is_windows():
        from . import macoffice
        computer = _office_computer(host)
        account = (username or "").split("\\")[-1].strip()
        folder = folder_label(folder_name)
        letter = _drive_letter(drive)
        if not account or not folder:
            raise ValueError("Choose the user before creating the folder.")
        if not password:
            raise ValueError("Enter the administrator password for that PC.")
        try:
            macoffice.create_drive_folder(computer, letter, account, username, password, folder)
        except macoffice.MacOfficeError as exc:
            raise ValueError(str(exc) or "The folder could not be created on that computer.") from exc
        return
    computer = _office_computer(host)
    account = (username or "").split("\\")[-1].strip()
    folder = folder_label(folder_name)
    letter = _drive_letter(drive)
    if not account or not folder:
        raise ValueError("Choose the user before creating the folder.")
    script = """
$pc = @PC@
$account = @ACCOUNT@
$folder = @FOLDER@
$drive = @DRIVE@
$ErrorActionPreference = 'Stop'
try {
  $root = "\\\\$pc\\$($drive + '$')"
  if (-not (Test-Path -LiteralPath $root)) {
    throw "This PC cannot open drive ${drive}: on that computer. The account signed in here has to be an administrator on that computer."
  }
  $dir = Join-Path $root $folder
  New-Item -ItemType Directory -Force -Path $dir | Out-Null
  & icacls.exe $dir /grant "*S-1-1-0:(OI)(CI)M" /C | Out-Null
  if ($LASTEXITCODE -ne 0) {
    throw "The folder was created, but Windows did not allow scans to be saved there."
  }
  $local = $drive + ':\\' + $folder
  $share = $folder.Replace('"','')
  $class = [wmiclass]"\\\\$pc\\root\\cimv2:Win32_Share"
  $created = $class.Create($local, $share, 0, 4294967295, 'TraKoRi scans')
  if ($created.ReturnValue -ne 0 -and $created.ReturnValue -ne 22) {
    throw "The folder was created, but it could not be shared on that drive."
  }
  $trustee = ([wmiclass]"\\\\$pc\\root\\cimv2:Win32_Trustee").CreateInstance()
  $trustee.SID = ([System.Security.Principal.SecurityIdentifier]'S-1-1-0').BinaryForm
  $ace = ([wmiclass]"\\\\$pc\\root\\cimv2:Win32_ACE").CreateInstance()
  $ace.AccessMask = 2032127
  $ace.AceFlags = 3
  $ace.AceType = 0
  $ace.Trustee = $trustee
  $sd = ([wmiclass]"\\\\$pc\\root\\cimv2:Win32_SecurityDescriptor").CreateInstance()
  $sd.DACL = @($ace)
  $sd.ControlFlags = 4
  $filter = "Name='" + $share.Replace("'","''") + "'"
  $found = Get-WmiObject -ComputerName $pc -Class Win32_Share -Filter $filter
  if (-not $found) {
    throw "The folder was created, but it could not be shared on that drive."
  }
  $opened = $found.SetShareInfo(4294967295, 'TraKoRi scans', $sd)
  $shareCode = 8
  if ($null -ne $opened.ReturnValue) { $shareCode = [int]$opened.ReturnValue }
  elseif ($opened -is [ValueType]) { $shareCode = [int]$opened }
  if ($shareCode -ne 0) {
    $access = Get-SmbShareAccess -Name $share -ErrorAction SilentlyContinue
    $open = $false
    foreach ($entry in $access) {
      if ($entry.AccessControlType -eq 'Allow' -and $entry.AccountName -match 'Everyone' -and $entry.AccessRight -eq 'Full') { $open = $true }
    }
    if (-not $open) {
      throw "The folder was created, but it could not be shared on that drive."
    }
  }
  $profile = "\\\\$pc\\C$\\Users\\$account"
  if (-not (Test-Path -LiteralPath $profile)) {
    throw "This PC cannot open that user's folder. The account signed in here has to be an administrator on that computer."
  }
  $desktop = Join-Path $profile "Desktop"
  if (-not (Test-Path -LiteralPath $desktop)) {
    $moved = Join-Path $profile "OneDrive\\Desktop"
    if (Test-Path -LiteralPath $moved) { $desktop = $moved }
    else { throw "That user's desktop was not found." }
  }
  $shell = New-Object -ComObject WScript.Shell
  $link = $shell.CreateShortcut((Join-Path $desktop ($folder + ".lnk")))
  $link.TargetPath = $local
  $link.Save()
} catch {
  Write-Output $_.Exception.Message
  exit 1
}
""".replace("@PC@", _ps_literal(computer)).replace("@ACCOUNT@", _ps_literal(account)).replace("@FOLDER@", _ps_literal(folder)).replace("@DRIVE@", _ps_literal(letter))
    import subprocess
    try:
        done = _office_powershell(script, 40)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError("The folder could not be created on that computer.") from exc
    if done.returncode != 0:
        raise ValueError(_office_error(done, "The folder could not be created on that computer."))


def remove_desktop_folder(host: str, username: str, folder_name: str, password: str = "") -> str:
    """Remove the drive folder, its share, and the desktop shortcut this office created.

    The same account signed in on this PC creates that folder. A path inside another
    folder, and a share this office did not create, stays on that computer.
    """
    label = " ".join((host or "").split()) or "that PC"
    raw = str(folder_name or "").strip()
    folder = folder_label(raw)
    account = (username or "").split("\\")[-1].strip()
    if not folder or "\\" in raw or "/" in raw or folder != raw:
        return ""
    if simulate():
        return ""
    if not is_windows():
        from . import macoffice
        if not account or not password:
            return f"The folder is still on {label}. The sign-in for that PC was not saved."
        try:
            return macoffice.remove_drive_folder(_office_computer(label), folder, account, username, password)
        except macoffice.MacOfficeError as exc:
            return f"The folder is still on {label}. {exc}"
    if not account:
        return f"The folder is still on {label}. The sign-in for that PC was not saved."
    computer = _office_computer(label)
    script = """
$pc = @PC@
$account = @ACCOUNT@
$folder = @FOLDER@
$ErrorActionPreference = 'Stop'
try {
  $shareName = $folder.Replace('"','')
  $filter = "Name='" + $shareName.Replace("'","''") + "'"
  $found = Get-CimInstance -ClassName Win32_Share -ComputerName $pc -Filter $filter
  if (-not $found) { Write-Output 'GONE'; exit 0 }
  $path = [string]$found.Path
  $remark = ([string]$found.Description).Trim()
  $expected = '^[A-Za-z]:\\' + [regex]::Escape($folder) + '$'
  if (($remark -ne 'TraKoRi scans' -and $remark -ne '') -or $path -notmatch $expected) {
    Write-Output 'LEFT'
    exit 0
  }
  $letter = $path.Substring(0, 1)
  $dir = Join-Path ("\\\\$pc\\" + $letter + '$') $folder
  if (Test-Path -LiteralPath $dir) { Remove-Item -LiteralPath $dir -Recurse -Force }
  Invoke-CimMethod -InputObject $found -MethodName Delete | Out-Null
  $profile = "\\\\$pc\\C$\\Users\\$account"
  foreach ($desktopName in @('Desktop', 'OneDrive\\Desktop')) {
    $link = Join-Path (Join-Path $profile $desktopName) ($folder + '.lnk')
    if (Test-Path -LiteralPath $link) { Remove-Item -LiteralPath $link -Force }
  }
  Write-Output 'REMOVED'
} catch {
  Write-Output $_.Exception.Message
  exit 1
}
""".replace("@PC@", _ps_literal(computer)).replace("@ACCOUNT@", _ps_literal(account)).replace("@FOLDER@", _ps_literal(folder))
    import subprocess
    try:
        done = _office_powershell(script, 40)
    except (OSError, subprocess.TimeoutExpired):
        return f"The folder is still on {label}."
    line = next((item.strip() for item in (done.stdout or "").splitlines() if item.strip()), "")
    if done.returncode != 0:
        return f"The folder is still on {label}. {_office_error(done, 'The folder could not be removed.')}"
    if line == "REMOVED":
        return f"The folder, the share, and the desktop shortcut were removed from {label}."
    if line == "GONE":
        return f"The share {folder} was already gone from {label}."
    return ""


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


_EVENT_LABEL = {
    "delivered": ("delivered", "Delivered"),
    "opened": ("delivered", "Delivered"),
    "clicked": ("delivered", "Delivered"),
    "delivery_delayed": ("delayed", "Delayed"),
    "bounced": ("bounced", "Bounced"),
    "complained": ("spam", "Marked as spam"),
    "failed": ("failed", "Failed"),
    "sent": ("sent", "Sent to the mail service"),
    "queued": ("sent", "Sent to the mail service"),
}


def _clock(stamp: float) -> str:
    if stamp <= 0:
        return ""
    when = datetime.fromtimestamp(stamp)
    hour = when.hour % 12 or 12
    return f"{when.strftime('%b %d')}, {hour}:{when.minute:02d} {'AM' if when.hour < 12 else 'PM'}"


def _parse_stamp(text: str) -> float:
    raw = str(text or "").strip()
    if not raw:
        return 0
    for pattern in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(raw[:19], pattern).replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            continue
    return 0


def _size_label(size: int) -> str:
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} MB"
    if size >= 1024:
        return f"{max(1, round(size / 1024))} KB"
    return f"{size} B" if size else ""


def mail_status(status: str, event: str = "") -> tuple[str, str]:
    """The delivery state a person should see for one emailed scan."""
    key = str(event or "").strip().lower()
    if key in _EVENT_LABEL:
        return _EVENT_LABEL[key]
    state = str(status or "").strip().upper()
    if state in {"QUEUED", "SENDING"}:
        return "sending", "Sending"
    if state == "FAILED":
        return "failed", "Failed"
    if state == "SUCCESS":
        return "sent", "Sent to the mail service"
    if state == "SAVED":
        return "saved", "Saved on this PC"
    return "saved", "Saved on this PC"


def _folder_in_path(folder: str, path: str) -> bool:
    parts = [part for part in path.replace("\\", "/").split("/") if part]
    return bool(folder) and folder in parts


def _same_recipient(person: str, recipients: str) -> bool:
    wanted = " ".join(person.lower().split())
    if not wanted:
        return False
    names = [" ".join(part.lower().split()) for part in str(recipients or "").split(",")]
    return wanted in names


def _logs_for_file(logs: list[dict], folder: str, filename: str, person: str) -> list[dict]:
    found = []
    for row in logs:
        path = str(row.get("file_path") or "")
        base = Path(path).name if path else ""
        if path:
            if base == filename and _folder_in_path(folder, path):
                found.append(row)
            continue
        if _same_recipient(person, str(row.get("recipient_name") or "")):
            found.append(row)
    return found


def _scan_folders(db: DB) -> list[str]:
    """Contact folders, plus a folder that still holds scans after the person was removed."""
    names: list[str] = []
    seen: set[str] = set()
    for contact in db.contacts():
        folder = str(contact.get("smb_folder_name") or "")
        if folder and folder not in seen:
            seen.add(folder)
            names.append(folder)
    root = scans_root()
    if root.is_dir():
        for path in sorted(root.iterdir()):
            if path.is_dir() and path.name not in seen and list_scans(path.name):
                seen.add(path.name)
                names.append(path.name)
    return names


def _contact_for_folder(db: DB, folder: str) -> dict | None:
    for contact in db.contacts():
        if str(contact.get("smb_folder_name") or "") == folder:
            return contact
    return None


def _logged_person(logs: list[dict], folder: str, filename: str) -> str:
    for row in logs:
        path = str(row.get("file_path") or "")
        if Path(path).name == filename and _folder_in_path(folder, path):
            name = str(row.get("recipient_name") or "").strip()
            if name:
                return name.split(",")[0].strip()
    return folder.replace("_", " ")


def _log_for_file(logs: list[dict], folder: str, filename: str, person: str, modified: int) -> dict | None:
    chosen = None
    chosen_gap = 10**9
    chosen_email = False
    for row in _logs_for_file(logs, folder, filename, person):
        email = str(row.get("delivery_method") or "").upper() == "EMAIL"
        gap = abs(_parse_stamp(str(row.get("created_at") or "")) - modified) if modified else 0
        better = (
            chosen is None
            or (email and not chosen_email)
            or (email == chosen_email and (gap < chosen_gap or (gap == chosen_gap and int(row.get("id") or 0) > int(chosen.get("id") or 0))))
        )
        if better:
            chosen = row
            chosen_gap = gap
            chosen_email = email
    return chosen


def _files_in(folder: Path) -> list[dict[str, object]]:
    files = []
    try:
        found = list(folder.iterdir())
    except OSError:
        return []
    for path in found:
        try:
            if not path.is_file() or path.suffix.lower() not in SCAN_SUFFIXES:
                continue
            stat = path.stat()
        except OSError:
            continue
        files.append({"name": path.name, "size": stat.st_size, "modified": int(stat.st_mtime)})
    files.sort(key=lambda item: int(item["modified"]), reverse=True)
    return files


def network_folder_files(host: str, path: str, username: str, password: str) -> list[dict[str, object]]:
    """Scan files saved on that computer. An unreachable PC adds nothing, and the password stays here."""
    if simulate():
        return []
    if not is_windows():
        from . import macoffice
        return macoffice.folder_files(host, path, username, password)
    share_host = " ".join(str(host or "").split()).strip("\\")
    share_path = str(path or "").replace("/", "\\").strip("\\")
    account = str(username or "").strip()
    secret = str(password or "")
    if not share_host or not share_path or not account or not secret:
        return []
    parts = [part for part in share_path.split("\\") if part and part not in {".", ".."}]
    if not parts:
        return []
    try:
        if _is_this_computer(share_host):
            folder = _local_share_path(parts[0])
            for part in parts[1:]:
                folder = folder / part
            return _files_in(folder)
        from .scanplace import _connect_names, _disconnect
        connected: list[str] = []
        try:
            last = ValueError("That folder could not be opened.")
            for candidate in _share_accounts(account, share_host):
                try:
                    connected = _connect_names(share_host, candidate, secret, [parts[0]])
                    break
                except ValueError as exc:
                    last = exc
            if not connected:
                raise last
            folder = Path(rf"\\{share_host}\{parts[0]}")
            for part in parts[1:]:
                folder = folder / part
            return _files_in(folder)
        finally:
            for remote in connected:
                _disconnect(remote)
    except (OSError, ValueError):
        return []


def _network_entries(db: DB) -> list[dict[str, object]]:
    rows = []
    for contact in db.contacts():
        if str(contact.get("destination") or "") not in {"smb", "both"}:
            continue
        host = str(contact.get("smb_host") or "")
        path = str(contact.get("smb_path") or "")
        for item in network_folder_files(
            host, path, str(contact.get("smb_username") or ""), str(contact.get("smb_password") or ""),
        ):
            place = "\\\\" + host.strip().strip("\\") + "\\" + path.replace("/", "\\").strip("\\")
            rows.append({
                "person": str(contact.get("full_name") or ""),
                "place": place,
                "filename": str(item["name"]),
                "size": int(item["size"]),
                "modified": int(item["modified"]),
            })
    return rows


def library_rows(db: DB) -> list[dict[str, object]]:
    """Every scan this PC still knows about, with the delivery state."""
    logs = db.scan_logs(400)
    mail_by_log = {
        int(row["log_id"]): row
        for row in db.scan_mail_rows(400)
        if row.get("log_id")
    }
    used_logs: set[int] = set()
    seen_files: set[tuple[str, str]] = set()
    rows: list[dict[str, object]] = []
    now = time.time()
    for folder in _scan_folders(db):
        contact = _contact_for_folder(db, folder)
        destination = str((contact or {}).get("destination") or "email")
        for item in list_scans(folder):
            filename = str(item["name"])
            modified = int(item["modified"])
            person = str(contact["full_name"]) if contact else _logged_person(logs, folder, filename)
            email = ""
            if contact and destination != "smb":
                email = str(contact.get("email") or "")
            matches = _logs_for_file(logs, folder, filename, person)
            log = _log_for_file(logs, folder, filename, person, modified)
            mail = mail_by_log.get(int(log["id"])) if log else None
            seen_files.add((folder, filename))
            for match in matches:
                used_logs.add(int(match["id"]))
            method = str((log or {}).get("delivery_method") or ("SMB" if destination == "smb" else "EMAIL"))
            if method == "SMB":
                key, label = "folder", "Saved to folder"
            elif mail:
                key, label = mail_status(str(mail.get("status") or ""), str(mail.get("mail_event") or ""))
            elif log:
                key, label = mail_status(str(log.get("status") or ""))
            else:
                key, label = "saved", "Saved on this PC"
            stamp = _parse_stamp(str((log or {}).get("created_at") or "")) or float(modified)
            rows.append({
                "person": person,
                "email": email,
                "folder": folder,
                "filename": filename,
                "size": int(item["size"]),
                "size_label": _size_label(int(item["size"])),
                "when": _clock(stamp),
                "stamp": stamp,
                "age_days": max(0, int((now - stamp) / 86400)) if stamp else 999,
                "method": "Folder" if method == "SMB" else "Email",
                "method_key": "folder" if method == "SMB" else "email",
                "status_key": key,
                "status_label": label,
                "error": str((mail or log or {}).get("error_message") or ""),
                "download": f"/api/scans/download/{folder}/{filename}",
                "thumb": f"/api/scans/thumbnail/{folder}/{filename}",
                "on_pc": True,
                "find": f"{person} {email} {filename} {label} {method}".lower(),
            })
    leftover: dict[tuple[str, str], list[dict]] = {}
    loose: list[dict] = []
    for log in logs:
        log_id = int(log["id"])
        if log_id in used_logs:
            continue
        path = str(log.get("file_path") or "")
        filename = Path(path).name if path else ""
        folder = Path(path).parent.name if path else ""
        if folder and filename and (folder, filename) in seen_files:
            used_logs.add(log_id)
            continue
        if folder and filename:
            leftover.setdefault((folder, filename), []).append(log)
        else:
            loose.append(log)
    for (folder, filename), group in leftover.items():
        chosen = None
        chosen_email = False
        for row in group:
            email_log = str(row.get("delivery_method") or "").upper() == "EMAIL"
            if chosen is None or (email_log and not chosen_email) or (
                email_log == chosen_email and int(row.get("id") or 0) > int(chosen.get("id") or 0)
            ):
                chosen = row
                chosen_email = email_log
            used_logs.add(int(row["id"]))
        if chosen is not None:
            loose.append(chosen)
    for log in loose:
        log_id = int(log["id"])
        method = str(log.get("delivery_method") or "")
        path = str(log.get("file_path") or "")
        filename = Path(path).name if path else ""
        folder = Path(path).parent.name if path else ""
        if folder and filename and (folder, filename) in seen_files:
            continue
        person = str(log.get("recipient_name") or "")
        mail = mail_by_log.get(log_id)
        if method == "SMB":
            key, label = ("folder", "Saved to folder") if str(log.get("status") or "") == "SUCCESS" else mail_status(str(log.get("status") or ""))
        elif mail:
            key, label = mail_status(str(mail.get("status") or ""), str(mail.get("mail_event") or ""))
        else:
            key, label = mail_status(str(log.get("status") or ""))
        stamp = _parse_stamp(str(log.get("created_at") or ""))
        on_pc = False
        if folder and filename:
            try:
                resolve_scan(folder, filename)
                on_pc = True
            except ValueError:
                on_pc = False
        rows.append({
            "person": person,
            "email": "",
            "folder": folder,
            "filename": filename or "Scan",
            "size": int(log.get("file_size_bytes") or 0),
            "size_label": _size_label(int(log.get("file_size_bytes") or 0)),
            "when": _clock(stamp),
            "stamp": stamp,
            "age_days": max(0, int((now - stamp) / 86400)) if stamp else 999,
            "method": "Folder" if method == "SMB" else "Email",
            "method_key": "folder" if method == "SMB" else "email",
            "status_key": key,
            "status_label": label,
            "error": str((mail or log).get("error_message") or ""),
            "download": f"/api/scans/download/{folder}/{filename}" if on_pc else "",
            "thumb": f"/api/scans/thumbnail/{folder}/{filename}" if on_pc else "",
            "on_pc": on_pc,
            "find": f"{person} {filename} {label} {method}".lower(),
        })
    shown = {
        (str(row["person"]).lower(), str(row["filename"]).lower())
        for row in rows if row.get("method_key") == "folder"
    }
    now_stamp = time.time()
    for entry in _network_entries(db):
        person = str(entry["person"])
        filename = str(entry["filename"])
        if (person.lower(), filename.lower()) in shown:
            continue
        shown.add((person.lower(), filename.lower()))
        modified = int(entry["modified"])
        place = str(entry["place"])
        rows.append({
            "person": person,
            "email": "",
            "place": place,
            "folder": "",
            "filename": filename,
            "size": int(entry["size"]),
            "size_label": _size_label(int(entry["size"])),
            "when": _clock(float(modified)),
            "stamp": float(modified),
            "age_days": max(0, int((now_stamp - modified) / 86400)) if modified else 999,
            "method": "Folder",
            "method_key": "folder",
            "status_key": "folder",
            "status_label": "Saved to folder",
            "error": "",
            "download": "",
            "thumb": "",
            "on_pc": False,
            "find": f"{person} {filename} {place} folder".lower(),
        })
    rows.sort(key=lambda item: float(item["stamp"] or 0), reverse=True)
    return rows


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
    if simulate():
        db.set_setting("scan_share_error", "")
        return f"Scans are kept in {root}"
    if not is_windows():
        from . import macoffice
        try:
            macoffice.provision_scan_share(root, share_name(db), account_name(db), account_password(db))
        except macoffice.MacOfficeError as exc:
            text = str(exc) or "Copiers cannot save scans to this Mac yet. Turn on File Sharing, then choose Allow copiers to save scans."
            db.set_setting("scan_share_error", text)
            return text
        db.set_setting("scan_share_error", "")
        return _ready_message(db)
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
            path = str(scans_root() / folder / str(item["name"]))
            if db.scan_logged(path) or _logs_for_file(db.scan_logs(400), folder, str(item["name"]), str(person["full_name"])):
                continue
            db.add_scan_log(
                printer_id="",
                recipient_name=str(person["full_name"]),
                delivery_method="SMB",
                file_path=path,
                file_size_bytes=int(item["size"]),
                status="SUCCESS",
            )
    db.set_setting("scan_seen", "|".join(fresh))
