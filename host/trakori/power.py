"""Keep the office PC available while the host agent is running.

The screen can turn off. Idle sleep, the unattended sleep timer, and the
lid-close sleep stay off until the agent stops. Choosing Sleep turns the
screen off. If the computer still suspends, TraKoRi wakes it. Shutting the
computer off stops TraKoRi. On a Mac, closing the lid and choosing Sleep
stay available only after an administrator allows it.
"""
from __future__ import annotations

import atexit
import ctypes
import json
import logging
import os
import re
import subprocess
import sys
import threading
import uuid
from ctypes import wintypes
from datetime import datetime, timedelta

log = logging.getLogger("trakori.power")

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ES_AWAYMODE_REQUIRED = 0x00000040
POWER_REQUEST_CONTEXT_VERSION = 0
POWER_REQUEST_CONTEXT_SIMPLE_STRING = 0x00000001
POWER_REQUEST_SYSTEM_REQUIRED = 1
POWER_REQUEST_AWAYMODE_REQUIRED = 2
POWER_REQUEST_EXECUTION_REQUIRED = 3
_REASON = "TraKoRi host agent is sharing printers"
_SLEEP_GROUP = uuid.UUID("238c9fa8-0aad-41ed-83f4-97be242c8f20")
_BUTTONS = uuid.UUID("4f971e89-eebd-4455-a8de-9e59040e7347")
_STANDBY_AFTER = uuid.UUID("29f6c1db-86da-48c5-9fdb-f2b67b1f44da")
_HIBERNATE_AFTER = uuid.UUID("9d7815a6-7ee4-497e-8888-515a05f02364")
_UNATTENDED = uuid.UUID("7bc4a2f9-d8fc-4469-b07b-33eb785aaca0")
_LID = uuid.UUID("5ca83367-6e45-459f-a27b-476b1d01c936")
_AWAY = uuid.UUID("25dfa149-5dd1-4736-b5ab-e8a37b5b8187")
_SLEEP_BUTTON = uuid.UUID("96996bc0-ad50-47ec-923b-6f41874dd9eb")
_WAKE_TIMERS = uuid.UUID("bd3b718a-0680-4d9d-8ab2-e1d2b4ac806d")
_KEEP = (POWER_REQUEST_SYSTEM_REQUIRED, POWER_REQUEST_AWAYMODE_REQUIRED, POWER_REQUEST_EXECUTION_REQUIRED)
_POLICY = {
    "ac_standby": (_SLEEP_GROUP, _STANDBY_AFTER, True),
    "dc_standby": (_SLEEP_GROUP, _STANDBY_AFTER, False),
    "ac_hibernate": (_SLEEP_GROUP, _HIBERNATE_AFTER, True),
    "dc_hibernate": (_SLEEP_GROUP, _HIBERNATE_AFTER, False),
    "ac_unattended": (_SLEEP_GROUP, _UNATTENDED, True),
    "dc_unattended": (_SLEEP_GROUP, _UNATTENDED, False),
    "ac_lid": (_BUTTONS, _LID, True),
    "dc_lid": (_BUTTONS, _LID, False),
    "ac_away": (_SLEEP_GROUP, _AWAY, True),
    "dc_away": (_SLEEP_GROUP, _AWAY, False),
    "ac_wake": (_SLEEP_GROUP, _WAKE_TIMERS, True),
    "dc_wake": (_SLEEP_GROUP, _WAKE_TIMERS, False),
    "ac_sleep_button": (_BUTTONS, _SLEEP_BUTTON, True),
    "dc_sleep_button": (_BUTTONS, _SLEEP_BUTTON, False),
}
_EXTRA_KEYS = (
    "ac_unattended", "dc_unattended", "ac_lid", "dc_lid", "ac_away", "dc_away",
    "ac_wake", "dc_wake", "ac_sleep_button", "dc_sleep_button",
)
# Away mode and wake timers stay on. The sleep button turns the screen off.
_WHILE_RUNNING = {
    "ac_away": 1, "dc_away": 1, "ac_wake": 1, "dc_wake": 1,
    "ac_sleep_button": 4, "dc_sleep_button": 4,
}


