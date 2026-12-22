"""Computers on the office network, and the Windows accounts created on each one."""
from __future__ import annotations

import ctypes
import ipaddress
import json
import os
import socket
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor, wait
from ctypes import wintypes
from pathlib import Path
from typing import Any

from .config import is_windows, simulate
from .hidden import run as hidden_run
from .reach import local_networks, on_network, usable_adapter

# Windows creates these on every PC. They are not people who sign in to work.
_BUILT_IN_ACCOUNTS = {
    "administrator", "guest", "defaultaccount", "wdagutilityaccount",
    "defaultuser0", "krbtgt",
}


def _local_ips() -> set[str]:
    found = {"127.0.0.1", "::1"}
    try:
        host = socket.gethostname()
        for item in socket.getaddrinfo(host, None):
            found.add(item[4][0])
    except OSError:
        pass
    return found


def _usable(ip: str) -> bool:
    if not ip or ip in _local_ips():
        return False
    if ip.startswith(("127.", "169.254.", "224.", "255.")):
        return False
    parts = ip.split(".")
    if len(parts) != 4 or not all(part.isdigit() for part in parts):
        return False
    return parts[3] not in {"0", "255"}


def gateways() -> set[str]:
    """The router addresses on this PC. They are not computers."""
    if simulate():
        return set()
    if not is_windows():
        return _unix_gateways()
    done = hidden_run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command",
         "(Get-NetRoute -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue).NextHop"],
        capture_output=True, text=True, timeout=15,
    )
    found: set[str] = set()
    for line in (done.stdout or "").splitlines():
        text = line.strip()
        if text and text != "0.0.0.0":
            found.add(text)
    return found


def _unix_gateways() -> set[str]:
    try:
        done = hidden_run(["route", "-n", "get", "default"], capture_output=True, text=True, timeout=8)
    except (OSError, TimeoutError):
        done = None
    found: set[str] = set()
    text = (done.stdout or "") if done else ""
    for line in text.splitlines():
        if "gateway:" in line.lower():
            hop = line.split(":", 1)[-1].strip()
            if hop:
                found.add(hop)
    return found


def _unix_neighbors() -> list[dict[str, str]]:
    try:
        done = hidden_run(["arp", "-an"], capture_output=True, text=True, timeout=15)
    except (OSError, TimeoutError):
        return []
    found: list[dict[str, str]] = []
    for line in (done.stdout or "").splitlines():
        if "(" not in line or ")" not in line:
            continue
        ip = line.split("(", 1)[1].split(")", 1)[0]
        mac = ""
        if " at " in line:
            mac = line.split(" at ", 1)[1].split(" ", 1)[0].replace("-", ":").lower()
        if _usable(ip):
            found.append({"ip": ip, "mac": mac if mac and "incomplete" not in mac else "", "state": "Reachable"})
    skip = gateways()
    nets = local_networks()
    return [item for item in found if item["ip"] not in skip and (not nets or on_network(item["ip"], nets))]


