"""Office jobs a Mac host does with the tools macOS already has.

File sharing, a scan account, and a Windows disk opened from this Mac use
the same names and passwords as the Windows office PC.
"""
from __future__ import annotations

import os
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import quote

from .config import data_dir

_scan_user = ""


class MacOfficeError(Exception):
    pass


def _run(args: list[str], timeout: int = 60, env: dict[str, str] | None = None) -> str:
    try:
        done = subprocess.run(args, capture_output=True, text=True, timeout=timeout, env=env)
    except (OSError, subprocess.SubprocessError) as exc:
        raise MacOfficeError(str(exc)) from exc
    if done.returncode != 0:
        detail = (done.stderr or done.stdout or "").strip()
        raise MacOfficeError(detail or f"{args[0]} failed ({done.returncode})")
    return (done.stdout or "").strip()


def provision_scan_share(path: Path, share: str, username: str, password: str) -> None:
    """Share the Scans folder and keep the copier account password in sync."""
    global _scan_user
    path.mkdir(parents=True, exist_ok=True)
    _ensure_scan_user(username, password)
    _scan_user = username
    own_scan_tree(path)
    subprocess.run(["launchctl", "enable", "system/com.apple.smbd"], capture_output=True, timeout=20)
    subprocess.run(["launchctl", "kickstart", "-k", "system/com.apple.smbd"], capture_output=True, timeout=20)
    listed = subprocess.run(["sharing", "-l"], capture_output=True, text=True, timeout=20)
    if share not in (listed.stdout or ""):
        _run(["sharing", "-a", str(path), "-S", share, "-s", "001", "-g", "000"], timeout=30)
    else:
        subprocess.run(["sharing", "-e", share, "-s", "001"], capture_output=True, timeout=20)


def own_scan_tree(path: Path) -> None:
    """The copier signs in as the scan account, so that account must own the scan folders."""
    username = _scan_user
    if not username:
        return
    try:
        import pwd
        info = pwd.getpwnam(username)
    except (ImportError, KeyError):
        try:
            os.chmod(path, 0o770)
        except OSError:
            pass
        return
    try:
        os.chmod(path, 0o770)
    except OSError:
        pass
    for root, dirs, files in os.walk(path):
        try:
            os.chown(root, info.pw_uid, info.pw_gid)
        except OSError:
            pass
        for name in dirs + files:
            try:
                os.chown(os.path.join(root, name), info.pw_uid, info.pw_gid)
            except OSError:
                pass


def _ensure_scan_user(username: str, password: str) -> None:
    existing = subprocess.run(["dscl", ".", "-read", f"/Users/{username}"], capture_output=True, timeout=15)
    if existing.returncode != 0:
        _run(["sysadminctl", "-addUser", username, "-fullName", "TraKoRi scans", "-password", password])
        subprocess.run(["dscl", ".", "-create", f"/Users/{username}", "UserShell", "/usr/bin/false"],
                       capture_output=True, timeout=15)
    else:
        _run(["dscl", ".", "-passwd", f"/Users/{username}", password])


def mount_share(host: str, share: str, username: str, password: str) -> Path:
    """Open one Windows share. The caller unmounts the folder when finished."""
    mount = Path(tempfile.mkdtemp(prefix="trakori-smb-"))
    user = quote(username, safe="")
    secret = quote(password, safe="")
    target = f"//{user}:{secret}@{host}/{share}"
    try:
        _run(["mount_smbfs", target, str(mount)], timeout=30)
    except MacOfficeError:
        shutil.rmtree(mount, ignore_errors=True)
        raise
    return mount


def unmount(mount: Path) -> None:
    subprocess.run(["umount", str(mount)], capture_output=True, timeout=20)
    shutil.rmtree(mount, ignore_errors=True)


def drives_on(host: str, username: str = "", password: str = "") -> list[dict[str, str]]:
    found: list[dict[str, str]] = []
    letters = ["C", "D", "E", "F"]
    for letter in letters:
        share = f"{letter}$"
        try:
            if username and password:
                mount = mount_share(host, share, username, password)
                unmount(mount)
            else:
                probe = subprocess.run(
                    ["nc", "-z", "-G", "2", host, "445"],
                    capture_output=True, timeout=4,
                )
                if probe.returncode != 0:
                    continue
        except MacOfficeError:
            continue
        found.append({"letter": letter, "label": "Local Disk" if letter == "C" else "Data"})
    return found or [{"letter": "C", "label": "Local Disk"}]


