"""The one-click Windows helper. It stages the driver on the client, then connects the share."""
from __future__ import annotations


def _ps_quote(value: str) -> str:
    """A PowerShell single-quoted string. An apostrophe in a share name stays data."""
    text = str(value).replace("\r", "").replace("\n", "")
    return text.replace("'", "''")


def _client_header(host: str) -> str:
    """Identity of the person at the keyboard, and a driver install that elevates only pnputil."""
    quoted = _ps_quote(host)
    return f"""$ErrorActionPreference = 'Stop'
$HostName = '{quoted}'
$quiet = $env:TRAKORI_QUIET -eq '1'
Add-Type -AssemblyName System.Windows.Forms
function Show-TraKoRi([string]$Message, [switch]$Important) {{
  if ($quiet -and -not $Important) {{ return }}
  if ($Message) {{ [System.Windows.Forms.MessageBox]::Show($Message, 'TraKoRi') | Out-Null }}
}}
$computerName = $env:COMPUTERNAME
$userName = $env:USERNAME
$taskUser = $env:USERNAME
try {{
  $console = [string](Get-CimInstance -ClassName Win32_ComputerSystem -ErrorAction Stop).UserName
  if ($console -and $console.Contains('\\')) {{
    $taskUser = $console
    $userName = $console
  }}
}} catch {{ }}
$elevated = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if ($elevated -and $userName -and ($userName -ne $env:USERNAME)) {{
  Show-TraKoRi "This window is running as $env:USERNAME, so the printer would be added for that account. Close it and open TraKoRi-Connect again. Do not use Run as administrator." -Important
  return
}}
function Get-TraKoRiFile([string]$Url, [string]$OutFile) {{
  $keyPath = Join-Path $env:ProgramData 'TraKoRi\\Client\\trust\\public.xml'
  if (-not (Test-Path -LiteralPath $keyPath)) {{ throw 'Open TraKoRi-Connect once so this PC can remember the office PC.' }}
  $req = [System.Net.HttpWebRequest]::Create($Url)
  $resp = $req.GetResponse()
  try {{
    $sig = $resp.Headers['X-TraKoRi-Signature']
    if (-not $sig) {{ throw 'The office PC did not sign this file.' }}
    $ms = New-Object System.IO.MemoryStream
    $resp.GetResponseStream().CopyTo($ms)
    $bytes = $ms.ToArray()
    $rsa = New-Object System.Security.Cryptography.RSACryptoServiceProvider
    $rsa.PersistKeyInCsp = $false
    $rsa.FromXmlString(([System.IO.File]::ReadAllText($keyPath)).Trim())
    $check = New-Object System.Security.Cryptography.RSAPKCS1SignatureDeformatter $rsa
    $check.SetHashAlgorithm('SHA256')
    $sha = [System.Security.Cryptography.SHA256]::Create()
    if (-not $check.VerifySignature($sha.ComputeHash($bytes), [Convert]::FromBase64String($sig))) {{
      throw 'TraKoRi refused this file. It was not signed by the office PC.'
    }}
    if ($OutFile) {{ [System.IO.File]::WriteAllBytes($OutFile, $bytes) }}
  }} finally {{
    $resp.Close()
  }}
}}
function Install-TraKoRiDriver([string]$Dest) {{
  $marker = Join-Path $Dest 'driver\\trakori-driver.txt'
  if (-not (Test-Path -LiteralPath $marker)) {{ throw 'The driver package did not say which file to install.' }}
  $relative = ((Get-Content -Raw -LiteralPath $marker).Trim() -replace '/', ([string][char]92))
  $infPath = Join-Path (Join-Path $Dest 'driver') $relative
  if (-not (Test-Path -LiteralPath $infPath)) {{ throw 'The driver file was not in the package.' }}
  if ($quiet) {{ throw 'Signing in cannot install a driver. Open TraKoRi-Connect again.' }}
  $runner = Join-Path $Dest 'install-driver.ps1'
  $quoted = $infPath.Replace("'", "''")
  Set-Content -LiteralPath $runner -Encoding ascii -Value "& pnputil.exe /add-driver '$quoted' /install; exit `$LASTEXITCODE"
  $proc = Start-Process -FilePath "$env:SystemRoot\\System32\\WindowsPowerShell\\v1.0\\powershell.exe" -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$runner`"" -Verb RunAs -Wait -PassThru
  if (-not $proc -or $proc.ExitCode -ne 0) {{ throw 'Windows did not install this driver. An administrator has to allow it.' }}
}}
"""


