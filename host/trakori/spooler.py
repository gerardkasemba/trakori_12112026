"""Windows print spooler: TCP/IP ports, shared queues, and finisher notes."""
from __future__ import annotations

import json
import subprocess
import time
from typing import Any

from .config import is_windows, simulate
from .hidden import run as hidden_run


class SpoolerError(Exception):
    def __init__(self, message: str, raw: str = "") -> None:
        super().__init__(message)
        self.raw = raw or message


def plain_error(text: str) -> str:
    """A sentence for the page. The activity log keeps the original text."""
    raw = str(text or "").strip()
    low = raw.lower()
    if any(bit in low for bit in (
        "access is denied", "access was denied", "access denied",
        "unauthorizedaccessexception", "0x80070005",
    )):
        return "TraKoRi needs administrator rights for this."
    if any(bit in low for bit in (
        "no longer in the queue", "cannot find the job", "specified job",
        "job was not found", "already finished", "already completed",
    )):
        return "That job has already finished."
    if any(bit in low for bit in (
        "that queue is not on this pc", "cannot find the printer",
        "specified printer", "queue not found", "no matching",
    )):
        return "That printer is not on this PC."
    if "fullyqualifiederrorid" in low or "categoryinfo" in low or "\n" in raw or len(raw) > 180:
        return _short_spooler_error(raw) or "That could not be changed."
    return raw or "That could not be changed."


def _short_spooler_error(raw: str) -> str:
    """The one sentence inside a PowerShell error, without the stack trace."""
    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith("+") or line.lower().startswith("at line"):
            continue
        low = line.lower()
        if low.startswith("categoryinfo") or "fullyqualifiederrorid" in low:
            continue
        if ":" in line:
            left, right = line.split(":", 1)
            label = left.strip()
            if right.strip() and (" " not in label or label.endswith("Exception")):
                line = right.strip()
        if len(line) > 180:
            line = line[:177].rstrip() + "..."
        return line
    return ""


_queue_seen: dict[str, tuple[float, bool]] = {}
_installed_names: set[str] | None = None
_installed_at = 0.0
_spooler_at = 0.0
_spooler_ok = False


def remember_queue(share: str, installed: bool) -> None:
    if not share:
        return
    _queue_seen[share] = (time.monotonic(), installed)
    if _installed_names is None:
        return
    if installed:
        _installed_names.add(share)
    else:
        _installed_names.discard(share)


def _installed_queue_names() -> set[str]:
    """Every queue Windows has, from one lookup. A page must not start PowerShell once per copier."""
    global _installed_names, _installed_at
    now = time.monotonic()
    if _installed_names is not None and now - _installed_at < 30:
        return _installed_names
    if simulate() or not is_windows():
        return set(_installed_names or ())
    try:
        text = _ps("@(Get-Printer | Select-Object -ExpandProperty Name) -join [char]10")
    except SpoolerError:
        return set(_installed_names or ())
    names = {line.strip() for line in text.splitlines() if line.strip()}
    _installed_names = names
    _installed_at = now
    return names


def _ps(script: str, timeout: int = 60, env: dict[str, str] | None = None) -> str:
    if simulate():
        return "simulated"
    import os
    full_env = os.environ.copy()
    if env:
        full_env.update(env)
    try:
        done = hidden_run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, text=True, timeout=timeout, env=full_env,
        )
    except subprocess.TimeoutExpired as exc:
        raise SpoolerError("Windows did not answer in time. Try again.") from exc
    except (OSError, subprocess.SubprocessError) as exc:
        raise SpoolerError(str(exc)) from exc
    if done.returncode != 0:
        detail = (done.stderr or done.stdout or "").strip()
        raise SpoolerError(plain_error(detail), raw=detail or f"PowerShell failed ({done.returncode})")
    return (done.stdout or "").strip()


def _quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def create_port(ip: str, port: int) -> str:
    name = f"IP_{ip}"
    if port == 515:
        script = (
            f"$n={_quote(name)}; $ip={_quote(ip)}; "
            "if (-not (Get-PrinterPort -Name $n -ErrorAction SilentlyContinue)) { "
            "Add-PrinterPort -Name $n -LprHostAddress $ip -LprQueueName 'lp' }"
        )
    else:
        number = f" -PortNumber {int(port)}" if int(port) != 9100 else ""
        script = (
            f"$n={_quote(name)}; $ip={_quote(ip)}; "
            "if (-not (Get-PrinterPort -Name $n -ErrorAction SilentlyContinue)) { "
            f"Add-PrinterPort -Name $n -PrinterHostAddress $ip{number} }}"
        )
    _ps(script)
    return name


def queue_driver(share: str) -> str:
    """The driver Windows attached to this queue."""
    if simulate() or not is_windows() or not share:
        return ""
    try:
        return _ps(f"(Get-Printer -Name {_quote(share)} -ErrorAction Stop).DriverName")
    except SpoolerError:
        return ""


def queue_settings(share: str) -> dict[str, str]:
    """Color, sides, and paper currently saved on the queue."""
    if simulate() or not share:
        return {}
    if not is_windows():
        from . import unixprint
        return unixprint.queue_settings(share)
    script = (
        f"$c = Get-PrintConfiguration -PrinterName {_quote(share)} -ErrorAction Stop; "
        "Write-Output $c.Color; Write-Output $c.DuplexingMode; Write-Output $c.PaperSize"
    )
    try:
        lines = [line.strip() for line in _ps(script).splitlines() if line.strip()]
    except SpoolerError:
        return {}
    if len(lines) < 3:
        return {}
    color = {"True": "Color", "False": "Black and white"}.get(lines[0], "")
    sides = {
        "OneSided": "One side",
        "TwoSidedLongEdge": "Both sides, long edge",
        "TwoSidedShortEdge": "Both sides, short edge",
    }.get(lines[1], "")
    paper = lines[2] if lines[2] not in {"", "Custom"} else ""
    return {"color_label": color, "sides_label": sides, "paper_label": paper}


