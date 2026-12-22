# Draws the office dashboard used on the setup wizard. Colors match the office app.
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Drawing

function Color-Of([int] $r, [int] $g, [int] $b) {
    return [System.Drawing.Color]::FromArgb(255, $r, $g, $b)
}

$Ink = Color-Of 28 36 48
$Muted = Color-Of 94 104 118
$Paper = Color-Of 243 239 230
$Card = Color-Of 255 253 248
$Action = Color-Of 61 90 44
$Soft = Color-Of 239 232 218
$Good = Color-Of 31 122 69
$Cream = Color-Of 246 241 232
$Side = Color-Of 28 36 48
$Pill = Color-Of 229 246 236

function New-Brush([System.Drawing.Color] $color) {
    return New-Object System.Drawing.SolidBrush $color
}

function Fill-Round($g, [System.Drawing.Color] $color, [int] $x, [int] $y, [int] $w, [int] $h, [int] $r) {
    if ($w -lt 4 -or $h -lt 4) { return }
    $path = New-Object System.Drawing.Drawing2D.GraphicsPath
    $d = [Math]::Min($r * 2, [Math]::Min($w, $h) - 1)
    $path.AddArc($x, $y, $d, $d, 180, 90)
    $path.AddArc(($x + $w - $d), $y, $d, $d, 270, 90)
    $path.AddArc(($x + $w - $d), ($y + $h - $d), $d, $d, 0, 90)
    $path.AddArc($x, ($y + $h - $d), $d, $d, 90, 90)
    $path.CloseFigure()
    $brush = New-Brush $color
    $g.FillPath($brush, $path)
    $brush.Dispose()
    $path.Dispose()
}

function Draw-Text($g, [string] $text, $font, [System.Drawing.Color] $color, [single] $x, [single] $y) {
    $brush = New-Brush $color
    $g.DrawString($text, $font, $brush, $x, $y)
    $brush.Dispose()
}

function New-Font([single] $size, [switch] $Bold) {
    $style = [System.Drawing.FontStyle]::Regular
    if ($Bold) { $style = [System.Drawing.FontStyle]::Bold }
    return New-Object System.Drawing.Font "Segoe UI", $size, $style
}

function Draw-Wide($g, [int] $width, [int] $height) {
    $g.Clear($Paper)
    $side = 210
    $g.FillRectangle((New-Brush $Side), 0, 0, $side, $height)
    $logo = New-Font 22 -Bold
    $navOn = New-Font 12 -Bold
    $nav = New-Font 12
    Draw-Text $g "TraKoRi" $logo $Cream 22 28
    $g.FillEllipse((New-Brush (Color-Of 125 206 160)), 24, 78, 12, 12)
    Draw-Text $g "This computer" (New-Font 12 -Bold) $Cream 44 72
    Draw-Text $g "localhost:8080" $nav (Color-Of 201 208 196) 44 92
    $items = @("Copiers", "Queue", "Find copiers", "Users", "License", "Scans")
    $y = 140
    for ($i = 0; $i -lt $items.Length; $i++) {
        if ($i -eq 0) {
            Fill-Round $g $Card 16 ($y - 8) ($side - 32) 34 10
            Draw-Text $g $items[$i] $navOn $Ink 28 ($y - 2)
        } else {
            Draw-Text $g $items[$i] $nav (Color-Of 214 210 198) 28 $y
        }
        $y += 36
    }

    $x = $side + 28
    $right = $width - 28
    Draw-Text $g "LOCALHOST  ·  THIS COMPUTER" (New-Font 10 -Bold) $Action $x 26
    Draw-Text $g "Office host" (New-Font 28 -Bold) $Ink $x 46
    Draw-Text $g "Copiers on this PC, shared with the rest of the office." (New-Font 11) $Muted $x 92

    $labels = @(@("Copiers", "3"), @("Print spooler", "Running"), @("This PC", "Stays awake"), @("Agent", "Ready"))
    $gap = 12
    $boxW = [int](($right - $x - (3 * $gap)) / 4)
    for ($n = 0; $n -lt 4; $n++) {
        $sx = $x + ($n * ($boxW + $gap))
        Fill-Round $g $Soft $sx 126 $boxW 64 12
        Draw-Text $g $labels[$n][0] (New-Font 10) $Muted ($sx + 12) 134
        Draw-Text $g $labels[$n][1] (New-Font 13 -Bold) $Ink ($sx + 12) 154
    }

    $cardY = 208
    Fill-Round $g $Card $x $cardY ($right - $x) ($height - $cardY - 22) 16
    Draw-Text $g "Copiers on this host" (New-Font 14 -Bold) $Ink ($x + 18) ($cardY + 14)
    $rows = @(
        @("Canon imageRUNNER", "10.0.0.21   ·   Front office", "Online", "229,246,236", "31,122,69"),
        @("HP LaserJet", "10.0.0.22   ·   Back office", "Ready", "229,246,236", "31,122,69"),
        @("Xerox VersaLink", "10.0.0.23   ·   Reception", "Sleeping", "231,240,251", "29,79,134")
    )
    $rowY = $cardY + 52
    foreach ($row in $rows) {
        $bg = $row[3].Split(",")
        $fg = $row[4].Split(",")
        Draw-Text $g $row[0] (New-Font 13 -Bold) $Ink ($x + 18) $rowY
        Draw-Text $g $row[1] (New-Font 11) $Muted ($x + 18) ($rowY + 20)
        $pillX = $right - 118
        Fill-Round $g (Color-Of ([int]$bg[0]) ([int]$bg[1]) ([int]$bg[2])) $pillX ($rowY + 6) 96 26 12
        Draw-Text $g $row[2] (New-Font 10 -Bold) (Color-Of ([int]$fg[0]) ([int]$fg[1]) ([int]$fg[2])) ($pillX + 16) ($rowY + 10)
        $rowY += 58
    }
}