def _neighbors() -> list[dict[str, str]]:
    if not is_windows():
        return _unix_neighbors()
    script = (
        "Get-NetNeighbor -AddressFamily IPv4 | "
        "Where-Object { $_.State -eq 'Reachable' -or $_.State -eq 'Stale' } | "
        "Select-Object IPAddress, LinkLayerAddress, @{n='State';e={$_.State.ToString()}} | "
        "ConvertTo-Json -Compress"
    )
    done = hidden_run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True, text=True, timeout=25,
    )
    if done.returncode != 0 or not (done.stdout or "").strip():
        return []
    try:
        payload = json.loads(done.stdout)
    except json.JSONDecodeError:
        return []
    rows = payload if isinstance(payload, list) else [payload]
    found: list[dict[str, str]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        ip = str(row.get("IPAddress") or "")
        mac = str(row.get("LinkLayerAddress") or "").replace("-", ":").lower()
        if _usable(ip):
            found.append({
                "ip": ip,
                "mac": mac if mac and set(mac) != {":", "0"} else "",
                "state": str(row.get("State") or ""),
            })
    skip = gateways()
    nets = local_networks()
    kept = [
        item for item in found
        if item["ip"] not in skip and (not nets or on_network(item["ip"], nets))
    ]
    kept.sort(key=lambda item: 0 if item["state"] == "Reachable" else 1)
    return kept


def _host_label(name: str, ip: str) -> str:
    raw = name.strip().rstrip(".")
    if not raw or raw == ip:
        return ""
    parts = raw.split(".")
    if len(parts) == 4 and all(part.isdigit() for part in parts):
        return ""
    label = parts[0].strip()
    return "" if not label or label.isdigit() else label


def _ask(ip: str) -> tuple[bool, str]:
    """Whether that address answered, and its computer name when Windows knows one."""
    if not ip.replace(".", "").isdigit():
        return False, ""
    try:
        if is_windows():
            done = hidden_run(
                ["ping", "-a", "-n", "1", "-w", "700", ip],
                capture_output=True, text=True, timeout=3,
            )
        else:
            done = hidden_run(
                ["ping", "-c", "1", "-t", "1", ip],
                capture_output=True, text=True, timeout=3,
            )
    except (OSError, TimeoutError):
        return False, ""
    text = done.stdout or ""
    if not is_windows():
        if done.returncode != 0:
            return False, ""
        try:
            label = _host_label(socket.gethostbyaddr(ip)[0], ip)
        except OSError:
            label = ""
        return True, label
    if done.returncode != 0 and "Reply from" not in text:
        return False, ""
    for line in text.splitlines():
        row = line.strip()
        if not row.lower().startswith("pinging "):
            continue
        rest = row.split(" ", 1)[1]
        if "[" not in rest:
            continue
        return True, _host_label(rest.split("[", 1)[0], ip)
    return True, ""


def keep_account(name: str) -> bool:
    """A person who signs in. Built-in Windows accounts are not users.

    A company or Microsoft 365 account keeps its domain, as in AzureAD\\JohnSmith.
    """
    clean = " ".join(str(name or "").split())
    if not clean or "/" in clean or clean.count("\\") > 1:
        return False
    if "\\" in clean:
        domain, person = clean.split("\\", 1)
        if not domain.strip() or not person.strip() or person.endswith("$") or domain.endswith("$"):
            return False
        return person.strip().lower() not in _BUILT_IN_ACCOUNTS
    if clean.endswith("$"):
        return False
    return clean.lower() not in _BUILT_IN_ACCOUNTS


def signed_in_account() -> str:
    """The Windows account using this PC right now."""
    if simulate() or not is_windows():
        return ""
    name = os.environ.get("USERNAME") or ""
    return name if keep_account(name) else ""


def addresses_in(ip: str, prefix: int) -> list[str]:
    """Every other host on that subnet. A wider network is limited to this PC's /24."""
    try:
        width = int(prefix)
        if width < 24:
            width = 24
        if width > 30:
            return []
        net = ipaddress.IPv4Network(f"{ip}/{width}", strict=False)
    except (ValueError, TypeError):
        return []
    own = str(ip or "").strip()
    return [str(host) for host in net.hosts() if str(host) != own]


def office_addresses() -> list[str]:
    """Every address on each office subnet, not only the computers this PC talked to recently."""
    if simulate():
        return []
    try:
        import ifaddr
    except ImportError:
        return []
    found: list[str] = []
    seen: set[str] = set()
    for adapter in ifaddr.get_adapters():
        if not usable_adapter(adapter.nice_name or adapter.name or ""):
            continue
        for item in adapter.ips:
            if not isinstance(item.ip, str) or ":" in item.ip:
                continue
            for host in addresses_in(item.ip, int(item.network_prefix)):
                if host in seen or not _usable(host):
                    continue
                seen.add(host)
                found.append(host)
                if len(found) >= 508:
                    return found
    return found


def _enum_accounts(server: str) -> tuple[bool, list[str]]:
    """Windows account names on this PC, or on \\\\server. False means Windows refused or did not answer."""
    class USER_INFO_0(ctypes.Structure):
        _fields_ = [("usri0_name", ctypes.c_wchar_p)]

    net = ctypes.WinDLL("netapi32", use_last_error=True)
    net.NetUserEnum.argtypes = [
        ctypes.c_wchar_p, wintypes.DWORD, wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p), wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
    ]
    net.NetUserEnum.restype = wintypes.DWORD
    net.NetApiBufferFree.argtypes = [ctypes.c_void_p]
    net.NetApiBufferFree.restype = wintypes.DWORD
    target = None
    if str(server or "").strip():
        target = "\\\\" + str(server).strip().lstrip("\\")
    names: list[str] = []
    resume = wintypes.DWORD(0)
    for _ in range(8):
        buf = ctypes.c_void_p()
        entries = wintypes.DWORD(0)
        total = wintypes.DWORD(0)
        status = net.NetUserEnum(
            target, 0, 2, ctypes.byref(buf), 0xFFFFFFFF,
            ctypes.byref(entries), ctypes.byref(total), ctypes.byref(resume),
        )
        try:
            if status not in (0, 234):
                return False, []
            if buf.value:
                rows = ctypes.cast(buf, ctypes.POINTER(USER_INFO_0))
                for index in range(int(entries.value)):
                    found = rows[index].usri0_name or ""
                    if found:
                        names.append(found)
        finally:
            if buf.value:
                net.NetApiBufferFree(buf)
        if status == 0:
            return True, names
    return False, []


