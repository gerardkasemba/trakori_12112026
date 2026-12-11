"""Golden-master printing defaults.

The host queue's Level 8 DEVMODE is what Windows gives every computer that
connects to the share. The private driver bytes (user codes, trays, finishers)
stay intact. PrinterDriverData is the matching hardware record.
"""
from __future__ import annotations

import base64
import copy
import json
import subprocess
from typing import Any

from .config import is_windows, simulate

PRIVATE = b"TRAKORI-PRIVATE!!"
_DM_SIZE = 220
_COLOR = {"MONOCHROME": 1, "COLOR": 2}
_DUPLEX = {"SIMPLEX": 1, "DUPLEX_LONG_EDGE": 2, "DUPLEX_SHORT_EDGE": 3}
_PAPER = {"LETTER": 1, "LEGAL": 5, "A4": 9}
_COLOR_LABEL = {1: "Black and white", 2: "Color"}
_DUPLEX_NAME = {1: "SIMPLEX", 2: "DUPLEX_LONG_EDGE", 3: "DUPLEX_SHORT_EDGE"}
_DUPLEX_LABEL = {1: "One side", 2: "Both sides, long edge", 3: "Both sides, short edge"}
_PAPER_NAME = {1: "LETTER", 5: "LEGAL", 9: "A4"}
_PAPER_LABEL = {1: "Letter", 5: "Legal", 9: "A4"}
_DM_COLOR = 0x00000800
_DM_DUPLEX = 0x00001000
_DM_PAPERSIZE = 0x00000002

_sim_blob: dict[str, bytes] = {}
_sim_reg: dict[str, dict[str, Any]] = {}


class DevModeError(Exception):
    pass


def synthetic(color: int = 1, duplex: int = 2, paper: int = 1) -> bytes:
    """A Level 8 buffer with a private tail, used when Windows is not in the test."""
    buf = bytearray(_DM_SIZE + len(PRIVATE))
    name = "TraKoRi".encode("utf-16le")
    buf[:len(name)] = name
    buf[64:66] = (0x0401).to_bytes(2, "little")
    buf[68:70] = _DM_SIZE.to_bytes(2, "little")
    buf[70:72] = len(PRIVATE).to_bytes(2, "little")
    buf[76:80] = (_DM_PAPERSIZE | _DM_COLOR | _DM_DUPLEX).to_bytes(4, "little")
    buf[82:84] = int(paper).to_bytes(2, "little", signed=True)
    buf[96:98] = int(color).to_bytes(2, "little", signed=True)
    buf[98:100] = int(duplex).to_bytes(2, "little", signed=True)
    buf[_DM_SIZE:] = PRIVATE
    return bytes(buf)


def _default_registry() -> dict[str, Any]:
    return {
        "values": {
            "Tray2": {"t": 1, "s": "Letterhead"},
            "Finisher": {"t": 4, "n": 1},
        },
        "keys": {},
    }


def _whole(blob: bytes) -> bytes:
    if len(blob) < 100:
        raise DevModeError("The saved driver defaults are incomplete.")
    size = int.from_bytes(blob[68:70], "little")
    extra = int.from_bytes(blob[70:72], "little")
    total = size + extra
    if size < 100 or total > len(blob) or total < 100:
        raise DevModeError("The saved driver defaults are incomplete.")
    return bytes(blob[:total])


def describe(blob: bytes) -> dict[str, str]:
    raw = _whole(blob)
    color = int.from_bytes(raw[96:98], "little", signed=True)
    duplex = int.from_bytes(raw[98:100], "little", signed=True)
    paper = int.from_bytes(raw[82:84], "little", signed=True)
    return {
        "color_mode": "MONOCHROME" if color == 1 else "COLOR",
        "duplex": _DUPLEX_NAME.get(duplex, "DUPLEX_LONG_EDGE"),
        "paper": _PAPER_NAME.get(paper, ""),
        "color_label": _COLOR_LABEL.get(color, "Color"),
        "sides_label": _DUPLEX_LABEL.get(duplex, "Both sides, long edge"),
        "paper_label": _PAPER_LABEL.get(paper, ""),
    }


