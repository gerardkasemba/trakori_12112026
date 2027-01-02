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
    INTEL_WHEELS,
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
INTEL_FIELD_APP = ROOT / "build" / "intel-field" / "TraKoRi Field.app"
ENTITLEMENTS = ROOT / "installer" / "macos-entitlements.plist"


def run(command: list[str], **kwargs) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(command, check=True, text=True, **kwargs)
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or "").strip()
        if detail:
            raise SystemExit(detail) from exc
        raise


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


def strip_signature(path: Path) -> None:
    """lipo leaves a broken signature on a joined Mac program. Remove it before signing."""
    subprocess.run(
        ["codesign", "--remove-signature", str(path)],
        check=False,
        text=True,
        capture_output=True,
    )


def adhoc_sign(path: Path) -> None:
    """Give a joined Mac program a valid signature slot that Developer ID can replace."""
    run(["codesign", "--force", "--sign", "-", str(path)])


def describe_macho(path: Path) -> str:
    lines = [str(path)]
    for command in (
        ["file", "-b", str(path)],
        ["lipo", "-archs", str(path)],
        ["codesign", "-dv", "--verbose=4", str(path)],
    ):
        done = subprocess.run(command, check=False, text=True, capture_output=True)
        text = ((done.stdout or "") + (done.stderr or "")).strip()
        if text:
            lines.append(text)
    return "\n".join(lines)


def sign_macho(path: Path, identity: str, entitlements: bool = False) -> None:
    strip_signature(path)
    adhoc_sign(path)
    command = [
        "codesign", "--force", "--timestamp", "--options", "runtime",
        "--sign", identity, str(path),
    ]
    if entitlements:
        command[5:5] = ["--entitlements", str(ENTITLEMENTS)]
    try:
        run(command)
    except (subprocess.CalledProcessError, SystemExit):
        print(describe_macho(path), flush=True)
        raise


def sign_tree(folder: Path, identity: str) -> None:
    files = sorted((path for path in folder.rglob("*") if macho(path)), key=lambda path: len(path.parts), reverse=True)
    for path in files:
        sign_macho(path, identity, entitlements=path.suffix.lower() not in {".so", ".dylib"})


def _tree_has_macho(folder: Path) -> bool:
    for path in folder.rglob("*"):
        if path.is_symlink() or not path.is_file():
            continue
        if macho(path):
            return True
    return False


def _move_macos_data(source: Path, macos: Path, resources: Path) -> None:
    relative = source.relative_to(macos)
    destination = resources / relative
    destination.parent.mkdir(parents=True, exist_ok=True)
    _merge_data(source, destination, relative)
    source.symlink_to(os.path.relpath(destination, start=source.parent))


def _merge_data(source: Path, destination: Path, relative: Path) -> None:
    """Nuitka already keeps some folders, such as tcl-files/cookiejar0.2, in Resources."""
    if not destination.exists() and not destination.is_symlink():
        shutil.move(str(source), str(destination))
        return
    if source.is_symlink() and source.resolve() == destination.resolve():
        source.unlink()
        return
    if source.is_dir() and destination.is_dir() and not source.is_symlink() and not destination.is_symlink():
        for child in sorted(source.iterdir(), key=lambda path: path.name):
            _merge_data(child, destination / child.name, relative / child.name)
        source.rmdir()
        return
    if source.is_file() and destination.is_file() and source.read_bytes() == destination.read_bytes():
        source.unlink()
        return
    raise SystemExit(f"The Field Tool Mac resources already contain a different {relative.as_posix()}.")


def _relocate_macos_folder(folder: Path, macos: Path, resources: Path, keep: set[str] | None = None) -> None:
    keep = keep or set()
    for child in sorted(folder.iterdir(), key=lambda path: path.name):
        if child.name in keep or child.is_symlink():
            continue
        if child.is_file():
            if not macho(child):
                _move_macos_data(child, macos, resources)
            continue
        if child.is_dir():
            if _tree_has_macho(child):
                _relocate_macos_folder(child, macos, resources)
            else:
                _move_macos_data(child, macos, resources)


def relocate_field_data(app: Path) -> None:
    """Contents/MacOS may only hold code. Move Field data files into Resources."""
    macos = app / "Contents" / "MacOS"
    resources = app / "Contents" / "Resources"
    if not macos.is_dir():
        raise SystemExit("The Field Tool Mac app is missing its program folder.")
    resources.mkdir(parents=True, exist_ok=True)
    _relocate_macos_folder(macos, macos, resources, keep={"TraKoRiField"})
    print("Moved Field Tool data files into Contents/Resources.", flush=True)