def _console_python() -> str:
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        console = exe.with_name("python.exe")
        if console.exists():
            return str(console)
    return str(exe)


def _emit(text: str) -> None:
    """Print even when the installed program has no console of its own."""
    if sys.stdout is not None:
        sys.stdout.write(text)
        try:
            sys.stdout.flush()
        except OSError:
            pass
        return
    if not is_windows():
        return
    import msvcrt
    handle = ctypes.windll.kernel32.GetStdHandle(-11)
    if not handle or int(handle) in (-1, 0xFFFFFFFF):
        return
    fd = msvcrt.open_osfhandle(int(handle), os.O_WRONLY | os.O_BINARY)
    os.write(fd, text.encode("utf-8"))


def report_accounts(server: str) -> int:
    """Print the accounts on one computer, then exit. This must not start the host."""
    ok, names = _enum_accounts(server) if is_windows() else _unix_accounts(server)
    text = "OK\n" if ok else "NO\n"
    if ok and names:
        text += "\n".join(names) + "\n"
    _emit(text)
    return 0


def _account_reader(server: str) -> list[str]:
    """Ask a short-lived copy to list accounts. The installed exe ignores python -c."""
    target = str(server or "").strip()
    if getattr(sys, "frozen", False):
        return [str(Path(sys.executable)), "--list-accounts", target]
    return [_console_python(), "-m", "trakori", "--list-accounts", target]


def _service_account() -> bool:
    """True when this process is the Windows service, not the person at the keyboard."""
    if not is_windows():
        return False
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    adv.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    adv.OpenProcessToken.restype = wintypes.BOOL
    adv.GetTokenInformation.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
    ]
    adv.GetTokenInformation.restype = wintypes.BOOL
    adv.IsWellKnownSid.argtypes = [ctypes.c_void_p, ctypes.c_int]
    adv.IsWellKnownSid.restype = wintypes.BOOL
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    token = wintypes.HANDLE()
    if not adv.OpenProcessToken(kernel.GetCurrentProcess(), 0x0008, ctypes.byref(token)):
        return False
    try:
        needed = wintypes.DWORD()
        adv.GetTokenInformation(token, 1, None, 0, ctypes.byref(needed))
        if not needed.value:
            return False
        buf = ctypes.create_string_buffer(needed.value)
        if not adv.GetTokenInformation(token, 1, buf, needed, ctypes.byref(needed)):
            return False
        sid = ctypes.cast(buf, ctypes.POINTER(ctypes.c_void_p))[0]
        return bool(adv.IsWellKnownSid(sid, 22))
    finally:
        kernel.CloseHandle(token)