def mutate(blob: bytes, overrides: dict[str, Any] | None) -> bytes:
    """Change only the public color, sides, and paper. The private driver bytes stay as they are."""
    raw = bytearray(_whole(blob))
    fields = int.from_bytes(raw[76:80], "little")
    chosen = overrides or {}
    color = str(chosen.get("color_mode") or "")
    duplex = str(chosen.get("duplex") or "")
    paper = str(chosen.get("paper_size") or "")
    if color:
        if color not in _COLOR:
            raise DevModeError("Choose color or black and white.")
        raw[96:98] = _COLOR[color].to_bytes(2, "little", signed=True)
        fields |= _DM_COLOR
    if duplex:
        if duplex not in _DUPLEX:
            raise DevModeError("Choose one side or both sides.")
        raw[98:100] = _DUPLEX[duplex].to_bytes(2, "little", signed=True)
        fields |= _DM_DUPLEX
    if paper:
        if paper not in _PAPER:
            raise DevModeError("Choose Letter, Legal, or A4.")
        raw[82:84] = _PAPER[paper].to_bytes(2, "little", signed=True)
        fields |= _DM_PAPERSIZE
    raw[76:80] = fields.to_bytes(4, "little")
    return bytes(raw)


def txt_record(summary: dict[str, str], *, note: str) -> dict[str, str]:
    from .config import host_name, port
    return {
        "Color": "F" if summary.get("color_mode") == "MONOCHROME" else "T",
        "Duplex": "F" if summary.get("duplex") == "SIMPLEX" else "T",
        "adminurl": f"http://{host_name()}:{port()}",
        "note": note,
    }


def ipp_defaults(summary: dict[str, str]) -> dict[str, str]:
    duplex = summary.get("duplex") or ""
    sides = {
        "SIMPLEX": "one-sided",
        "DUPLEX_LONG_EDGE": "two-sided-long-edge",
        "DUPLEX_SHORT_EDGE": "two-sided-short-edge",
    }.get(duplex, "one-sided")
    return {
        "print-color-mode-default": "monochrome" if summary.get("color_mode") == "MONOCHROME" else "color",
        "sides-default": sides,
    }


def registry_count(registry: dict[str, Any] | None) -> int:
    if not registry:
        return 0
    total = len(registry.get("values") or {})
    for child in (registry.get("keys") or {}).values():
        total += registry_count(child)
    return total


def registry_json(registry: dict[str, Any]) -> str:
    return json.dumps(registry, separators=(",", ":"))


def launch_defaults(share: str) -> None:
    """Show the driver window on this PC and store the result as the shared defaults."""
    if edit_shared_defaults(share) == "cancel":
        raise DevModeError("The driver window was closed. Nothing was saved.")


def edit_shared_defaults(share: str) -> str:
    """Open the driver window here. Returns ok, or cancel when it was closed without saving."""
    if simulate() or not is_windows() or not share:
        return "ok"
    chosen = _prompt_shared_defaults(share)
    if chosen is None:
        return "cancel"
    try:
        _write_level8(share, chosen)
    except PermissionError:
        _apply_elevated(share, chosen)
    return "ok"


def _prompt_shared_defaults(share: str) -> bytes | None:
    """The driver's own window. None means it was closed without OK."""
    import ctypes
    from ctypes import wintypes

    class PrinterDefaults(ctypes.Structure):
        _fields_ = [
            ("pDatatype", ctypes.c_void_p),
            ("pDevMode", ctypes.c_void_p),
            ("DesiredAccess", wintypes.DWORD),
        ]

    winspool = ctypes.WinDLL("winspool.drv", use_last_error=True)
    winspool.OpenPrinterW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.HANDLE), ctypes.c_void_p]
    winspool.OpenPrinterW.restype = wintypes.BOOL
    winspool.ClosePrinter.argtypes = [wintypes.HANDLE]
    winspool.ClosePrinter.restype = wintypes.BOOL
    winspool.DocumentPropertiesW.argtypes = [
        wintypes.HWND, wintypes.HANDLE, wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD,
    ]
    winspool.DocumentPropertiesW.restype = ctypes.c_long
    handle = wintypes.HANDLE()
    defaults = PrinterDefaults()
    defaults.DesiredAccess = 0x000F000C
    opened = winspool.OpenPrinterW(share, ctypes.byref(handle), ctypes.byref(defaults))
    if not opened:
        opened = winspool.OpenPrinterW(share, ctypes.byref(handle), None)
    if not opened:
        raise DevModeError("That queue is not on this computer yet. Create the shared printer first.")
    try:
        size = int(winspool.DocumentPropertiesW(None, handle, share, None, None, 0))
        if size < 100:
            raise DevModeError("The driver window did not open on this computer.")
        mem = ctypes.create_string_buffer(size)
        if int(winspool.DocumentPropertiesW(None, handle, share, mem, None, 2)) < 0:
            raise DevModeError("The driver window did not open on this computer.")
        # 2 copy out, 8 copy in, 4 show the window. 1 is OK and 2 is Cancel.
        result = int(winspool.DocumentPropertiesW(None, handle, share, mem, mem, 14))
        if result == 2:
            return None
        if result != 1:
            raise DevModeError("The driver window did not open on this computer.")
        return _whole(mem.raw)
    finally:
        winspool.ClosePrinter(handle)