def connect_all_script(host: str, groups_on: bool = False, listen: int | None = None) -> str:
    """Add every shared queue for the signed-in person. Sign-in cannot install a new driver."""
    if groups_on:
        empty = (
            "No printer is assigned to this Windows account. "
            "On the TraKoRi host, open Users and put this user in a group that has a printer."
        )
    else:
        empty = "No shared printer is ready on the TraKoRi host yet."
    from .config import port as configured_port
    listen = configured_port() if listen is None else int(listen)
    return f"""# TraKoRi Connect
{_client_header(host)}
$printers = Invoke-RestMethod -Uri "http://${{HostName}}:{listen}/api/printers?computer=$([uri]::EscapeDataString($computerName))&user=$([uri]::EscapeDataString($userName))" -UseBasicParsing
$ready = @($printers | Where-Object {{ $_.status -eq 'ONLINE' -and $_.shared_name }})
$root = Join-Path $env:ProgramData 'TraKoRi\\Client'
New-Item -ItemType Directory -Force -Path $root | Out-Null
$stateFile = Join-Path $root 'connected.txt'
$known = @{{}}
if (Test-Path $stateFile) {{
  foreach ($line in Get-Content $stateFile) {{
    $parts = $line -split '\\|', 2
    if ($parts.Count -eq 2) {{ $known[$parts[0]] = $parts[1] }}
  }}
}}
$changed = 0
$lines = New-Object System.Collections.Generic.List[string]
$pending = New-Object System.Collections.Generic.List[string]
$offered = @{{}}
foreach ($p in $ready) {{
  if ($p.shared_name) {{ $offered[[string]$p.shared_name] = $true }}
}}
foreach ($old in @($known.Keys)) {{
  if (-not $offered.ContainsKey([string]$old)) {{
    $stale = "\\\\$HostName\\$old"
    $gone = Get-Printer -Name $stale -ErrorAction SilentlyContinue
    if ($gone) {{
      Remove-Printer -Name $stale -ErrorAction SilentlyContinue
      $changed++
    }}
  }}
}}
if (-not $ready) {{
  Set-Content -Path $stateFile -Value $lines -Encoding ascii
  Show-TraKoRi '{_ps_quote(empty)}'
  return
}}
foreach ($p in $ready) {{
  $Share = [string]$p.shared_name
  $Rev = [string]$p.driver_revision
  if (-not $Share) {{ continue }}
  if ($known.ContainsKey($Share) -and $known[$Share] -eq $Rev) {{
    $lines.Add("$Share|$Rev")
    continue
  }}
  $Dest = Join-Path $root $Share
  $connection = "\\\\$HostName\\$Share"
  if ($quiet -and $known.ContainsKey($Share)) {{
    $pending.Add("A new driver for $Share is on the office PC. Open TraKoRi-Connect to install it. Signing in cannot install a driver.")
    $lines.Add("$Share|$($known[$Share])")
    continue
  }}
  try {{
    if (-not $quiet) {{
      New-Item -ItemType Directory -Force -Path $Dest | Out-Null
      Get-TraKoRiFile "http://${{HostName}}:{listen}/api/client/driver/$($p.id)?computer=$([uri]::EscapeDataString($computerName))&user=$([uri]::EscapeDataString($userName))" (Join-Path $Dest 'driver.zip')
      $zip = Join-Path $Dest 'driver.zip'
      if ((Get-Item $zip).Length -gt 64) {{
        if (Test-Path (Join-Path $Dest 'driver')) {{ Remove-Item -LiteralPath (Join-Path $Dest 'driver') -Recurse -Force }}
        Expand-Archive -Path $zip -DestinationPath (Join-Path $Dest 'driver') -Force
        Install-TraKoRiDriver $Dest
      }}
    }}
    $have = Get-Printer -Name $connection -ErrorAction SilentlyContinue
    if ($have) {{ Remove-Printer -Name $connection -ErrorAction SilentlyContinue }}
    Add-Printer -ConnectionName $connection
    $lines.Add("$Share|$Rev")
    $changed++
  }} catch {{
    if ($known.ContainsKey($Share)) {{ $lines.Add("$Share|$($known[$Share])") }}
    if ($quiet) {{
      $pending.Add("Signing in cannot install a driver for $Share. Open TraKoRi-Connect again.")
    }} else {{
      $pending.Add("$Share`: $($_.Exception.Message)")
    }}
  }}
}}
Set-Content -Path $stateFile -Value $lines -Encoding ascii
$taskName = 'TraKoRi Connect'
try {{
  $checker = Join-Path $env:ProgramData 'TraKoRi\\Client\\trust\\check.ps1'
  if (Test-Path -LiteralPath $checker) {{
    $arg = "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -Command `"`$env:TRAKORI_QUIET='1'; & $checker`""
    $action = New-ScheduledTaskAction -Execute "$env:SystemRoot\\System32\\WindowsPowerShell\\v1.0\\powershell.exe" -Argument $arg
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User $taskUser
    Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Force | Out-Null
  }}
}} catch {{
  Write-Host "The sign-in check was not scheduled."
}}
if ($pending.Count -gt 0) {{
  Show-TraKoRi ($pending -join [Environment]::NewLine) -Important
}} elseif ($changed -gt 0) {{
  Show-TraKoRi "TraKoRi added or updated $changed printer(s) in Printers & scanners. You do not also choose Add device. A new driver later needs TraKoRi-Connect to be opened again. Signing in cannot install a driver. It does not stay running."
}} else {{
  Show-TraKoRi 'Your TraKoRi printers are already up to date.'
}}
"""


