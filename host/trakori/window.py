"""The host agent window and the icon in the hidden icons.

The Windows service does the printing. This window only opens the page.
Closing it does not stop the service, and the window does not sit on the taskbar.
"""
from __future__ import annotations

import logging
import os
import sys
import webbrowser

log = logging.getLogger("trakori.window")

_tray_icon = None
_tray_ready = False
_agent_mutex = None
_SHOW_AGENT = "TraKoRi.ShowAgent"
_TRAY_CALLBACK = 0x8001
# A click in the hidden icons is NIN_SELECT, not the taskbar's mouse-up.
_TRAY_OPEN = {0x0201, 0x0202, 0x0203, 0x0400, 0x0401}
_TRAY_MENU = {0x007B, 0x0204, 0x0205}


def claim_agent(name: str = "Local\\TraKoRiAgent") -> bool:
    """True when this process is the one agent. A second open only reveals the first."""
    global _agent_mutex
    if sys.platform != "win32":
        return True
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel32.CreateMutexW(None, False, name)
    already = ctypes.get_last_error() == 183
    if not handle:
        return True
    if already:
        kernel32.CloseHandle(handle)
        return False
    _agent_mutex = handle
    return True


def reveal_running_agent() -> bool:
    """Ask the agent that is already by the clock to open its window."""
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowW.restype = wintypes.HWND
    user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
    user32.RegisterWindowMessageW.restype = wintypes.UINT
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.PostMessageW.restype = wintypes.BOOL
    hwnd = user32.FindWindowW(None, "TraKoRi agent")
    if not hwnd:
        return False
    message = user32.RegisterWindowMessageW(_SHOW_AGENT)
    return bool(message and user32.PostMessageW(hwnd, message, 0, 0))


def _local_page(url: str) -> str:
    """The admin page on this computer. A network address is not that page."""
    from urllib.parse import urlsplit

    split = urlsplit(url if "://" in (url or "") else f"http://{url or ''}")
    number = split.port
    if not number:
        from .config import port as configured
        number = configured()
    return f"http://127.0.0.1:{number}"


def _status_line(payload: object) -> str:
    """One line for the agent window, from the office host status."""
    if not isinstance(payload, dict):
        return "TraKoRi is not answering on this PC yet."
    awake = "Stays awake" if payload.get("stay_awake") else "Can sleep"
    spooler = "The print spooler is running" if payload.get("spooler_running") else "The print spooler is not running"
    count = payload.get("monitored_printers_count")
    copiers = f"{int(count)} copiers" if isinstance(count, int) else ""
    if copiers:
        return f"{awake}. {spooler}. {copiers}."
    return f"{awake}. {spooler}."


def _read_status(page: str) -> str:
    import json
    import urllib.request

    try:
        with urllib.request.urlopen(page.rstrip("/") + "/api/status", timeout=0.8) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (OSError, ValueError, TypeError):
        return _status_line(None)
    return _status_line(payload)


