"""Create a person's scan folder, or explain how to create it on a Mac.

A Windows folder is <drive>:\\Users\\<account>\\<person> on that person's PC, shared so the
copier can write to it, with a shortcut of that name on the desktop. A Mac has no admin
share TraKoRi can open, so the office PC only records the path and the steps.
"""
from __future__ import annotations

import os
import re
import shutil
import socket
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .config import is_windows, simulate
from .copiersync import normalize_share

_PROFILE_CHARS = set('\\/:*?"<>|')
_MAC_ACCOUNT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,30}")
_IPV4 = re.compile(r"\d{1,3}(?:\.\d{1,3}){3}")
_CREATED_REMARK = "TraKoRi scans"
_CREATED_FOLDER = re.compile(r"[A-Z]:\\Users\\[^\\]+\\[^\\]+")
_CREATED_UNC = re.compile(r"\\\\[^\\]+\\[A-Za-z]\$\\Users\\[^\\]+\\[^\\]+")


@dataclass(frozen=True)
class Made:
    host: str
    path: str
    local_path: str
    placed_shortcut: bool


def profile_candidates(account: str) -> list[str]:
    """Folder names Windows may have used for this account."""
    clean = " ".join(str(account or "").split())
    if not clean or clean in {".", ".."}:
        raise ValueError("Choose a Windows account from the users list.")
    if "\\" in clean:
        domain, person = clean.split("\\", 1)
        domain, person = domain.strip(), person.strip()
        if not domain or not person or _bad_profile(person) or _bad_profile(domain):
            raise ValueError("That Windows account cannot be used as a folder name.")
        ordered = [person, f"{person}.{domain}"]
    else:
        if _bad_profile(clean):
            raise ValueError("That Windows account cannot be used as a folder name.")
        ordered = [clean]
    seen: list[str] = []
    for item in ordered:
        if item and item not in seen:
            seen.append(item)
    return seen


def scan_drive(value: str = "C") -> str:
    """A drive letter. An empty choice stays on C."""
    text = str(value or "C").strip().rstrip(":\\").upper()
    if not text:
        text = "C"
    if not re.fullmatch(r"[A-Z]", text):
        raise ValueError("Choose a drive letter, such as C or D.")
    return text


def match_profile(account: str, folders: list[str], drive: str = "C") -> str:
    """The real Users folder for this account on that drive."""
    letter = scan_drive(drive)
    by_lower: dict[str, str] = {}
    for name in folders:
        if not name or name in {".", ".."} or _bad_profile(name):
            continue
        by_lower.setdefault(name.lower(), name)
    for candidate in profile_candidates(account):
        found = by_lower.get(candidate.lower())
        if found:
            return found
    shown = profile_candidates(account)[0]
    raise ValueError(
        f"There is no {letter}:\\Users\\{shown} folder. That person has to sign in on the PC once, "
        "so Windows creates their user folder, then you can add them again."
    )


def folder_name_for(person: str) -> str:
    """The folder and shortcut name. This is the person's name, not a generic Scans folder."""
    text = " ".join(str(person or "").split())
    cleaned = "".join(char for char in text if char not in _PROFILE_CHARS).rstrip(". ")
    if not cleaned or _bad_profile(cleaned):
        raise ValueError("Enter a name for this person. That name is used for the folder and the desktop shortcut.")
    return cleaned[:80]


def local_scan_path(profile: str, drive: str = "C", folder: str = "") -> str:
    letter = scan_drive(drive)
    if not profile or profile in {".", ".."} or _bad_profile(profile):
        raise ValueError("That Windows account cannot be used as a folder name.")
    label = folder_name_for(folder or profile)
    return f"{letter}:\\Users\\{profile}\\{label}"


def share_candidates(label: str) -> list[str]:
    """Share names to try. The person's name is first. A taken name gets a number."""
    base = folder_name_for(label)[:80]
    raw = [base]
    for number in range(2, 6):
        suffix = f"-{number}"
        raw.append(f"{base[:80 - len(suffix)]}{suffix}")
    seen: list[str] = []
    for name in raw:
        if name.lower() not in {item.lower() for item in seen}:
            seen.append(name)
    return seen