def test_share(host: str, path: str, username: str, password: str) -> str:
    parts = [part for part in path.replace("/", "\\").split("\\") if part]
    if not parts:
        raise MacOfficeError("Enter the folder on that computer.")
    mount = mount_share(host, parts[0], username, password)
    try:
        target = mount.joinpath(*parts[1:]) if len(parts) > 1 else mount
        if not target.exists():
            raise MacOfficeError("That folder could not be opened.")
    finally:
        unmount(mount)
    return f"Connected to \\\\{host}\\{path} as {username}."


def folder_files(host: str, path: str, username: str, password: str) -> list[dict[str, object]]:
    parts = [part for part in path.replace("/", "\\").split("\\") if part and part not in {".", ".."}]
    if not parts:
        return []
    try:
        mount = mount_share(host, parts[0], username, password)
    except MacOfficeError:
        return []
    try:
        folder = mount.joinpath(*parts[1:]) if len(parts) > 1 else mount
        files = []
        suffixes = {".pdf", ".tif", ".tiff", ".jpg", ".jpeg", ".png"}
        try:
            entries = list(folder.iterdir())
        except OSError:
            return []
        for item in entries:
            try:
                if not item.is_file() or item.suffix.lower() not in suffixes:
                    continue
                stat = item.stat()
            except OSError:
                continue
            files.append({"name": item.name, "size": stat.st_size, "modified": int(stat.st_mtime)})
        files.sort(key=lambda row: int(row["modified"]), reverse=True)
        return files
    finally:
        unmount(mount)


def create_windows_folder(host: str, drive: str, account: str, username: str, password: str,
                          person: str, match_profile, folder_name_for, local_scan_path) -> tuple[str, str, bool]:
    """Create the folder on that Windows PC and share it. Returns share, local path, shortcut placed."""
    letter = (drive or "C").strip().rstrip(":\\").upper()[:1] or "C"
    mount = mount_share(host, f"{letter}$", username, password)
    try:
        users = mount / "Users"
        if not users.is_dir():
            raise MacOfficeError(
                f"There is no Users folder on {letter}:. Choose the drive where that person's Windows folder is."
            )
        names = [entry.name for entry in users.iterdir() if entry.is_dir()]
        profile = match_profile(account, names, letter)
        label = folder_name_for(person or profile)
        folder = users / profile / label
        folder.mkdir(exist_ok=True)
        place = local_scan_path(profile, letter, label)
        placed = _place_shortcut(users / profile, label, place)
    finally:
        unmount(mount)
    share = _add_windows_share(host, username, password, label, place)
    return share, place, placed


def create_drive_folder(host: str, drive: str, account: str, username: str, password: str,
                        folder: str) -> tuple[str, str, bool]:
    """Create the drive-root folder Windows uses, share it, and put a desktop shortcut."""
    letter = (drive or "C").strip().rstrip(":\\").upper()[:1] or "C"
    mount = mount_share(host, f"{letter}$", username, password)
    try:
        target = mount / folder
        target.mkdir(exist_ok=True)
        place = f"{letter}:\\{folder}"
        profile = _profile_on_c(host, account, username, password) if letter != "C" else mount / "Users" / account
        placed = False
        if letter == "C":
            placed = _place_shortcut(profile, folder, place)
    finally:
        unmount(mount)
    if letter != "C":
        placed = _shortcut_on_c(host, account, username, password, folder, place)
    share = _add_windows_share(host, username, password, folder, place)
    return share, place, placed