def _active_session() -> int | None:
    """The Windows sign-in at this PC. Session 0 is the service and is skipped."""
    wts = ctypes.WinDLL("wtsapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)

    class Info(ctypes.Structure):
        _fields_ = [
            ("SessionId", wintypes.DWORD),
            ("pWinStationName", wintypes.LPWSTR),
            ("State", wintypes.DWORD),
        ]

    wts.WTSEnumerateSessionsW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.DWORD),
    ]
    wts.WTSEnumerateSessionsW.restype = wintypes.BOOL
    wts.WTSFreeMemory.argtypes = [ctypes.c_void_p]
    kernel.WTSGetActiveConsoleSessionId.restype = wintypes.DWORD
    listed = ctypes.c_void_p()
    count = wintypes.DWORD()
    if not wts.WTSEnumerateSessionsW(None, 0, 1, ctypes.byref(listed), ctypes.byref(count)):
        return None
    try:
        rows = ctypes.cast(listed, ctypes.POINTER(Info))
        active = [int(rows[index].SessionId) for index in range(int(count.value)) if rows[index].State == 0 and rows[index].SessionId]
    finally:
        wts.WTSFreeMemory(listed)
    if not active:
        return None
    console = int(kernel.WTSGetActiveConsoleSessionId())
    return console if console in active else active[0]


def _run_as_signed_in(args: list[str], timeout: int, stdin: bytes | None = None) -> subprocess.CompletedProcess[str] | None:
    """Run one account list as the person signed in here. None means that could not be started."""
    if not _service_account():
        return None
    session = _active_session()
    if session is None:
        return None
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    wts = ctypes.WinDLL("wtsapi32", use_last_error=True)
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    wts.WTSQueryUserToken.argtypes = [wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    wts.WTSQueryUserToken.restype = wintypes.BOOL
    token = wintypes.HANDLE()
    if not wts.WTSQueryUserToken(session, ctypes.byref(token)) or not token:
        return None
    try:
        return _process_as_user(kernel, adv, token, args, timeout, stdin)
    finally:
        kernel.CloseHandle(token)


def _process_as_user(kernel, adv, token, args: list[str], timeout: int, stdin: bytes | None = None) -> subprocess.CompletedProcess[str] | None:  # noqa: ANN001
    """Start the account list with the signed-in token and collect what it prints."""

    class Security(ctypes.Structure):
        _fields_ = [("nLength", wintypes.DWORD), ("lpSecurityDescriptor", ctypes.c_void_p), ("bInheritHandle", wintypes.BOOL)]

    class Startup(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR), ("lpDesktop", wintypes.LPWSTR),
            ("lpTitle", wintypes.LPWSTR), ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD),
            ("dwXSize", wintypes.DWORD), ("dwYSize", wintypes.DWORD), ("dwXCountChars", wintypes.DWORD),
            ("dwYCountChars", wintypes.DWORD), ("dwFillAttribute", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
            ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD), ("lpReserved2", ctypes.c_void_p),
            ("hStdInput", wintypes.HANDLE), ("hStdOutput", wintypes.HANDLE), ("hStdError", wintypes.HANDLE),
        ]

    class ProcessInfo(ctypes.Structure):
        _fields_ = [
            ("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE),
            ("dwProcessId", wintypes.DWORD), ("dwThreadId", wintypes.DWORD),
        ]

    kernel.CreatePipe.argtypes = [ctypes.POINTER(wintypes.HANDLE), ctypes.POINTER(wintypes.HANDLE), ctypes.POINTER(Security), wintypes.DWORD]
    kernel.CreatePipe.restype = wintypes.BOOL
    kernel.SetHandleInformation.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD]
    kernel.SetHandleInformation.restype = wintypes.BOOL
    kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(Security), wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.ReadFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    kernel.ReadFile.restype = wintypes.BOOL
    kernel.WriteFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    kernel.WriteFile.restype = wintypes.BOOL
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel.GetExitCodeProcess.restype = wintypes.BOOL
    adv.CreateProcessAsUserW.argtypes = [
        wintypes.HANDLE, wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p,
        wintypes.BOOL, wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR,
        ctypes.POINTER(Startup), ctypes.POINTER(ProcessInfo),
    ]
    adv.CreateProcessAsUserW.restype = wintypes.BOOL
    inherit = Security(ctypes.sizeof(Security), None, True)
    read = wintypes.HANDLE()
    write = wintypes.HANDLE()
    if not kernel.CreatePipe(ctypes.byref(read), ctypes.byref(write), ctypes.byref(inherit), 65536):
        return None
    kernel.SetHandleInformation(read, 1, 0)
    nul = kernel.CreateFileW("NUL", 0x80000000, 3, ctypes.byref(inherit), 3, 0, None)
    if not nul or int(nul) == -1:
        kernel.CloseHandle(read)
        kernel.CloseHandle(write)
        return None
    info = Startup()
    info.cb = ctypes.sizeof(Startup)
    info.lpDesktop = "winsta0\\default"
    info.dwFlags = 0x00000101
    info.wShowWindow = 0
    in_read = wintypes.HANDLE()
    in_write = wintypes.HANDLE()
    if stdin is None:
        info.hStdInput = nul
    elif kernel.CreatePipe(ctypes.byref(in_read), ctypes.byref(in_write), ctypes.byref(inherit), 0):
        kernel.SetHandleInformation(in_write, 1, 0)
        info.hStdInput = in_read
    else:
        kernel.CloseHandle(read)
        kernel.CloseHandle(write)
        kernel.CloseHandle(nul)
        return None
    info.hStdOutput = write
    info.hStdError = nul
    command = ctypes.create_unicode_buffer(subprocess.list2cmdline(args))
    started = ProcessInfo()
    ok = adv.CreateProcessAsUserW(
        token, args[0], command, None, None, True, 0x08000000, None, None,
        ctypes.byref(info), ctypes.byref(started),
    )
    kernel.CloseHandle(write)
    kernel.CloseHandle(nul)
    if not ok:
        kernel.CloseHandle(read)
        if stdin is not None:
            kernel.CloseHandle(in_read)
            kernel.CloseHandle(in_write)
        return None
    if stdin is not None:
        kernel.CloseHandle(in_read)
        written = wintypes.DWORD()
        incoming = ctypes.create_string_buffer(stdin)
        kernel.WriteFile(in_write, incoming, len(stdin), ctypes.byref(written), None)
        kernel.CloseHandle(in_write)
    waited = kernel.WaitForSingleObject(started.hProcess, int(timeout * 1000))
    if waited != 0:
        kernel.TerminateProcess(started.hProcess, 1)
        kernel.WaitForSingleObject(started.hProcess, 1000)
    code = wintypes.DWORD()
    kernel.GetExitCodeProcess(started.hProcess, ctypes.byref(code))
    chunks: list[bytes] = []
    block = ctypes.create_string_buffer(4096)
    got = wintypes.DWORD()
    while kernel.ReadFile(read, block, 4096, ctypes.byref(got), None) and got.value:
        chunks.append(block.raw[:got.value])
    kernel.CloseHandle(read)
    kernel.CloseHandle(started.hThread)
    kernel.CloseHandle(started.hProcess)
    text = b"".join(chunks).decode("utf-8", errors="replace")
    return subprocess.CompletedProcess(args, int(code.value), text, "")


