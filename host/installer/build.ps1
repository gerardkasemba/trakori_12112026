# Build the company download: dist\TraKoRi-Host-Setup.exe
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
& "$PSScriptRoot\make_wizard_images.ps1"
& .\.venv\Scripts\python.exe -m PyInstaller --noconfirm TraKoRiEngine.spec
& "$PSScriptRoot\sign_windows.ps1" -Path "$root\dist\TraKoRiEngine\TraKoRiEngine.exe"
$iscc = @(
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup 6 is not installed." }
& $iscc "installer\TraKoRi-Host-Setup.iss"
& "$PSScriptRoot\sign_windows.ps1" -Path "$root\dist\TraKoRi-Host-Setup.exe"
Write-Host "Built $root\dist\TraKoRi-Host-Setup.exe"
