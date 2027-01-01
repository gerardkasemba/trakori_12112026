"""Sign, notarize, and staple the Mac office installer and Field Tool.

This runs on a Mac, including a GitHub Actions macOS runner. It reads the
Developer ID certificates and Apple notarization login from the environment.
It never prints those secrets.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hostsetup.pack import (  # noqa: E402
    INSTALL_ROOT,
    LINUX_OUT,
    OUT,
    PKG_OUT,
    _linux_installer,
    _postinstall,
    application_archive,
    mac_wheels,
    zip_bytes,
)
from hostsetup.pack_field import zip_bytes as field_zip_bytes  # noqa: E402

FIELD_ZIP = ROOT / "website" / "TraKoRi-Field.zip"
FIELD_PKG = ROOT / "website" / "TraKoRi-Field.pkg"
FIELD_APP = ROOT / "dist" / "TraKoRi Field.app"
ENTITLEMENTS = ROOT / "installer" / "macos-entitlements.plist"


def run(command: list[str], **kwargs) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, check=True, text=True, **kwargs)


def need(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise SystemExit(f"{name} is missing.")
    return value


def identities() -> tuple[str, str]:
    listed = run(["security", "find-identity", "-v"], capture_output=True).stdout
    application = next((line.split('"')[1] for line in listed.splitlines() if "Developer ID Application:" in line), "")
    installer = next((line.split('"')[1] for line in listed.splitlines() if "Developer ID Installer:" in line), "")
    if not application or not installer:
        raise SystemExit("The Mac keychain does not have both Developer ID certificates.")
    return application, installer


def macho(path: Path) -> bool:
    if not path.is_file() or path.is_symlink():
        return False
    try:
        kind = run(["file", "-b", str(path)], capture_output=True).stdout
    except (subprocess.CalledProcessError, FileNotFoundError, OSError):
        return False
    return "Mach-O" in kind


def sign_macho(path: Path, identity: str) -> None:
    run([
        "codesign", "--force", "--timestamp", "--options", "runtime",
        "--entitlements", str(ENTITLEMENTS),
        "--sign", identity, str(path),
    ])


def sign_tree(folder: Path, identity: str) -> None:
    files = sorted((path for path in folder.rglob("*") if macho(path)), key=lambda path: len(path.parts), reverse=True)
    for path in files:
        sign_macho(path, identity)


def signed_wheels(identity: str) -> bytes:
    raw = mac_wheels()
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        archive_path = folder / "wheels.tgz"
        archive_path.write_bytes(raw)
        wheels = folder / "wheels"
        wheels.mkdir()
        with tarfile.open(archive_path, "r:gz") as archive:
            archive.extractall(wheels, filter="fully_trusted")
        for wheel in sorted(wheels.glob("*.whl")):
            unpacked = folder / (wheel.stem + "-open")
            unpacked.mkdir()
            with zipfile.ZipFile(wheel) as packed:
                packed.extractall(unpacked)
            sign_tree(unpacked, identity)
            rebuilt = folder / wheel.name
            with zipfile.ZipFile(rebuilt, "w", compression=zipfile.ZIP_DEFLATED) as packed:
                for path in unpacked.rglob("*"):
                    if path.is_file():
                        packed.write(path, path.relative_to(unpacked).as_posix())
            wheel.write_bytes(rebuilt.read_bytes())
        buf_path = folder / "signed-wheels.tgz"
        with tarfile.open(buf_path, "w:gz") as archive:
            for path in sorted(wheels.iterdir()):
                if path.is_file():
                    archive.add(path, arcname=path.name)
        return buf_path.read_bytes()


def notary_args() -> list[str]:
    return [
        "--key", need("APPLE_API_KEY_PATH"),
        "--key-id", need("APPLE_API_KEY_ID"),
        "--issuer", need("APPLE_API_ISSUER_ID"),
    ]


def notarize(path: Path, staple: bool = True) -> None:
    result = subprocess.run(
        ["xcrun", "notarytool", "submit", str(path), *notary_args(), "--wait"],
        text=True,
        capture_output=True,
    )
    sys.stdout.write(result.stdout)
    sys.stderr.write(result.stderr)
    if result.returncode != 0 or "status: Accepted" not in result.stdout:
        raise SystemExit(f"Apple did not accept {path.name} for notarization.")
    if staple:
        run(["xcrun", "stapler", "staple", str(path)])


def apple_office_pkg(archive: bytes, wheels: bytes, destination: Path) -> None:
    """Build a flat installer with Apple's pkgbuild, which productsign can read."""
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        payload = folder / "payload"
        scripts = folder / "scripts"
        payload.mkdir()
        scripts.mkdir()
        (payload / "Host.tgz").write_bytes(archive)
        (payload / "Wheels.tgz").write_bytes(wheels)
        post = scripts / "postinstall"
        post.write_text(_postinstall(), encoding="utf-8", newline="\n")
        post.chmod(0o755)
        component = folder / "TraKoRi-Host-component.pkg"
        run([
            "pkgbuild",
            "--root", str(payload),
            "--scripts", str(scripts),
            "--identifier", "com.trakori.host",
            "--version", "1.0.0",
            "--install-location", INSTALL_ROOT,
            str(component),
        ])
        distribution = folder / "Distribution.xml"
        distribution.write_text(
            """<?xml version="1.0" encoding="utf-8"?>
<installer-gui-script minSpecVersion="1">
    <title>TraKoRi</title>
    <options customize="never" require-scripts="false" hostArchitectures="arm64"/>
    <choices-outline>
        <line choice="default"/>
    </choices-outline>
    <choice id="default" title="TraKoRi">
        <pkg-ref id="com.trakori.host"/>
    </choice>
    <pkg-ref id="com.trakori.host" version="1.0.0">TraKoRi-Host-component.pkg</pkg-ref>
</installer-gui-script>
""",
            encoding="utf-8",
        )
        run(["productbuild", "--distribution", str(distribution), "--package-path", str(folder), str(destination)])