def clone_queue(source: str, share: str) -> str:
    """A second shared queue on the same port, using the driver already on the original."""
    if simulate():
        remember_queue(share, True)
        return ""
    if not is_windows():
        from . import unixprint
        driver = unixprint.clone_queue(source, share)
        remember_queue(share, True)
        return driver
    script = (
        "$ErrorActionPreference = 'Stop'; "
        f"$src = Get-Printer -Name {_quote(source)} -ErrorAction Stop; "
        f"$q = {_quote(share)}; "
        "if (Get-Printer -Name $q -ErrorAction SilentlyContinue) { "
        "Set-Printer -Name $q -DriverName $src.DriverName -PortName $src.PortName -Shared:$true -ShareName $q } "
        "else { Add-Printer -Name $q -DriverName $src.DriverName -PortName $src.PortName "
        "-Shared:$true -ShareName $q }; "
        "Write-Output $src.DriverName"
    )
    text = _ps(script, timeout=120)
    remember_queue(share, True)
    return text.splitlines()[0].strip() if text else ""


def queue_script(share: str, driver: str, port_name: str, inf: str = "") -> str:
    """Install the driver, then share the queue. A packaged driver is added with pnputil, not -InfPath first."""
    if inf:
        stage = _stage_driver("$d", _quote(inf))
    else:
        stage = (
            "if (-not (Get-PrinterDriver -Name $d -ErrorAction SilentlyContinue)) { "
            "Add-PrinterDriver -Name $d }"
        )
    return (
        f"$q={_quote(share)}; $d={_quote(driver)}; $p={_quote(port_name)}; "
        + stage
        + "; if (Get-Printer -Name $q -ErrorAction SilentlyContinue) { "
        "Set-Printer -Name $q -DriverName $d -PortName $p -Shared:$true -ShareName $q } "
        "else { Add-Printer -Name $q -DriverName $d -PortName $p -Shared:$true -ShareName $q }"
    )


def create_queue(share: str, driver: str, port_name: str, inf: str = "") -> str:
    driver_name = _quote(driver)
    queue = _quote(share)
    port = _quote(port_name)
    if inf:
        # Package-aware drivers reject Add-PrinterDriver -InfPath. Stage with pnputil first.
        stage = _stage_driver(driver_name, _quote(inf))
    else:
        stage = (
            f"if (-not (Get-PrinterDriver -Name {driver_name} -ErrorAction SilentlyContinue)) {{ "
            f"Add-PrinterDriver -Name {driver_name} }}"
        )
    script = (
        "$ErrorActionPreference = 'Stop'; "
        f"{stage}; "
        f"if (Get-Printer -Name {queue} -ErrorAction SilentlyContinue) {{ "
        f"Set-Printer -Name {queue} -DriverName {driver_name} -PortName {port} -Shared:$true -ShareName {queue} }} "
        f"else {{ Add-Printer -Name {queue} -DriverName {driver_name} -PortName {port} "
        f"-Shared:$true -ShareName {queue} }}"
    )
    _ps(script, timeout=180)
    try:
        _ps(
            f"Set-Printer -Name {_quote(share)} -RenderingMode SSR -Shared:$true -ShareName {_quote(share)}"
        )
    except SpoolerError:
        pass
    remember_queue(share, True)
    return share


def queue_defaults_script(share: str, driver: str, port_name: str, *, color: bool, duplex: str, paper: str,
                          code_file: str = "") -> str:
    """One elevated script. The code stays in a file this script deletes, not in the script itself."""
    color_flag = "$true" if color else "$false"
    script = (
        f"$q={_quote(share)}; $d={_quote(driver)}; $p={_quote(port_name)}; "
        "if (-not (Get-PrinterDriver -Name $d -ErrorAction SilentlyContinue)) { Add-PrinterDriver -Name $d }; "
        "if (Get-Printer -Name $q -ErrorAction SilentlyContinue) { "
        "Set-Printer -Name $q -DriverName $d -PortName $p -Shared:$true -ShareName $q } "
        "else { Add-Printer -Name $q -DriverName $d -PortName $p -Shared:$true -ShareName $q }; "
        "Set-Printer -Name $q -RenderingMode SSR -Shared:$true -ShareName $q; "
        f"$name = $q; Set-PrintConfiguration -PrinterName $name -Color {color_flag} "
        f"-DuplexingMode {_quote(duplex)} -PaperSize {_quote(paper)}; "
    )
    if not code_file:
        return script
    return script + (
        f"$code = ''; $secret = {_quote(code_file)}; "
        "if (Test-Path -LiteralPath $secret) { $code = [IO.File]::ReadAllText($secret); "
        "Remove-Item -LiteralPath $secret -Force }; "
        "if ($code) { $cfg = Get-PrintConfiguration -PrinterName $name; $xml = [string]$cfg.PrintTicketXml; "
        "if ($xml -and $xml.Contains('psf:PrintTicket')) { "
        "$safe = [System.Security.SecurityElement]::Escape($code); "
        "$node = '<psf:ParameterInit name=\"psk:JobPasscode\"><psf:Value xsi:type=\"xsd:string\">' + $safe + '</psf:Value></psf:ParameterInit>'; "
        "if ($xml.Contains('psk:JobPasscode')) { "
        "$xml = [regex]::Replace($xml, '<psf:ParameterInit name=\"psk:JobPasscode\">[\\s\\S]*?</psf:ParameterInit>', $node) } "
        "else { $xml = $xml.Replace('</psf:PrintTicket>', $node + '</psf:PrintTicket>') }; "
        "Set-PrintConfiguration -PrinterName $name -PrintTicketXml $xml } }"
    )


