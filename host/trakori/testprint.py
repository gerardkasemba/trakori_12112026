"""One-page JPEG test sheet. Brothers on this network accept JPEG, not PDF."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from .hidden import run as hidden_run


def build_jpeg(title: str, lines: list[str]) -> bytes:
    if sys.platform == "win32":
        try:
            return _windows_jpeg(title, lines)
        except (OSError, RuntimeError, subprocess.SubprocessError):
            pass
    data = Path(__file__).with_name("test-page.jpg").read_bytes()
    if not data.startswith(b"\xff\xd8"):
        raise RuntimeError("The test page was not a JPEG.")
    return data


def _windows_jpeg(title: str, lines: list[str]) -> bytes:
    safe_title = title.replace("'", "''")
    safe_lines = [line.replace("'", "''") for line in lines[:6]]
    line_script = "\n".join(
        f"$g.DrawString('{line}', $small, [System.Drawing.Brushes]::Black, 60, {220 + i * 54})"
        for i, line in enumerate(safe_lines)
    )
    script = f"""
Add-Type -AssemblyName System.Drawing
$bmp = New-Object System.Drawing.Bitmap 1200, 1600
$g = [System.Drawing.Graphics]::FromImage($bmp)
$g.Clear([System.Drawing.Color]::White)
$g.TextRenderingHint = [System.Drawing.Text.TextRenderingHint]::AntiAlias
$titleFont = New-Object System.Drawing.Font 'Segoe UI', 42
$small = New-Object System.Drawing.Font 'Segoe UI', 24
$g.DrawString('{safe_title}', $titleFont, [System.Drawing.Brushes]::Black, 60, 70)
{line_script}
$g.FillRectangle([System.Drawing.Brushes]::Black, 60, 620, 220, 180)
$g.FillRectangle([System.Drawing.Brushes]::Cyan, 310, 620, 220, 180)
$g.FillRectangle([System.Drawing.Brushes]::Magenta, 560, 620, 220, 180)
$g.FillRectangle([System.Drawing.Brushes]::Yellow, 810, 620, 220, 180)
$path = Join-Path $env:TEMP 'trakori-test-page.jpg'
$bmp.Save($path, [System.Drawing.Imaging.ImageFormat]::Jpeg)
$g.Dispose(); $bmp.Dispose()
Write-Output $path
"""
    done = hidden_run(
        ["powershell", "-NoProfile", "-Command", script],
        capture_output=True, text=True, timeout=30,
    )
    if done.returncode != 0:
        detail = (done.stderr or done.stdout or "Could not draw the test page.").strip()
        raise RuntimeError(detail.splitlines()[-1])
    path = Path(done.stdout.strip().splitlines()[-1])
    data = path.read_bytes()
    if not data.startswith(b"\xff\xd8"):
        raise RuntimeError("The test page was not a JPEG.")
    return data
