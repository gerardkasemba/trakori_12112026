# Draws TraKoRi-logo\trakori-app-icon.svg at several sizes and writes trakori\static\trakori.ico.
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Drawing

$root = Split-Path -Parent $PSScriptRoot
$out = Join-Path $root "trakori\static\trakori.ico"
$temp = Join-Path $env:TEMP "trakori-icon-png"
New-Item -ItemType Directory -Force -Path $temp | Out-Null

function New-TraKoRiBitmap([int]$size) {
    $bmp = New-Object System.Drawing.Bitmap $size, $size
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
    $g.PixelOffsetMode = [System.Drawing.Drawing2D.PixelOffsetMode]::HighQuality
    $g.Clear([System.Drawing.Color]::Transparent)
    $scale = $size / 512.0
    $green = [System.Drawing.Color]::FromArgb(255, 0x3d, 0x5a, 0x2c)
    $paper = [System.Drawing.Color]::FromArgb(255, 0xf3, 0xef, 0xe6)
    $fill = New-Object System.Drawing.SolidBrush $green
    $disc = New-Object System.Drawing.SolidBrush $paper
    $radius = [Math]::Max(1.0, 112.0 * $scale)
    $diameter = $radius * 2
    $path = New-Object System.Drawing.Drawing2D.GraphicsPath
    $path.AddArc(0, 0, $diameter, $diameter, 180, 90)
    $path.AddArc($size - $diameter, 0, $diameter, $diameter, 270, 90)
    $path.AddArc($size - $diameter, $size - $diameter, $diameter, $diameter, 0, 90)
    $path.AddArc(0, $size - $diameter, $diameter, $diameter, 90, 90)
    $path.CloseFigure()
    $g.FillPath($fill, $path)
    $r = 160.0 * $scale
    $c = 256.0 * $scale
    $g.FillEllipse($disc, $c - $r, $c - $r, $r * 2, $r * 2)
    $pen = New-Object System.Drawing.Pen $green, ([Math]::Max(1.0, 22.0 * $scale))
    $pen.StartCap = [System.Drawing.Drawing2D.LineCap]::Round
    $pen.EndCap = [System.Drawing.Drawing2D.LineCap]::Round
    $pen.LineJoin = [System.Drawing.Drawing2D.LineJoin]::Round
    $raw = @(
        @(120, 272), @(196, 272), @(224, 208), @(256, 328), @(284, 232), @(304, 272), @(392, 272)
    )
    $pts = New-Object 'System.Drawing.PointF[]' $raw.Count
    for ($i = 0; $i -lt $raw.Count; $i++) {
        $pts[$i] = New-Object System.Drawing.PointF ([single]($raw[$i][0] * $scale)), ([single]($raw[$i][1] * $scale))
    }
    $g.DrawLines($pen, $pts)
    $pen.Dispose()
    $fill.Dispose()
    $disc.Dispose()
    $path.Dispose()
    $g.Dispose()
    return $bmp
}

$sizes = 16, 24, 32, 48, 64, 128, 256
foreach ($size in $sizes) {
    $bmp = New-TraKoRiBitmap $size
    $bmp.Save((Join-Path $temp "$size.png"), [System.Drawing.Imaging.ImageFormat]::Png)
    $bmp.Dispose()
}

$py = Join-Path $root ".venv\Scripts\python.exe"
& $py -c @"
import struct
from pathlib import Path
temp = Path(r'$temp')
dest = Path(r'$out')
pngs = [(int(p.stem), p.read_bytes()) for p in sorted(temp.glob('*.png'), key=lambda p: int(p.stem))]
count = len(pngs)
blob = struct.pack('<HHH', 0, 1, count)
offset = 6 + 16 * count
body = b''
for size, data in pngs:
    w = 0 if size >= 256 else size
    blob += struct.pack('<BBBBHHII', w, w, 0, 0, 1, 32, len(data), offset)
    body += data
    offset += len(data)
dest.write_bytes(blob + body)
print(dest, dest.stat().st_size)
"@
