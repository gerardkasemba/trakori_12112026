"""Hand a phone or Mac print job to the Windows printer it was sent to."""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

from .config import data_dir, is_windows, simulate
from .hidden import run as hidden_run
from .spooler import SpoolerError, plain_error

_MAX_BYTES = 40 * 1024 * 1024


class Unsupported(Exception):
    """The phone sent a file this office cannot print."""


def kind_of(document: bytes) -> str:
    """pdf, jpeg, or png. Anything else is empty."""
    if document.startswith(b"%PDF"):
        return "pdf"
    if document.startswith(b"\xff\xd8"):
        return "jpeg"
    if document.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if document.startswith(b"UNIRAST"):
        return "urf"
    return ""


def too_large(size: int) -> bool:
    return size > _MAX_BYTES


def submit(share: str, document: bytes) -> None:
    """Print this document on the named Windows queue. Tests do not print."""
    name = " ".join(str(share or "").split())
    if not name:
        raise SpoolerError("That printer is not on this PC.")
    if too_large(len(document)):
        raise Unsupported("That file is too large to print from a phone.")
    kind = kind_of(document)
    if not kind:
        raise Unsupported("A phone can print a PDF or a photo. This file is neither.")
    pages = [document]
    if kind == "urf":
        from .urf import pngs_from_urf
        try:
            pages = pngs_from_urf(document)
        except ValueError as exc:
            raise Unsupported("That Apple Raster job could not be read.") from exc
        kind = "png"
    if simulate():
        return
    suffix = {"pdf": ".pdf", "jpeg": ".jpg", "png": ".png"}[kind]
    folder = data_dir() / "spool" / "temp"
    folder.mkdir(parents=True, exist_ok=True)
    for page in pages:
        handle, raw = tempfile.mkstemp(suffix=suffix, prefix="phone-", dir=folder)
        path = Path(raw)
        try:
            os.write(handle, page)
            os.close(handle)
            handle = -1
            if is_windows():
                _print(name, path)
            else:
                _print_cups(name, path)
        finally:
            if handle >= 0:
                os.close(handle)
            path.unlink(missing_ok=True)


def _script() -> Path:
    bundled = getattr(sys, "_MEIPASS", "")
    if bundled:
        packed = Path(bundled) / "trakori" / "phoneprint.ps1"
        if packed.is_file():
            return packed
    return Path(__file__).resolve().parent / "phoneprint.ps1"


def _print_cups(share: str, path: Path) -> None:
    try:
        done = hidden_run(
            ["lp", "-d", share, "-t", "TraKoRi phone", str(path)],
            capture_output=True, text=True, timeout=120,
        )
    except OSError as exc:
        raise SpoolerError("This computer could not print that phone job.") from exc
    if done.returncode != 0:
        detail = (done.stderr or done.stdout or "").strip()
        raise SpoolerError(plain_error(detail) or "This computer could not print that phone job.", raw=detail)


def _print(share: str, path: Path) -> None:
    script = _script()
    if not script.is_file():
        raise SpoolerError("Phone printing is not installed on this PC.")
    try:
        done = hidden_run(
            [
                "powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                "-File", str(script), "-Printer", share, "-Path", str(path),
            ],
            capture_output=True, text=True, timeout=120,
        )
    except OSError as exc:
        raise SpoolerError("Windows could not print that phone job.") from exc
    if done.returncode != 0:
        detail = (done.stderr or done.stdout or "").strip()
        raise SpoolerError(plain_error(detail) or "Windows could not print that phone job.", raw=detail)