def macho_arches(path: Path) -> str:
    try:
        return run(["lipo", "-archs", str(path)], capture_output=True).stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError, OSError):
        return ""


def _thin(path: Path, arch: str, destination: Path) -> None:
    arches = macho_arches(path).split()
    if arches == [arch]:
        shutil.copy2(path, destination)
        return
    if arch not in arches:
        raise SystemExit(f"{path.name} does not contain {arch}.")
    run(["lipo", "-thin", arch, str(path), "-output", str(destination)])


def universal_field_app(arm: Path, intel: Path, destination: Path) -> None:
    """Join the Apple Silicon and Intel Field apps into one universal app."""
    if not arm.is_dir() or not intel.is_dir():
        raise SystemExit("Both Field Tool Mac apps are required.")
    if destination.resolve() in {arm.resolve(), intel.resolve()}:
        raise SystemExit("The universal Field Tool app needs its own folder.")
    if destination.exists():
        shutil.rmtree(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    run(["ditto", str(arm), str(destination)])
    arm_machos = sorted(path.relative_to(destination) for path in destination.rglob("*") if macho(path))
    intel_machos = sorted(path.relative_to(intel) for path in intel.rglob("*") if macho(path))
    if arm_machos != intel_machos:
        raise SystemExit("The Intel and Apple Silicon Field apps do not contain the same programs.")
    with tempfile.TemporaryDirectory() as raw:
        folder = Path(raw)
        for relative in arm_machos:
            target = destination / relative
            other = intel / relative
            mode = target.stat().st_mode
            arm_thin = folder / "arm"
            intel_thin = folder / "intel"
            combined = folder / "universal"
            _thin(target, "arm64", arm_thin)
            _thin(other, "x86_64", intel_thin)
            strip_signature(arm_thin)
            strip_signature(intel_thin)
            run(["lipo", "-create", str(arm_thin), str(intel_thin), "-output", str(combined)])
            strip_signature(combined)
            adhoc_sign(combined)
            shutil.copy2(combined, target)
            target.chmod(mode)
            arches = macho_arches(target)
            if "arm64" not in arches or "x86_64" not in arches:
                raise SystemExit(f"{relative.as_posix()} is not a universal Mac program.")


def signed_wheels(identity: str) -> bytes:
    if not INTEL_WHEELS.is_dir():
        raise SystemExit("The Intel Mac wheels are missing.")
    raw = mac_wheels(require_intel=True)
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


def apple_office_pkg(archive: bytes, wheels: bytes, destination: Path, python: dict[str, bytes], app: Path) -> None:
    """Build a flat installer with Apple's pkgbuild, which productsign can read."""
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        payload = folder / "payload"
        scripts = folder / "scripts"
        payload.mkdir()
        scripts.mkdir()
        (payload / "Host.tgz").write_bytes(archive)
        (payload / "Wheels.tgz").write_bytes(wheels)
        (payload / "Python-arm64.tgz").write_bytes(python["arm64"])
        (payload / "Python-x86_64.tgz").write_bytes(python["x86_64"])
        if not app.is_dir():
            raise SystemExit("The signed TraKoRi Mac app is missing.")
        run(["ditto", str(app), str(payload / "TraKoRi.app")])
        post = scripts / "postinstall"
        post.write_text(_postinstall(), encoding="utf-8", newline="\n")
        post.chmod(0o755)
        component = folder / "TraKoRi-Host-component.pkg"
        # TraKoRi.app lives in Application Support only long enough to be copied
        # into Applications. Relocation would update an older copy elsewhere and
        # leave the installer with no app to copy.
        bundles = folder / "component.plist"
        bundles.write_text(
            """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<array>
  <dict>
    <key>RootRelativeBundlePath</key>
    <string>TraKoRi.app</string>
    <key>BundleIsRelocatable</key>
    <false/>
    <key>BundleIsVersionChecked</key>
    <false/>
    <key>BundleHasStrictIdentifier</key>
    <true/>
    <key>BundleOverwriteAction</key>
    <string>upgrade</string>
  </dict>
</array>
</plist>
""",
            encoding="utf-8",
        )
        run([
            "pkgbuild",
            "--root", str(payload),
            "--scripts", str(scripts),
            "--identifier", "com.trakori.host",
            "--version", "1.0.0",
            "--install-location", INSTALL_ROOT,
            "--component-plist", str(bundles),
            str(component),
        ])
        distribution = folder / "Distribution.xml"
        distribution.write_text(
            """<?xml version="1.0" encoding="utf-8"?>
<installer-gui-script minSpecVersion="1">
    <title>TraKoRi</title>
    <options customize="never" require-scripts="false" hostArchitectures="x86_64,arm64"/>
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
    from hostsetup.mac_bundle import LAUNCHER, prepare_office_app, prepare_office_bundle

    prepare_office_bundle()
    run([
        "codesign", "--force", "--timestamp", "--options", "runtime",
        "--entitlements", str(ENTITLEMENTS),
        "--sign", application, str(LAUNCHER),
    ])
    office_app = prepare_office_app()
    run([
        "codesign", "--force", "--timestamp", "--options", "runtime",
        "--entitlements", str(ENTITLEMENTS),
        "--sign", application, str(office_app),
    ])
    run(["codesign", "--verify", "--deep", "--strict", str(office_app)])
    submit = ROOT / "website" / "TraKoRi-Host-app.zip"
    submit.parent.mkdir(parents=True, exist_ok=True)
    if submit.exists():
        submit.unlink()
    run(["ditto", "-c", "-k", "--keepParent", str(office_app), str(submit)])
    notarize(submit, staple=False)
    run(["xcrun", "stapler", "staple", str(office_app)])
    submit.unlink(missing_ok=True)
    archive = application_archive()
    from hostsetup.mac_python import prepare_office_python

    python = prepare_office_python(sign=lambda folder: sign_tree(folder, application))
    unsigned = ROOT / "website" / "TraKoRi-Host-unsigned.pkg"
    PKG_OUT.parent.mkdir(parents=True, exist_ok=True)
    apple_office_pkg(archive, signed_wheels(application), unsigned, python, office_app)
    run(["productsign", "--sign", installer, "--timestamp", str(unsigned), str(PKG_OUT)])
    unsigned.unlink(missing_ok=True)
    notarize(PKG_OUT)
    linux = _linux_installer(archive)
    LINUX_OUT.write_bytes(linux)
    OUT.write_bytes(zip_bytes(PKG_OUT.read_bytes(), linux))
    print(PKG_OUT, PKG_OUT.stat().st_size)
    print(OUT, OUT.stat().st_size)


def build_field(application: str, installer: str) -> None:
    from hostsetup.mac_bundle import prepare_field_icon

    icon = prepare_field_icon()
    env = os.environ.copy()
    env["TRAKORI_MAC_ARCH"] = "arm64"
    env["TRAKORI_MAC_ICON"] = str(icon)
    from hostsetup.nuitka_field_mac import build as build_field_mac, smoke
    build_field_mac("arm64", icon)
    if not FIELD_APP.is_dir():
        raise SystemExit("The Field Tool Mac app was not built.")
    if not INTEL_FIELD_APP.is_dir():
        raise SystemExit("The Intel Field Tool Mac app is missing.")
    staged = ROOT / "build" / "field-universal" / "TraKoRi Field.app"
    universal_field_app(FIELD_APP, INTEL_FIELD_APP, staged)
    if FIELD_APP.exists():
        shutil.rmtree(FIELD_APP)
    run(["ditto", str(staged), str(FIELD_APP)])
    arches = macho_arches(FIELD_APP / "Contents" / "MacOS" / "TraKoRiField")
    if "arm64" not in arches or "x86_64" not in arches:
        raise SystemExit("The Field Tool Mac app is not universal.")
    relocate_field_data(FIELD_APP)
    sign_tree(FIELD_APP, application)
    strip_signature(FIELD_APP)
    run([
        "codesign", "--force", "--timestamp", "--options", "runtime",
        "--entitlements", str(ENTITLEMENTS),
        "--sign", application, str(FIELD_APP),
    ])
    run(["codesign", "--verify", "--deep", "--strict", str(FIELD_APP)])
    smoke(FIELD_APP)
    run(["codesign", "--verify", "--deep", "--strict", str(FIELD_APP)])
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
        "The tool opens in a browser on this computer.\n"
        "Read the agreement and accept it before you connect to a copier.\n"
        "A pull or push needs internet and a Field Tool key.\n",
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
        scripts = folder / "scripts"
        scripts.mkdir()
        post = scripts / "postinstall"
        post.write_text(
            """#!/bin/bash
set -euo pipefail
uid=$(stat -f %u /dev/console 2>/dev/null || true)
if [[ -n "$uid" && "$uid" != "0" ]]; then
  launchctl asuser "$uid" /usr/bin/open "/Applications/TraKoRi Field.app" 2>/dev/null || true
fi
""",
            encoding="utf-8",
            newline="\n",
        )
        post.chmod(0o755)
        run([
            "pkgbuild",
            "--component", str(FIELD_APP),
            "--scripts", str(scripts),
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
    <options customize="never" require-scripts="false" hostArchitectures="x86_64,arm64"/>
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