def accounts_on(server: str) -> tuple[bool, list[str]]:
    """Accounts created on that computer, without the built-in Windows ones.

    A remote PC is asked in a separate process so a PC that does not answer can be
    stopped. The service asks as the Windows account signed in on this PC, because
    the other computer will not answer the service account. That process only lists
    accounts. It does not open the host.
    """
    if simulate():
        return False, []
    if not is_windows():
        return _unix_accounts(server)
    if not str(server or "").strip():
        ok, names = _enum_accounts("")
        return ok, [name for name in names if keep_account(name)]
    args = _account_reader(str(server).strip())
    done = _run_as_signed_in(args, 4)
    if done is None:
        try:
            done = hidden_run(
                args, capture_output=True, text=True, timeout=4,
                cwd=str(Path(__file__).resolve().parents[1]),
            )
        except (OSError, subprocess.TimeoutExpired):
            return False, []
    lines = [line.strip() for line in (done.stdout or "").splitlines() if line.strip()]
    if not lines or lines[0] != "OK":
        return False, []
    return True, [line for line in lines[1:] if keep_account(line)]


def _self_computer() -> tuple[str, str]:
    name = _host_label(socket.gethostname(), "") or "This PC"
    ip = ""
    try:
        import ifaddr
    except ImportError:
        return name, ip
    for adapter in ifaddr.get_adapters():
        if not usable_adapter(adapter.nice_name or adapter.name or ""):
            continue
        for item in adapter.ips:
            if isinstance(item.ip, str) and ":" not in item.ip and _usable_self(item.ip):
                return name, item.ip
    return name, ip