def capture(share: str) -> tuple[bytes, dict[str, Any]]:
    if simulate() or not is_windows():
        blob = _sim_blob.get(share) or synthetic()
        registry = copy.deepcopy(_sim_reg.get(share) or _default_registry())
        return bytes(blob), registry
    blob = _read_level8(share)
    return blob, _read_registry(share)


def apply(share: str, blob: bytes) -> None:
    raw = _whole(blob)
    if simulate() or not is_windows():
        _sim_blob[share] = raw
        return
    try:
        _write_level8(share, raw)
    except PermissionError:
        _apply_elevated(share, raw)


def copy_driver_data(source: str, dest: str, registry: dict[str, Any]) -> bool:
    if registry_count(registry) < 1:
        return False
    if simulate() or not is_windows():
        _sim_reg[dest] = copy.deepcopy(registry)
        return True
    try:
        _reg_copy(source, dest)
        return True
    except FileNotFoundError:
        _write_registry(dest, registry)
        return True


def write_registry(share: str, registry: dict[str, Any]) -> None:
    if registry_count(registry) < 1:
        return
    if simulate() or not is_windows():
        _sim_reg[share] = copy.deepcopy(registry)
        return
    try:
        _write_registry(share, registry)
    except PermissionError as exc:
        raise DevModeError("Windows needs permission to save the trays and finisher on this computer.") from exc


def _read_level8(share: str) -> bytes:
    import ctypes
    from ctypes import wintypes

    winspool = ctypes.WinDLL("winspool.drv")
    winspool.OpenPrinterW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.HANDLE), ctypes.c_void_p]
    winspool.OpenPrinterW.restype = wintypes.BOOL
    winspool.ClosePrinter.argtypes = [wintypes.HANDLE]
    winspool.ClosePrinter.restype = wintypes.BOOL
    winspool.GetPrinterW.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                     ctypes.POINTER(wintypes.DWORD)]
    winspool.GetPrinterW.restype = wintypes.BOOL
    handle = wintypes.HANDLE()
    if not winspool.OpenPrinterW(share, ctypes.byref(handle), None):
        raise DevModeError("That queue is not on this computer yet. Provision it first.")
    try:
        needed = wintypes.DWORD(0)
        winspool.GetPrinterW(handle, 8, None, 0, ctypes.byref(needed))
        if needed.value < ctypes.sizeof(ctypes.c_void_p):
            raise DevModeError("This printer has no default settings yet. Open Edit default settings and press OK.")
        buf = ctypes.create_string_buffer(needed.value)
        if not winspool.GetPrinterW(handle, 8, buf, needed.value, ctypes.byref(needed)):
            code = ctypes.get_last_error() or 0
            if code == 5:
                raise PermissionError("Windows needs permission to read these driver defaults.")
            raise DevModeError("Windows did not return the driver defaults.")
        address = int.from_bytes(buf.raw[:ctypes.sizeof(ctypes.c_void_p)], "little")
        if not address:
            raise DevModeError("This printer has no default settings yet. Open Edit default settings and press OK.")
        head = ctypes.string_at(address, 72)
        size = int.from_bytes(head[68:70], "little")
        extra = int.from_bytes(head[70:72], "little")
        total = size + extra
        if total < 100:
            raise DevModeError("Windows returned incomplete driver defaults.")
        return _whole(ctypes.string_at(address, total))
    finally:
        winspool.ClosePrinter(handle)