class _ReasonContext(ctypes.Structure):
    _fields_ = [
        ("Version", wintypes.ULONG),
        ("Flags", wintypes.DWORD),
        ("SimpleReasonString", wintypes.LPCWSTR),
    ]


class _Guid(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", wintypes.BYTE * 8),
    ]


def _guid(value: uuid.UUID) -> _Guid:
    return _Guid(value.time_low, value.time_mid, value.time_hi_version, (wintypes.BYTE * 8)(*value.bytes[8:]))


class _Luid(ctypes.Structure):
    _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]


class _LuidAndAttributes(ctypes.Structure):
    _fields_ = [("Luid", _Luid), ("Attributes", wintypes.DWORD)]


class _TokenPrivileges(ctypes.Structure):
    _fields_ = [("PrivilegeCount", wintypes.DWORD), ("Privileges", _LuidAndAttributes * 1)]


def _enable_wake_privilege(kernel) -> None:
    """Wake timers are ignored unless this process may wake the PC."""
    try:
        advapi = ctypes.WinDLL("advapi32", use_last_error=True)
        advapi.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
        advapi.OpenProcessToken.restype = wintypes.BOOL
        advapi.LookupPrivilegeValueW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.POINTER(_Luid)]
        advapi.LookupPrivilegeValueW.restype = wintypes.BOOL
        advapi.AdjustTokenPrivileges.argtypes = [
            wintypes.HANDLE, wintypes.BOOL, ctypes.POINTER(_TokenPrivileges),
            wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p,
        ]
        advapi.AdjustTokenPrivileges.restype = wintypes.BOOL
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        token = wintypes.HANDLE()
        if not advapi.OpenProcessToken(kernel.GetCurrentProcess(), 0x0028, ctypes.byref(token)):
            return
        luid = _Luid()
        if not advapi.LookupPrivilegeValueW(None, "SeWakeAlarmPrivilege", ctypes.byref(luid)):
            kernel.CloseHandle(token)
            return
        privileges = _TokenPrivileges()
        privileges.PrivilegeCount = 1
        privileges.Privileges[0].Luid = luid
        privileges.Privileges[0].Attributes = 0x00000002
        advapi.AdjustTokenPrivileges(token, False, ctypes.byref(privileges), 0, None, None)
        kernel.CloseHandle(token)
    except (AttributeError, OSError):
        return


_MAC_OWNER = "TraKoRi"
_MAC_STAMP = re.compile(r"\d{2}/\d{2}/\d{2} \d{2}:\d{2}:\d{2}")
_MAC_SOURCES = (("battery", "-b"), ("ac", "-c"))


def parse_pmset_custom(text: str) -> dict[str, dict[str, int]]:
    """Sleep timers reported by `pmset -g custom`, per power source."""
    sections = {"battery": {}, "ac": {}, "ups": {}}
    current = None
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("Battery Power"):
            current = "battery"
            continue
        if line.startswith("AC Power"):
            current = "ac"
            continue
        if line.startswith("UPS Power"):
            current = "ups"
            continue
        if current is None:
            continue
        parts = line.split()
        if len(parts) < 2 or parts[0] not in ("sleep", "disksleep"):
            continue
        try:
            sections[current][parts[0]] = int(parts[1])
        except ValueError:
            continue
    return {name: values for name, values in sections.items() if values}


def parse_sleep_disabled(text: str) -> int:
    """1 when `pmset -g` says the Mac will not sleep at all."""
    for raw in text.splitlines():
        parts = raw.split()
        if len(parts) >= 2 and parts[0] == "SleepDisabled":
            try:
                return 1 if int(parts[1]) else 0
            except ValueError:
                return 0
    return 0


