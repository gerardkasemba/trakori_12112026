"""Run the TraKoRi engine as a Windows service.

Windows starts this through StartServiceCtrlDispatcher. A normal double-click
does not, and this module then exits instead of opening a second copy of the site.
"""
from __future__ import annotations

import ctypes
import sys
import traceback
from ctypes import wintypes

SERVICE_NAME = "TraKoRiService"
_WIN32_OWN_PROCESS = 0x10
_START_PENDING = 2
_RUNNING = 4
_STOP_PENDING = 3
_STOPPED = 1
_ACCEPT_STOP = 1
_CONTROL_STOP = 1

_kept: list[object] = []


def run() -> int:
    if sys.platform != "win32":
        return 1
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)

    class ServiceStatus(ctypes.Structure):
        _fields_ = [
            ("dwServiceType", wintypes.DWORD),
            ("dwCurrentState", wintypes.DWORD),
            ("dwControlsAccepted", wintypes.DWORD),
            ("dwWin32ExitCode", wintypes.DWORD),
            ("dwServiceSpecificExitCode", wintypes.DWORD),
            ("dwCheckPoint", wintypes.DWORD),
            ("dwWaitHint", wintypes.DWORD),
        ]

    class TableEntry(ctypes.Structure):
        _fields_ = [
            ("lpServiceName", wintypes.LPWSTR),
            ("lpServiceProc", ctypes.c_void_p),
        ]

    handler_type = ctypes.WINFUNCTYPE(None, wintypes.DWORD)
    main_type = ctypes.WINFUNCTYPE(None, wintypes.DWORD, ctypes.POINTER(wintypes.LPWSTR))
    handle = wintypes.HANDLE()
    server_box: dict[str, object] = {}

    def report(state: int, accept: int = 0, hint: int = 0) -> None:
        status = ServiceStatus(_WIN32_OWN_PROCESS, state, accept, 0, 0, 0, hint)
        advapi.SetServiceStatus(handle, ctypes.byref(status))

    def on_control(control: int) -> None:
        if control != _CONTROL_STOP:
            return
        report(_STOP_PENDING, 0, 8000)
        server = server_box.get("server")
        if server is not None:
            server.should_exit = True  # type: ignore[attr-defined]

    def service_main(argc: int, argv: ctypes.POINTER) -> None:  # noqa: ARG001
        handle.value = advapi.RegisterServiceCtrlHandlerW(SERVICE_NAME, control_cb)
        report(_START_PENDING, 0, 20000)
        try:
            _serve(server_box, report)
        except Exception:
            _note(traceback.format_exc())
        report(_STOPPED)

    control_cb = handler_type(on_control)
    main_cb = main_type(service_main)
    _kept.extend((control_cb, main_cb))
    table = (TableEntry * 2)()
    table[0].lpServiceName = SERVICE_NAME
    table[0].lpServiceProc = ctypes.cast(main_cb, ctypes.c_void_p)
    advapi.StartServiceCtrlDispatcherW.argtypes = [ctypes.POINTER(TableEntry)]
    advapi.StartServiceCtrlDispatcherW.restype = wintypes.BOOL
    advapi.RegisterServiceCtrlHandlerW.argtypes = [wintypes.LPCWSTR, handler_type]
    advapi.RegisterServiceCtrlHandlerW.restype = wintypes.HANDLE
    advapi.SetServiceStatus.argtypes = [wintypes.HANDLE, ctypes.POINTER(ServiceStatus)]
    advapi.SetServiceStatus.restype = wintypes.BOOL
    if not advapi.StartServiceCtrlDispatcherW(table):
        return ctypes.get_last_error() or 1
    return 0


def _serve(server_box: dict[str, object], report) -> None:  # noqa: ANN001
    # A Windows service has no console. Uvicorn asks stdout if it is a terminal.
    # Tell Windows the service is running before the app loads, so setup does not wait on that.
    _ensure_stdio()
    report(_RUNNING, _ACCEPT_STOP, 0)
    import uvicorn

    from .config import port
    from .web import create_app

    config = uvicorn.Config(create_app(), host="0.0.0.0", port=port(), log_level="info")
    server = uvicorn.Server(config)
    server_box["server"] = server
    server.run()


def _ensure_stdio() -> None:
    """pythonw has no console. The web server asks stdout whether it is a terminal."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    import os
    sink = open(os.devnull, "w", encoding="utf-8")
    if sys.stdout is None:
        sys.stdout = sink
    if sys.stderr is None:
        sys.stderr = sink


def _note(text: str) -> None:
    try:
        from .config import data_dir
        path = data_dir() / "logs" / "service.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(text)
            if not text.endswith("\n"):
                handle.write("\n")
    except OSError:
        return