def apply_queue_defaults(share: str, driver: str, port_name: str, *, color: bool, duplex: str, paper: str,
                        code: str = "") -> None:
    """Save color, sides, paper, and a code on the shared queue. Everyone printing through it gets them."""
    if simulate():
        return
    if not is_windows():
        from . import unixprint
        unixprint.apply_defaults(share, {
            "color_mode": "COLOR" if color else "MONOCHROME",
            "duplex": {
                "OneSided": "SIMPLEX",
                "TwoSidedLongEdge": "DUPLEX_LONG_EDGE",
                "TwoSidedShortEdge": "DUPLEX_SHORT_EDGE",
            }.get(duplex, duplex),
            "paper": {"Letter": "LETTER", "Legal": "LEGAL", "A4": "A4"}.get(paper, paper),
        })
        return
    create_queue(share, driver, port_name)
    script = r"""
$ErrorActionPreference = 'Stop'
$name = $env:TRAKORI_QUEUE
$color = $env:TRAKORI_COLOR -eq '1'
Set-PrintConfiguration -PrinterName $name -Color $color -DuplexingMode $env:TRAKORI_SIDES -PaperSize $env:TRAKORI_PAPER
if ($env:TRAKORI_QUEUE_CODE) {
  $cfg = Get-PrintConfiguration -PrinterName $name
  $xml = [string]$cfg.PrintTicketXml
  if ($xml -and $xml.Contains('psf:PrintTicket')) {
    $safe = [System.Security.SecurityElement]::Escape($env:TRAKORI_QUEUE_CODE)
    $node = '<psf:ParameterInit name="psk:JobPasscode"><psf:Value xsi:type="xsd:string">' + $safe + '</psf:Value></psf:ParameterInit>'
    if ($xml.Contains('psk:JobPasscode')) {
      $xml = [regex]::Replace($xml, '<psf:ParameterInit name="psk:JobPasscode">[\s\S]*?</psf:ParameterInit>', $node)
    } else {
      $xml = $xml.Replace('</psf:PrintTicket>', $node + '</psf:PrintTicket>')
    }
    Set-PrintConfiguration -PrinterName $name -PrintTicketXml $xml
  }
}
"""
    _ps(script, timeout=120, env={
        "TRAKORI_QUEUE": share,
        "TRAKORI_COLOR": "1" if color else "0",
        "TRAKORI_SIDES": duplex,
        "TRAKORI_PAPER": paper,
        "TRAKORI_QUEUE_CODE": code,
    })


def _stage_driver(driver_quoted: str, inf_quoted: str) -> str:
    """Put an uploaded driver in Windows only when that driver is not already installed.

    pnputil prints "already exists" on success. With ErrorAction Stop, PowerShell
    treats that text as a failure, so the call runs with Continue.
    """
    return (
        f"if (-not (Get-PrinterDriver -Name {driver_quoted} -ErrorAction SilentlyContinue)) {{ "
        f"$pref = $ErrorActionPreference; $ErrorActionPreference = 'Continue'; "
        f"$pn = (& pnputil.exe /add-driver {inf_quoted} /install 2>&1 | Out-String).Trim(); "
        f"$ErrorActionPreference = 'Stop'; "
        f"if (-not (Get-PrinterDriver -Name {driver_quoted} -ErrorAction SilentlyContinue)) {{ "
        f"try {{ Add-PrinterDriver -Name {driver_quoted} -ErrorAction Stop }} catch {{ }} }}; "
        f"if (-not (Get-PrinterDriver -Name {driver_quoted} -ErrorAction SilentlyContinue)) {{ "
        f"try {{ Add-PrinterDriver -Name {driver_quoted} -InfPath {inf_quoted} -ErrorAction Stop }} "
        f"catch {{ $pn = ($pn + ' ' + $_.Exception.Message).Trim() }} }}; "
        f"if (-not (Get-PrinterDriver -Name {driver_quoted} -ErrorAction SilentlyContinue)) {{ "
        f"throw ('Windows did not add the driver. ' + $pn) }} }}"
    )


def refresh_queues_script(shares: list[str], driver: str, inf: str) -> str:
    """Install one print driver, then point each existing queue at that driver."""
    driver_name = _quote(driver)
    stage = ""
    if inf:
        inf_quoted = _quote(inf)
        stage = _stage_driver(driver_name, inf_quoted)
    updates = []
    for share in shares:
        if not share:
            continue
        queue = _quote(share)
        updates.append(
            f"if (Get-Printer -Name {queue} -ErrorAction SilentlyContinue) {{ "
            f"Set-Printer -Name {queue} -DriverName {driver_name} -RenderingMode SSR -Shared:$true -ShareName {queue} "
            f"}} else {{ throw 'The queue {share} is not on this PC.' }}"
        )
    if not updates:
        return ""
    return "$ErrorActionPreference = 'Stop'; " + stage + " ".join(updates)


def refresh_driver(share: str, driver: str, inf: str = "") -> None:
    """Point an existing shared queue at a driver. A failure is reported, not ignored."""
    if simulate() or not share:
        return
    script = refresh_queues_script([share], driver, inf)
    if script:
        _ps(script, timeout=180)


def update_port(share: str, ip: str, port: int) -> str:
    if simulate():
        return f"IP_{ip}"
    if not is_windows():
        from . import unixprint
        return unixprint.update_port(share, ip, port)
    port_name = create_port(ip, port)
    _ps(f"Set-Printer -Name {_quote(share)} -PortName {_quote(port_name)}")
    return port_name


