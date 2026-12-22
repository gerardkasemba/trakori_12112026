"""Read an Apple Raster job from a phone or a Mac and turn each page into a PNG."""
from __future__ import annotations

import struct
import zlib

_MAGIC = b"UNIRAST\x00"
_MAX_PAGES = 50
_MAX_PIXELS = 40_000_000


def pngs_from_urf(document: bytes) -> list[bytes]:
    """Each page as a PNG. A job with no page, or a page that is too large, is refused."""
    if not document.startswith(_MAGIC) or len(document) < 12:
        raise ValueError("That Apple Raster job could not be read.")
    declared = struct.unpack(">I", document[8:12])[0]
    offset = 12
    pages: list[bytes] = []
    while offset + 32 <= len(document) and len(pages) < _MAX_PAGES:
        if declared and len(pages) >= declared:
            break
        header = document[offset:offset + 32]
        offset += 32
        bits = header[0]
        width = struct.unpack(">I", header[12:16])[0]
        height = struct.unpack(">I", header[16:20])[0]
        pixel = {8: 1, 24: 3, 32: 4}.get(bits)
        if not pixel or width < 1 or height < 1 or width * height > _MAX_PIXELS:
            raise ValueError("That Apple Raster page could not be read.")
        rows, offset = _page_rows(document, offset, width, height, pixel)
        pages.append(_png(width, height, rows, pixel))
    if not pages:
        raise ValueError("That Apple Raster job has no pages.")
    return pages


def _page_rows(document: bytes, offset: int, width: int, height: int, pixel: int) -> tuple[list[bytes], int]:
    rows: list[bytes] = []
    stride = width * pixel
    while len(rows) < height:
        if offset >= len(document):
            raise ValueError("That Apple Raster page ended early.")
        repeat = document[offset] + 1
        offset += 1
        line = bytearray(stride)
        col = 0
        while col < width:
            if offset >= len(document):
                raise ValueError("That Apple Raster page ended early.")
            code = document[offset]
            offset += 1
            signed = code - 256 if code > 127 else code
            if signed == -128:
                line[col * pixel:] = b"\xff" * ((width - col) * pixel)
                col = width
                break
            if signed >= 0:
                run = signed + 1
                if run > width - col or offset + pixel > len(document):
                    raise ValueError("That Apple Raster page could not be read.")
                sample = document[offset:offset + pixel]
                offset += pixel
                for _ in range(run):
                    line[col * pixel:(col + 1) * pixel] = sample
                    col += 1
            else:
                run = 1 - signed
                need = run * pixel
                if run > width - col or offset + need > len(document):
                    raise ValueError("That Apple Raster page could not be read.")
                line[col * pixel:col * pixel + need] = document[offset:offset + need]
                offset += need
                col += run
        for _ in range(repeat):
            if len(rows) >= height:
                break
            rows.append(bytes(line))
    return rows, offset


def _png(width: int, height: int, rows: list[bytes], pixel: int) -> bytes:
    raw = bytearray()
    for row in rows:
        raw.append(0)
        if pixel == 1:
            for value in row:
                raw.extend((value, value, value))
        elif pixel == 3:
            raw.extend(row)
        else:
            for index in range(0, len(row), 4):
                raw.extend(row[index:index + 3])
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + chunk(b"IEND", b"")