def connect_script(host: str, share: str, printer_id: str, point_and_print: bool, listen: int | None = None) -> str:
    policy = ""
    if point_and_print:
        policy = r"""
New-Item -Path 'HKLM:\SOFTWARE\Policies\Microsoft\Windows NT\Printers\PointAndPrint' -Force | Out-Null
New-ItemProperty -Path 'HKLM:\SOFTWARE\Policies\Microsoft\Windows NT\Printers\PointAndPrint' -Name 'RestrictDriverInstallationToAdministrators' -Value 0 -PropertyType DWord -Force | Out-Null
New-ItemProperty -Path 'HKLM:\SOFTWARE\Policies\Microsoft\Windows NT\Printers\PointAndPrint' -Name 'NoWarningNoElevationOnInstall' -Value 1 -PropertyType DWord -Force | Out-Null
New-ItemProperty -Path 'HKLM:\SOFTWARE\Policies\Microsoft\Windows NT\Printers\PointAndPrint' -Name 'UpdatePromptSettings' -Value 2 -PropertyType DWord -Force | Out-Null
"""
    from .config import port as configured_port
    listen = configured_port() if listen is None else int(listen)
    quoted_host = _ps_quote(host)
    quoted_share = _ps_quote(share)
    quoted_id = _ps_quote(printer_id)
    return f"""# TraKoRi Connect
# Attaches this PC to \\\\{quoted_host}\\{quoted_share}
{_client_header(host)}
$Share = '{quoted_share}'
$PrinterId = '{quoted_id}'
$Dest = Join-Path $env:ProgramData "TraKoRi\\Client\\$Share"
New-Item -ItemType Directory -Force -Path $Dest | Out-Null
try {{
  Get-TraKoRiFile "http://${{HostName}}:{listen}/api/client/driver/$PrinterId?computer=$([uri]::EscapeDataString($computerName))&user=$([uri]::EscapeDataString($userName))" (Join-Path $Dest 'driver.zip')
  $zip = Join-Path $Dest 'driver.zip'
  if ((Get-Item $zip).Length -gt 64) {{
    if (Test-Path (Join-Path $Dest 'driver')) {{ Remove-Item -LiteralPath (Join-Path $Dest 'driver') -Recurse -Force }}
    Expand-Archive -Path $zip -DestinationPath (Join-Path $Dest 'driver') -Force
    Install-TraKoRiDriver $Dest
  }}
}} catch {{
  Show-TraKoRi $_.Exception.Message -Important
  return
}}
{policy}
Add-Printer -ConnectionName "\\\\$HostName\\$Share"
Show-TraKoRi "TraKoRi added $Share on this computer."
"""