def _self_addresses() -> set[str]:
    """Every address on this PC. A second adapter is still this computer."""
    found: set[str] = set()
    try:
        import ifaddr
    except ImportError:
        return found
    for adapter in ifaddr.get_adapters():
        if not usable_adapter(adapter.nice_name or adapter.name or ""):
            continue
        for item in adapter.ips:
            if isinstance(item.ip, str) and ":" not in item.ip and _usable_self(item.ip):
                found.add(item.ip)
    return found


def _usable_self(ip: str) -> bool:
    parts = str(ip or "").split(".")
    if len(parts) != 4 or not all(part.isdigit() for part in parts):
        return False
    if ip.startswith(("127.", "169.254.", "224.", "255.")):
        return False
    return parts[3] not in {"0", "255"}


def _unix_accounts(server: str) -> tuple[bool, list[str]]:
    import shutil
    rpc = shutil.which("rpcclient")
    if not rpc:
        for folder in ("/opt/homebrew/bin", "/usr/local/bin", "/opt/local/bin"):
            candidate = Path(folder) / "rpcclient"
            if candidate.is_file():
                rpc = str(candidate)
                break
    if not rpc:
        return False, []
    target = str(server or "").strip() or "127.0.0.1"
    try:
        done = hidden_run(
            [rpc, "-U", "%", "-N", target, "-c", "enumdomusers"],
            capture_output=True, text=True, timeout=6,
        )
    except (OSError, TimeoutError):
        return False, []
    names: list[str] = []
    for line in (done.stdout or "").splitlines():
        if "user:[" not in line:
            continue
        name = line.split("user:[", 1)[1].split("]", 1)[0].strip()
        if keep_account(name):
            names.append(name)
    if done.returncode != 0 and not names:
        return False, []
    return True, names


def _unix_ping_sweep(ips: list[str]) -> set[str]:
    found: set[str] = set()

    def one(ip: str) -> str:
        try:
            done = hidden_run(["ping", "-c", "1", "-t", "1", ip], capture_output=True, text=True, timeout=3)
        except (OSError, TimeoutError):
            return ""
        return ip if done.returncode == 0 else ""

    pool = ThreadPoolExecutor(max_workers=32)
    try:
        for ip in pool.map(one, ips):
            if ip:
                found.add(ip)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return found


def _ping_sweep(ips: list[str]) -> set[str]:
    """Which of these addresses answer. One sweep, so the whole subnet stays bounded."""
    clean = [ip for ip in ips if _usable(ip)]
    if not clean:
        return set()
    if not is_windows():
        return _unix_ping_sweep(clean)
    quoted = ",".join("'" + ip + "'" for ip in clean)
    script = (
        "$ErrorActionPreference = 'SilentlyContinue'\n"
        f"$ips = @({quoted})\n"
        "$tasks = foreach ($ip in $ips) {\n"
        "  [pscustomobject]@{ ip = $ip; task = (New-Object System.Net.NetworkInformation.Ping).SendPingAsync($ip, 350) }\n"
        "}\n"
        "$wait = [System.Threading.Tasks.Task[]]@($tasks | ForEach-Object { $_.task })\n"
        "if ($wait.Length -gt 0) { [void][System.Threading.Tasks.Task]::WaitAll($wait, 12000) }\n"
        "foreach ($item in $tasks) {\n"
        "  if ($item.task.Status -eq 'RanToCompletion' -and $item.task.Result.Status -eq 'Success') {\n"
        "    Write-Output $item.ip\n"
        "  }\n"
        "}\n"
    )
    handle = tempfile.NamedTemporaryFile("w", suffix=".ps1", delete=False, encoding="utf-8-sig")
    path = handle.name
    try:
        handle.write(script)
        handle.close()
        done = hidden_run(
            ["powershell", "-NoProfile", "-NonInteractive", "-File", path],
            capture_output=True, text=True, timeout=20,
        )
    except (OSError, subprocess.TimeoutExpired):
        return set()
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    return {line.strip() for line in (done.stdout or "").splitlines() if line.strip()}