def pick_share(profile: str, existing: dict[str, str], wanted: str) -> tuple[str, bool]:
    """The share to use, and whether it already points at this folder."""
    folded = {name.lower(): (name, path) for name, path in existing.items()}
    for candidate in share_candidates(profile):
        current = folded.get(candidate.lower())
        if current is None:
            return candidate, False
        _name, path = current
        if _same_dir(path, wanted):
            return candidate, True
    raise ValueError(
        "That PC already has a share with this person's name pointed at another folder. "
        "Choose The folder is already there, and enter the share name."
    )


def mac_share(computer: str, account: str, person: str = "") -> tuple[str, str]:
    """\\MacName\\shortname\\Public\\Person, inside the Public folder macOS already shares."""
    short = str(account or "").strip()
    if not _MAC_ACCOUNT.fullmatch(short):
        raise ValueError(
            "Enter the Mac account's short name, such as jane. It is the name of the home folder in Finder."
        )
    label = folder_name_for(person or short)
    try:
        return normalize_share(computer, f"{short}\\Public\\{label}")
    except ValueError as exc:
        if "computer name" in str(exc).lower():
            raise ValueError("Enter the Mac's name, such as JANE-MAC.") from exc
        raise


def mac_notice(account: str, person: str = "") -> str:
    short = str(account or "").strip() or "their account"
    label = folder_name_for(person) if str(person or "").strip() else "their name"
    return (
        f"On the Mac, open the Public folder in {short}'s home folder, create a folder named {label}, "
        "and put an alias of it on the desktop. Then turn on File Sharing. "
        "The Mac has to be awake when someone scans."
    )


def windows_notice(made: Made) -> str:
    name = made.local_path.rsplit("\\", 1)[-1]
    if made.placed_shortcut:
        return f"The folder is at {made.local_path}, with a shortcut named {name} on the desktop."
    return (
        f"The folder is at {made.local_path}. "
        f"The desktop shortcut named {name} could not be added, so that person can make one from the folder."
    )


def copier_host(name: str, ip: str) -> str:
    """The computer name the copier should use."""
    label = str(name or "").strip()
    address = str(ip or "").strip()
    for candidate in (label, address):
        if not candidate:
            continue
        try:
            host, _path = normalize_share(candidate, "Scans")
        except ValueError:
            continue
        return host
    raise ValueError("That computer has no name TraKoRi can use. Add it again on the Users page.")


def connect_host(name: str, ip: str) -> str:
    """Where to open the disk. An address is used when the users list has one."""
    address = str(ip or "").strip()
    if _IPV4.fullmatch(address):
        return address
    return copier_host(name, ip)


def same_pc(name: str, ip: str) -> bool:
    if not is_windows():
        return False
    host = socket.gethostname().split(".")[0].strip().lower()
    label = str(name or "").split(".")[0].strip().lower()
    if host and label == host:
        return True
    return str(ip or "").strip() in {"127.0.0.1", "::1"}


