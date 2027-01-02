# Build the Field Tool download: dist\TraKoRi-Field-Setup.exe
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
& "$PSScriptRoot\make_field_images.ps1"
& .\.venv\Scripts\python.exe -m PyInstaller --noconfirm TraKoRiField.spec
& "$PSScriptRoot\sign_windows.ps1" -Path "$root\dist\TraKoRiField\TraKoRiField.exe"
$iscc = @(
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup 6 is not installed." }
& $iscc "installer\TraKoRi-Field-Setup.iss"
& "$PSScriptRoot\sign_windows.ps1" -Path "$root\dist\TraKoRi-Field-Setup.exe"
Write-Host "Built $root\dist\TraKoRi-Field-Setup.exe"