def checker_script(host: str, port: int) -> str:
    """Runs on the employee PC from the key it saved. It refuses an unsigned script."""
    quoted = _ps_quote(host)
    return f"""$ErrorActionPreference = 'Stop'
$trust = Join-Path $env:ProgramData 'TraKoRi\\Client\\trust\\public.xml'
if (-not (Test-Path -LiteralPath $trust)) {{ throw 'Open TraKoRi-Connect once so this PC can remember the office PC.' }}
$req = [System.Net.HttpWebRequest]::Create('http://{quoted}:{int(port)}/api/client/TraKoRi-Connect.ps1')
$resp = $req.GetResponse()
try {{
  $sig = $resp.Headers['X-TraKoRi-Signature']
  if (-not $sig) {{ throw 'The office PC did not sign this file.' }}
  $ms = New-Object System.IO.MemoryStream
  $resp.GetResponseStream().CopyTo($ms)
  $bytes = $ms.ToArray()
  $rsa = New-Object System.Security.Cryptography.RSACryptoServiceProvider
  $rsa.PersistKeyInCsp = $false
  $rsa.FromXmlString(([System.IO.File]::ReadAllText($trust)).Trim())
  $check = New-Object System.Security.Cryptography.RSAPKCS1SignatureDeformatter $rsa
  $check.SetHashAlgorithm('SHA256')
  $sha = [System.Security.Cryptography.SHA256]::Create()
  if (-not $check.VerifySignature($sha.ComputeHash($bytes), [Convert]::FromBase64String($sig))) {{
    throw 'TraKoRi refused this file. It was not signed by the office PC.'
  }}
  $tmp = Join-Path $env:TEMP 'TraKoRi-Connect-checked.ps1'
  [System.IO.File]::WriteAllBytes($tmp, $bytes)
}} finally {{ $resp.Close() }}
& "$env:SystemRoot\\System32\\WindowsPowerShell\\v1.0\\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File $tmp
"""


