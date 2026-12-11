"""Keep the office PC available while the host agent is running.

The screen can turn off. Idle sleep, the unattended sleep timer, and the
lid-close sleep stay off until the agent stops. Shutting the computer off,
or choosing Sleep, stops it.
"""
from __future__ import annotations

import atexit
import ctypes
import json
import logging
import subprocess
import sys
import threading
import uuid
from ctypes import wintypes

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
_KEEP = (POWER_REQUEST_SYSTEM_REQUIRED, POWER_REQUEST_EXECUTION_REQUIRED)
_POLICY = {
    "ac_standby": (_SLEEP_GROUP, _STANDBY_AFTER, True),
    "dc_standby": (_SLEEP_GROUP, _STANDBY_AFTER, False),
    "ac_hibernate": (_SLEEP_GROUP, _HIBERNATE_AFTER, True),
    "dc_hibernate": (_SLEEP_GROUP, _HIBERNATE_AFTER, False),
    "ac_unattended": (_SLEEP_GROUP, _UNATTENDED, True),
    "dc_unattended": (_SLEEP_GROUP, _UNATTENDED, False),
    "ac_lid": (_BUTTONS, _LID, True),
    "dc_lid": (_BUTTONS, _LID, False),
}
_EXTRA_KEYS = ("ac_unattended", "dc_unattended", "ac_lid", "dc_lid")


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
        self.active = True
        if not self._exit_hook:
            atexit.register(self.release)
            self._exit_hook = True
        log.info("This PC will stay available while the TraKoRi host agent is running")
        return True

    def _acquire_unix(self) -> bool:
        if sys.platform == "darwin":
            command = ["caffeinate", "-is"]
        else:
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
            kernel.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)

    def _rearm(self) -> None:
        """Put the stay-awake request back. Windows drops it on battery and when the cord moves."""
        kernel = self._kernel
        if kernel is None or self._context is None:
            return
        self._pulse()
        fresh = kernel.PowerCreateRequest(ctypes.byref(self._context))
        if not fresh:
            return
        if not all(kernel.PowerSetRequest(fresh, kind) for kind in _KEEP):
            kernel.CloseHandle(fresh)
            return
        previous = self._handle
        self._handle = fresh
        if previous:
            for kind in (*_KEEP, POWER_REQUEST_AWAYMODE_REQUIRED):
                kernel.PowerClearRequest(previous, kind)
            kernel.CloseHandle(previous)

    def _start_pulse(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._hold, name="trakori-stay-awake", daemon=True)
        self._thread.start()

    def _hold(self) -> None:
        while not self._stop.wait(30):
            self._rearm()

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
        if key in saved:
            held[key] = 0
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
        _write_index(scheme, group, setting, int(values[key]), ac=ac)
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