def create_on_windows(computer: str, ip: str, account: str, username: str, password: str,
                      drive: str = "C", person: str = "") -> Made:
    """Create the folder, the share, and the desktop shortcut on that Windows PC."""
    if simulate():
        raise RuntimeError("Folder creation does not run during a simulated session.")
    if not is_windows():
        from . import macoffice
        user, secret = _sign_in(username, password)
        host = copier_host(computer, ip)
        target = connect_host(computer, ip)
        try:
            share, place, placed = macoffice.create_windows_folder(
                target, drive, account, user, secret, person or account,
                match_profile, folder_name_for, local_scan_path,
            )
        except macoffice.MacOfficeError as exc:
            raise ValueError(str(exc) or _reach_message(computer)) from exc
        return Made(host=host, path=share, local_path=place, placed_shortcut=placed)
    letter = scan_drive(drive)
    user, secret = _sign_in(username, password)
    host = copier_host(computer, ip)
    target = connect_host(computer, ip)
    local = same_pc(computer, ip)
    wanted_profile = profile_candidates(account)
    if not wanted_profile:
        raise ValueError("Choose a Windows account from the users list.")
    users = Path(f"{letter}:\\Users") if local else Path(f"\\\\{target}\\{letter}$\\Users")
    connected: list[str] = []
    try:
        if not local:
            connected = _connect(target, user, secret, letter)
        try:
            names = _folder_names(users)
        except OSError as exc:
            raise ValueError(
                f"There is no Users folder on {letter}:. Choose the drive where that person's Windows folder is."
            ) from exc
        profile = match_profile(account, names, letter)
        label = folder_name_for(person or profile)
        place = local_scan_path(profile, letter, label)
        folder = users / profile / label
        try:
            folder.mkdir(exist_ok=True)
        except OSError as exc:
            raise ValueError(
                f"The folder could not be created at {place}. "
                "That sign-in has to be an administrator on that PC, and the PC has to be on."
            ) from exc
        _grant_folder(str(folder))
        placed = _place_shortcut(folder, place)
        share = _ensure_share(None if local else f"\\\\{target}", label, place)
    finally:
        for remote in connected:
            _disconnect(remote)
    return Made(host=host, path=share, local_path=place, placed_shortcut=placed)


def remove_created(host: str, share: str, username: str, password: str) -> str:
    """Remove a folder this office created: its share, its files, and the desktop shortcut.

    A folder that was already on the PC, or a Mac folder, is left where it is.
    """
    label = str(host or "").strip() or "that PC"
    name = str(share or "").strip()
    if not name or "\\" in name or "/" in name:
        return f"The folder was left on {label}. Remove it on that computer."
    if simulate():
        return ""
    if not is_windows():
        from . import macoffice
        user = str(username or "").strip()
        secret = str(password or "")
        if not user or not secret:
            return f"The folder is still on {label}. The sign-in for that PC was not saved."
        try:
            target = connect_host(label, "")
            macoffice.remove_windows_folder(target, name, user, secret)
        except (ValueError, macoffice.MacOfficeError) as exc:
            return f"The folder is still on {label}. {exc}"
        return f"The share {name} was removed from {label}. The folder was left on that computer if it still had files."
    user = str(username or "").strip()
    secret = str(password or "")
    if not user or not secret or any(char in user + secret for char in "\r\n\x00"):
        return f"The folder is still on {label}. The sign-in for that PC was not saved."
    try:
        target = connect_host(label, "")
    except ValueError:
        return f"The folder is still on {label}. That computer could not be opened."
    local = same_pc(label, "")
    server = None if local else f"\\\\{target}"
    connected: list[str] = []
    try:
        if not local:
            connected = _connect_names(target, user, secret, ["IPC$"])
        found = _share_info(server, name)
        if found is None:
            return f"The share {name} was already gone from {label}."
        place, remark = found
        if str(remark or "").strip() != _CREATED_REMARK or not _created_folder(place):
            return f"The network folder was already on {label}, so it was left there."
        letter = place[0].upper()
        if not local:
            connected.extend(_connect_names(target, user, secret, [f"{letter}$"]))
        folder = _folder_on_disk(place, target, local)
        problems: list[str] = []
        try:
            _remove_shortcuts(folder.parent, folder.name)
        except OSError:
            problems.append("the desktop shortcut")
        try:
            _remove_folder(folder)
        except OSError:
            problems.append("the folder")
        try:
            _delete_share(server, name)
        except ValueError:
            problems.append("the share")
    except ValueError as exc:
        return f"The folder is still on {label}. {exc}"
    finally:
        for remote in connected:
            _disconnect(remote)
    if not problems:
        return f"The folder, the share, and the desktop shortcut were removed from {label}."
    if len(problems) == 3:
        return f"The folder is still on {label}."
    return f"Part of that folder is still on {label}. {' and '.join(problems)} could not be removed."