def remove_windows_folder(host: str, share: str, username: str, password: str) -> str:
    """Remove a folder this office created: the share, the folder, and the desktop shortcut."""
    name = str(share or "").strip()
    if not name:
        raise MacOfficeError("That folder was left on the computer.")
    found = _created_place(host, name, username, password)
    _remove_windows_share(host, username, password, name)
    if not found:
        return f"The share {name} was removed from {host}."
    letter, relative, profile = found
    mount = mount_share(host, f"{letter}$", username, password)
    try:
        folder = mount.joinpath(*relative)
        if folder.is_dir():
            shutil.rmtree(folder, ignore_errors=True)
        if profile:
            _remove_shortcuts(mount / "Users" / profile if letter == "C" else None, name)
    finally:
        unmount(mount)
    if letter != "C" and profile:
        _remove_shortcuts_on_c(host, profile, username, password, name)
    return f"The folder, the share, and the desktop shortcut were removed from {host}."


def remove_drive_folder(host: str, folder: str, account: str, username: str, password: str) -> str:
    """Remove the drive-root folder, its share, and the desktop shortcut."""
    label = str(folder or "").strip()
    if not label:
        return ""
    place = _share_place(host, label, username, password)
    if place and not _drive_root_place(place, label):
        return ""
    removed = False
    for letter in ("C", "D", "E", "F"):
        try:
            mount = mount_share(host, f"{letter}$", username, password)
        except MacOfficeError:
            continue
        try:
            target = mount / label
            if target.is_dir():
                shutil.rmtree(target, ignore_errors=True)
                removed = True
            if letter == "C":
                _remove_shortcuts(mount / "Users" / account, label)
        finally:
            unmount(mount)
    _remove_windows_share(host, username, password, label)
    if account:
        _remove_shortcuts_on_c(host, account, username, password, label)
    if removed or place:
        return f"The folder, the share, and the desktop shortcut were removed from {host}."
    return f"The share {label} was already gone from {host}."


def _profile_on_c(host: str, account: str, username: str, password: str) -> Path:
    return Path("Users") / account


def _shortcut_on_c(host: str, account: str, username: str, password: str, label: str, place: str) -> bool:
    try:
        mount = mount_share(host, "C$", username, password)
    except MacOfficeError:
        return False
    try:
        return _place_shortcut(mount / "Users" / account, label, place)
    finally:
        unmount(mount)


def _remove_shortcuts_on_c(host: str, account: str, username: str, password: str, label: str) -> None:
    try:
        mount = mount_share(host, "C$", username, password)
    except MacOfficeError:
        return
    try:
        _remove_shortcuts(mount / "Users" / account, label)
    finally:
        unmount(mount)


def _place_shortcut(profile: Path | None, label: str, place: str) -> bool:
    if profile is None or not profile.is_dir():
        return False
    placed = False
    for desktop in _desktops(profile):
        shortcut = desktop / f"{label}.lnk"
        try:
            shortcut.write_bytes(_shell_link(place))
            placed = True
        except OSError:
            url = desktop / f"{label}.url"
            try:
                target = place.replace("\\", "/")
                url.write_text(f"[InternetShortcut]\nURL=file:///{target}\n", encoding="utf-8")
                placed = True
            except OSError:
                continue
    return placed


def _remove_shortcuts(profile: Path | None, label: str) -> None:
    if profile is None or not profile.is_dir():
        return
    for desktop in _desktops(profile):
        for name in (f"{label}.lnk", f"{label}.url"):
            path = desktop / name
            try:
                if path.is_file():
                    path.unlink()
            except OSError:
                continue


def _desktops(profile: Path) -> list[Path]:
    found: list[Path] = []
    desktop = profile / "Desktop"
    if desktop.is_dir():
        found.append(desktop)
    try:
        children = list(profile.iterdir())
    except OSError:
        return found
    for child in children:
        moved = child / "Desktop"
        if child.name.lower().startswith("onedrive") and moved.is_dir() and moved not in found:
            found.append(moved)
    if not found:
        try:
            desktop.mkdir(exist_ok=True)
            found.append(desktop)
        except OSError:
            return []
    return found


