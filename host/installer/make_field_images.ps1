# Places the TraKoRi logo on the Field Tool art and writes the installer bitmaps.
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Drawing

$here = $PSScriptRoot
$art = Join-Path $here "field-art"
$static = Join-Path (Split-Path -Parent $here) "trakori\static"
$webPublic = Join-Path (Split-Path -Parent (Split-Path -Parent $here)) "web\public"

$Ink = [System.Drawing.Color]::FromArgb(255, 28, 36, 48)
$Olive = [System.Drawing.Color]::FromArgb(255, 61, 90, 44)
$Cream = [System.Drawing.Color]::FromArgb(255, 243, 239, 230)
$Paper = [System.Drawing.Color]::FromArgb(255, 255, 253, 248)

function Draw-Mark($g, [int] $x, [int] $y, [int] $size) {
    $scale = $size / 96.0
    $olive = New-Object System.Drawing.SolidBrush $Olive
    $cream = New-Object System.Drawing.SolidBrush $Paper
    $g.FillEllipse($olive, $x, $y, $size, $size)
    $pen = New-Object System.Drawing.Pen $Paper, ([Math]::Max(2.0, 5.5 * $scale))
    $pen.StartCap = [System.Drawing.Drawing2D.LineCap]::Round
    $pen.EndCap = [System.Drawing.Drawing2D.LineCap]::Round
    $pen.LineJoin = [System.Drawing.Drawing2D.LineJoin]::Round
    $raw = @(@(14, 52), @(33, 52), @(40, 36), @(48, 66), @(55, 42), @(60, 52), @(82, 52))
    $pts = New-Object 'System.Drawing.PointF[]' $raw.Count
    for ($i = 0; $i -lt $raw.Count; $i++) {
        $pts[$i] = New-Object System.Drawing.PointF ([single]($x + $raw[$i][0] * $scale)), ([single]($y + $raw[$i][1] * $scale))
    }
    $g.DrawLines($pen, $pts)
    $pen.Dispose(); $olive.Dispose(); $cream.Dispose()
}

function Draw-Wordmark($g, [int] $x, [int] $y, [single] $size) {
    $font = New-Object System.Drawing.Font "Segoe UI", $size, ([System.Drawing.FontStyle]::Bold)
    $ink = New-Object System.Drawing.SolidBrush $Ink
    $olive = New-Object System.Drawing.SolidBrush $Olive
    $g.DrawString("TraKo", $font, $ink, $x, $y)
    $width = $g.MeasureString("TraKo", $font).Width - 6
    $g.DrawString("R", $font, $olive, ($x + $width), $y)
    $rWidth = $g.MeasureString("R", $font).Width - 8
    $g.DrawString("i", $font, $ink, ($x + $width + $rWidth), $y)
    $font.Dispose(); $ink.Dispose(); $olive.Dispose()
}

function Open-Art([string] $name) {
    return [System.Drawing.Image]::FromFile((Join-Path $art $name))
}

function Save-Bmp($bmp, [string] $path) {
    $rect = New-Object System.Drawing.Rectangle 0, 0, $bmp.Width, $bmp.Height
    $copy = $bmp.Clone($rect, [System.Drawing.Imaging.PixelFormat]::Format24bppRgb)
    $copy.Save($path, [System.Drawing.Imaging.ImageFormat]::Bmp)
    $copy.Dispose()
}

function Save-Jpg($bmp, [string] $path) {
    $bmp.Save($path, [System.Drawing.Imaging.ImageFormat]::Jpeg)
}

# Tall installer panel. Fit the whole illustration so nothing is cropped.
$sideSrc = Open-Art "wizard-side.jpg"
$side = New-Object System.Drawing.Bitmap 492, 942
$g = [System.Drawing.Graphics]::FromImage($side)
$g.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
$g.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
$g.Clear($Cream)
$scale = [Math]::Min(492 / $sideSrc.Width, 942 / $sideSrc.Height)
$drawW = [int]($sideSrc.Width * $scale)
$drawH = [int]($sideSrc.Height * $scale)
$drawX = [int]((492 - $drawW) / 2)
$drawY = [int]((942 - $drawH) / 2)
$g.DrawImage($sideSrc, $drawX, $drawY, $drawW, $drawH)
$g.FillRectangle((New-Object System.Drawing.SolidBrush ([System.Drawing.Color]::FromArgb(210, 243, 239, 230))), 0, 0, 492, 168)
Draw-Mark $g 28 28 56
Draw-Wordmark $g 96 38 22
$font = New-Object System.Drawing.Font "Segoe UI", 12, ([System.Drawing.FontStyle]::Bold)
$g.DrawString("FIELD TOOL", $font, (New-Object System.Drawing.SolidBrush $Olive), 98, 72)
$font.Dispose()
Save-Bmp $side (Join-Path $here "field-wizard-side.bmp")
$g.Dispose(); $side.Dispose(); $sideSrc.Dispose()

# Small installer mark
$mark = New-Object System.Drawing.Bitmap 123, 123
$g = [System.Drawing.Graphics]::FromImage($mark)
$g.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
$g.Clear($Cream)
Draw-Mark $g 18 18 86
Save-Bmp $mark (Join-Path $here "field-wizard-mark.bmp")
$g.Dispose(); $mark.Dispose()

function Write-Hero([string] $source, [string] $dest, [int] $width) {
    $src = Open-Art $source
    $height = [int][Math]::Round($width * $src.Height / $src.Width)
    $bmp = New-Object System.Drawing.Bitmap $width, $height
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
    $g.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
    $g.DrawImage($src, 0, 0, $width, $height)
    $g.FillRectangle((New-Object System.Drawing.SolidBrush ([System.Drawing.Color]::FromArgb(200, 243, 239, 230))), 0, 0, [int]($width * 0.42), $height)
    Draw-Mark $g 36 36 52
    Draw-Wordmark $g 100 44 20
    Save-Jpg $bmp $dest
    $g.Dispose(); $bmp.Dispose(); $src.Dispose()
}

New-Item -ItemType Directory -Force -Path $static | Out-Null
Write-Hero "portal-hero.jpg" (Join-Path $static "field-hero.jpg") 1400
if (Test-Path $webPublic) {
    Write-Hero "download-hero.jpg" (Join-Path $webPublic "field-download-hero.jpg") 1400
}

Write-Host "Wrote Field Tool images"