def _window_handle(root):  # noqa: ANN001
    """The real Windows window. Tk's id is the child inside it."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetParent.argtypes = [wintypes.HWND]
    user32.GetParent.restype = wintypes.HWND
    child = wintypes.HWND(root.winfo_id())
    return user32, user32.GetParent(child) or child


def _keep_off_taskbar(root) -> None:  # noqa: ANN001
    """A tool window stays in the hidden icons. It does not get a taskbar button."""
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes

    try:
        user32, hwnd = _window_handle(root)
    except Exception:
        return
    if not hwnd:
        return
    user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
    user32.SetWindowPos.argtypes = [
        wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT,
    ]
    user32.SetWindowPos.restype = wintypes.BOOL
    style = user32.GetWindowLongPtrW(hwnd, -20)
    style = (style & ~0x00040000) | 0x00000080
    user32.SetWindowLongPtrW(hwnd, -20, style)
    user32.SetWindowPos(hwnd, None, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0004 | 0x0020)


def _park_tray_icon() -> None:
    """Keep this program's icon in the hidden icons, not on the taskbar."""
    if sys.platform != "win32":
        return
    import os
    import winreg

    exe = os.path.normcase(os.path.abspath(sys.executable))
    if not exe.endswith("trakoriengine.exe"):
        return
    try:
        root = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\NotifyIconSettings")
    except OSError:
        return
    try:
        count = winreg.QueryInfoKey(root)[0]
        names = [winreg.EnumKey(root, index) for index in range(count)]
    except OSError:
        names = []
    finally:
        winreg.CloseKey(root)
    for name in names:
        path = rf"Control Panel\NotifyIconSettings\{name}"
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE)
        except OSError:
            continue
        try:
            found, _kind = winreg.QueryValueEx(key, "ExecutablePath")
            if os.path.normcase(os.path.abspath(str(found))) != exe:
                continue
            current = 1
            try:
                current, _kind = winreg.QueryValueEx(key, "IsPromoted")
            except OSError:
                current = 1
            if int(current) != 0:
                winreg.SetValueEx(key, "IsPromoted", 0, winreg.REG_DWORD, 0)
        except OSError:
            continue
        finally:
            winreg.CloseKey(key)


def _force_show(root) -> None:  # noqa: ANN001
    """Open the window before the hidden-icons menu closes. A later callback is too late."""
    import tkinter as tk

    try:
        root.deiconify()
        _place_window(root)
        root.lift()
        root.attributes("-topmost", True)
        root.focus_force()
        root.after(250, lambda: root.attributes("-topmost", False))
    except tk.TclError:
        log.exception("The agent window could not open")
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes

    try:
        user32, hwnd = _window_handle(root)
    except Exception:
        return
    if not hwnd:
        return
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ShowWindow.restype = wintypes.BOOL
    user32.ShowWindow(hwnd, 1)
    _keep_off_taskbar(root)
    user32.ShowWindow(hwnd, 1)
    _bring_forward(root)
    _restore_tray_icon()


def _bring_forward(root) -> None:  # noqa: ANN001
    """Windows will not raise a window after a hidden-icons click unless we ask."""
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes

    try:
        user32, hwnd = _window_handle(root)
    except Exception:
        return
    if not hwnd:
        return
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    user32.AttachThreadInput.restype = wintypes.BOOL
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    user32.BringWindowToTop.argtypes = [wintypes.HWND]
    user32.BringWindowToTop.restype = wintypes.BOOL
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentThreadId.restype = wintypes.DWORD
    foreground = user32.GetForegroundWindow()
    fore_thread = user32.GetWindowThreadProcessId(foreground, None) if foreground else 0
    this_thread = kernel32.GetCurrentThreadId()
    attached = bool(fore_thread and fore_thread != this_thread and user32.AttachThreadInput(fore_thread, this_thread, True))
    user32.SetForegroundWindow(hwnd)
    user32.BringWindowToTop(hwnd)
    if attached:
        user32.AttachThreadInput(fore_thread, this_thread, False)


