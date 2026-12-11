"""
Driver import for the technician portal.

Manufacturers ship Linux/macOS drivers in many wrappers: a bare .ppd, a .ppd.gz, a .zip, a .tar.gz,
a Debian .deb, or several of these nested inside each other (Kyocera ships a zip of tarballs of
.debs). This module unpacks all of them safely and returns every PPD found.

A PPD is a text file describing the printer's options (trays, stapling, department codes). Some PPDs
are self-contained PostScript drivers and work anywhere. Others name a manufacturer "filter" program
(a compiled binary) that must also be installed; we detect that and warn instead of failing silently.
"""
from __future__ import annotations

import gzip
import hashlib
import io
import os
import re
import shutil
import tarfile
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

FILTER_DIRS = ["/usr/lib/cups/filter", "/usr/libexec/cups/filter"]
# Filters that ship with CUPS / cups-filters themselves.
STANDARD_FILTERS = {"-", "pstops", "rastertopclx", "rastertopdf", "pdftops", "pdftopdf", "gstoraster",
                    "gstopxl", "rastertopwg", "rastertoescpx", "rastertolabel", "rastertoepson",
                    "rastertohp", "foomatic-rip", "commandtops", "imagetops", "texttopdf", "sys5ippprinter"}

MAX_DOWNLOAD = 400 * 1024 * 1024       # manufacturer bundles can be large
MAX_EXTRACTED = 1500 * 1024 * 1024
MAX_FILES = 40_000
MAX_DEPTH = 5


class DriverError(Exception):
    pass


@dataclass
class PPDInfo:
    path: str
    nickname: str = ""
    manufacturer: str = ""
    model: str = ""
    language: str = ""
    filters: list[str] = field(default_factory=list)
    missing_filters: list[str] = field(default_factory=list)
    sha: str = ""

    @property
    def display(self) -> str:
        return self.nickname or self.model or Path(self.path).name

    def to_dict(self) -> dict:
        return {"path": self.path, "nickname": self.nickname, "manufacturer": self.manufacturer,
                "model": self.model, "language": self.language, "display": self.display,
                "missing_filters": self.missing_filters, "sha": self.sha}


# ---------------------------------------------------------------------------- PPD parsing
def read_ppd_bytes(path: str | Path) -> bytes:
    data = Path(path).read_bytes()
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    return data


def is_ppd(data: bytes) -> bool:
    return data.lstrip()[:10] == b"*PPD-Adobe"


def filter_installed(name: str) -> bool:
    if name in STANDARD_FILTERS:
        return True
    if name.startswith("/"):
        return os.path.exists(name)
    return any(os.path.exists(os.path.join(d, name)) for d in FILTER_DIRS)


def parse_ppd(data: bytes, path: str = "") -> PPDInfo:
    text = data.decode("latin-1", "replace")

    def attr(key: str) -> str:
        m = re.search(rf'^\*{key}:\s*"([^"]*)"', text, re.M)
        return m.group(1).strip() if m else ""

    filters = []
    for m in re.finditer(r'^\*cupsFilter2?:\s*"([^"]*)"', text, re.M):
        parts = m.group(1).split()
        if parts:
            filters.append(parts[-1])
    info = PPDInfo(path=path, nickname=attr("NickName"), manufacturer=attr("Manufacturer"),
                   model=attr("ModelName"), language=attr("LanguageVersion"),
                   filters=filters, sha=hashlib.sha256(data).hexdigest()[:16])
    info.missing_filters = sorted({f for f in filters if not filter_installed(f)})
    return info


# ---------------------------------------------------------------------------- extraction
class _Budget:
    def __init__(self) -> None:
        self.bytes = 0
        self.files = 0

    def charge(self, nbytes: int) -> None:
        self.bytes += nbytes
        self.files += 1
        if self.bytes > MAX_EXTRACTED or self.files > MAX_FILES:
            raise DriverError("This package is too large to unpack on the hub.")


def _safe_member(name: str) -> bool:
    # A leading slash is absolute on Linux and a drive-relative path on Windows. Reject both.
    if not name or name.startswith(("/", "\\")):
        return False
    return ".." not in Path(name).parts


def _read_ar(data: bytes) -> dict[str, bytes]:
    """Minimal 'ar' archive reader (the container format of .deb packages)."""
    if not data.startswith(b"!<arch>\n"):
        raise DriverError("Not a valid .deb package")
    out, i = {}, 8
    while i + 60 <= len(data):
        header = data[i:i + 60]
        name = header[:16].decode("ascii", "replace").strip().rstrip("/")
        size = int(header[48:58].decode().strip() or 0)
        out[name] = data[i + 60:i + 60 + size]
        i += 60 + size + (size % 2)
    return out


def _kind(name: str, head: bytes) -> str:
    n = name.lower()
    if head.startswith(b"!<arch>\n") or n.endswith(".deb"):
        return "deb"
    if head.startswith(b"PK\x03\x04"):
        return "zip"
    if n.endswith((".tar", ".tar.gz", ".tgz", ".tar.xz", ".txz", ".tar.bz2", ".tbz2")) or head[257:262] == b"ustar":
        return "tar"
    if head[:2] == b"\x1f\x8b":
        return "gz"   # .ppd.gz or a gzip that wraps a tar
    if head.startswith(b"\xfd7zXZ"):
        return "tar"  # xz is (almost) always a tarball here
    if is_ppd(head + b" " * 16):
        return "ppd"
    return "other"


_WINDOWS_SUFFIXES = (".inf", ".cat", ".dll", ".sys", ".exe", ".msi", ".cab")


def _is_windows_driver(name: str, data: bytes) -> bool:
    return name.lower().endswith(_WINDOWS_SUFFIXES) or data[:2] == b"MZ"


