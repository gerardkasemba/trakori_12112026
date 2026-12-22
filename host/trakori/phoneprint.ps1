param(
    [Parameter(Mandatory = $true)][string]$Path,
    [string]$Printer = "",
    [switch]$Check
)
$ErrorActionPreference = "Stop"
trap {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
}
Add-Type -AssemblyName System.Drawing
Add-Type -AssemblyName System.Runtime.WindowsRuntime

$images = New-Object System.Collections.Generic.List[System.Drawing.Bitmap]
$held = New-Object System.Collections.Generic.List[System.IO.MemoryStream]

function Await-Result($operation, $resultType) {
    $method = [System.WindowsRuntimeSystemExtensions].GetMethods() |
        Where-Object {
            $_.Name -eq "AsTask" -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and
            $_.GetParameters()[0].ParameterType.Name -eq "IAsyncOperation``1"
        } | Select-Object -First 1
    $task = $method.MakeGenericMethod($resultType).Invoke($null, @($operation))
    $task.Wait()
    if ($task.IsFaulted) { throw $task.Exception.GetBaseException() }
    return $task.Result
}

function Await-Action($action) {
    $method = [System.WindowsRuntimeSystemExtensions].GetMethods() |
        Where-Object {
            $_.Name -eq "AsTask" -and -not $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and
            $_.GetParameters()[0].ParameterType.Name -eq "IAsyncAction"
        } | Select-Object -First 1
    $task = $method.Invoke($null, @($action))
    $task.Wait()
    if ($task.IsFaulted) { throw $task.Exception.GetBaseException() }
}

function Add-Bitmap([byte[]]$bytes) {
    $memory = New-Object System.IO.MemoryStream(,$bytes)
    $held.Add($memory)
    $images.Add([System.Drawing.Bitmap]::FromStream($memory))
}

$kind = [System.IO.Path]::GetExtension($Path).ToLowerInvariant()
if ($kind -eq ".jpg" -or $kind -eq ".jpeg" -or $kind -eq ".png") {
    Add-Bitmap ([System.IO.File]::ReadAllBytes($Path))
}
elseif ($kind -eq ".pdf") {
    $null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
    $null = [Windows.Data.Pdf.PdfDocument, Windows.Data.Pdf, ContentType = WindowsRuntime]
    $null = [Windows.Storage.Streams.InMemoryRandomAccessStream, Windows.Storage.Streams, ContentType = WindowsRuntime]
    $null = [Windows.Graphics.Imaging.BitmapEncoder, Windows.Graphics.Imaging, ContentType = WindowsRuntime]
    $file = Await-Result ([Windows.Storage.StorageFile]::GetFileFromPathAsync($Path)) ([Windows.Storage.StorageFile])
    $pdf = Await-Result ([Windows.Data.Pdf.PdfDocument]::LoadFromFileAsync($file)) ([Windows.Data.Pdf.PdfDocument])
    $count = [Math]::Min([int]$pdf.PageCount, 50)
    if ($count -lt 1) { throw "That PDF has no pages." }
    for ($index = 0; $index -lt $count; $index++) {
        $page = $pdf.GetPage($index)
        $stream = New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
        $options = New-Object Windows.Data.Pdf.PdfPageRenderOptions
        $options.DestinationWidth = [uint32][Math]::Min(1700, [Math]::Max(600, $page.Size.Width * 2))
        $options.DestinationHeight = [uint32][Math]::Min(2200, [Math]::Max(800, $page.Size.Height * 2))
        Await-Action ($page.RenderToStreamAsync($stream, $options))
        $decoder = Await-Result ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $soft = Await-Result ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $out = New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
        $encoder = Await-Result ([Windows.Graphics.Imaging.BitmapEncoder]::CreateAsync([Windows.Graphics.Imaging.BitmapEncoder]::PngEncoderId, $out)) ([Windows.Graphics.Imaging.BitmapEncoder])
        $encoder.SetSoftwareBitmap($soft)
        Await-Action ($encoder.FlushAsync())
        $reader = New-Object Windows.Storage.Streams.DataReader($out.GetInputStreamAt(0))
        $size = [uint32]$out.Size
        $null = Await-Result ($reader.LoadAsync($size)) ([uint32])
        $bytes = New-Object byte[] $size
        $reader.ReadBytes($bytes)
        Add-Bitmap $bytes
        $page.Dispose()
        $stream.Dispose()
        $out.Dispose()
    }
}
else {
    throw "A phone can print a PDF or a photo. This file is neither."
}

if ($images.Count -lt 1) { throw "Nothing in that file could be printed." }
if ($Check) {
    Write-Output $images.Count
    foreach ($picture in $images) { $picture.Dispose() }
    exit 0
}
if (-not $Printer) { throw "Name the printer." }

$job = New-Object System.Drawing.Printing.PrintDocument
$job.PrinterSettings.PrinterName = $Printer
if (-not $job.PrinterSettings.IsValid) { throw "That printer is not on this PC." }
$job.DocumentName = "TraKoRi"
$state = @{ Index = 0; Images = $images }
$onPage = {
    param($sender, $event)
    $picture = $state.Images[$state.Index]
    $area = $event.MarginBounds
    $scale = [Math]::Min($area.Width / $picture.Width, $area.Height / $picture.Height)
    $width = [int]($picture.Width * $scale)
    $height = [int]($picture.Height * $scale)
    $x = $area.Left + [int](($area.Width - $width) / 2)
    $y = $area.Top + [int](($area.Height - $height) / 2)
    $event.Graphics.DrawImage($picture, $x, $y, $width, $height)
    $state.Index++
    $event.HasMorePages = $state.Index -lt $state.Images.Count
}.GetNewClosure()
$job.add_PrintPage($onPage)
$job.Print()
foreach ($picture in $images) { $picture.Dispose() }
foreach ($memory in $held) { $memory.Dispose() }