def _place_window(root) -> None:  # noqa: ANN001
    """Size the window to its text and center it. A fixed size was cutting a line off."""
    root.update_idletasks()
    width = max(root.winfo_reqwidth() + 4, 440)
    height = root.winfo_reqheight() + 12
    screen_w = root.winfo_screenwidth()
    screen_h = root.winfo_screenheight()
    width = min(width, max(320, screen_w - 48))
    height = min(height, max(240, screen_h - 80))
    x = max(0, (screen_w - width) // 2)
    y = max(0, (screen_h - height) // 2)
    root.geometry(f"{width}x{height}+{x}+{y}")
    root.minsize(width, height)


def agent_window(url: str, *, tray: bool = False, start_hidden: bool = False, run: bool = True):  # noqa: ANN201
    """Show the agent. Closing the window leaves the icon by the clock. It does not stop the service."""
    import tkinter as tk

    root = tk.Tk()
    root.title("TraKoRi agent")
    _mac_stay_with_app()
    _use_window_icon(root)
    root.withdraw()
    root.resizable(False, False)
    root.configure(bg="#f3efe6")
    address = tk.StringVar(value=_local_page(url))
    state = tk.StringVar(value="Refresh reads whether this PC is staying awake.")
    ink = "#1c2430"
    muted = "#5e6876"
    paper = "#f3efe6"

    def open_site() -> None:
        webbrowser.open(address.get())

    def refresh() -> None:
        address.set(_local_page(address.get()))
        state.set("Reading this PC…")
        root.update_idletasks()
        state.set(_read_status(address.get()))

    def show() -> None:
        if getattr(root, "_trakori_showing", False):
            return
        root._trakori_showing = True
        try:
            _force_show(root)
        finally:
            root._trakori_showing = False

    def hide() -> None:
        # Closing the window must leave the icon in place. Quitting here made the icon a dead one.
        if sys.platform == "darwin":
            root.iconify()
            return
        if _tray_ready:
            root.withdraw()
            return
        root.withdraw()

    def stop() -> None:
        _remove_tray()
        root.quit()

    def note(text: str, *, first: bool = False, small: bool = False) -> None:
        tk.Label(
            root, text=text, bg=paper, fg=muted, justify="center", wraplength=400,
            font=("Segoe UI", 9 if small else 10),
        ).pack(padx=28, pady=(14 if first else 2, 0))

    tk.Label(root, text="TraKoRi host agent", bg=paper, fg=ink,
             font=("Segoe UI", 16, "bold")).pack(pady=(22, 6))
    tk.Label(root, text="This office PC only. Employees do not install it.", bg=paper, fg=muted,
             font=("Segoe UI", 10), wraplength=400, justify="center").pack(padx=28)
    tk.Label(root, textvariable=address, bg=paper, fg=ink, font=("Segoe UI", 13)).pack(pady=(14, 2))
    tk.Label(root, textvariable=state, bg=paper, fg=muted, font=("Segoe UI", 10),
             wraplength=400, justify="center").pack(padx=28)
    row = tk.Frame(root, bg=paper)
    row.pack(pady=(14, 0))
    tk.Button(row, text="Open", command=open_site, bg="#3d5a2c", fg="white",
              activebackground="#314a23", activeforeground="white", relief="flat",
              padx=14, pady=6, font=("Segoe UI", 10)).pack(side="left", padx=4)
    tk.Button(row, text="Refresh", command=refresh, bg="#3d5a2c", fg="white",
              activebackground="#314a23", activeforeground="white", relief="flat",
              padx=14, pady=6, font=("Segoe UI", 10)).pack(side="left", padx=4)
    tk.Button(row, text="Close", command=hide, bg="#efe8da", fg=ink,
              activebackground="#e3dccf", activeforeground=ink, relief="flat",
              padx=14, pady=6, font=("Segoe UI", 10)).pack(side="left", padx=4)
    if sys.platform == "darwin":
        asleep = (
            "The screen can turn off. This Mac will not go to sleep on its own.",
            "Closing the lid, or choosing Sleep, leaves TraKoRi running.",
            "macOS asks for an administrator so TraKoRi can do that.",
            "Shutting the Mac off stops TraKoRi.",
        )
    else:
        asleep = (
            "The screen can turn off. This PC will not go to sleep on its own, and closing the lid leaves TraKoRi running.",
            "Choosing Sleep turns the screen off. If Windows still sleeps, TraKoRi wakes this PC.",
            "Shutting the computer off stops TraKoRi.",
        )
    for index, line in enumerate(asleep):
        note(line, first=index == 0)
    if sys.platform == "darwin":
        note("Closing this window leaves TraKoRi in the Dock. It does not stop printing.", small=True)
        root.createcommand("::tk::mac::ReopenApplication", show)
    else:
        note("Closing this window leaves TraKoRi in the hidden icons. It does not stop printing.", small=True)
    root.protocol("WM_DELETE_WINDOW", hide)
    root.bind("<Map>", lambda _event: _keep_off_taskbar(root), add="+")
    _place_window(root)
    _keep_off_taskbar(root)
    if not start_hidden:
        root.deiconify()
        _keep_off_taskbar(root)
    if sys.platform == "win32":
        try:
            _install_tray(root, show, open_site)
        except (OSError, AttributeError):
            log.exception("The tray icon could not be added")
            if start_hidden:
                root.deiconify()
    if not run:
        return root
    root.mainloop()
    _remove_tray()
    try:
        root.destroy()
    except tk.TclError:
        pass
    return None


def field_window(url: str) -> None:
    """Keep TraKoRi Field visible on a Mac. Closing this window stops the tool."""
    import tkinter as tk

    root = tk.Tk()
    root.title("TraKoRi Field")
    _use_window_icon(root)
    root.resizable(False, False)
    root.configure(bg="#f3efe6")
    ink = "#1c2430"
    muted = "#5e6876"
    paper = "#f3efe6"
    tk.Label(root, text="TraKoRi Field", bg=paper, fg=ink, font=("Segoe UI", 16, "bold")).pack(pady=(22, 6))
    tk.Label(
        root, text="This tool is running on this Mac. Leave this window open while you work.",
        bg=paper, fg=muted, wraplength=400, justify="center", font=("Segoe UI", 10),
    ).pack(padx=28)
    tk.Label(root, text=url, bg=paper, fg=ink, font=("Segoe UI", 13)).pack(pady=(14, 2))
    row = tk.Frame(root, bg=paper)
    row.pack(pady=(14, 22))
    tk.Button(
        row, text="Open", command=lambda: webbrowser.open(url), bg="#3d5a2c", fg="white",
        activebackground="#314a23", activeforeground="white", relief="flat",
        padx=14, pady=6, font=("Segoe UI", 10),
    ).pack(side="left", padx=4)
    tk.Button(
        row, text="Quit", command=root.destroy, bg="#efe8da", fg=ink,
        activebackground="#e3dccf", activeforeground=ink, relief="flat",
        padx=14, pady=6, font=("Segoe UI", 10),
    ).pack(side="left", padx=4)
    _place_window(root)
    root.deiconify()
    root.mainloop()


def _install_tray(root, show, refresh) -> None:  # noqa: ANN001
    import ctypes
    from ctypes import wintypes

    global _tray_icon, _tray_ready
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    root.update_idletasks()
    user32.GetParent.argtypes = [wintypes.HWND]
    user32.GetParent.restype = wintypes.HWND
    child = wintypes.HWND(root.winfo_id())
    hwnd = user32.GetParent(child) or child
    listener, listener_proc = _tray_listener(show, lambda tray_hwnd: _popup(user32, hwnd, show, refresh))
    icon_hwnd = listener or hwnd
    root._trakori_tray_hwnd = icon_hwnd  # type: ignore[attr-defined]
    root._trakori_tray_proc = listener_proc  # type: ignore[attr-defined]
    message = _TRAY_CALLBACK
    user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
    user32.RegisterWindowMessageW.restype = wintypes.UINT
    show_message = user32.RegisterWindowMessageW(_SHOW_AGENT)

    class NotifyData(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("hWnd", wintypes.HWND),
            ("uID", wintypes.UINT),
            ("uFlags", wintypes.UINT),
            ("uCallbackMessage", wintypes.UINT),
            ("hIcon", wintypes.HICON),
            ("szTip", wintypes.WCHAR * 128),
        ]

    icon = _make_icon()
    data = NotifyData()
    data.cbSize = ctypes.sizeof(NotifyData)
    data.hWnd = icon_hwnd
    data.uID = 1
    data.uFlags = 0x1 | 0x2 | 0x4
    data.uCallbackMessage = message
    data.hIcon = icon
    data.szTip = "TraKoRi. Click to open."
    if not shell32.Shell_NotifyIconW(0, ctypes.byref(data)):
        raise OSError("Windows did not add the TraKoRi tray icon")
    _tray_icon = (shell32, data, icon)
    root.after(300, _park_tray_icon)
    root.after(1500, _park_tray_icon)

    prototype = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    previous = ctypes.c_void_p()

    def dispatch(window, msg, wparam, lparam):
        try:
            event = int(lparam) & 0xFFFF
            # Mouse-move and balloon popups are not a click. Everything else opens the window,
            # including the hidden-icons click, which is not a normal mouse-up.
            if msg == message and event in _TRAY_MENU:
                _popup(user32, window, show, refresh)
                return 0
            if msg == show_message or (msg == message and event not in (0x0200, 0x0402, 0x0403, 0x0404)):
                show()
                return 0
        except Exception:
            log.exception("The tray click could not open the window")
            return 0
        return user32.CallWindowProcW(previous, window, msg, wparam, lparam)

    callback = prototype(dispatch)
    user32.SetWindowLongPtrW.restype = ctypes.c_void_p
    user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, prototype]
    user32.CallWindowProcW.restype = ctypes.c_ssize_t
    user32.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    previous.value = user32.SetWindowLongPtrW(hwnd, -4, callback) or 0
    root._trakori_tray = callback  # type: ignore[attr-defined]
    _tray_ready = True


def _tray_listener(show, menu):  # noqa: ANN001
    """Receive the hidden-icons click on our own window. Tk's window was not getting it."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    window_proc = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

    def wndproc(hwnd, msg, wparam, lparam):
        if msg == _TRAY_CALLBACK:
            event = int(lparam) & 0xFFFF
            try:
                if event in _TRAY_MENU:
                    menu(hwnd)
                elif event not in (0x0200, 0x0402, 0x0403, 0x0404):
                    show()
            except Exception:
                log.exception("The tray click could not open the window")
            return 0
        user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.DefWindowProcW.restype = ctypes.c_ssize_t
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    callback = window_proc(wndproc)

    class WindowClass(ctypes.Structure):
        _fields_ = [
            ("style", wintypes.UINT),
            ("lpfnWndProc", window_proc),
            ("cbClsExtra", ctypes.c_int),
            ("cbWndExtra", ctypes.c_int),
            ("hInstance", wintypes.HINSTANCE),
            ("hIcon", wintypes.HICON),
            ("hCursor", wintypes.HICON),
            ("hbrBackground", wintypes.HBRUSH),
            ("lpszMenuName", wintypes.LPCWSTR),
            ("lpszClassName", wintypes.LPCWSTR),
        ]

    kernel32.GetModuleHandleW.restype = wintypes.HINSTANCE
    instance = kernel32.GetModuleHandleW(None)
    user32.RegisterClassW.argtypes = [ctypes.POINTER(WindowClass)]
    user32.RegisterClassW.restype = wintypes.ATOM
    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, ctypes.c_void_p,
    ]
    user32.CreateWindowExW.restype = wintypes.HWND
    info = WindowClass()
    info.lpfnWndProc = callback
    info.hInstance = instance
    info.lpszClassName = "TraKoRiTray"
    user32.RegisterClassW(ctypes.byref(info))
    created = user32.CreateWindowExW(
        0, "TraKoRiTray", "TraKoRi", 0, 0, 0, 0, 0, wintypes.HWND(-3), None, instance, None,
    )
    if not created:
        log.warning("The tray click window was not created (%s)", ctypes.get_last_error())
        return None, callback
    return created, callback


def _popup(user32, hwnd, show, refresh) -> None:  # noqa: ANN001
    import ctypes
    from ctypes import wintypes

    class Point(ctypes.Structure):
        _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

    menu = user32.CreatePopupMenu()
    user32.AppendMenuW(menu, 0, 1, "Show window")
    user32.AppendMenuW(menu, 0, 2, "Open page")
    point = Point()
    user32.GetCursorPos(ctypes.byref(point))
    user32.SetForegroundWindow(hwnd)
    choice = user32.TrackPopupMenu(menu, 0x0100 | 0x0080, point.x, point.y, 0, hwnd, None)
    user32.PostMessageW(hwnd, 0, 0, 0)
    user32.DestroyMenu(menu)
    if choice == 1:
        show()
    elif choice == 2:
        refresh()


def _icon_file():
    """The square app icon, beside this file or inside the packaged program."""
    from pathlib import Path

    candidates = []
    bundled = getattr(sys, "_MEIPASS", "")
    names = ("trakori-mac.png", "trakori.icns", "trakori.ico") if sys.platform == "darwin" else ("trakori.ico",)
    roots = []
    if bundled:
        roots.append(Path(bundled) / "trakori" / "static")
    roots.append(Path(__file__).resolve().parent / "static")
    for folder in roots:
        for name in names:
            candidates.append(folder / name)
    for path in candidates:
        if path.is_file():
            return path
    return None


def _mac_stay_with_app() -> None:
    """The office window is started by TraKoRi.app. Python must not add a second Dock icon."""
    if sys.platform != "darwin" or os.environ.get("TRAKORI_FROM_APP") != "1":
        return
    try:
        import ctypes

        objc = ctypes.cdll.LoadLibrary("/usr/lib/libobjc.A.dylib")
        objc.objc_getClass.restype = ctypes.c_void_p
        objc.objc_getClass.argtypes = [ctypes.c_char_p]
        objc.sel_registerName.restype = ctypes.c_void_p
        objc.sel_registerName.argtypes = [ctypes.c_char_p]
        send = objc.objc_msgSend
        send.restype = ctypes.c_void_p
        send.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        app = send(objc.objc_getClass(b"NSApplication"), objc.sel_registerName(b"sharedApplication"))
        send.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_long]
        send.restype = ctypes.c_bool
        send(app, objc.sel_registerName(b"setActivationPolicy:"), 1)
    except Exception:
        log.exception("The TraKoRi window could not stay with the TraKoRi app")


def _set_mac_dock_icon(path) -> None:  # noqa: ANN001
    """The Dock shows Python unless this process sets the TraKoRi icon."""
    if sys.platform != "darwin" or path is None:
        return
    try:
        import ctypes

        objc = ctypes.cdll.LoadLibrary("/usr/lib/libobjc.A.dylib")
        objc.objc_getClass.restype = ctypes.c_void_p
        objc.objc_getClass.argtypes = [ctypes.c_char_p]
        objc.sel_registerName.restype = ctypes.c_void_p
        objc.sel_registerName.argtypes = [ctypes.c_char_p]

        send = objc.objc_msgSend
        send.restype = ctypes.c_void_p
        send.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_char_p]
        ns_string = send(
            objc.objc_getClass(b"NSString"),
            objc.sel_registerName(b"stringWithUTF8String:"),
            str(path).encode("utf-8"),
        )
        send.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        allocated = send(objc.objc_getClass(b"NSImage"), objc.sel_registerName(b"alloc"))
        send.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        image = send(allocated, objc.sel_registerName(b"initWithContentsOfFile:"), ns_string)
        if not image:
            return
        send.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        app = send(objc.objc_getClass(b"NSApplication"), objc.sel_registerName(b"sharedApplication"))
        send.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        send.restype = None
        send(app, objc.sel_registerName(b"setApplicationIconImage:"), image)
    except Exception:
        log.exception("The TraKoRi Dock icon could not be set")


def _use_window_icon(root) -> None:  # noqa: ANN001
    """Replace the Tk feather on the agent window and its taskbar button."""
    path = _icon_file()
    if path is None:
        return
    if sys.platform == "darwin":
        try:
            import tkinter as tk

            if path.suffix.lower() == ".png":
                photo = tk.PhotoImage(file=str(path))
                root.iconphoto(True, photo)
                root._trakori_icon = photo
            _set_mac_dock_icon(path)
        except Exception:
            log.exception("The agent window could not use the TraKoRi icon")
        return
    try:
        root.iconbitmap(default=str(path))
        root.iconbitmap(str(path))
    except Exception:
        log.exception("The agent window could not use the TraKoRi icon")


def _make_icon():
    loaded = _load_icon_file()
    if loaded:
        return loaded
    return _draw_icon()


def _load_icon_file():
    path = _icon_file()
    if path is None or sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.LoadImageW.argtypes = [
        wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
        ctypes.c_int, ctypes.c_int, wintypes.UINT,
    ]
    user32.LoadImageW.restype = wintypes.HANDLE
    user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    user32.GetSystemMetrics.restype = ctypes.c_int
    size = user32.GetSystemMetrics(49) or 16
    handle = user32.LoadImageW(None, str(path), 1, size, size, 0x00000010)
    return handle or None


def _draw_icon():
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

    class Header(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD),
            ("biWidth", wintypes.LONG),
            ("biHeight", wintypes.LONG),
            ("biPlanes", wintypes.WORD),
            ("biBitCount", wintypes.WORD),
            ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD),
            ("biXPelsPerMeter", wintypes.LONG),
            ("biYPelsPerMeter", wintypes.LONG),
            ("biClrUsed", wintypes.DWORD),
            ("biClrImportant", wintypes.DWORD),
        ]

    class IconInfo(ctypes.Structure):
        _fields_ = [
            ("fIcon", wintypes.BOOL),
            ("xHotspot", wintypes.DWORD),
            ("yHotspot", wintypes.DWORD),
            ("hbmMask", wintypes.HBITMAP),
            ("hbmColor", wintypes.HBITMAP),
        ]

    header = Header()
    header.biSize = ctypes.sizeof(Header)
    header.biWidth = 16
    header.biHeight = -16
    header.biPlanes = 1
    header.biBitCount = 32
    bits = ctypes.c_void_p()
    screen = user32.GetDC(None)
    color = gdi32.CreateDIBSection(screen, ctypes.byref(header), 0, ctypes.byref(bits), None, 0)
    if not color or not bits:
        user32.ReleaseDC(None, screen)
        return user32.LoadIconW(None, 32512)
    pixels = (ctypes.c_uint32 * 256).from_address(bits.value)
    olive = 0xFF3D5A2C
    paper = 0xFFF8FDF8
    for y in range(16):
        for x in range(16):
            edge = x < 1 or y < 1 or x > 14 or y > 14
            pixels[y * 16 + x] = paper if edge else olive
    mask = gdi32.CreateBitmap(16, 16, 1, 1, None)
    memory = gdi32.CreateCompatibleDC(screen)
    previous = gdi32.SelectObject(memory, mask)
    gdi32.PatBlt(memory, 0, 0, 16, 16, 0x00000042)
    gdi32.SelectObject(memory, previous)
    gdi32.DeleteDC(memory)
    info = IconInfo(True, 0, 0, mask, color)
    icon = user32.CreateIconIndirect(ctypes.byref(info))
    user32.ReleaseDC(None, screen)
    gdi32.DeleteObject(color)
    gdi32.DeleteObject(mask)
    return icon or user32.LoadIconW(None, 32512)


def _restore_tray_icon() -> None:
    """A click in the hidden icons can drop the icon. Put it back."""
    packed = _tray_icon
    if not packed or sys.platform != "win32":
        return
    import ctypes

    shell32, data, _icon = packed
    if shell32.Shell_NotifyIconW(0, ctypes.byref(data)):
        return
    shell32.Shell_NotifyIconW(1, ctypes.byref(data))


def _remove_tray() -> None:
    global _tray_icon, _tray_ready
    packed = _tray_icon
    _tray_icon = None
    _tray_ready = False
    if not packed:
        return
    shell32, data, icon = packed
    import ctypes
    shell32.Shell_NotifyIconW(2, ctypes.byref(data))
    if icon:
        ctypes.WinDLL("user32").DestroyIcon(icon)