def _bad_profile(name: str) -> bool:
    if not name or name in {".", ".."} or ".." in name:
        return True
    return any(char in name for char in _PROFILE_CHARS) or name.endswith(".") or name.endswith(" ")


def _same_dir(left: str, right: str) -> bool:
    return os.path.normcase(os.path.normpath(left or "")) == os.path.normcase(os.path.normpath(right or ""))


def _sign_in(username: str, password: str) -> tuple[str, str]:
    user = str(username or "").strip()
    secret = str(password or "")
    if not user or any(char in user for char in "\r\n\x00") or len(user) > 104:
        raise ValueError("Enter an administrator username for that PC.")
    if not secret or any(char in secret for char in "\r\n\x00") or len(secret) > 256:
        raise ValueError("Enter an administrator password for that PC.")
    return user, secret


def _reach_message(computer: str) -> str:
    label = str(computer or "").strip() or "That computer"
    return (
        f"{label} did not open its disk. Turn it on and allow file sharing. "
        "The sign-in has to be an administrator there. On a PC that is not in a company domain, "
        "Windows often allows only the built-in Administrator account to do this from another computer."
    )


def _folder_names(users: Path) -> list[str]:
    names: list[str] = []
    with os.scandir(users) as found:
        for entry in found:
            try:
                if entry.is_dir():
                    names.append(entry.name)
            except OSError:
                continue
    return names


def _place_shortcut(folder: Path, target: str) -> bool:
    """Put a shortcut on that person's desktop.

    The TraKoRi service is not allowed to run a PowerShell script, so the shortcut
    file is written from this program. A long person name uses the same path.
    """
    if not re.fullmatch(r"[A-Z]:\\Users\\[^\\]+\\[^\\]+", target):
        return False
    desktops = _desktop_dirs(folder.parent)
    if not desktops:
        desktop = folder.parent / "Desktop"
        try:
            desktop.mkdir(exist_ok=True)
        except OSError:
            return False
        desktops = [desktop]
    name = f"{Path(target).name}.lnk"
    placed = False
    for desktop in desktops:
        if _write_shortcut(desktop / name, target):
            placed = True
    return placed


def _desktop_dirs(profile: Path) -> list[Path]:
    found: list[Path] = []
    desktop = profile / "Desktop"
    if _present(desktop):
        found.append(desktop)
    try:
        children = list(profile.iterdir())
    except OSError:
        return found
    for child in children:
        try:
            moved = child / "Desktop"
        except OSError:
            continue
        if child.name.lower().startswith("onedrive") and _present(moved) and moved not in found:
            found.append(moved)
    return found


def _present(path: Path) -> bool:
    try:
        return os.path.lexists(path)
    except OSError:
        return False


def _write_shortcut(dest: Path, target: str) -> bool:
    try:
        dest.parent.mkdir(exist_ok=True)
    except OSError:
        if not _present(dest.parent):
            return False
    for path in _shortcut_paths(dest):
        try:
            _save_shell_link(path, target)
        except OSError:
            continue
        if os.path.isfile(path):
            return True
    descriptor, raw = tempfile.mkstemp(suffix=".lnk")
    os.close(descriptor)
    local = Path(raw)
    try:
        local.unlink()
        _save_shell_link(str(local), target)
        if not local.is_file():
            return False
        for path in _shortcut_paths(dest):
            try:
                shutil.copyfile(local, path)
            except OSError:
                continue
            if os.path.isfile(path):
                return True
        return False
    except OSError:
        return False
    finally:
        try:
            local.unlink()
        except OSError:
            pass


def _shortcut_paths(dest: Path) -> list[str]:
    text = os.path.abspath(dest)
    paths = [text]
    if text.startswith("\\\\?\\") or len(text) < 240:
        return paths
    if text.startswith("\\\\"):
        paths.append("\\\\?\\UNC\\" + text[2:])
    else:
        paths.append("\\\\?\\" + text)
    return paths


