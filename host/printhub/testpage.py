"""
Generates a one-page PDF test page with no dependencies.

The page proves the whole chain to the technician and the customer:
  logical name -> physical device -> IP address, plus CMYK patches for color.
"""
from __future__ import annotations

import time


def _esc(text: str) -> str:
    text = text.encode("latin-1", "replace").decode("latin-1")
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def build(printer_name: str, make_model: str, address: str, hub_name: str, driver: str) -> bytes:
    W, H = 612, 792  # US Letter; A4 printers scale it to fit
    when = time.strftime("%Y-%m-%d %H:%M")
    ops: list[str] = []

    def text(x: float, y: float, size: float, s: str, bold: bool = False, gray: float = 0.0) -> None:
        ops.append(f"BT /{'F2' if bold else 'F1'} {size} Tf {gray} g {x} {y} Td ({_esc(s)}) Tj ET")

    # Header band
    ops.append("0.33 0.42 0.18 rg 0 712 612 80 re f")
    ops.append(f"BT /F2 22 Tf 1 g 54 742 Td ({_esc('TrakoRi')}) Tj ET")
    ops.append(f"BT /F1 11 Tf 0.85 g 54 724 Td ({_esc('Test page')}) Tj ET")

    # The logical printer name, large: this is what employees see.
    text(54, 640, 40, printer_name, bold=True)
    text(54, 612, 13, "This is the name employees choose when they print.", gray=0.35)

    # The physical chain
    rows = [
        ("Device", make_model or "Unknown"),
        ("Address", address),
        ("Driver", driver),
        ("Printed via", hub_name),
        ("Printed at", when),
    ]
    y = 560
    for label, value in rows:
        text(54, y, 11, label, gray=0.45)
        text(160, y, 13, value)
        ops.append(f"0.85 G 0.5 w 54 {y - 9} m 558 {y - 9} l S")
        y -= 30

    # CMYK patches
    text(54, 370, 13, "Color check", bold=True)
    text(54, 352, 11, "On a color device these read cyan, magenta, yellow, black. On mono, all appear as grays.",
         gray=0.35)
    patches = [(1, 0, 0, 0), (0, 1, 0, 0), (0, 0, 1, 0), (0, 0, 0, 1)]
    for i, (c, m, yy, k) in enumerate(patches):
        x = 54 + i * 126
        ops.append(f"{c} {m} {yy} {k} k {x} 250 112 80 re f")

    # Gray ramp for density
    for i in range(10):
        g = round(i / 9, 2)
        ops.append(f"{g} g {54 + i * 50.4} 200 50.4 30 re f")
    ops.append("0 G 0.5 w 54 200 504 30 re S")

    text(54, 150, 11, "If you can read this page, printing through TrakoRi works.", gray=0.2)
    text(54, 60, 9, "TrakoRi: connect it once, everyone prints.", gray=0.55)

    content = "\n".join(ops).encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {W} {H}] /Contents 6 0 R "
        f"/Resources << /Font << /F1 4 0 R /F2 5 0 R >> >> >>".encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>",
        b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream",
    ]
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)