def spooler_running() -> bool:
    global _spooler_at, _spooler_ok
    if simulate():
        return True
    now = time.monotonic()
    if now - _spooler_at < 30:
        return _spooler_ok
    if not is_windows():
        from . import unixprint
        _spooler_ok = unixprint.spooler_running()
    else:
        try:
            done = hidden_run(
                ["sc", "query", "Spooler"], capture_output=True, text=True, timeout=8,
            )
        except (OSError, subprocess.SubprocessError):
            done = None
        _spooler_ok = bool(done and "RUNNING" in (done.stdout or "").upper())
    _spooler_at = now
    return _spooler_ok


def write_finishers(share: str, finishers: list[str]) -> str:
    """Record detected accessories on the queue. Binary DEVMODE layouts differ by driver."""
    if simulate() or not finishers:
        return "simulated" if simulate() else ""
    text = "; ".join(finishers).replace("'", "''")
    key = f"HKLM:\\SYSTEM\\CurrentControlSet\\Control\\Print\\Printers\\{share}\\PrinterDriverData"
    script = (
        f"$k={_quote(key)}; "
        "if (-not (Test-Path $k)) { New-Item -Path $k -Force | Out-Null }; "
        f"New-ItemProperty -Path $k -Name 'TraKoRiFinishers' -Value '{text}' -PropertyType String -Force | Out-Null"
    )
    try:
        return _ps(script)
    except SpoolerError as exc:
        return str(exc)


def remove_queue(share: str) -> None:
    """Delete one shared printer from this computer. The copier itself is left alone."""
    if simulate() or not share:
        return
    if not is_windows():
        from . import unixprint
        unixprint.remove_queue(share)
        remember_queue(share, False)
        return
    _ps(
        f"$q={_quote(share)}; "
        "if (Get-Printer -Name $q -ErrorAction SilentlyContinue) { Remove-Printer -Name $q }"
    )
    remember_queue(share, False)


def remove_port(name: str) -> None:
    """Drop a TraKoRi port after its last queue is gone."""
    if simulate() or not name or not is_windows():
        return
    try:
        _ps(
            f"$p={_quote(name)}; "
            "if (Get-PrinterPort -Name $p -ErrorAction SilentlyContinue) { "
            "$busy = @(Get-Printer | Where-Object { $_.PortName -eq $p }); "
            "if (-not $busy) { Remove-PrinterPort -Name $p } }"
        )
    except SpoolerError:
        return


def printer_driver_installed(name: str) -> bool:
    """True when Windows already lists this print driver."""
    if simulate() or not name or not is_windows():
        return False
    try:
        text = _ps(f"(Get-PrinterDriver -Name {_quote(name)} -ErrorAction Stop).Name")
    except SpoolerError:
        return False
    return bool(text)


def queue_installed(share: str) -> bool:
    if simulate() or not share:
        return False
    cached = _queue_seen.get(share)
    if cached and time.monotonic() - cached[0] < 30:
        return cached[1]
    if not is_windows():
        from . import unixprint
        found = unixprint.queue_installed(share)
    else:
        found = share in _installed_queue_names()
    remember_queue(share, found)
    return found


def test_page_script() -> str:
    """Print two pages with the queue's saved driver settings, including black and white."""
    return r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
