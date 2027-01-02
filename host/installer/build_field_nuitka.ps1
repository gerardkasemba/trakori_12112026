# Compile the Field Tool with Nuitka. Brand parsers stay out of this build.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$python = Join-Path $root ".venv\Scripts\python.exe"
$out = Join-Path $root "dist\nuitka-field"
if (Test-Path $out) { Remove-Item $out -Recurse -Force }
& $python -m nuitka `
    --standalone `
    --assume-yes-for-downloads `
    --msvc=latest `
    --windows-console-mode=disable `
    --windows-icon-from-ico=trakori\static\trakori.ico `
    --include-package=trakori `
    --include-package=printhub `
    --nofollow-import-to=trakori.copierbook `
    --nofollow-import-to=trakori.copiersmtp `
    --nofollow-import-to=trakori.copiersync `
    --nofollow-import-to=trakori.brandsvc `
    --nofollow-import-to=trakori.fieldjobs `
    --include-data-dir=trakori\templates=trakori\templates `
    --include-data-dir=trakori\static=trakori\static `
    --include-data-file=trakori\field_eula.txt=trakori\field_eula.txt `
    --output-dir=$out `
    --output-filename=TraKoRiField.exe `
    installer\field_launch.py
$built = Join-Path $out "field_launch.dist"
if (-not (Test-Path (Join-Path $built "TraKoRiField.exe"))) {
    throw "Nuitka did not produce TraKoRiField.exe."
}
$dest = Join-Path $root "dist\TraKoRiField"
if (Test-Path $dest) { Remove-Item $dest -Recurse -Force }
Move-Item $built $dest
Write-Host "Compiled $dest\TraKoRiField.exe"