def windows_driver_message(filename: str) -> str:
    """What to tell a technician who uploaded a Windows package instead of a PPD."""
    low = filename.lower()
    if "kyocera" in low or re.search(r"kx|kxdriver", low):
        return ("This is Kyocera's Windows KX driver. Install that file on each computer, then set the "
                "printer to Full features so stapling and trays stay in the Windows print dialog. "
                "To add a driver on this hub, go back to the same Kyocera page and download "
                "Linux Print Driver, or the smaller Linux PPD for this model. Do not upload KX Print Driver.")
    return ("This is a Windows driver, so it can't be installed on the hub. Install it on each computer "
            "and choose Full features for the printer. To add a driver here, download the Linux or "
            "macOS package from the manufacturer.")


def _walk(name: str, data: bytes, out: dict[str, tuple[str, bytes]], budget: _Budget, depth: int,
          windows: list[str]) -> None:
    if depth > MAX_DEPTH:
        return
    kind = _kind(name, data[:512])
    if kind == "ppd":
        out.setdefault(hashlib.sha256(data).hexdigest(), (name, data))
    elif kind == "gz":
        try:
            inner = gzip.decompress(data)
        except (OSError, EOFError):
            return
        budget.charge(len(inner))
        _walk(name[:-3] if name.lower().endswith(".gz") else name + ".out", inner, out, budget, depth + 1, windows)
    elif kind == "zip":
        try:
            zf = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile:
            return
        for info in zf.infolist():
            if info.is_dir() or not _safe_member(info.filename):
                continue
            budget.charge(info.file_size)
            _walk(info.filename, zf.read(info), out, budget, depth + 1, windows)
    elif kind == "tar":
        try:
            tf = tarfile.open(fileobj=io.BytesIO(data), mode="r:*")
        except tarfile.TarError:
            return
        with tf:
            for m in tf.getmembers():
                if not m.isfile() or not _safe_member(m.name):
                    continue
                budget.charge(m.size)
                f = tf.extractfile(m)
                if f:
                    _walk(m.name, f.read(), out, budget, depth + 1, windows)
    elif kind == "deb":
        for member, payload in _read_ar(data).items():
            if member.startswith("data.tar"):
                budget.charge(len(payload))
                _walk(member, payload, out, budget, depth + 1, windows)
    elif _is_windows_driver(name, data):
        windows.append(name)


def extract_ppds(source: Path, dest_dir: Path) -> list[PPDInfo]:
    """Unpack `source` (any supported wrapper), write each distinct PPD to dest_dir, return their info."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    found: dict[str, tuple[str, bytes]] = {}
    windows: list[str] = []
    data = source.read_bytes()
    _walk(source.name, data, found, _Budget(), 0, windows)
    if not found and windows:
        raise DriverError(windows_driver_message(" ".join([source.name, *windows[:12]])))
    results = []
    for i, (inner_name, ppd) in enumerate(found.values()):
        info = parse_ppd(ppd)
        safe = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(inner_name).name)[:80] or "driver.ppd"
        if not safe.lower().endswith(".ppd"):
            safe += ".ppd"
        out = dest_dir / f"{i:05d}_{safe}"
        out.write_bytes(ppd)
        info.path = str(out)
        results.append(info)
    # English first, then by name: easier to pick from long manufacturer lists.
    results.sort(key=lambda r: (r.language.lower() not in ("english", ""), r.display.lower()))
    return results


# ---------------------------------------------------------------------------- download
def download(url: str, dest: Path, progress: dict | None = None) -> Path:
    parsed = urllib.parse.urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise DriverError("Enter a full web address starting with https://")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (TrakoRi driver download)"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            ctype = resp.headers.get("Content-Type", "")
            if "text/html" in ctype:
                raise DriverError("That link opens a web page, not a file. On the manufacturer's site, "
                                  "right-click the download button and copy the link address.")
            total = int(resp.headers.get("Content-Length") or 0)
            if total > MAX_DOWNLOAD:
                raise DriverError("That download is too large for the hub.")
            name = Path(urllib.parse.unquote(parsed.path)).name or "driver.bin"
            cd = resp.headers.get("Content-Disposition", "")
            m = re.search(r'filename="?([^";]+)"?', cd)
            if m:
                name = Path(m.group(1)).name
            target = dest / re.sub(r"[^A-Za-z0-9._-]+", "_", name)
            got = 0
            with open(target, "wb") as f:
                while chunk := resp.read(1024 * 256):
                    got += len(chunk)
                    if got > MAX_DOWNLOAD:
                        raise DriverError("That download is too large for the hub.")
                    f.write(chunk)
                    if progress is not None:
                        progress.update(received=got, total=total)
            return target
    except DriverError:
        raise
    except Exception as e:  # network errors, HTTP 404, TLS problems
        raise DriverError(f"The download failed: {e}. Check the hub has internet access and the link works.") from e


def cleanup(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True)


def best_match(make_model: str, candidates: list[dict], key: str = "name") -> dict | None:
    """Pick the driver whose name shares the most model tokens with the device (e.g. 'MZ5001ci')."""
    tokens = {t for t in re.findall(r"[a-z0-9]+", make_model.lower()) if len(t) > 1}
    if not tokens:
        return None
    # Model numbers (containing digits) matter far more than words like "printer".
    weight = {t: (5 if any(c.isdigit() for c in t) else 1) for t in tokens}
    best, best_score = None, 0
    for c in candidates:
        ctoks = set(re.findall(r"[a-z0-9]+", str(c.get(key, "")).lower()))
        score = sum(w for t, w in weight.items() if t in ctoks)
        if score > best_score:
            best, best_score = c, score
    # Require at least one model-number match, otherwise it's a guess.
    return best if best_score >= 5 else None