def _save_shell_link(path: str, target: str) -> None:
    """Write a folder shortcut. The password is not part of this file."""
    import ctypes
    import uuid
    from ctypes import POINTER, byref, c_void_p, c_wchar_p, wintypes

    class GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", wintypes.DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", ctypes.c_ubyte * 8),
        ]

        def __init__(self, text: str) -> None:
            super().__init__()
            value = uuid.UUID(text)
            self.Data1 = value.time_low
            self.Data2 = value.time_mid
            self.Data3 = value.time_hi_version
            self.Data4[:] = value.bytes[8:]

    ole32 = ctypes.WinDLL("ole32")
    ole32.CoInitializeEx.argtypes = [c_void_p, wintypes.DWORD]
    ole32.CoInitializeEx.restype = ctypes.c_long
    ole32.CoUninitialize.argtypes = []
    started = ole32.CoInitializeEx(None, 2)
    own = started == 0
    if started < 0 and (started & 0xFFFFFFFF) != 0x80010106:
        raise OSError("The desktop shortcut could not be created.")
    ole32.CoCreateInstance.argtypes = [
        POINTER(GUID), c_void_p, wintypes.DWORD, POINTER(GUID), POINTER(c_void_p),
    ]
    ole32.CoCreateInstance.restype = ctypes.c_long
    shell = c_void_p()
    stored = c_void_p()
    release = None
    release_file = None
    try:
        clsid = GUID("00021401-0000-0000-C000-000000000046")
        shell_iid = GUID("000214F9-0000-0000-C000-000000000046")
        file_iid = GUID("0000010b-0000-0000-C000-000000000046")
        if ole32.CoCreateInstance(byref(clsid), None, 1, byref(shell_iid), byref(shell)) < 0 or not shell:
            raise OSError("The desktop shortcut could not be created.")
        table = ctypes.cast(shell, POINTER(POINTER(c_void_p)))[0]
        set_path = ctypes.WINFUNCTYPE(ctypes.c_long, c_void_p, c_wchar_p)(table[20])
        set_dir = ctypes.WINFUNCTYPE(ctypes.c_long, c_void_p, c_wchar_p)(table[9])
        set_text = ctypes.WINFUNCTYPE(ctypes.c_long, c_void_p, c_wchar_p)(table[7])
        query = ctypes.WINFUNCTYPE(ctypes.c_long, c_void_p, POINTER(GUID), POINTER(c_void_p))(table[0])
        release = ctypes.WINFUNCTYPE(ctypes.c_ulong, c_void_p)(table[2])
        if set_path(shell, target) < 0:
            raise OSError("The desktop shortcut could not be created.")
        set_dir(shell, target)
        set_text(shell, Path(target).name)
        if query(shell, byref(file_iid), byref(stored)) < 0 or not stored:
            raise OSError("The desktop shortcut could not be created.")
        file_table = ctypes.cast(stored, POINTER(POINTER(c_void_p)))[0]
        save = ctypes.WINFUNCTYPE(ctypes.c_long, c_void_p, c_wchar_p, wintypes.BOOL)(file_table[6])
        release_file = ctypes.WINFUNCTYPE(ctypes.c_ulong, c_void_p)(file_table[2])
        if save(stored, path, True) < 0:
            raise OSError("The desktop shortcut could not be created.")
    finally:
        if stored and release_file is not None:
            release_file(stored)
        if shell and release is not None:
            release(shell)
        if own:
            ole32.CoUninitialize()


def _connect(target: str, username: str, password: str, drive: str = "C") -> list[str]:
    """Sign in to that PC's disk. The password stays in this process, not on a command line."""
    letter = scan_drive(drive)
    try:
        return _connect_names(target, username, password, ["IPC$", f"{letter}$"])
    except ValueError as exc:
        if "did not answer" in str(exc):
            raise ValueError(
                f"That PC has no {letter}: drive, or it did not answer. "
                "Choose the drive that contains that person's Users folder."
            ) from exc
        raise


def _connect_names(target: str, username: str, password: str, shares: list[str]) -> list[str]:
    opened: list[str] = []
    try:
        for share in shares:
            remote = f"\\\\{target}\\{share}"
            _wnet_add(remote, username, password)
            opened.append(remote)
    except ValueError:
        for remote in opened:
            _disconnect(remote)
        raise
    return opened