def _write_level8(share: str, blob: bytes) -> None:
    import ctypes
    from ctypes import wintypes

    class Info(ctypes.Structure):
        _fields_ = [("pDevMode", ctypes.c_void_p)]

    class PrinterDefaults(ctypes.Structure):
        _fields_ = [
            ("pDatatype", ctypes.c_void_p),
            ("pDevMode", ctypes.c_void_p),
            ("DesiredAccess", wintypes.DWORD),
        ]

    winspool = ctypes.WinDLL("winspool.drv", use_last_error=True)
    winspool.OpenPrinterW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.HANDLE), ctypes.c_void_p]
    winspool.OpenPrinterW.restype = wintypes.BOOL
    winspool.ClosePrinter.argtypes = [wintypes.HANDLE]
    winspool.ClosePrinter.restype = wintypes.BOOL
    winspool.SetPrinterW.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
    winspool.SetPrinterW.restype = wintypes.BOOL
    handle = wintypes.HANDLE()
    defaults = PrinterDefaults()
    defaults.DesiredAccess = 0x000F000C
    opened = winspool.OpenPrinterW(share, ctypes.byref(handle), ctypes.byref(defaults))
    if not opened:
        opened = winspool.OpenPrinterW(share, ctypes.byref(handle), None)
    if not opened:
        raise DevModeError("That queue is not on this computer yet. Create the shared printer first.")
    mem = ctypes.create_string_buffer(blob)
    info = Info(ctypes.addressof(mem))
    try:
        if not winspool.SetPrinterW(handle, 8, ctypes.byref(info), 0):
            code = ctypes.get_last_error() or 0
            if code == 5:
                raise PermissionError("Windows needs permission to save these driver defaults.")
            raise DevModeError("Windows did not save the driver defaults.")
    finally:
        winspool.ClosePrinter(handle)


def _apply_elevated(share: str, blob: bytes) -> None:
    import os
    import secrets
    import tempfile
    from pathlib import Path

    from . import driverstore

    folder = Path(os.environ.get("TEMP", tempfile.gettempdir()))
    path = folder / f"trakori-devmode-{secrets.token_hex(8)}.bin"
    path.write_bytes(blob)
    script = (
        f"$blobPath = '{str(path).replace(chr(39), chr(39)*2)}'\r\n"
        f"$name = '{share.replace(chr(39), chr(39)*2)}'\r\n"
        "$bytes = [IO.File]::ReadAllBytes($blobPath)\r\n"
        "Add-Type -TypeDefinition @'\r\n"
        "using System;\r\nusing System.Runtime.InteropServices;\r\n"
        "public static class TraKoRiDevMode {\r\n"
        "  [StructLayout(LayoutKind.Sequential)]\r\n"
        "  public class PrinterDefaults {\r\n"
        "    public IntPtr pDatatype;\r\n"
        "    public IntPtr pDevMode;\r\n"
        "    public int DesiredAccess;\r\n"
        "  }\r\n"
        "  [DllImport(\"winspool.drv\", CharSet=CharSet.Unicode, SetLastError=true)]\r\n"
        "  public static extern bool OpenPrinter(string n, out IntPtr h, PrinterDefaults d);\r\n"
        "  [DllImport(\"winspool.drv\", SetLastError=true)]\r\n"
        "  public static extern bool SetPrinter(IntPtr h, uint level, IntPtr info, uint cmd);\r\n"
        "  [DllImport(\"winspool.drv\", SetLastError=true)]\r\n"
        "  public static extern bool ClosePrinter(IntPtr h);\r\n"
        "  public static void Apply(string printer, byte[] data) {\r\n"
        "    IntPtr h;\r\n"
        "    var access = new PrinterDefaults();\r\n"
        "    access.DesiredAccess = 0x000F000C;\r\n"
        "    if (!OpenPrinter(printer, out h, access)) throw new System.ComponentModel.Win32Exception();\r\n"
        "    IntPtr mem = Marshal.AllocHGlobal(data.Length);\r\n"
        "    Marshal.Copy(data, 0, mem, data.Length);\r\n"
        "    IntPtr info = Marshal.AllocHGlobal(IntPtr.Size);\r\n"
        "    Marshal.WriteIntPtr(info, mem);\r\n"
        "    try {\r\n"
        "      if (!SetPrinter(h, 8, info, 0)) throw new System.ComponentModel.Win32Exception();\r\n"
        "    } finally { Marshal.FreeHGlobal(mem); Marshal.FreeHGlobal(info); ClosePrinter(h); }\r\n"
        "  }\r\n"
        "}\r\n'@\r\n"
        "[TraKoRiDevMode]::Apply($name, $bytes)\r\n"
        "Remove-Item -LiteralPath $blobPath -Force\r\n"
    )
    try:
        ok, message = driverstore.run_elevated(script)
    finally:
        path.unlink(missing_ok=True)
    if not ok:
        raise DevModeError(message or "Windows did not save the driver defaults.")