def _shell_link(target: str) -> bytes:
    """A Windows folder shortcut. The password is not part of this file."""
    path = target.encode("utf-16le") + b"\x00\x00"
    header = struct.pack(
        "<I16sIIQQQIiIHHII",
        0x4C,
        bytes.fromhex("0114020000000000c000000000000046"),
        0x00000002 | 0x00000080,  # HasLinkInfo | IsUnicode
        0x10,  # directory
        0, 0, 0, 0, 0,
        1,  # SW_SHOWNORMAL
        0, 0, 0, 0,
    )
    local = target.encode("mbcs", "replace") + b"\x00" if os.name == "nt" else target.encode("latin-1", "replace") + b"\x00"
    suffix = b"\x00"
    header_size = 0x1C
    volume_offset = header_size
    local_offset = volume_offset + 16
    suffix_offset = local_offset + len(local)
    link_info_size = suffix_offset + len(suffix)
    volume = struct.pack("<IIII", 16, 3, 0, 16) + b"\x00\x00\x00\x00"
    info = struct.pack(
        "<IIIIIII",
        link_info_size,
        header_size,
        1,
        volume_offset,
        local_offset,
        0,
        suffix_offset,
    ) + volume + local + suffix
    return header + info


def _share_tool() -> str:
    for name in ("rpcclient", "net"):
        found = shutil.which(name)
        if found:
            return found
    for folder in ("/opt/homebrew/bin", "/usr/local/bin", "/opt/local/bin"):
        for name in ("rpcclient", "net"):
            path = Path(folder) / name
            if path.is_file():
                return str(path)
    return ""


def _add_windows_share(host: str, username: str, password: str, name: str, place: str) -> str:
    tool = _share_tool()
    if not tool:
        raise MacOfficeError(
            f"The folder was created at {place}, but this Mac could not share it. "
            "Share that folder on the Windows PC, then add it as a folder that is already there."
        )
    env = os.environ.copy()
    try:
        if Path(tool).name == "net":
            _run([tool, "rpc", "share", "add", f"{name}={place}", "-S", host, "-U", f"{username}%{password}"],
                 timeout=30, env=env)
        else:
            _run([tool, f"//{host}", "-U", f"{username}%{password}", "-c", f"netshareadd {name} {place} TraKoRi scans"],
                 timeout=30, env=env)
    except MacOfficeError as exc:
        raise MacOfficeError(
            f"The folder was created at {place}, but it could not be shared on that drive. {exc}"
        ) from exc
    return name


def _remove_windows_share(host: str, username: str, password: str, name: str) -> None:
    tool = _share_tool()
    if not tool or Path(tool).name != "rpcclient":
        return
    try:
        _run([tool, f"//{host}", "-U", f"{username}%{password}", "-c", f"netsharedel {name}"], timeout=30)
    except MacOfficeError:
        return


def _share_place(host: str, name: str, username: str, password: str) -> str:
    tool = _share_tool()
    if not tool or Path(tool).name != "rpcclient":
        return ""
    try:
        text = _run([tool, f"//{host}", "-U", f"{username}%{password}", "-c", f"netsharegetinfo {name}"], timeout=20)
    except MacOfficeError:
        return ""
    for line in text.splitlines():
        if "path:" in line.lower():
            return line.split(":", 1)[-1].strip()
    return ""


def _drive_root_place(place: str, folder: str) -> bool:
    text = place.replace("/", "\\").rstrip("\\")
    return len(text) >= 3 and text[1] == ":" and text[3:].lower() == folder.lower()


def _created_place(host: str, share: str, username: str, password: str) -> tuple[str, list[str], str] | None:
    place = _share_place(host, share, username, password)
    if place:
        text = place.replace("/", "\\")
        if len(text) >= 3 and text[1] == ":":
            letter = text[0].upper()
            parts = [part for part in text[3:].split("\\") if part]
            profile = parts[1] if len(parts) >= 3 and parts[0].lower() == "users" else ""
            return letter, parts, profile
    for letter in ("C", "D", "E", "F"):
        try:
            mount = mount_share(host, f"{letter}$", username, password)
        except MacOfficeError:
            continue
        try:
            users = mount / "Users"
            if not users.is_dir():
                continue
            for profile in users.iterdir():
                folder = profile / share
                shortcut = False
                for desktop in _desktops(profile):
                    if (desktop / f"{share}.lnk").is_file() or (desktop / f"{share}.url").is_file():
                        shortcut = True
                if folder.is_dir() and shortcut:
                    return letter, ["Users", profile.name, share], profile.name
        finally:
            unmount(mount)
    return None


def data_scans() -> Path:
    root = data_dir() / "Scans"
    root.mkdir(parents=True, exist_ok=True)
    return root