def _disconnect(remote: str) -> None:
    try:
        _wnet_cancel(remote)
    except OSError:
        pass


def _wnet_add(remote: str, username: str, password: str) -> None:
    import ctypes
    from ctypes import wintypes

    class NETRESOURCEW(ctypes.Structure):
        _fields_ = [
            ("dwScope", wintypes.DWORD),
            ("dwType", wintypes.DWORD),
            ("dwDisplayType", wintypes.DWORD),
            ("dwUsage", wintypes.DWORD),
            ("lpLocalName", wintypes.LPWSTR),
            ("lpRemoteName", wintypes.LPWSTR),
            ("lpComment", wintypes.LPWSTR),
            ("lpProvider", wintypes.LPWSTR),
        ]

    resource = NETRESOURCEW()
    resource.dwType = 1
    resource.lpRemoteName = remote
    library = ctypes.WinDLL("mpr", use_last_error=True)
    library.WNetAddConnection2W.argtypes = [
        ctypes.POINTER(NETRESOURCEW), wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ]
    library.WNetAddConnection2W.restype = wintypes.DWORD
    code = int(library.WNetAddConnection2W(ctypes.byref(resource), password, username, 4))
    if code == 1219:
        _wnet_cancel(remote)
        code = int(library.WNetAddConnection2W(ctypes.byref(resource), password, username, 4))
    if code != 0:
        raise ValueError(_windows_message(code))


def _wnet_cancel(remote: str) -> None:
    import ctypes
    from ctypes import wintypes

    library = ctypes.WinDLL("mpr", use_last_error=True)
    library.WNetCancelConnection2W.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.BOOL]
    library.WNetCancelConnection2W.restype = wintypes.DWORD
    library.WNetCancelConnection2W(remote, 0, True)


def _ensure_share(server: str | None, profile: str, folder: str) -> str:
    existing: dict[str, str] = {}
    for candidate in share_candidates(profile):
        path = _share_path(server, candidate)
        if path is not None:
            existing[candidate] = path
    name, ready = pick_share(profile, existing, folder)
    if ready:
        return name
    _add_share(server, name, folder)
    return name


def _share_path(server: str | None, name: str) -> str | None:
    found = _share_info(server, name)
    return None if found is None else found[0]


def _share_info(server: str | None, name: str) -> tuple[str, str] | None:
    import ctypes
    from ctypes import wintypes

    class SHARE_INFO_2(ctypes.Structure):
        _fields_ = [
            ("shi2_netname", wintypes.LPWSTR),
            ("shi2_type", wintypes.DWORD),
            ("shi2_remark", wintypes.LPWSTR),
            ("shi2_permissions", wintypes.DWORD),
            ("shi2_max_uses", wintypes.DWORD),
            ("shi2_current_uses", wintypes.DWORD),
            ("shi2_path", wintypes.LPWSTR),
            ("shi2_passwd", wintypes.LPWSTR),
        ]

    netapi = ctypes.WinDLL("netapi32", use_last_error=True)
    netapi.NetShareGetInfo.argtypes = [
        wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p),
    ]
    netapi.NetShareGetInfo.restype = wintypes.DWORD
    netapi.NetApiBufferFree.argtypes = [ctypes.c_void_p]
    netapi.NetApiBufferFree.restype = wintypes.DWORD
    buf = ctypes.c_void_p()
    status = int(netapi.NetShareGetInfo(server, name, 2, ctypes.byref(buf)))
    if status == 2310:
        return None
    if status != 0:
        raise ValueError(_windows_message(status))
    try:
        info = ctypes.cast(buf, ctypes.POINTER(SHARE_INFO_2)).contents
        return str(info.shi2_path or ""), str(info.shi2_remark or "")
    finally:
        netapi.NetApiBufferFree(buf)


