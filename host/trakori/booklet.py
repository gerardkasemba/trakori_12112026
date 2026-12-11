"""Four labeled pages used to check a fold, a staple, and which side is up.

Nothing is sent to the copier unless someone presses the button, and tests never send it.
"""
from __future__ import annotations

from .config import is_windows, simulate
from .hidden import run as hidden_run

PAGES = (
    "Page 1, front cover",
    "Page 2, inside left",
    "Page 3, inside right",
    "Page 4, back cover",
)


def describe() -> list[str]:
    return list(PAGES)


def script(share: str) -> str:
    """The print job. The page number lives on an object, because a plain counter resets on every page."""
    name = str(share or "").replace("'", "''")
    lines = "\n".join(
        f"$pages.Add('{line.replace(chr(39), chr(39) * 2)}')"
        for line in PAGES
    )
    total = len(PAGES)
    return f"""
Add-Type -AssemblyName System.Drawing
$pages = New-Object System.Collections.Generic.List[string]
{lines}
$state = @{{ Index = 0 }}
$doc = New-Object System.Drawing.Printing.PrintDocument
$doc.PrinterSettings.PrinterName = '{name}'
if (-not $doc.PrinterSettings.IsValid) {{ throw 'That share is not on this computer.' }}
$doc.PrinterSettings.Copies = 1
$doc.DocumentName = 'TraKoRi finishing check'
$doc.PrintController = New-Object System.Drawing.Printing.StandardPrintController
$handler = {{
  param($sender, $e)
  $i = [int]$state['Index']
  if ($i -ge {total}) {{
    $e.HasMorePages = $false
    return
  }}
  if ($null -ne $e.Graphics) {{
    $g = $e.Graphics
    $font = New-Object System.Drawing.Font 'Segoe UI', 28
    $g.DrawString([string]$pages[$i], $font, [System.Drawing.Brushes]::Black, 80, 80)
    $g.DrawString(('Sheet ' + ($i + 1) + ' of {total}'), $font, [System.Drawing.Brushes]::Black, 80, 160)
  }}
  $state['Index'] = $i + 1
  $e.HasMorePages = ($state['Index'] -lt {total})
}}.GetNewClosure()
$doc.add_PrintPage($handler)
$doc.Print()
"""


def send(share: str) -> dict[str, object]:
    if simulate() or not is_windows():
        return {"pages": len(PAGES), "sent": False}
    done = hidden_run(
        ["powershell", "-NoProfile", "-Command", script(share)],
        capture_output=True, text=True, timeout=90,
    )
    if done.returncode != 0:
        detail = (done.stderr or done.stdout or "Windows did not print the check.").strip()
        raise RuntimeError(detail.splitlines()[-1][:240])
    return {"pages": len(PAGES), "sent": True}