def mac_saved_settings(custom: str, overview: str) -> dict:
    """The timers to put back when TraKoRi stops. Display sleep is not included."""
    parsed = parse_pmset_custom(custom)
    sources = {}
    for name in ("battery", "ac"):
        found = parsed.get(name) or {}
        kept = {key: found[key] for key in ("sleep", "disksleep") if key in found}
        if kept:
            sources[name] = kept
    return {
        "platform": "mac",
        "sources": sources,
        "disablesleep": parse_sleep_disabled(overview),
        "wakes": [],
    }


def _clean_mac_saved(data: dict) -> dict:
    if not isinstance(data, dict) or data.get("platform") != "mac":
        raise ValueError("not a Mac sleep record")
    raw_sources = data.get("sources") or {}
    if not isinstance(raw_sources, dict):
        raise ValueError("not a Mac sleep record")
    sources = {}
    for name in ("battery", "ac"):
        raw = raw_sources.get(name) or {}
        if not isinstance(raw, dict):
            continue
        kept = {}
        for key in ("sleep", "disksleep"):
            if key in raw:
                kept[key] = int(raw[key])
        if kept:
            sources[name] = kept
    wakes = [item for item in data.get("wakes") or [] if isinstance(item, str) and _MAC_STAMP.fullmatch(item)]
    return {
        "platform": "mac",
        "sources": sources,
        "disablesleep": 1 if int(data.get("disablesleep", 0)) else 0,
        "wakes": wakes,
    }


def _shell_quote(value: str) -> str:
    return "'" + value.replace("'", "'\\''") + "'"


def mac_wake_stamps(now: datetime, count: int = 15, step: int = 2) -> list[str]:
    """Local times when a sleeping Mac should wake. The first is `step` seconds ahead."""
    return [(now + timedelta(seconds=step * (index + 1))).strftime("%m/%d/%y %H:%M:%S") for index in range(count)]


def mac_hold_lines(saved: dict, stamps: list[str]) -> list[str]:
    """Turn idle sleep off, keep the Mac up with the lid closed, and arm wakes."""
    lines = []
    for name, flag in _MAC_SOURCES:
        values = (saved.get("sources") or {}).get(name) or {}
        parts = []
        if "sleep" in values:
            parts.extend(["sleep", "0"])
        if "disksleep" in values:
            parts.extend(["disksleep", "0"])
        if parts:
            lines.append("pmset " + flag + " " + " ".join(parts))
    lines.append("pmset -a disablesleep 1")
    lines.extend(mac_schedule_lines(stamps))
    return lines


def mac_schedule_lines(stamps: list[str]) -> list[str]:
    return [
        f"pmset schedule wakeorpoweron {_shell_quote(stamp)} {_MAC_OWNER} || true"
        for stamp in stamps
        if _MAC_STAMP.fullmatch(stamp)
    ]


def mac_cancel_lines(stamps: list[str], keep: list[str] | None = None) -> list[str]:
    """Cancel TraKoRi wakes. Stamps in `keep` stay, so a refresh does not erase the new ones."""
    spared = set(keep or [])
    return [
        f"pmset schedule cancel wakeorpoweron {_shell_quote(stamp)} {_MAC_OWNER} || true"
        for stamp in stamps
        if stamp not in spared and _MAC_STAMP.fullmatch(stamp)
    ]


def mac_restore_lines(saved: dict, stamps: list[str]) -> list[str]:
    """Put back the timers TraKoRi changed, and cancel only TraKoRi's wakes."""
    lines = []
    for name, flag in _MAC_SOURCES:
        values = (saved.get("sources") or {}).get(name) or {}
        parts = []
        if "sleep" in values:
            parts.extend(["sleep", str(int(values["sleep"]))])
        if "disksleep" in values:
            parts.extend(["disksleep", str(int(values["disksleep"]))])
        if parts:
            lines.append("pmset " + flag + " " + " ".join(parts))
    lines.append("pmset -a disablesleep " + ("1" if int(saved.get("disablesleep", 0)) else "0"))
    lines.extend(mac_cancel_lines(stamps))
    return lines