def _printer_key(share: str) -> str:
    return rf"SYSTEM\CurrentControlSet\Control\Print\Printers\{share}\PrinterDriverData"


def _read_registry(share: str) -> dict[str, Any]:
    import winreg

    try:
        key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _printer_key(share))
    except FileNotFoundError:
        return {"values": {}, "keys": {}}
    except OSError as exc:
        raise DevModeError("Windows did not return the tray and finisher settings.") from exc
    try:
        return _read_key(key)
    finally:
        winreg.CloseKey(key)


def _read_key(key: Any) -> dict[str, Any]:
    import winreg

    values: dict[str, Any] = {}
    index = 0
    while True:
        try:
            name, data, kind = winreg.EnumValue(key, index)
        except OSError:
            break
        values[str(name)] = _pack(kind, data)
        index += 1
    keys: dict[str, Any] = {}
    index = 0
    while True:
        try:
            child_name = winreg.EnumKey(key, index)
        except OSError:
            break
        child = winreg.OpenKey(key, child_name)
        try:
            keys[str(child_name)] = _read_key(child)
        finally:
            winreg.CloseKey(child)
        index += 1
    return {"values": values, "keys": keys}


def _pack(kind: int, data: Any) -> dict[str, Any]:
    if kind in (1, 2):
        return {"t": kind, "s": str(data)}
    if kind == 7:
        return {"t": kind, "m": [str(item) for item in data]}
    if kind in (4, 11):
        return {"t": kind, "n": int(data)}
    raw = data if isinstance(data, bytes) else str(data).encode()
    return {"t": kind, "b": base64.b64encode(raw).decode("ascii")}


def _write_registry(share: str, registry: dict[str, Any]) -> None:
    import winreg

    key = winreg.CreateKey(winreg.HKEY_LOCAL_MACHINE, _printer_key(share))
    try:
        _write_key(key, registry)
    finally:
        winreg.CloseKey(key)


def _write_key(key: Any, registry: dict[str, Any]) -> None:
    import winreg

    for name, packed in (registry.get("values") or {}).items():
        kind = int(packed.get("t") or 1)
        if "s" in packed:
            winreg.SetValueEx(key, name, 0, kind, packed["s"])
        elif "m" in packed:
            winreg.SetValueEx(key, name, 0, kind, list(packed["m"]))
        elif "n" in packed:
            winreg.SetValueEx(key, name, 0, kind, int(packed["n"]))
        else:
            winreg.SetValueEx(key, name, 0, kind, base64.b64decode(packed.get("b") or ""))
    for name, child in (registry.get("keys") or {}).items():
        sub = winreg.CreateKey(key, name)
        try:
            _write_key(sub, child)
        finally:
            winreg.CloseKey(sub)