def _inspect(ip: str, mac: str) -> dict[str, Any]:
    _ok, label = _ask(ip)
    host = label or ip
    read, names = accounts_on(host if label else ip)
    if not read and label:
        read, names = accounts_on(ip)
    return {
        "name": host if label else ip,
        "ip": ip,
        "mac": mac,
        "accounts": names if read else [],
        "accounts_read": read,
        "local": False,
    }


def scan_network(skip: set[str] | None = None) -> dict[str, Any]:
    """Computers that answered with at least one account, plus how far the sweep got.

    This is a helper. Windows often refuses, and a company sign-in is not stored on the PC.
    """
    if simulate():
        return {"computers": [], "answered": 0, "timed_out": 0, "unfinished": 0}
    blocked = {ip for ip in (skip or set()) if ip}
    blocked |= gateways()
    found: list[dict[str, Any]] = []
    seen: set[str] = set()
    self_name, self_ip = _self_computer()
    seen.update(_self_addresses())
    if self_ip:
        seen.add(self_ip)
    read, names = accounts_on("")
    found.append({
        "name": self_name,
        "ip": self_ip,
        "mac": "",
        "accounts": names,
        "accounts_read": read,
        "local": True,
    })
    neighbors = _neighbors()
    macs = {item["ip"]: item["mac"] for item in neighbors}
    reachable = {item["ip"] for item in neighbors if item.get("state") == "Reachable" and item["ip"] not in blocked}
    targets = [ip for ip in office_addresses() if ip not in blocked and ip not in seen]
    answered_ips = _ping_sweep(targets)
    live: list[str] = []
    for ip in targets:
        if ip in answered_ips or ip in reachable:
            live.append(ip)
    for ip in reachable:
        if ip not in seen and ip not in live and ip not in blocked:
            live.append(ip)
    answered = len(live)
    unread = live[80:]
    live = live[:80]
    learned: dict[str, dict[str, Any]] = {}
    leftover: set = set()
    if live:
        pool = ThreadPoolExecutor(max_workers=8)
        pending = {pool.submit(_inspect, ip, macs.get(ip, "")): ip for ip in live}
        finished, leftover = wait(pending, timeout=28)
        for future in finished:
            try:
                row = future.result()
            except Exception:
                continue
            if row and row.get("ip"):
                learned[str(row["ip"])] = row
        for future in leftover:
            future.cancel()
        pool.shutdown(wait=False, cancel_futures=True)
    for ip in live:
        row = learned.get(ip)
        if not row:
            continue
        if not row.get("accounts_read") or not row.get("accounts"):
            continue
        found_name = str(row.get("name") or "").split(".")[0].lower()
        if self_name and found_name == self_name.split(".")[0].lower():
            continue
        found.append(row)
    silent = len(targets) - len([ip for ip in targets if ip in answered_ips or ip in reachable])
    return {
        "computers": found,
        "answered": answered,
        "timed_out": silent,
        "unfinished": len(leftover) + len(unread),
    }


def _queue_ready(share: str) -> bool:
    if simulate():
        return True
    from . import spooler
    return spooler.queue_installed(share)


def shares_for(db: Any) -> list[dict[str, str]]:
    """Shared drivers that are actually on this PC, with the copier each one belongs to."""
    rows: list[dict[str, str]] = []
    seen: set[str] = set()
    for printer in db.printers():
        names = [str(printer.get("shared_name") or "")]
        for profile in db.queue_profiles(str(printer["id"])):
            share = str(profile.get("share_name") or "")
            if share not in names:
                names.append(share)
        label = f"{printer.get('brand') or ''} {printer.get('model') or ''}".strip()
        for share in names:
            if not share or share in seen or not _queue_ready(share):
                continue
            seen.add(share)
            rows.append({"share": share, "copier": label, "printer_id": str(printer["id"])})
    return rows
