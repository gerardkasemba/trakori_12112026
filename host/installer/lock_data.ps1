# Limit TraKoRi's data folder to Administrators and the account TraKoRi runs as.
# DriverCache can be changed by administrators only. This script must run elevated.
# The driver cache can hold thousands of files. Lock the folders, and walk a folder only when it is still open to other accounts.
$ErrorActionPreference = 'Continue'
$account = $env:TRAKORI_ACCOUNT
if (-not $account) { $account = "$env:USERDOMAIN\$env:USERNAME" }
$accountSid = ''
try {
  $accountSid = (New-Object System.Security.Principal.NTAccount($account)).Translate([System.Security.Principal.SecurityIdentifier]).Value
} catch {}
$data = $env:TRAKORI_DATA
if (-not $data) { $data = Join-Path $env:ProgramData 'TraKoRi' }
foreach ($name in @('config', 'logs', 'connect', 'spool', 'Scans', 'DriverCache')) {
  New-Item -ItemType Directory -Force -Path (Join-Path $data $name) | Out-Null
}

function Test-OpenFolder([string]$path) {
  $listed = & icacls $path
  return [bool](@($listed | Select-String -Pattern 'BUILTIN\\Users|Everyone:'))
}

# The data folder itself. Do not walk every saved driver from here.
& icacls $data /inheritance:d /C | Out-Null
& icacls $data /remove:g '*S-1-5-32-545' /C | Out-Null
& icacls $data /remove:g '*S-1-1-0' /C | Out-Null
& icacls $data /grant '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' | Out-Null

# This account can open the folder. It cannot hand the folder to every Windows user.
& icacls $data /remove:g $account | Out-Null
if ($accountSid) { & icacls $data /remove:g "*$accountSid" | Out-Null }
& icacls $data /grant "${account}:(RX)" | Out-Null
& icacls $data /setowner '*S-1-5-32-544' | Out-Null

foreach ($name in @('config', 'logs', 'connect', 'spool', 'Scans')) {
  $path = Join-Path $data $name
  & icacls $path /grant '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' "${account}:(OI)(CI)M" /T /C | Out-Null
  & icacls $path /remove:g '*S-1-5-32-545' /T /C | Out-Null
}

$cache = Join-Path $data 'DriverCache'
& icacls $cache /setowner '*S-1-5-32-544' /C | Out-Null
& icacls $cache /grant '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' "${account}:(OI)(CI)RX" /C | Out-Null
& icacls $cache /remove:g '*S-1-5-32-545' /C | Out-Null
& icacls $cache /remove:g '*S-1-1-0' /C | Out-Null
& icacls $cache /remove:g '*S-1-3-0' /C | Out-Null
& icacls $cache /remove:g $account /C | Out-Null
if ($accountSid) { & icacls $cache /remove:g "*$accountSid" /C | Out-Null }
& icacls $cache /grant "${account}:(RX)" /C | Out-Null
& icacls $cache /grant "${account}:(OI)(CI)(RX)" | Out-Null

Get-ChildItem -LiteralPath $cache -Force -ErrorAction SilentlyContinue | ForEach-Object {
  if (-not (Test-OpenFolder $_.FullName)) { return }
  & icacls $_.FullName /setowner '*S-1-5-32-544' /T /C | Out-Null
  & icacls $_.FullName /grant '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' "${account}:(OI)(CI)RX" /T /C | Out-Null
  & icacls $_.FullName /remove:g '*S-1-5-32-545' /T /C | Out-Null
  & icacls $_.FullName /remove:g '*S-1-1-0' /T /C | Out-Null
  & icacls $_.FullName /remove:g '*S-1-3-0' /T /C | Out-Null
  & icacls $_.FullName /remove:g $account /T /C | Out-Null
  if ($accountSid) { & icacls $_.FullName /remove:g "*$accountSid" /T /C | Out-Null }
  & icacls $_.FullName /grant "${account}:(RX)" /T /C | Out-Null
}

$open = @()
if (Test-OpenFolder $cache) { $open += $cache }
Get-ChildItem -LiteralPath $cache -Force -ErrorAction SilentlyContinue | ForEach-Object {
  if (Test-OpenFolder $_.FullName) { $open += $_.FullName }
}
if ($open.Count -gt 0) { throw 'The data folder is still open to other Windows accounts.' }
