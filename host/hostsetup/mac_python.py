"""The Python that ships inside the Mac office installer.

Office Macs should not have to find or install Python. The signed build
downloads one pinned CPython for Intel and Apple Silicon, checks the
published hashes, and signs every program file before it goes in the pkg.
"""
from __future__ import annotations

import hashlib
import io
import os
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "build" / "mac-python"
RELEASE = "20261215"
VERSION = "3.12.16"
ARCHIVES = {
    "arm64": (
        f"cpython-{VERSION}+{RELEASE}-aarch64-apple-darwin-install_only.tar.gz",
        "8f49cf65aeaf5f9e412ba809c8fd298bdd062e51995dcbe68fc566d70495ead4",
    ),
    "x86_64": (
        f"cpython-{VERSION}+{RELEASE}-x86_64-apple-darwin-install_only.tar.gz",
        "b97d29d167d50b9e266b853edfcf8a2ff7923fb063cdf72c7e8f62e4ea9fc2f6",
    ),
}


def archive_name(arch: str) -> str:
    return f"Python-{arch}.tgz"


def _url(filename: str) -> str:
    return f"https://github.com/astral-sh/python-build-standalone/releases/download/{RELEASE}/{filename}"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download_archive(arch: str) -> Path:
    filename, expected = ARCHIVES[arch]
    CACHE.mkdir(parents=True, exist_ok=True)
    destination = CACHE / filename
    if destination.is_file() and _sha256(destination) == expected:
        return destination
    temporary = destination.with_suffix(destination.suffix + ".part")
    urllib.request.urlretrieve(_url(filename), temporary)
    if _sha256(temporary) != expected:
        temporary.unlink(missing_ok=True)
        raise SystemExit(f"The bundled Mac Python download for {arch} did not match its published hash.")
    temporary.replace(destination)
    return destination


def _extract(archive: Path, destination: Path) -> Path:
    if destination.exists():
        shutil.rmtree(destination)
    destination.mkdir(parents=True)
    with tarfile.open(archive, "r:gz") as packed:
        packed.extractall(destination, filter="fully_trusted")
    runtime = destination / "python"
    binary = runtime / "bin" / "python3"
    if not binary.exists():
        raise SystemExit(f"The bundled Mac Python for {archive.name} is missing python3.")
    return runtime


def _pack(runtime: Path) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", format=tarfile.GNU_FORMAT) as archive:
        archive.add(runtime, arcname="python")
    return buf.getvalue()


def _run_python(binary: Path, arch: str, script: str) -> None:
    command = [str(binary), "-c", script]
    if arch == "x86_64" and os.uname().machine != "x86_64":
        command = ["/usr/bin/arch", "-x86_64", *command]
    subprocess.run(command, check=True)


def prepare_python(arch: str, sign=None) -> bytes:  # noqa: ANN001
    """Return a signed Python tree for one Mac architecture."""
    archive = download_archive(arch)
    with tempfile.TemporaryDirectory() as raw:
        runtime = _extract(archive, Path(raw) / "unpacked")
        if sign is not None:
            sign(runtime)
        binary = runtime / "bin" / "python3"
        try:
            _run_python(
                binary,
                arch,
                "import platform, sys, tkinter, venv; "
                f"raise SystemExit(0 if platform.machine() == '{arch}' and sys.version_info[:2] == (3, 12) else 1)",
            )
        except (subprocess.CalledProcessError, FileNotFoundError, OSError) as error:
            if arch == "x86_64":
                kind = subprocess.run(["file", "-b", str(binary)], check=True, capture_output=True, text=True).stdout
                if "x86_64" not in kind:
                    raise SystemExit("The bundled Intel Mac Python is not an Intel program.") from error
            else:
                raise SystemExit(f"The bundled Mac Python for {arch} could not start.") from error
        packed = CACHE / archive_name(arch)
        packed.write_bytes(_pack(runtime))
        return packed.read_bytes()


def prepare_office_python(sign=None) -> dict[str, bytes]:  # noqa: ANN001
    return {arch: prepare_python(arch, sign=sign) for arch in ("arm64", "x86_64")}


def cached_office_python() -> dict[str, bytes]:
    found: dict[str, bytes] = {}
    for arch in ("arm64", "x86_64"):
        path = CACHE / archive_name(arch)
        if not path.is_file():
            raise SystemExit("The Mac office installer needs the bundled Python for Intel and Apple Silicon.")
        found[arch] = path.read_bytes()
    return found