def _save_printer_settings(share: str, dest: Path) -> bool:
    """Read this queue's defaults the same way Windows copies a printer."""
    import subprocess

    dest.unlink(missing_ok=True)
    try:
        subprocess.run(
            ["rundll32.exe", "printui.dll,PrintUIEntry", "/Ss", "/n", share, "/a", str(dest), "d", "g"],
            timeout=45, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return dest.is_file() and dest.stat().st_size > 0


def install_duplicate(source: str, dest: str, blob: bytes) -> None:
    """Add the copy and its defaults in one Windows permission prompt."""
    if simulate() or not is_windows():
        return
    import os
    import tempfile
    from pathlib import Path

    from . import driverstore, spooler

    def quote(value: str) -> str:
        return "'" + value.replace("'", "''") + "'"

    folder = Path(os.environ.get("TEMP", tempfile.gettempdir()))
    settings = folder / "trakori-printer-settings.dat"
    progress = folder / "trakori-driver-setup.txt"
    saved = _save_printer_settings(source, settings)
    restore = ""
    if saved:
        restore = (
            f"'added' | Set-Content -Encoding utf8 {quote(str(progress))}\r\n"
            "Start-Process -FilePath rundll32.exe -ArgumentList "
            "'printui.dll,PrintUIEntry','/Sr','/n',$q,'/a',$settings,'d','g','r' "
            "-Wait -WindowStyle Hidden\r\n"
        )
    script = (
        "$ErrorActionPreference = 'Stop'\r\n"
        f"$src = Get-Printer -Name {quote(source)}\r\n"
        f"$q = {quote(dest)}\r\n"
        f"$settings = {quote(str(settings))}\r\n"
        "$kept = @(Get-CimInstance Win32_Printer | Where-Object { ($_.Attributes -band 4) -and $_.Name -ne $q } | Select-Object -First 1 -ExpandProperty Name)\r\n"
        "$srcPort = Get-PrinterPort -Name $src.PortName -ErrorAction SilentlyContinue\r\n"
        "$portName = $src.PortName\r\n"
        "if ($srcPort -and $srcPort.PrinterHostAddress) {\r\n"
        "  $suffix = -join ($q.ToCharArray() | Where-Object { $_ -match '[A-Za-z0-9]' })\r\n"
        "  if (-not $suffix) { $suffix = 'Copy' }\r\n"
        "  if ($suffix.Length -gt 24) { $suffix = $suffix.Substring(0, 24) }\r\n"
        "  $portName = 'IP_' + $srcPort.PrinterHostAddress + '_' + $suffix\r\n"
        "  $number = $srcPort.PortNumber\r\n"
        "  if (-not $number) { $number = 9100 }\r\n"
        "  if (-not (Get-PrinterPort -Name $portName -ErrorAction SilentlyContinue)) {\r\n"
        "    Add-PrinterPort -Name $portName -PrinterHostAddress $srcPort.PrinterHostAddress -PortNumber $number\r\n"
        "  }\r\n"
        "}\r\n"
        "if (Get-Printer -Name $q -ErrorAction SilentlyContinue) {\r\n"
        "  Set-Printer -Name $q -DriverName $src.DriverName -PortName $portName -Shared:$true -ShareName $q\r\n"
        "} else {\r\n"
        "  Add-Printer -Name $q -DriverName $src.DriverName -PortName $portName -Shared:$true -ShareName $q\r\n"
        "}\r\n"
        "if ($kept) {\r\n"
        "  $back = Get-CimInstance Win32_Printer | Where-Object { $_.Name -eq $kept } | Select-Object -First 1\r\n"
        "  if ($back) { Invoke-CimMethod -InputObject $back -MethodName SetDefaultPrinter | Out-Null }\r\n"
        "}\r\n"
        "if (-not (Get-Printer -Name $q -ErrorAction SilentlyContinue)) {\r\n"
        "  throw 'Windows did not add the copy of this driver.'\r\n"
        "}\r\n"
        f"{restore}"
    )
    try:
        ok, message = driverstore.run_elevated(
            script,
            cancelled="Windows asked for permission to copy this driver, and that was cancelled.",
        )
    finally:
        settings.unlink(missing_ok=True)
    if ok:
        return
    if spooler.queue_installed(dest):
        return
    raise DevModeError(message or "Windows did not copy this driver.")


def _reg_copy(source: str, dest: str) -> None:
    src = rf"HKLM\{_printer_key(source)}"
    dst = rf"HKLM\{_printer_key(dest)}"
    done = subprocess.run(["reg", "copy", src, dst, "/s", "/f"], capture_output=True, text=True, timeout=60)
    detail = (done.stderr or done.stdout or "").strip()
    if done.returncode == 0:
        return
    if "denied" in detail.lower() or done.returncode == 5:
        raise PermissionError(detail or "Windows needs permission to copy the tray and finisher settings.")
    raise FileNotFoundError(detail or "The source driver has no tray settings to copy.")