def _delete_share(server: str | None, name: str) -> None:
    import ctypes
    from ctypes import wintypes

    netapi = ctypes.WinDLL("netapi32", use_last_error=True)
    netapi.NetShareDel.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD]
    netapi.NetShareDel.restype = wintypes.DWORD
    status = int(netapi.NetShareDel(server, name, 0))
    if status not in (0, 2310):
        raise ValueError(_windows_message(status))


def _created_folder(place: str) -> bool:
    text = str(place or "").strip()
    if len(text) >= 2 and text[1] == ":":
        text = text[0].upper() + text[1:]
    return bool(_CREATED_FOLDER.fullmatch(text))


def _folder_on_disk(place: str, target: str, local: bool) -> Path:
    text = str(place or "").strip()
    if len(text) >= 2 and text[1] == ":":
        text = text[0].upper() + text[1:]
    if local:
        return Path(text)
    letter = text[0]
    rest = text[3:]
    return Path(f"\\\\{target}\\{letter}$") / rest


def _remove_shortcuts(profile: Path, label: str) -> None:
    name = f"{label}.lnk"
    failed = False
    for desktop in _desktop_dirs(profile):
        dest = desktop / name
        try:
            if _present(dest):
                dest.unlink()
        except OSError:
            failed = True
    if failed:
        raise OSError("The desktop shortcut could not be removed.")


def _remove_folder(folder: Path) -> None:
    text = str(folder)
    if not (_created_folder(text) or _CREATED_UNC.fullmatch(text)):
        raise OSError("That folder is not a scan folder TraKoRi created.")
    if not _present(folder):
        return
    if folder.is_symlink():
        folder.unlink()
        return
    shutil.rmtree(folder)


def _grant_folder(path: str) -> None:
    """Let a copier save a scan. Everyone can change this folder, and the owner's access stays."""
    import subprocess
    windir = os.environ.get("SystemRoot", r"C:\Windows")
    program = str(Path(windir) / "System32" / "icacls.exe")
    try:
        done = subprocess.run(
            [program, path, "/grant", "*S-1-1-0:(OI)(CI)M", "/C"],
            capture_output=True, text=True, timeout=20, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError(
            f"The folder was created at {path}, but Windows did not allow scans to be saved there."
        ) from exc
    if done.returncode != 0:
        raise ValueError(
            f"The folder was created at {path}, but Windows did not allow scans to be saved there."
        )


def _everyone_descriptor():
    """A share permission that lets any signed-in account write a scan."""
    import ctypes
    from ctypes import wintypes

    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.DWORD),
    ]
    advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    descriptor = ctypes.c_void_p()
    size = wintypes.DWORD(0)
    made = advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW(
        "D:(A;;FA;;;WD)", 1, ctypes.byref(descriptor), ctypes.byref(size),
    )
    if not made or not descriptor:
        raise ValueError("Windows could not prepare the share permissions.")
    return descriptor, kernel