Add-Type -ReferencedAssemblies System.Drawing -TypeDefinition @'
using System;
using System.Drawing;
using System.Runtime.InteropServices;
public static class TraKoRiDev {
  [StructLayout(LayoutKind.Sequential, CharSet=CharSet.Unicode)]
  struct DocInfo {
    public int cbSize;
    [MarshalAs(UnmanagedType.LPWStr)] public string docName;
    [MarshalAs(UnmanagedType.LPWStr)] public string output;
    [MarshalAs(UnmanagedType.LPWStr)] public string datatype;
    public int type;
  }
  [DllImport("winspool.drv", CharSet=CharSet.Unicode, SetLastError=true)]
  static extern bool OpenPrinter(string name, out IntPtr handle, IntPtr defaults);
  [DllImport("winspool.drv", SetLastError=true)]
  static extern bool ClosePrinter(IntPtr handle);
  [DllImport("winspool.drv", CharSet=CharSet.Unicode, SetLastError=true)]
  static extern int DocumentProperties(IntPtr hwnd, IntPtr handle, string name, IntPtr output, IntPtr input, int mode);
  [DllImport("kernel32.dll", SetLastError=true)]
  static extern IntPtr GlobalAlloc(uint flags, UIntPtr bytes);
  [DllImport("kernel32.dll")]
  static extern IntPtr GlobalLock(IntPtr handle);
  [DllImport("kernel32.dll")]
  static extern bool GlobalUnlock(IntPtr handle);
  [DllImport("kernel32.dll")]
  static extern IntPtr GlobalFree(IntPtr handle);
  [DllImport("gdi32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
  static extern IntPtr CreateDC(string driver, string device, string output, IntPtr devmode);
  [DllImport("gdi32.dll")]
  static extern bool DeleteDC(IntPtr hdc);
  [DllImport("gdi32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
  static extern int StartDoc(IntPtr hdc, ref DocInfo info);
  [DllImport("gdi32.dll")]
  static extern int StartPage(IntPtr hdc);
  [DllImport("gdi32.dll")]
  static extern int EndPage(IntPtr hdc);
  [DllImport("gdi32.dll")]
  static extern int EndDoc(IntPtr hdc);
  static IntPtr Defaults(string name) {
    IntPtr printer;
    if (!OpenPrinter(name, out printer, IntPtr.Zero))
      throw new InvalidOperationException("That share is not on this computer.");
    try {
      int size = DocumentProperties(IntPtr.Zero, printer, name, IntPtr.Zero, IntPtr.Zero, 0);
      if (size < 100) throw new InvalidOperationException("This driver has no saved settings yet.");
      IntPtr mem = GlobalAlloc(0x0042, (UIntPtr)size);
      if (mem == IntPtr.Zero) throw new InvalidOperationException("Windows did not keep the driver settings.");
      IntPtr locked = GlobalLock(mem);
      try {
        if (DocumentProperties(IntPtr.Zero, printer, name, locked, IntPtr.Zero, 2) < 0)
          throw new InvalidOperationException("Windows did not return the driver settings.");
      } finally { GlobalUnlock(mem); }
      return mem;
    } finally { ClosePrinter(printer); }
  }
  public static void ForceMono(IntPtr mem) {
    IntPtr locked = GlobalLock(mem);
    try {
      int fields = Marshal.ReadInt32(locked, 72);
      Marshal.WriteInt32(locked, 72, fields | 0x800);
      Marshal.WriteInt16(locked, 92, 1);
    } finally { GlobalUnlock(mem); }
  }
  public static void Print(string name, bool mono) {
    if (string.IsNullOrEmpty(name)) throw new InvalidOperationException("That share is not on this computer.");
    IntPtr mem = Defaults(name);
    try {
      if (mono) ForceMono(mem);
      IntPtr locked = GlobalLock(mem);
      IntPtr hdc = IntPtr.Zero;
      try {
        hdc = CreateDC("WINSPOOL", name, null, locked);
        if (hdc == IntPtr.Zero) throw new InvalidOperationException("Windows did not open that driver.");
        var info = new DocInfo();
        info.cbSize = Marshal.SizeOf(typeof(DocInfo));
        info.docName = "TraKoRi test page";
        if (StartDoc(hdc, ref info) <= 0) throw new InvalidOperationException("Windows did not print the test page.");
        for (int page = 1; page <= 2; page++) {
          if (StartPage(hdc) <= 0) throw new InvalidOperationException("Windows did not print the test page.");
          using (var g = Graphics.FromHdc(hdc)) {
            g.PageUnit = GraphicsUnit.Point;
            using (var font = new Font("Segoe UI", 28))
            using (var small = new Font("Segoe UI", 16)) {
              g.DrawString("TraKoRi test page", font, Brushes.Black, 40, 36);
              string note = mono ? "Black and white" : "Color";
              g.DrawString(note + ". Page " + page + " of 2.", small, Brushes.Black, 40, 90);
            }
            float x = 40;
            Brush[] blocks = mono
              ? new Brush[] { Brushes.Black, Brushes.DimGray, Brushes.Gray, Brushes.LightGray }
              : new Brush[] { Brushes.Black, Brushes.Cyan, Brushes.Magenta, Brushes.Yellow };
            foreach (var block in blocks) {
              g.FillRectangle(block, x, 150, 90, 90);
              x += 110;
            }
          }
          EndPage(hdc);
        }
        EndDoc(hdc);
      } finally {
        if (hdc != IntPtr.Zero) DeleteDC(hdc);
        GlobalUnlock(mem);
      }
    } finally { GlobalFree(mem); }
  }
}
'@
if (-not $env:TRAKORI_QUEUE) { throw 'That share is not on this computer.' }
[TraKoRiDev]::Print($env:TRAKORI_QUEUE, ($env:TRAKORI_MONO -eq '1'))
"""


def print_test_page(share: str, *, mono: bool = False) -> None:
    """Print through the driver. Black and white stays black and white."""
    if simulate():
        return
    if not is_windows():
        from . import unixprint
        unixprint.print_test_page(share)
        return
    _ps(test_page_script(), timeout=90, env={
        "TRAKORI_QUEUE": share,
        "TRAKORI_MONO": "1" if mono else "0",
    })


_SKIP_WHEN_EMPTY = {
    "Microsoft Print to PDF",
    "Microsoft XPS Document Writer",
    "Fax",
    "OneNote (Desktop)",
    "Send To OneNote 16",
}

_PRINTER_STATUS = {
    "Normal": "Ready",
    "Paused": "Paused",
    "Error": "Error",
    "PaperJam": "Paper jam",
    "PaperOut": "Out of paper",
    "Offline": "Offline",
    "Busy": "Busy",
    "Printing": "Printing",
    "TonerLow": "Toner low",
    "NoToner": "Out of toner",
    "DoorOpen": "Door open",
    "UserIntervention": "Needs attention",
    "OutputBinFull": "Output bin full",
    "WarmingUp": "Warming up",
    "PowerSave": "Power save",
}

_JOB_STATUS = {
    "None": "Waiting",
    "Normal": "Waiting",
    "Paused": "Stopped",
    "Printing": "Printing",
    "Spooling": "Receiving",
    "Deleting": "Removing",
    "Error": "Error",
    "Blocked": "Blocked",
    "Offline": "Offline",
    "PaperOut": "Out of paper",
    "Printed": "Printed",
    "UserIntervention": "Needs attention",
    "Restart": "Restarting",
    "Retained": "Held",
}


def _pretty(raw: str, table: dict[str, str]) -> str:
    text = str(raw or "").replace("|", " ").replace(",", " ")
    parts = [part.strip() for part in text.split() if part.strip()]
    if not parts:
        return "Ready"
    return ", ".join(table.get(part, part) for part in parts)


def _as_list(value: Any) -> list:
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        return [value]
    return []


_JOB_BITS = (
    (0x1, "Paused"),
    (0x2, "Error"),
    (0x4, "Deleting"),
    (0x8, "Spooling"),
    (0x10, "Printing"),
    (0x20, "Offline"),
    (0x40, "Out of paper"),
    (0x80, "Printed"),
    (0x100, "Deleted"),
    (0x200, "Blocked"),
    (0x400, "Needs attention"),
    (0x800, "Restarting"),
)

_CIM_PRINTER = {
    1: "Other",
    2: "Unknown",
    3: "Ready",
    4: "Printing",
    5: "Warming up",
    6: "Stopped",
    7: "Offline",
}


def _job_bits(value: int) -> str:
    labels = [label for bit, label in _JOB_BITS if value & bit]
    return ", ".join(labels)


def list_queues(names: list[str] | None = None) -> list[dict[str, Any]]:
    """Print queues on this host. names limits the read to those queues."""
    if simulate():
        return []
    if names is not None and not names:
        return []
    if not is_windows():
        from . import unixprint
        queues = unixprint.list_queues()
        if names is None:
            return queues
        wanted = {name.casefold() for name in names}
        return [queue for queue in queues if str(queue.get("name") or "").casefold() in wanted]
    import base64
    payload = base64.b64encode("\n".join(names or []).encode()).decode()
    script = f"""
$ErrorActionPreference = 'Stop'
function To-Int([object]$value) {{
  $n = 0
  if ($null -eq $value) {{ return 0 }}
  if ($value -is [ValueType] -and $value -isnot [bool]) {{
    try {{ return [int]$value }} catch {{ return 0 }}
  }}
  if ([int]::TryParse([string]$value, [ref]$n)) {{ return $n }}
  return 0
}}
$raw = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{payload}'))
$names = @()
foreach ($n in ($raw -split "`n")) {{
  $trim = $n.Trim()
  if ($trim) {{ $names += $trim }}
}}
if (-not $raw.Trim()) {{
  $names = @(Get-Printer -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Name)
}}
$out = @()
foreach ($name in $names) {{
  $printer = Get-Printer -Name $name -ErrorAction SilentlyContinue
  if (-not $printer) {{ continue }}
  $items = @()
  foreach ($j in @(Get-PrintJob -PrinterName $name -ErrorAction SilentlyContinue)) {{
    $when = ''
    if ($j.SubmittedTime) {{ $when = ([datetime]$j.SubmittedTime).ToString('yyyy-MM-dd HH:mm') }}
    $items += [pscustomobject]@{{
      id = (To-Int $j.Id)
      document = [string]$j.DocumentName
      user = [string]$j.UserName
      computer = [string]$j.ComputerName
      status = [string]$j.JobStatus
      job_status = 0
      priority = (To-Int $j.Priority)
      pages = (To-Int $j.TotalPages)
      printed = (To-Int $j.PagesPrinted)
      submitted = $when
    }}
  }}
  $label = [string]$printer.PrinterStatus
  $paused = ($label -eq 'Paused')
  if ($paused) {{ $label = 'Normal' }}
  $out += [pscustomobject]@{{
    name = [string]$printer.Name
    share = [string]$printer.ShareName
    status = $label
    paused = $paused
    jobs = @($items)
  }}
}}
if ($out.Count -eq 0) {{ '[]' }}
elseif ($out.Count -eq 1) {{ '[' + (ConvertTo-Json -InputObject $out[0] -Depth 6 -Compress) + ']' }}
else {{ ConvertTo-Json -InputObject @($out) -Depth 6 -Compress }}
"""
    text = _ps(script, timeout=12)
    start = text.find("[")
    if start < 0:
        return []
    raw = json.loads(text[start:])
    queues = []
    for item in _as_list(raw):
        name = str(item.get("name") or "")
        if not name:
            continue
        jobs = []
        for job in _as_list(item.get("jobs")):
            bits = int(job.get("job_status") or 0)
            status = _job_bits(bits) if bits else _pretty(str(job.get("status") or ""), _JOB_STATUS)
            jobs.append({
                "id": int(job.get("id") or 0),
                "document": job.get("document") or "Document",
                "user": job.get("user") or "Unknown",
                "computer": job.get("computer") or "",
                "status": status or "Waiting",
                "stopped": bool(bits & 0x1) or "Paused" in status or "Stopped" in status,
                "priority": int(job.get("priority") or 1),
                "pages": int(job.get("pages") or 0),
                "printed": int(job.get("printed") or 0),
                "submitted": job.get("submitted") or "",
            })
        try:
            status = _CIM_PRINTER.get(int(item.get("status") or 0), "Ready")
        except (TypeError, ValueError):
            status = _pretty(str(item.get("status") or ""), _PRINTER_STATUS)
        paused = bool(item.get("paused"))
        if paused:
            status = "Paused" if status in {"Ready", "Unknown", "Other"} else f"{status}, Paused"
        if not jobs and name in _SKIP_WHEN_EMPTY:
            continue
        queues.append({
            "name": name,
            "share": item.get("share") or "",
            "status": status,
            "paused": paused,
            "jobs": jobs,
        })
    return queues


def job_action(printer: str, job_id: int, action: str, priority: int = 1) -> str:
    if action not in {"pause", "resume", "cancel", "priority", "next", "normal"}:
        raise SpoolerError("That action is not available.")
    if action == "next":
        priority = 99
    elif action == "normal":
        priority = 1
    if simulate():
        if action == "pause":
            return "Paused the job."
        if action == "resume":
            return "The job will print again."
        if action == "cancel":
            return "Removed the job."
        return "This job will print next." if int(priority) >= 99 else "This job is back to normal."
    if not is_windows():
        from . import unixprint
        return unixprint.job_action(printer, job_id, "priority" if action in {"next", "normal"} else action, priority)
    name = _quote(printer)
    jid = int(job_id)
    if action == "pause":
        _ps(f"Suspend-PrintJob -PrinterName {name} -ID {jid}")
        return "Paused the job."
    if action == "resume":
        _ps(f"Resume-PrintJob -PrinterName {name} -ID {jid}")
        return "The job will print again."
    if action == "cancel":
        _ps(f"Remove-PrintJob -PrinterName {name} -ID {jid}")
        return "Removed the job."
    level = max(1, min(99, int(priority)))
    _ps(_priority_script(name, jid, level))
    return "This job will print next." if level >= 99 else "This job is back to normal."


def _priority_script(printer: str, job_id: int, level: int) -> str:
    """Win32_PrintJob.Priority is read-only. The spooler itself accepts the change."""
    return """
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public class TraKoRiPrintJob {
    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    public struct SystemTime {
        public ushort Year, Month, DayOfWeek, Day, Hour, Minute, Second, Milliseconds;
    }
    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    public struct JobInfo {
        public uint JobId;
        public IntPtr PrinterName, MachineName, UserName, Document, Datatype, StatusText;
        public uint Status, Priority, Position, TotalPages, PagesPrinted;
        public SystemTime Submitted;
    }
    [StructLayout(LayoutKind.Sequential)]
    public struct PrinterDefaults {
        public IntPtr Datatype;
        public IntPtr DevMode;
        public uint DesiredAccess;
    }
    [DllImport("winspool.drv", CharSet = CharSet.Unicode, SetLastError = true)]
    static extern bool OpenPrinter(string name, out IntPtr printer, ref PrinterDefaults defaults);
    [DllImport("winspool.drv", SetLastError = true)]
    static extern bool ClosePrinter(IntPtr printer);
    [DllImport("winspool.drv", CharSet = CharSet.Unicode, SetLastError = true)]
    static extern bool GetJob(IntPtr printer, uint jobId, uint level, IntPtr job, uint bytes, out uint needed);
    [DllImport("winspool.drv", CharSet = CharSet.Unicode, SetLastError = true)]
    static extern bool SetJob(IntPtr printer, uint jobId, uint level, IntPtr job, uint command);
    public static void SetPriority(string printerName, uint jobId, uint priority) {
        var defaults = new PrinterDefaults();
        defaults.DesiredAccess = 0x000F000C;
        IntPtr printer;
        if (!OpenPrinter(printerName, out printer, ref defaults))
            throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());
        try {
            uint needed;
            GetJob(printer, jobId, 1, IntPtr.Zero, 0, out needed);
            if (needed == 0)
                throw new InvalidOperationException("That job is no longer in the queue.");
            IntPtr buffer = Marshal.AllocHGlobal((int)needed);
            try {
                if (!GetJob(printer, jobId, 1, buffer, needed, out needed))
                    throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());
                int offset = (int)Marshal.OffsetOf(typeof(JobInfo), "Priority");
                Marshal.WriteInt32(buffer, offset, (int)priority);
                if (!SetJob(printer, jobId, 1, buffer, 0))
                    throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());
            } finally {
                Marshal.FreeHGlobal(buffer);
            }
        } finally {
            ClosePrinter(printer);
        }
    }
}
'@
[TraKoRiPrintJob]::SetPriority(__PRINTER__, __JOB__, __LEVEL__)
""".replace("__PRINTER__", printer).replace("__JOB__", str(int(job_id))).replace("__LEVEL__", str(int(level)))


def clear_queue(printer: str) -> str:
    if simulate():
        return "Cleared the jobs waiting on this printer."
    if not is_windows():
        from . import unixprint
        return unixprint.clear_queue(printer)
    _ps(f"Get-PrintJob -PrinterName {_quote(printer)} -ErrorAction SilentlyContinue | Remove-PrintJob")
    return "Cleared the jobs waiting on this printer."


def set_queue_paused(printer: str, paused: bool) -> str:
    if simulate():
        return "Paused this printer." if paused else "This printer will print again."
    if not is_windows():
        from . import unixprint
        return unixprint.set_queue_paused(printer, paused)
    method = "Pause" if paused else "Resume"
    script = (
        f"$name={_quote(printer)}; "
        "$p = Get-CimInstance -ClassName Win32_Printer | Where-Object { $_.Name -eq $name }; "
        "if (-not $p) { throw 'That queue is not on this PC.' }; "
        f"Invoke-CimMethod -InputObject $p -MethodName {method} | Out-Null"
    )
    _ps(script)
    return "Paused this printer." if paused else "This printer will print again."


def rename_script(old: str, new: str) -> str:
    """Rename an existing queue. The share name is whatever was saved, not the model."""
    previous = _quote(old)
    queue = _quote(new)
    return (
        "$ErrorActionPreference = 'Stop'; "
        f"if (Get-Printer -Name {previous} -ErrorAction SilentlyContinue) {{ "
        f"Rename-Printer -Name {previous} -NewName {queue} }}; "
        f"Set-Printer -Name {queue} -Shared:$true -ShareName {queue}"
    )


def _rename_clause(previous: str, share: str) -> str:
    if not previous or previous == share:
        return ""
    return (
        f"if (Get-Printer -Name {_quote(previous)} -ErrorAction SilentlyContinue) {{ "
        f"Rename-Printer -Name {_quote(previous)} -NewName {_quote(share)} }};"
    )


def setup_script(printer: dict[str, Any], share: str, inf: str = "", previous: str = "") -> str:
    """One elevated script: put the uploaded driver in the store, then share the queue."""
    ip = str(printer["ip_address"])
    port = int(printer.get("port_number") or 9100)
    name = f"IP_{ip}"
    driver = _quote(str(printer["driver_name"]))
    queue = _quote(share)
    port_name = _quote(name)
    address = _quote(ip)
    if port == 515:
        port_cmd = (
            f"if (-not (Get-PrinterPort -Name {port_name} -ErrorAction SilentlyContinue)) {{ "
            f"Add-PrinterPort -Name {port_name} -LprHostAddress {address} -LprQueueName 'lp' }}"
        )
    else:
        # Port 9100 is the RAW default. Passing -PortNumber makes Windows reject the port
        # with "One or more specified parameters for this operation has an invalid value."
        number = f" -PortNumber {int(port)}" if int(port) != 9100 else ""
        port_cmd = (
            f"if (-not (Get-PrinterPort -Name {port_name} -ErrorAction SilentlyContinue)) {{ "
            f"Add-PrinterPort -Name {port_name} -PrinterHostAddress {address}{number} }}"
        )
    stage = (
        f"if (-not (Get-PrinterDriver -Name {driver} -ErrorAction SilentlyContinue)) {{ "
        f"Add-PrinterDriver -Name {driver} }}"
    )
    if inf:
        inf_quoted = _quote(inf)
        # Package-aware drivers reject Add-PrinterDriver -InfPath. Stage with pnputil,
        # then add by name. -InfPath stays as the last try for an older unpacked INF.
        stage = _stage_driver(driver, inf_quoted)
    return (
        "$ErrorActionPreference = 'Stop'; "
        f"{stage}; {port_cmd}; "
        f"{_rename_clause(previous, share)} "
        f"if (Get-Printer -Name {queue} -ErrorAction SilentlyContinue) {{ "
        f"Set-Printer -Name {queue} -DriverName {driver} -PortName {port_name} -Shared:$true -ShareName {queue} }} "
        f"else {{ Add-Printer -Name {queue} -DriverName {driver} -PortName {port_name} "
        f"-Shared:$true -ShareName {queue} }}; "
        f"try {{ Set-Printer -Name {queue} -RenderingMode SSR -Shared:$true -ShareName {queue} }} catch {{ }}"
    )


def provision(printer: dict[str, Any], share: str, inf: str = "") -> dict[str, Any]:
    if not simulate() and not is_windows():
        from . import unixprint
        return unixprint.provision(printer, share, inf)
    port_name = create_port(printer["ip_address"], int(printer.get("port_number") or 9100))
    create_queue(share, printer["driver_name"], port_name, inf)
    finisher_note = write_finishers(share, list(printer.get("finisher_capabilities") or []))
    return {"queue_name": share, "port_created": port_name, "driver_staged": printer["driver_name"],
            "finisher_note": finisher_note}

def enable_job_history() -> None:
    """Windows drops a job as soon as it prints. The print log is what History reads after that."""
    if simulate() or not is_windows():
        return
    _ps("wevtutil.exe sl Microsoft-Windows-PrintService/Operational /e:true", timeout=20)


def finished_jobs(names: list[str]) -> list[dict[str, Any]]:
    """Jobs Windows already finished on these queues. An empty or disabled log returns nothing."""
    if simulate() or not names:
        return []
    if not is_windows():
        from . import unixprint
        return unixprint.finished_jobs(names)
    import base64
    payload = base64.b64encode("\n".join(names).encode()).decode()
    script = f"""
$ErrorActionPreference = 'Stop'
$raw = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{payload}'))
$names = @{{}}
foreach ($n in ($raw -split "`n")) {{
  $trim = $n.Trim()
  if ($trim) {{ $names[$trim.ToLower()] = $true }}
}}
$events = @(Get-WinEvent -FilterHashtable @{{LogName='Microsoft-Windows-PrintService/Operational'; Id=307; StartTime=(Get-Date).AddDays(-14)}} -MaxEvents 80 -ErrorAction SilentlyContinue)
$out = @()
foreach ($e in $events) {{
  $p = @($e.Properties)
  if ($p.Count -lt 5) {{ continue }}
  $printer = [string]$p[4].Value
  if (-not $names.ContainsKey($printer.ToLower())) {{ continue }}
  $when = ''
  if ($e.TimeCreated) {{ $when = $e.TimeCreated.ToString('yyyy-MM-dd HH:mm') }}
  $out += [pscustomobject]@{{
    id = [string]$p[0].Value
    document = [string]$p[1].Value
    user = [string]$p[2].Value
    computer = [string]$p[3].Value
    printer = $printer
    pages = $(if ($p.Count -ge 8) {{ [string]$p[7].Value }} else {{ '0' }})
    submitted = $when
  }}
}}
if ($out.Count -eq 0) {{ '[]' }}
elseif ($out.Count -eq 1) {{ '[' + (ConvertTo-Json -InputObject $out[0] -Depth 4 -Compress) + ']' }}
else {{ ConvertTo-Json -InputObject @($out) -Depth 4 -Compress }}
"""
    try:
        text = _ps(script, timeout=12)
    except SpoolerError:
        return []
    start = text.find("[")
    if start < 0:
        return []
    try:
        raw = json.loads(text[start:])
    except json.JSONDecodeError:
        return []
    found = []
    for item in _as_list(raw):
        printer = str(item.get("printer") or "")
        if not printer:
            continue
        try:
            job_id = int(str(item.get("id") or "0").strip() or 0)
        except ValueError:
            job_id = 0
        try:
            pages = int(str(item.get("pages") or "0").strip() or 0)
        except ValueError:
            pages = 0
        found.append({
            "id": job_id,
            "document": item.get("document") or "Document",
            "user": item.get("user") or "Unknown",
            "computer": item.get("computer") or "",
            "printer": printer,
            "pages": pages,
            "submitted": item.get("submitted") or "",
        })
    return found


