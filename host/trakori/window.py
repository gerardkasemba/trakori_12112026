"""The host agent window and the taskbar-corner icon.

The Windows service does the printing. This window only opens the page.
Closing it does not stop the service.
"""
from __future__ import annotations

import logging
import sys
import webbrowser

log = logging.getLogger("trakori.window")

_tray_icon = None
_tray_ready = False
_agent_mutex = None
_SHOW_AGENT = "TraKoRi.ShowAgent"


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


def agent_window(url: str, *, tray: bool = False, start_hidden: bool = False, run: bool = True):  # noqa: ANN201
    """Show the agent. Closing the window leaves the icon by the clock. It does not stop the service."""
    import tkinter as tk

    root = tk.Tk()
    root.title("TraKoRi agent")
    _use_window_icon(root)
    if start_hidden:
        root.withdraw()
    root.geometry("460x380")
    root.resizable(False, False)
    root.configure(bg="white")
    address = tk.StringVar(value=url)

    def current_url() -> str:
        from printhub.netinfo import local_ip
        from .config import port
        return f"http://{local_ip() or '127.0.0.1'}:{port()}"

    def open_site() -> None:
        webbrowser.open(address.get())

    def refresh() -> None:
        address.set(current_url())
        open_site()

    def show() -> None:
        root.deiconify()
        root.lift()
        try:
            root.attributes("-topmost", True)
            root.focus_force()
            root.after(200, lambda: root.attributes("-topmost", False))
        except tk.TclError:
            pass

    def hide() -> None:
        if _tray_ready:
            root.withdraw()
            return
        stop()

    def stop() -> None:
        _remove_tray()
        root.quit()

    tk.Label(root, text="TraKoRi host agent", bg="white", fg="#16233F",
             font=("Segoe UI", 16, "bold")).pack(pady=(28, 6))
    tk.Label(root, text="This office PC only. Employees do not install it.", bg="white", fg="#586374",
             font=("Segoe UI", 10)).pack()
    tk.Label(root, textvariable=address, bg="white", fg="#16233F", font=("Segoe UI", 13)).pack(pady=16)
    row = tk.Frame(root, bg="white")
    row.pack()
    tk.Button(row, text="Open", command=open_site, bg="#556B2F", fg="white",
              activebackground="#3E4F22", activeforeground="white", relief="flat",
              padx=14, pady=6, font=("Segoe UI", 10)).pack(side="left", padx=4)
    tk.Button(row, text="Refresh", command=refresh, bg="#556B2F", fg="white",
              activebackground="#3E4F22", activeforeground="white", relief="flat",
              padx=14, pady=6, font=("Segoe UI", 10)).pack(side="left", padx=4)
    tk.Button(row, text="Close", command=hide, bg="#E7E1D6", fg="#16233F",
              activebackground="#D9D1C3", activeforeground="#16233F", relief="flat",
              padx=14, pady=6, font=("Segoe UI", 10)).pack(side="left", padx=4)
    tk.Label(root, text="The screen can turn off. This PC will not go to sleep on its own.",
             bg="white", fg="#586374", font=("Segoe UI", 10)).pack(pady=(18, 0))
    tk.Label(root, text="Closing the lid leaves TraKoRi running.",
             bg="white", fg="#586374", font=("Segoe UI", 10)).pack()
    tk.Label(root, text="Shutting the computer off, or choosing Sleep, stops TraKoRi.",
             bg="white", fg="#586374", font=("Segoe UI", 10)).pack()
    tk.Label(root, text="Closing this window leaves TraKoRi by the clock. It does not stop printing.",
             bg="white", fg="#586374", font=("Segoe UI", 9), wraplength=420).pack(pady=(12, 0))
    root.protocol("WM_DELETE_WINDOW", hide)
    if sys.platform == "win32":
        try:
            _install_tray(root, show, refresh)
        except (OSError, AttributeError):
            log.exception("The taskbar icon could not be added")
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
    message = 0x8001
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
    data.hWnd = hwnd
    data.uID = 1
    data.uFlags = 0x1 | 0x2 | 0x4
    data.uCallbackMessage = message
    data.hIcon = icon
    data.szTip = "TraKoRi. Click to open."
    if not shell32.Shell_NotifyIconW(0, ctypes.byref(data)):
        raise OSError("Windows did not add the TraKoRi taskbar icon")
    _tray_icon = (shell32, data, icon)

    prototype = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    previous = ctypes.c_void_p()

    def dispatch(window, msg, wparam, lparam):
        if msg == show_message:
            root.after(0, show)
            return 0
        if msg == message:
            if lparam in (0x0202, 0x0203):
                root.after(0, show)
            elif lparam == 0x0205:
                root.after(0, lambda: _popup(user32, window, show, refresh))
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


def _popup(user32, hwnd, show, refresh) -> None:  # noqa: ANN001
    import ctypes
    from ctypes import wintypes

    class Point(ctypes.Structure):
        _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

    menu = user32.CreatePopupMenu()
    user32.AppendMenuW(menu, 0, 1, "Open")
    user32.AppendMenuW(menu, 0, 2, "Refresh")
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
    if bundled:
        candidates.append(Path(bundled) / "trakori" / "static" / "trakori.ico")
    candidates.append(Path(__file__).resolve().parent / "static" / "trakori.ico")
    for path in candidates:
        if path.is_file():
            return path
    return None


def _use_window_icon(root) -> None:  # noqa: ANN001
    """Replace the Tk feather on the agent window and its taskbar button."""
    path = _icon_file()
    if path is None:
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