def _add_share(server: str | None, name: str, folder: str) -> None:
    import ctypes
    from ctypes import wintypes

    class SHARE_INFO_2(ctypes.Structure):
        _fields_ = [
            ("shi2_netname", wintypes.LPWSTR),
            ("shi2_type", wintypes.DWORD),
            ("shi2_remark", wintypes.LPWSTR),
            ("shi2_permissions", wintypes.DWORD),
            ("shi2_max_uses", wintypes.DWORD),
            ("shi2_current_uses", wintypes.DWORD),
            ("shi2_path", wintypes.LPWSTR),
            ("shi2_passwd", wintypes.LPWSTR),
        ]

    class SHARE_INFO_502(ctypes.Structure):
        _fields_ = [
            ("shi502_netname", wintypes.LPWSTR),
            ("shi502_type", wintypes.DWORD),
            ("shi502_remark", wintypes.LPWSTR),
            ("shi502_permissions", wintypes.DWORD),
            ("shi502_max_uses", wintypes.DWORD),
            ("shi502_current_uses", wintypes.DWORD),
            ("shi502_path", wintypes.LPWSTR),
            ("shi502_passwd", wintypes.LPWSTR),
            ("shi502_reserved", wintypes.DWORD),
            ("shi502_security_descriptor", ctypes.c_void_p),
        ]

    descriptor, kernel = _everyone_descriptor()
    remark = _CREATED_REMARK
    info = SHARE_INFO_502()
    info.shi502_netname = name
    info.shi502_type = 0
    info.shi502_remark = remark
    info.shi502_max_uses = 0xFFFFFFFF
    info.shi502_path = folder
    info.shi502_security_descriptor = descriptor
    held = (name, remark, folder)
    netapi = ctypes.WinDLL("netapi32", use_last_error=True)
    netapi.NetShareAdd.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD),
    ]
    netapi.NetShareAdd.restype = wintypes.DWORD
    parm = wintypes.DWORD(0)
    granted = False
    try:
        status = int(netapi.NetShareAdd(server, 502, ctypes.byref(info), ctypes.byref(parm)))
        granted = status == 0
        if status not in (0, 2118):
            plain = SHARE_INFO_2()
            plain.shi2_netname = name
            plain.shi2_type = 0
            plain.shi2_remark = remark
            plain.shi2_max_uses = 0xFFFFFFFF
            plain.shi2_path = folder
            status = int(netapi.NetShareAdd(server, 2, ctypes.byref(plain), ctypes.byref(parm)))
    finally:
        kernel.LocalFree(descriptor)
        del held
    if status == 2118:
        current = _share_path(server, name)
        if current is None or not _same_dir(current, folder):
            raise ValueError(
                f"The folder was created at {folder}, but the share name {name} is already used. "
                "Choose The folder is already there and enter that share."
            )
    elif status != 0:
        raise ValueError(
            f"The folder was created at {folder}, but it could not be shared. "
            f"{_windows_message(status)} Share that folder on the PC, then choose The folder is already there."
        )
    try:
        _open_share(server, name)
    except ValueError:
        if not granted:
            raise


def _open_share(server: str | None, name: str) -> None:
    """Everyone can change the share. A copier signs in as a normal account, not an elevated administrator."""
    import ctypes
    from ctypes import wintypes

    class SHARE_INFO_1501(ctypes.Structure):
        _fields_ = [
            ("shi1501_reserved", wintypes.DWORD),
            ("shi1501_security_descriptor", ctypes.c_void_p),
        ]

    descriptor, kernel = _everyone_descriptor()
    info = SHARE_INFO_1501()
    info.shi1501_security_descriptor = descriptor
    held = name
    netapi = ctypes.WinDLL("netapi32", use_last_error=True)
    netapi.NetShareSetInfo.argtypes = [
        wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD),
    ]
    netapi.NetShareSetInfo.restype = wintypes.DWORD
    parm = wintypes.DWORD(0)
    try:
        status = int(netapi.NetShareSetInfo(server, name, 1501, ctypes.byref(info), ctypes.byref(parm)))
    finally:
        kernel.LocalFree(descriptor)
        del held
    if status not in (0, 2310):
        raise ValueError(
            f"The folder was shared as {name}, but the copier is not allowed to save scans there. "
            f"{_windows_message(status)}"
        )


def _windows_message(code: int) -> str:
    known = {
        5: (
            "That sign-in is not allowed to change this PC. Use an administrator. "
            "On a PC that is not in a company domain, Windows often allows only the built-in "
            "Administrator account to do this from another computer."
        ),
        53: "That computer did not answer. Turn it on and allow file sharing.",
        64: "That computer closed the connection. Turn it on and allow file sharing.",
        67: "That computer did not answer. Turn it on and allow file sharing.",
        86: "That username or password was refused.",
        1219: (
            "This office PC is already connected to that computer with a different sign-in. "
            "Close that connection in File Explorer, then try again."
        ),
        1326: "That username or password was refused.",
        1330: "That password has expired. Change it on the PC, then try again.",
        1909: "That account is locked. Unlock it on the PC, then try again.",
        2242: "The password for that account has to be changed on the PC before TraKoRi can sign in.",
    }
    return known.get(int(code), f"Windows could not change that PC (error {int(code)}).")