def build_connect_exe(host: str, port: int | None = None) -> bytes:
    """A one-time helper. It connects the printer, then exits. It does not install a service."""
    from .hidden import run as hidden_run
    import tempfile
    from pathlib import Path
    from .config import data_dir, port as configured_port
    if port is None:
        port = configured_port()

    from . import clientsign
    import base64
    code = clientsign.short_code()
    icon = Path(__file__).resolve().parent / "static" / "trakori.ico"
    cache = data_dir() / "connect"
    cache.mkdir(parents=True, exist_ok=True)
    stamp = int(icon.stat().st_mtime) if icon.is_file() else 0
    target = cache / f"TraKoRi-Connect-{host}-{port}-{code}-{stamp}.exe"
    if target.is_file() and target.stat().st_size > 1000:
        return target.read_bytes()
    checker = base64.b64encode(checker_script(host, port).encode("utf-8")).decode("ascii")
    source = r"""
using System;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Windows.Forms;
static class Program {
    const string Host = "@@HOST@@";
    const int Port = @@PORT@@;
    const string PublicKeyXml = "@@XML@@";
    const string KeyCode = "@@CODE@@";
    const string Checker = "@@CHECK@@";
    [STAThread]
    static void Main() {
        byte[] body;
        string signature;
        try {
            var request = (HttpWebRequest)WebRequest.Create("http://" + Host + ":" + Port + "/api/client/TraKoRi-Connect.ps1");
            var response = (HttpWebResponse)request.GetResponse();
            signature = response.Headers["X-TraKoRi-Signature"];
            using (var memory = new MemoryStream()) {
                response.GetResponseStream().CopyTo(memory);
                body = memory.ToArray();
            }
            response.Close();
        } catch (Exception ex) {
            MessageBox.Show("Could not reach the TraKoRi host at " + Host + ".\r\n" + ex.Message, "TraKoRi");
            return;
        }
        if (!Verify(body, signature)) {
            MessageBox.Show("TraKoRi refused the file from " + Host + ". It was not signed by the office PC.", "TraKoRi");
            return;
        }
        string trust = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData), "TraKoRi", "Client", "trust");
        string keyFile = Path.Combine(trust, "public.xml");
        if (!File.Exists(keyFile)) {
            var answer = MessageBox.Show(
                "Before you choose OK, run Get-FileHash on this file and compare the SHA-256 with the Add printer page on the TraKoRi office PC. This window can show the right code and still be the wrong file.\r\n\r\nThe office PC also shows this code. It must match.\r\n\r\n" + KeyCode
                + "\r\n\r\nThe first copy can be carried on a USB stick.",
                "TraKoRi", MessageBoxButtons.OKCancel);
            if (answer != DialogResult.OK) return;
            if (!SaveTrust(Encoding.UTF8.GetString(Convert.FromBase64String(Checker)))) return;
        } else if (File.ReadAllText(keyFile).Trim() != PublicKeyXml) {
            MessageBox.Show("This PC remembers a different office PC. The file was not accepted.", "TraKoRi");
            return;
        }
        string dir = Path.Combine(Path.GetTempPath(), "TraKoRi-Connect");
        Directory.CreateDirectory(dir);
        string script = Path.Combine(dir, "connect.ps1");
        File.WriteAllBytes(script, body);
        var start = new ProcessStartInfo("powershell.exe", "-NoProfile -ExecutionPolicy Bypass -File \"" + script + "\"");
        start.UseShellExecute = false;
        start.CreateNoWindow = true;
        var running = Process.Start(start);
        if (running != null) running.WaitForExit();
        try { File.Delete(script); } catch { }
    }
    static bool Verify(byte[] data, string signature) {
        if (data == null || string.IsNullOrEmpty(signature)) return false;
        try {
            var rsa = new RSACryptoServiceProvider();
            rsa.PersistKeyInCsp = false;
            rsa.FromXmlString(PublicKeyXml);
            var check = new RSAPKCS1SignatureDeformatter(rsa);
            check.SetHashAlgorithm("SHA256");
            var sha = new SHA256CryptoServiceProvider();
            return check.VerifySignature(sha.ComputeHash(data), Convert.FromBase64String(signature));
        } catch {
            return false;
        }
    }
    static bool SaveTrust(string checker) {
        string dir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData), "TraKoRi", "Client", "trust");
        string temp = Path.Combine(Path.GetTempPath(), "trakori-trust");
        Directory.CreateDirectory(temp);
        var utf8 = new UTF8Encoding(false);
        string xmlFile = Path.Combine(temp, "public.xml");
        string checkFile = Path.Combine(temp, "check.ps1");
        File.WriteAllText(xmlFile, PublicKeyXml, utf8);
        File.WriteAllText(checkFile, checker, utf8);
        string setup = Path.Combine(temp, "lock.ps1");
        string ps = "$ErrorActionPreference='Stop'\r\n"
            + "$dir='" + dir.Replace("'", "''") + "'\r\n"
            + "New-Item -ItemType Directory -Force -Path $dir | Out-Null\r\n"
            + "Copy-Item -LiteralPath '" + xmlFile.Replace("'", "''") + "' -Destination (Join-Path $dir 'public.xml') -Force\r\n"
            + "Copy-Item -LiteralPath '" + checkFile.Replace("'", "''") + "' -Destination (Join-Path $dir 'check.ps1') -Force\r\n"
            + "icacls $dir /inheritance:r | Out-Null\r\n"
            + "icacls $dir /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' '*S-1-5-32-545:(OI)(CI)RX' | Out-Null\r\n";
        File.WriteAllText(setup, ps, utf8);
        var start = new ProcessStartInfo("powershell.exe", "-NoProfile -ExecutionPolicy Bypass -File \"" + setup + "\"");
        start.Verb = "runas";
        start.UseShellExecute = true;
        start.WindowStyle = ProcessWindowStyle.Hidden;
        try {
            var proc = Process.Start(start);
            if (proc == null) throw new InvalidOperationException("Windows did not ask for an administrator.");
            proc.WaitForExit();
            if (proc.ExitCode != 0) throw new InvalidOperationException("The office key was not saved.");
        } catch (Exception ex) {
            MessageBox.Show("An administrator has to allow TraKoRi to save the office key.\r\n" + ex.Message, "TraKoRi");
            return false;
        }
        string saved = Path.Combine(dir, "public.xml");
        if (!File.Exists(saved) || File.ReadAllText(saved).Trim() != PublicKeyXml) {
            MessageBox.Show("The office key was not saved.", "TraKoRi");
            return false;
        }
        return true;
    }
}
"""
    safe_host = host.replace("\\", "\\\\").replace('"', "").replace("\r", "").replace("\n", "")
    source = (source
              .replace("@@HOST@@", safe_host)
              .replace("@@PORT@@", str(int(port)))
              .replace("@@XML@@", clientsign.public_material())
              .replace("@@CODE@@", code)
              .replace("@@CHECK@@", checker))
    manifest = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">
  <trustInfo xmlns="urn:schemas-microsoft-com:asm.v2">
    <security><requestedPrivileges>
      <requestedExecutionLevel level="asInvoker" uiAccess="false"/>
    </requestedPrivileges></security>
  </trustInfo>