def build_office(application: str, installer: str) -> None:
    archive = application_archive()
    unsigned = ROOT / "website" / "TraKoRi-Host-unsigned.pkg"
    PKG_OUT.parent.mkdir(parents=True, exist_ok=True)
    apple_office_pkg(archive, signed_wheels(application), unsigned)
    run(["productsign", "--sign", installer, "--timestamp", str(unsigned), str(PKG_OUT)])
    unsigned.unlink(missing_ok=True)
    notarize(PKG_OUT)
    linux = _linux_installer(archive)
    LINUX_OUT.write_bytes(linux)
    OUT.write_bytes(zip_bytes(PKG_OUT.read_bytes(), linux))
    print(PKG_OUT, PKG_OUT.stat().st_size)
    print(OUT, OUT.stat().st_size)


def build_field(application: str, installer: str) -> None:
    run([sys.executable, "-m", "PyInstaller", "--noconfirm", "TraKoRiFieldMac.spec"], cwd=ROOT)
    if not FIELD_APP.is_dir():
        raise SystemExit("The Field Tool Mac app was not built.")
    sign_tree(FIELD_APP, application)
    run([
        "codesign", "--force", "--deep", "--timestamp", "--options", "runtime",
        "--entitlements", str(ENTITLEMENTS),
        "--sign", application, str(FIELD_APP),
    ])
    submit = ROOT / "website" / "TraKoRi-Field-notarize.zip"
    submit.parent.mkdir(parents=True, exist_ok=True)
    if submit.exists():
        submit.unlink()
    run(["ditto", "-c", "-k", "--keepParent", str(FIELD_APP), str(submit)])
    notarize(submit, staple=False)
    run(["xcrun", "stapler", "staple", str(FIELD_APP)])
    submit.unlink(missing_ok=True)
    build_field_pkg(installer)
    stage = ROOT / "website" / "TraKoRi Field"
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    run(["ditto", str(FIELD_APP), str(stage / "TraKoRi Field.app")])
    unsigned = field_zip_bytes()
    with tempfile.TemporaryDirectory() as tmp:
        raw = Path(tmp) / "unsigned.zip"
        raw.write_bytes(unsigned)
        with zipfile.ZipFile(raw) as archive:
            archive.extractall(Path(tmp) / "linux")
        linux_root = Path(tmp) / "linux" / "TraKoRi Field"
        for name in ("TraKoRi-Field.sh", "Read me.txt", "FIELD-EULA.txt"):
            source = linux_root / name
            if source.is_file():
                shutil.copy2(source, stage / name)
    (stage / "Read me.txt").write_text(
        "TraKoRi Field Tool\n\n"
        "On a Mac, open TraKoRi-Field.pkg.\n"
        "On Linux, run bash TraKoRi-Field.sh.\n"
        "The tool opens in a browser on this computer. No account is needed.\n"
        "Read the agreement and accept it before you connect to a copier.\n"
        "Passwords you type stay on this laptop.\n",
        encoding="utf-8",
    )
    if FIELD_ZIP.exists():
        FIELD_ZIP.unlink()
    run(["ditto", "-c", "-k", "--keepParent", str(stage), str(FIELD_ZIP)])
    print(FIELD_ZIP, FIELD_ZIP.stat().st_size)
    print(FIELD_PKG, FIELD_PKG.stat().st_size)


def build_field_pkg(installer: str) -> None:
    """Install TraKoRi Field.app with a signed package. A zip is what Chrome flags."""
    if FIELD_PKG.exists():
        FIELD_PKG.unlink()
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        component = folder / "TraKoRi-Field-component.pkg"
        run([
            "pkgbuild",
            "--component", str(FIELD_APP),
            "--install-location", "/Applications",
            "--identifier", "com.trakori.field",
            "--version", "1.0.0",
            str(component),
        ])
        distribution = folder / "Distribution.xml"
        distribution.write_text(
            """<?xml version="1.0" encoding="utf-8"?>
<installer-gui-script minSpecVersion="1">
    <title>TraKoRi Field</title>
    <options customize="never" require-scripts="false" hostArchitectures="arm64"/>
    <choices-outline>
        <line choice="default"/>
    </choices-outline>
    <choice id="default" title="TraKoRi Field">
        <pkg-ref id="com.trakori.field"/>
    </choice>
    <pkg-ref id="com.trakori.field" version="1.0.0">TraKoRi-Field-component.pkg</pkg-ref>
</installer-gui-script>
""",
            encoding="utf-8",
        )
        unsigned = folder / "TraKoRi-Field-unsigned.pkg"
        run(["productbuild", "--distribution", str(distribution), "--package-path", str(folder), str(unsigned)])
        run(["productsign", "--sign", installer, "--timestamp", str(unsigned), str(FIELD_PKG)])
    notarize(FIELD_PKG)


def main() -> None:
    if sys.platform != "darwin":
        raise SystemExit("Mac signing runs on macOS.")
    application, installer = identities()
    build_office(application, installer)
    build_field(application, installer)


if __name__ == "__main__":
    main()