function Draw-Tall($g, [int] $width, [int] $height) {
    $g.Clear($Paper)
    $g.FillRectangle((New-Brush $Side), 0, 0, $width, 168)
    Draw-Text $g "TraKoRi" (New-Font 28 -Bold) $Cream 28 28
    $g.FillEllipse((New-Brush (Color-Of 125 206 160)), 32, 92, 14, 14)
    Draw-Text $g "This computer" (New-Font 14 -Bold) $Cream 56 86
    Draw-Text $g "localhost:8080" (New-Font 12) (Color-Of 201 208 196) 56 110

    Draw-Text $g "LOCALHOST  ·  THIS COMPUTER" (New-Font 11 -Bold) $Action 28 192
    Draw-Text $g "Office host" (New-Font 32 -Bold) $Ink 28 214
    Draw-Text $g "The dashboard for the copiers on this PC." (New-Font 12) $Muted 28 264

    $labels = @(@("Copiers", "3"), @("Spooler", "Running"), @("This PC", "Awake"), @("Agent", "Ready"))
    $boxW = [int](($width - 28 - 28 - 12) / 2)
    $boxH = 72
    for ($n = 0; $n -lt 4; $n++) {
        $col = $n % 2
        $row = [int][Math]::Floor($n / 2)
        $sx = 28 + ($col * ($boxW + 12))
        $sy = 310 + ($row * ($boxH + 12))
        Fill-Round $g $Soft $sx $sy $boxW $boxH 14
        Draw-Text $g $labels[$n][0] (New-Font 11) $Muted ($sx + 14) ($sy + 12)
        Draw-Text $g $labels[$n][1] (New-Font 16 -Bold) $Ink ($sx + 14) ($sy + 34)
    }

    $cardY = 490
    Fill-Round $g $Card 28 $cardY ($width - 56) ($height - $cardY - 28) 16
    Draw-Text $g "Copiers on this host" (New-Font 16 -Bold) $Ink 46 ($cardY + 18)
    $rows = @(
        @("Canon imageRUNNER", "Front office"),
        @("HP LaserJet", "Back office"),
        @("Xerox VersaLink", "Reception")
    )
    $pills = @(
        @("Online", "229,246,236", "31,122,69"),
        @("Ready", "229,246,236", "31,122,69"),
        @("Sleeping", "231,240,251", "29,79,134")
    )
    $rowY = $cardY + 64
    for ($n = 0; $n -lt 3; $n++) {
        $bg = $pills[$n][1].Split(",")
        $fg = $pills[$n][2].Split(",")
        Draw-Text $g $rows[$n][0] (New-Font 15 -Bold) $Ink 46 $rowY
        Draw-Text $g $rows[$n][1] (New-Font 12) $Muted 46 ($rowY + 24)
        Fill-Round $g (Color-Of ([int]$bg[0]) ([int]$bg[1]) ([int]$bg[2])) ($width - 156) ($rowY + 8) 100 28 12
        Draw-Text $g $pills[$n][0] (New-Font 11 -Bold) (Color-Of ([int]$fg[0]) ([int]$fg[1]) ([int]$fg[2])) ($width - 136) ($rowY + 12)
        $rowY += 78
    }
}

function Save-Bitmap($bmp, [string] $path) {
    $rect = New-Object System.Drawing.Rectangle 0, 0, $bmp.Width, $bmp.Height
    $copy = $bmp.Clone($rect, [System.Drawing.Imaging.PixelFormat]::Format24bppRgb)
    $copy.Save($path, [System.Drawing.Imaging.ImageFormat]::Bmp)
    $copy.Dispose()
}

function New-Canvas([int] $width, [int] $height) {
    $bmp = New-Object System.Drawing.Bitmap $width, $height
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
    $g.TextRenderingHint = [System.Drawing.Text.TextRenderingHint]::ClearTypeGridFit
    return @{ Bitmap = $bmp; Graphics = $g }
}

$dir = $PSScriptRoot
$wide = New-Canvas 960 520
Draw-Wide $wide.Graphics 960 520
Save-Bitmap $wide.Bitmap (Join-Path $dir "wizard-dashboard.bmp")
$wide.Graphics.Dispose(); $wide.Bitmap.Dispose()

$tall = New-Canvas 492 942
Draw-Tall $tall.Graphics 492 942
Save-Bitmap $tall.Bitmap (Join-Path $dir "wizard-side.bmp")
$tall.Graphics.Dispose(); $tall.Bitmap.Dispose()

$mark = New-Canvas 58 58
$mark.Graphics.Clear($Action)
$mark.Graphics.FillEllipse((New-Brush $Cream), 8, 8, 42, 42)
$pen = New-Object System.Drawing.Pen $Action, 3
$mark.Graphics.DrawLines($pen, @(
    (New-Object System.Drawing.Point 16, 32),
    (New-Object System.Drawing.Point 24, 32),
    (New-Object System.Drawing.Point 28, 22),
    (New-Object System.Drawing.Point 34, 40),
    (New-Object System.Drawing.Point 38, 28),
    (New-Object System.Drawing.Point 42, 28)
))
$pen.Dispose()
Save-Bitmap $mark.Bitmap (Join-Path $dir "wizard-mark.bmp")
$mark.Graphics.Dispose(); $mark.Bitmap.Dispose()

Write-Host "Wrote wizard images"