def mac_script(lines: list[str]) -> str:
    return " && ".join(lines)


class WakeLock:
    """Block idle sleep and Modern Standby until release. The screen can still turn off."""

    def __init__(self) -> None:
        self.active = False
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._handle: int | None = None
        self._context: _ReasonContext | None = None
        self._kernel = None
        self._proc: subprocess.Popen[bytes] | None = None
        self._sleep_saved = False
        self._exit_hook = False
        self._wake_timer = None
        self._wake_guard = threading.Lock()
        self._mac_wakes: list[str] = []
        self._mac_refresh = False
        self._mac_guard = threading.Lock()

    def acquire(self) -> bool:
        if self.active:
            return True
        if sys.platform != "win32":
            return self._acquire_unix()
        try:
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.SetThreadExecutionState.argtypes = [wintypes.DWORD]
            kernel.SetThreadExecutionState.restype = wintypes.DWORD
            kernel.PowerCreateRequest.argtypes = [ctypes.POINTER(_ReasonContext)]
            kernel.PowerCreateRequest.restype = wintypes.HANDLE
            kernel.PowerSetRequest.argtypes = [wintypes.HANDLE, wintypes.INT]
            kernel.PowerSetRequest.restype = wintypes.BOOL
            kernel.PowerClearRequest.argtypes = [wintypes.HANDLE, wintypes.INT]
            kernel.PowerClearRequest.restype = wintypes.BOOL
            kernel.CloseHandle.argtypes = [wintypes.HANDLE]
            kernel.CloseHandle.restype = wintypes.BOOL
        except (AttributeError, OSError) as exc:
            log.warning("Sleep block is unavailable: %s", exc)
            return False
        self._kernel = kernel
        self._context = _ReasonContext(
            POWER_REQUEST_CONTEXT_VERSION,
            POWER_REQUEST_CONTEXT_SIMPLE_STRING,
            _REASON,
        )
        handle = kernel.PowerCreateRequest(ctypes.byref(self._context))
        if not handle:
            log.warning("Windows did not accept the stay-awake request (%s)", ctypes.get_last_error())
            self._pulse()
            self._start_pulse()
            self._hold_sleep_policy()
            self._arm_wake()
            self.active = True
            if not self._exit_hook:
                atexit.register(self.release)
                self._exit_hook = True
            return True
        self._handle = handle
        for kind in _KEEP:
            if not kernel.PowerSetRequest(handle, kind):
                log.warning("A stay-awake flag was not set (%s)", ctypes.get_last_error())
        self._pulse()
        self._start_pulse()
        self._hold_sleep_policy()
        self._arm_wake()
        self.active = True
        if not self._exit_hook:
            atexit.register(self.release)
            self._exit_hook = True
        log.info("This PC will stay available while the TraKoRi host agent is running")
        return True

    def _acquire_unix(self) -> bool:
        if sys.platform == "darwin":
            return self._acquire_mac()
        command = [
                "systemd-inhibit", "--what=sleep:idle", "--who=TraKoRi",
                "--why=TraKoRi host agent is sharing printers", "--mode=block",
                "sleep", "infinity",
            ]
        try:
            self._proc = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as exc:
            log.warning("Sleep block is unavailable: %s", exc)
            return False
        if self._proc.poll() is not None:
            log.warning("Sleep block exited immediately")
            self._proc = None
            return False
        self.active = True
        if not self._exit_hook:
            atexit.register(self.release)
            self._exit_hook = True
        log.info("This computer will stay available while the TraKoRi host agent is running")
        return True

    def release(self) -> None:
        self._stop.set()
        self._mac_refresh = False
        self._disarm_wake()
        self._release_mac()
        proc = self._proc
        self._proc = None
        if proc is not None and proc.poll() is None:
            proc.terminate()
        self._restore_sleep_policy()
        kernel = self._kernel
        handle = self._handle
        self._handle = None
        was_active = self.active
        self.active = False
        if kernel is None:
            return
        if handle:
            for kind in _KEEP:
                kernel.PowerClearRequest(handle, kind)
            kernel.CloseHandle(handle)
        kernel.SetThreadExecutionState(ES_CONTINUOUS)
        if was_active:
            log.info("The PC can sleep again")

    def _pulse(self) -> None:
        kernel = self._kernel
        if kernel is not None:
            kernel.SetThreadExecutionState(
                ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_AWAYMODE_REQUIRED
            )

    def _rearm(self) -> None:
        """Put the stay-awake request back. Windows drops it on battery and when the cord moves."""
        kernel = self._kernel
        if kernel is None or self._context is None:
            return
        self._pulse()
        self._arm_wake()
        fresh = kernel.PowerCreateRequest(ctypes.byref(self._context))
        if not fresh:
            return
        if not all(kernel.PowerSetRequest(fresh, kind) for kind in _KEEP):
            kernel.CloseHandle(fresh)
            return
        previous = self._handle
        self._handle = fresh
        if previous:
            for kind in _KEEP:
                kernel.PowerClearRequest(previous, kind)
            kernel.CloseHandle(previous)

    def _start_pulse(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._hold, name="trakori-stay-awake", daemon=True)
        self._thread.start()

    def _hold(self) -> None:
        while not self._stop.wait(30):
            self._rearm()

    def _acquire_mac(self) -> bool:
        """Keep a Mac available. The screen can still turn off."""
        from .config import simulate
        if simulate():
            self.active = True
            return True
        started = self._start_caffeinate()
        held = self._hold_mac_sleep()
        if not started and not held:
            return False
        if held and self._mac_root_ready():
            self._mac_refresh = True
            self._stop.clear()
            self._thread = threading.Thread(target=self._hold_mac, name="trakori-stay-awake", daemon=True)
            self._thread.start()
        elif not held:
            log.warning("Choosing Sleep or closing the lid still stops TraKoRi until an administrator allows it")
        self.active = True
        if not self._exit_hook:
            atexit.register(self.release)
            self._exit_hook = True
        log.info("This Mac will stay available while the TraKoRi host agent is running")
        return True

    def _start_caffeinate(self) -> bool:
        try:
            self._proc = subprocess.Popen(
                ["caffeinate", "-ims"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError as exc:
            log.warning("Sleep block is unavailable: %s", exc)
            return False
        if self._proc.poll() is not None:
            log.warning("Sleep block exited immediately")
            self._proc = None
            return False
        return True

    def _hold_mac(self) -> None:
        while not self._stop.wait(20):
            self._refresh_mac_wakes()

    def _hold_mac_sleep(self) -> bool:
        path = self._sleep_file()
        existed = False
        try:
            saved = None
            if path.is_file():
                existed = True
                loaded = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict) and loaded.get("platform") == "mac":
                    saved = _clean_mac_saved(loaded)
            if saved is None:
                saved = _clean_mac_saved(mac_saved_settings(self._pmset_text("-g", "custom"), self._pmset_text("-g")))
            previous = list(saved["wakes"])
            stamps = mac_wake_stamps(datetime.now())
            saved["wakes"] = stamps
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(saved), encoding="utf-8")
            lines = mac_hold_lines(saved, stamps) + mac_cancel_lines(previous, keep=stamps)
        except (OSError, ValueError, TypeError) as exc:
            log.warning("Idle sleep was not changed: %s", exc)
            return False
        result = self._run_mac_script(mac_script(lines), prompt=True)
        if result == "ok":
            self._sleep_saved = True
            self._mac_wakes = stamps
            log.info("Choosing Sleep or closing the lid leaves TraKoRi running. The screen can turn off.")
            return True
        if result == "cancel" and not existed:
            path.unlink(missing_ok=True)
            return False
        self._sleep_saved = True
        self._mac_wakes = previous
        if result != "cancel":
            log.warning("Idle sleep was not changed")
        return False

    def _refresh_mac_wakes(self) -> None:
        with self._mac_guard:
            if self._stop.is_set() or not self._mac_refresh:
                return
            fresh = mac_wake_stamps(datetime.now())
            previous = list(self._mac_wakes)
            if self._run_mac_script(
                mac_script(mac_schedule_lines(fresh) + mac_cancel_lines(previous, keep=fresh)),
                prompt=False,
            ) != "ok":
                return
            self._mac_wakes = fresh
            try:
                path = self._sleep_file()
                saved = _clean_mac_saved(json.loads(path.read_text(encoding="utf-8")))
                saved["wakes"] = fresh
                path.write_text(json.dumps(saved), encoding="utf-8")
            except (OSError, ValueError, TypeError):
                return

    def _release_mac(self) -> None:
        from .config import simulate
        if simulate() or sys.platform != "darwin" or not self._sleep_saved:
            return
        with self._mac_guard:
            path = self._sleep_file()
            try:
                saved = _clean_mac_saved(json.loads(path.read_text(encoding="utf-8")))
                stamps = list(self._mac_wakes) or list(saved["wakes"])
                lines = mac_restore_lines(saved, stamps)
            except (OSError, ValueError, TypeError) as exc:
                log.warning("The previous sleep setting was not restored: %s", exc)
                return
            if self._run_mac_script(mac_script(lines), prompt=True) != "ok":
                log.warning("This Mac will stay awake until TraKoRi can turn sleep back on")
                return
            self._mac_wakes = []
            try:
                path.unlink(missing_ok=True)
            except OSError as exc:
                log.warning("The previous sleep setting was not restored: %s", exc)
                return
            self._sleep_saved = False

    def _pmset_text(self, *args: str) -> str:
        try:
            done = subprocess.run(["pmset", *args], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        except OSError:
            return ""
        return done.stdout or ""

    def _mac_root_ready(self) -> bool:
        if sys.platform != "darwin":
            return False
        try:
            if os.geteuid() == 0:
                return True
        except AttributeError:
            return False
        try:
            done = subprocess.run(["sudo", "-n", "true"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            return False
        return done.returncode == 0

    def _run_mac_script(self, script: str, *, prompt: bool) -> str:
        """Return ok, cancel, or fail. A cancel means macOS showed the password dialog and it was dismissed."""
        if not script:
            return "ok"
        if sys.platform != "darwin":
            return "fail"
        try:
            if os.geteuid() == 0:
                command = ["sh", "-c", script]
            elif self._mac_root_ready():
                command = ["sudo", "-n", "sh", "-c", script]
            elif prompt:
                source = (
                    'do shell script "'
                    + script.replace("\\", "\\\\").replace('"', '\\"')
                    + '" with prompt "TraKoRi keeps this Mac available so printing can continue." '
                    + "with administrator privileges"
                )
                command = ["osascript", "-e", source]
            else:
                return "fail"
            done = subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        except (AttributeError, OSError) as exc:
            log.warning("TraKoRi could not change sleep on this Mac: %s", exc)
            return "fail"
        if done.returncode == 0:
            return "ok"
        detail = (done.stderr or "").strip()
        if "User canceled" in detail or "User cancelled" in detail:
            return "cancel"
        log.warning("TraKoRi could not change sleep on this Mac: %s", detail)
        return "fail"

    def _arm_wake(self) -> None:
        """If Windows suspends this PC anyway, wake it so shared printers come back."""
        from .config import simulate
        if simulate() or sys.platform != "win32":
            return
        kernel = self._kernel
        if kernel is None:
            return
        with self._wake_guard:
            if self._stop.is_set():
                return
            if self._wake_timer is None:
                _enable_wake_privilege(kernel)
                kernel.CreateWaitableTimerW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
                kernel.CreateWaitableTimerW.restype = wintypes.HANDLE
                kernel.SetWaitableTimer.argtypes = [
                    wintypes.HANDLE, ctypes.POINTER(ctypes.c_longlong), wintypes.LONG,
                    ctypes.c_void_p, ctypes.c_void_p, wintypes.BOOL,
                ]
                kernel.SetWaitableTimer.restype = wintypes.BOOL
                kernel.CancelWaitableTimer.argtypes = [wintypes.HANDLE]
                kernel.CancelWaitableTimer.restype = wintypes.BOOL
                handle = kernel.CreateWaitableTimerW(None, False, None)
                if not handle:
                    log.warning("Windows did not allow TraKoRi to wake this PC (%s)", ctypes.get_last_error())
                    return
                self._wake_timer = handle
                log.info("If this PC sleeps, TraKoRi will wake it so printing can continue")
            # One second, relative. A periodic timer wakes a PC that has already suspended.
            due = ctypes.c_longlong(-10_000_000)
            if not kernel.SetWaitableTimer(self._wake_timer, ctypes.byref(due), 1000, None, None, True):
                log.warning("Windows did not arm the wake timer (%s)", ctypes.get_last_error())

    def _disarm_wake(self) -> None:
        kernel = self._kernel
        with self._wake_guard:
            timer = self._wake_timer
            self._wake_timer = None
        if kernel is None or not timer:
            return
        kernel.CancelWaitableTimer(timer)
        kernel.CloseHandle(timer)

    def _sleep_file(self):
        from .config import data_dir
        return data_dir() / "config" / "sleep-before.json"

    def _hold_sleep_policy(self) -> None:
        """Remember the current sleep timers, then turn idle sleep and hibernate off."""
        from .config import simulate
        if simulate() or sys.platform != "win32" or self._sleep_saved:
            return
        path = self._sleep_file()
        try:
            if path.is_file():
                saved = json.loads(path.read_text(encoding="utf-8"))
            else:
                saved = _read_sleep_indexes()
            saved = remember_extra(saved, _current_extras())
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(saved), encoding="utf-8")
            _write_sleep_indexes(held_sleep_policy(saved))
        except (OSError, ValueError, TypeError) as exc:
            log.warning("Idle sleep was not changed: %s", exc)
            return
        self._sleep_saved = True
        log.info("Idle sleep is off while TraKoRi is running")

    def _restore_sleep_policy(self) -> None:
        from .config import simulate
        if simulate() or sys.platform != "win32" or not self._sleep_saved:
            return
        path = self._sleep_file()
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
            _write_sleep_indexes(saved)
            path.unlink(missing_ok=True)
        except (OSError, ValueError, TypeError) as exc:
            log.warning("The previous sleep setting was not restored: %s", exc)
            return
        self._sleep_saved = False


def remember_extra(saved: dict, current: dict) -> dict:
    """Keep the timers already saved. Add a timer only when it was not saved yet."""
    merged = dict(saved)
    for key, value in current.items():
        if key not in merged:
            merged[key] = value
    return merged


def held_sleep_policy(saved: dict) -> dict[str, int]:
    """The timers to use while TraKoRi is running."""
    held = {"ac_standby": 0, "dc_standby": 0, "ac_hibernate": 0, "dc_hibernate": 0}
    for key in _EXTRA_KEYS:
        if key not in saved:
            continue
        held[key] = _WHILE_RUNNING.get(key, 0)
    return held


def _read_sleep_indexes() -> dict[str, int]:
    scheme = _active_scheme()
    return {
        "ac_standby": _read_index(scheme, _SLEEP_GROUP, _STANDBY_AFTER, ac=True),
        "dc_standby": _read_index(scheme, _SLEEP_GROUP, _STANDBY_AFTER, ac=False),
        "ac_hibernate": _read_index(scheme, _SLEEP_GROUP, _HIBERNATE_AFTER, ac=True),
        "dc_hibernate": _read_index(scheme, _SLEEP_GROUP, _HIBERNATE_AFTER, ac=False),
    }


def _current_extras() -> dict[str, int]:
    scheme = _active_scheme()
    found: dict[str, int] = {}
    for key in _EXTRA_KEYS:
        group, setting, ac = _POLICY[key]
        try:
            found[key] = _read_index(scheme, group, setting, ac=ac)
        except OSError:
            continue
    return found


def _write_sleep_indexes(values: dict[str, int]) -> None:
    scheme = _active_scheme()
    for key, (group, setting, ac) in _POLICY.items():
        if key not in values:
            continue
        try:
            _write_index(scheme, group, setting, int(values[key]), ac=ac)
        except OSError:
            log.warning("Windows did not change the %s power setting", key)
    library = ctypes.WinDLL("powrprof", use_last_error=True)
    library.PowerSetActiveScheme.argtypes = [wintypes.HKEY, ctypes.POINTER(_Guid)]
    library.PowerSetActiveScheme.restype = wintypes.DWORD
    if library.PowerSetActiveScheme(None, ctypes.byref(scheme)):
        raise OSError("Windows did not apply the sleep setting")


def _active_scheme() -> _Guid:
    library = ctypes.WinDLL("powrprof", use_last_error=True)
    library.PowerGetActiveScheme.argtypes = [wintypes.HKEY, ctypes.POINTER(ctypes.POINTER(_Guid))]
    library.PowerGetActiveScheme.restype = wintypes.DWORD
    pointer = ctypes.POINTER(_Guid)()
    if library.PowerGetActiveScheme(None, ctypes.byref(pointer)):
        raise OSError("Windows did not report the active power plan")
    source = pointer.contents
    copied = _Guid(source.Data1, source.Data2, source.Data3, (wintypes.BYTE * 8)(*list(source.Data4)))
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    kernel.LocalFree(ctypes.cast(pointer, ctypes.c_void_p))
    return copied


def _read_index(scheme: _Guid, group_id: uuid.UUID, setting: uuid.UUID, *, ac: bool) -> int:
    library = ctypes.WinDLL("powrprof", use_last_error=True)
    group = _guid(group_id)
    choice = _guid(setting)
    index = wintypes.DWORD()
    reader = library.PowerReadACValueIndex if ac else library.PowerReadDCValueIndex
    reader.argtypes = [wintypes.HKEY, ctypes.POINTER(_Guid), ctypes.POINTER(_Guid), ctypes.POINTER(_Guid),
                       ctypes.POINTER(wintypes.DWORD)]
    reader.restype = wintypes.DWORD
    if reader(None, ctypes.byref(scheme), ctypes.byref(group), ctypes.byref(choice), ctypes.byref(index)):
        raise OSError("Windows did not report a sleep timer")
    return int(index.value)


def _write_index(scheme: _Guid, group_id: uuid.UUID, setting: uuid.UUID, seconds: int, *, ac: bool) -> None:
    library = ctypes.WinDLL("powrprof", use_last_error=True)
    group = _guid(group_id)
    choice = _guid(setting)
    writer = library.PowerWriteACValueIndex if ac else library.PowerWriteDCValueIndex
    writer.argtypes = [wintypes.HKEY, ctypes.POINTER(_Guid), ctypes.POINTER(_Guid), ctypes.POINTER(_Guid),
                       wintypes.DWORD]
    writer.restype = wintypes.DWORD
    if writer(None, ctypes.byref(scheme), ctypes.byref(group), ctypes.byref(choice), seconds):
        raise OSError("Windows did not change a sleep timer")