</assembly>
"""
    compiler = r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
    with tempfile.TemporaryDirectory() as folder:
        program = Path_write(folder, "Program.cs", source)
        man = Path_write(folder, "app.manifest", manifest)
        out = str(target)
        done = hidden_run(
            [compiler, "/nologo", "/target:winexe", "/optimize+", f"/win32icon:{icon}", f"/win32manifest:{man}", f"/out:{out}",
             "/r:System.Windows.Forms.dll", program],
            capture_output=True, text=True, timeout=60,
        )
        if done.returncode != 0 or not target.is_file():
            raise RuntimeError((done.stdout or done.stderr or "The helper could not be built.").strip())
    return target.read_bytes()


def Path_write(folder: str, name: str, text: str) -> str:
    from pathlib import Path
    path = Path(folder) / name
    path.write_text(text, encoding="utf-8")
    return str(path)


def double_click_bat(script_url: str) -> str:
    """Runs the checker this PC saved. It does not fetch a script and run it unseen."""
    lines = [
        "@echo off",
        "rem Open TraKoRi-Connect.exe once so this PC can remember the office key.",
        "rem Windows asks for an administrator only when a driver has to be installed.",
        "powershell -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File \"%ProgramData%\\TraKoRi\\Client\\trust\\check.ps1\"",
    ]
    return "\r\n".join(lines) + "\r\n"
