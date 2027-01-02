# Sign Windows files with the Azure Artifact Signing certificate.
# Requires the Artifact Signing Client Tools and an Azure CLI login on this PC.
param(
    [Parameter(Mandatory = $true)]
    [string[]]$Path
)

$ErrorActionPreference = "Stop"

function Find-SignTool {
    $roots = @(
        "${env:ProgramFiles(x86)}\Windows Kits\10\bin",
        "$env:ProgramFiles\Windows Kits\10\bin"
    )
    $found = foreach ($root in $roots) {
        if (Test-Path $root) {
            Get-ChildItem $root -Recurse -Filter "signtool.exe" -ErrorAction SilentlyContinue |
                Where-Object { $_.FullName -match "\\x64\\signtool.exe$" }
        }
    }
    $chosen = $found | Sort-Object FullName -Descending | Select-Object -First 1
    if (-not $chosen) { throw "Windows SDK signtool.exe was not found." }
    return $chosen.FullName
}

$signtool = Find-SignTool
$dlib = Join-Path $env:LOCALAPPDATA "Microsoft\MicrosoftArtifactSigningClientTools\Azure.CodeSigning.Dlib.dll"
if (-not (Test-Path $dlib)) {
    $dlib = "C:\Program Files (x86)\Microsoft\ArtifactSigningClientTools\bin\Azure.CodeSigning.Dlib.dll"
}
if (-not (Test-Path $dlib)) {
    throw "The Azure Artifact Signing client is not installed."
}

$endpoint = if ($env:TRAKORI_SIGN_ENDPOINT) { $env:TRAKORI_SIGN_ENDPOINT } else { "https://eus.codesigning.azure.net/" }
$account = if ($env:TRAKORI_SIGN_ACCOUNT) { $env:TRAKORI_SIGN_ACCOUNT } else { "trakori" }
$profile = if ($env:TRAKORI_SIGN_PROFILE) { $env:TRAKORI_SIGN_PROFILE } else { "trakoriPublic" }
$meta = Join-Path $env:TEMP "trakori-artifact-signing.json"
@{
    Endpoint = $endpoint
    CodeSigningAccountName = $account
    CertificateProfileName = $profile
} | ConvertTo-Json | Set-Content -Path $meta -Encoding ascii

foreach ($file in $Path) {
    if (-not (Test-Path $file)) { throw "The file to sign is missing: $file" }
    & $signtool sign /fd SHA256 /tr "http://timestamp.acs.microsoft.com" /td SHA256 /dlib $dlib /dmdf $meta $file
    if ($LASTEXITCODE -ne 0) { throw "Windows signing failed for $file" }
    $signed = Get-AuthenticodeSignature $file
    if ($signed.Status -ne "Valid") { throw "Windows did not accept the signature on $file" }
    Write-Host "Signed $file"
}
