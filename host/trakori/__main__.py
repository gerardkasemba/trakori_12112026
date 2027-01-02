"""Run the designated host:  python -m trakori"""
from __future__ import annotations

import logging
import os
import sys
import threading
from pathlib import Path

from .config import port, show_window


def _url() -> str:
    """The admin page on this PC. Other computers use TraKoRi-Connect."""
    return f"http://127.0.0.1:{port()}"


def _ensure_stdio() -> None:
    """A desktop click has no console. Uvicorn asks stdout whether it is a terminal."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    sink = open(os.devnull, "w", encoding="utf-8")
    if sys.stdout is None:
        sys.stdout = sink
    if sys.stderr is None:
        sys.stderr = sink


def _log_file() -> Path | None:
    from .config import data_dir
    candidates = [data_dir() / "logs" / "host.log"]
    local = os.environ.get("LOCALAPPDATA")
    if local:
        candidates.append(Path(local) / "TraKoRi" / "logs" / "host.log")
    for path in candidates:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8"):
                pass
        except OSError:
            continue
        return path
    return None


def _configure_logging() -> None:
    handlers: list[logging.Handler] = []
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler())
    if getattr(sys, "frozen", False):
        log_file = _log_file()
        if log_file is not None:
            try:
                handlers.append(logging.FileHandler(log_file, encoding="utf-8"))
            except OSError:
                pass
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        handlers=handlers or None)


def launch_kind(argv: list[str] | None = None, *, frozen: bool | None = None) -> str:
    """How this process should run. The installed program does not start a second host."""
    args = list(sys.argv if argv is None else argv)
    if "--list-accounts" in args:
        return "accounts"
    if "--share-scans" in args:
        return "scans"
    if "--service" in args:
        return "service"
    if "--tray" in args:
        return "tray"
    if "--window" in args:
        return "window"
    if "--field" in args:
        return "field"
    is_frozen = getattr(sys, "frozen", False) if frozen is None else frozen
    if is_frozen:
        return "open"
    return "server"


def _field_data_dir() -> None:
    """Keep Field Tool files apart from an office host on the same computer."""
    if os.environ.get("TRAKORI_DATA_DIR"):
        return
    if sys.platform == "win32":
        root = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "TraKoRi Field"
    elif sys.platform == "darwin":
        root = Path.home() / "Library" / "Application Support" / "TraKoRi Field"
    else:
        root = Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local" / "share"))) / "trakori-field"
    os.environ["TRAKORI_DATA_DIR"] = str(root)


def _start_field_seen() -> None:
    """Keep reporting while the Field Tool is open. A missed report waits for the next try."""
    def loop() -> None:
        import time
        from . import appseen
        while True:
            try:
                appseen.report("field")
            except Exception:
                logging.getLogger("trakori").info("Field Tool running report was not sent")
            time.sleep(300)

    threading.Thread(target=loop, daemon=True).start()


def _run_field() -> None:
    import webbrowser

    import uvicorn

    from .fieldweb import create_app, field_port

    _field_data_dir()
    os.environ["TRAKORI_FIELD_THIN"] = "1"
    _configure_logging()
    port = field_port()
    url = f"http://127.0.0.1:{port}/"
    if port != 8080:
        logging.getLogger("trakori").info("Port 8080 is already in use. The Field Tool is opening on %s", url)
    app = create_app()
    _start_field_seen()
    if not show_window():
        uvicorn.run(app, host="127.0.0.1", port=port, log_level="info")
        return
    server = threading.Thread(
        target=lambda: uvicorn.run(app, host="127.0.0.1", port=port, log_level="info"),
        daemon=True,
    )
    server.start()
    if not _wait_for_page(port, server):
        raise RuntimeError(f"The Field Tool page did not start on {url}")
    try:
        webbrowser.open(url)
    except Exception:
        logging.getLogger("trakori").info("Open %s in a browser.", url)
    if sys.platform == "darwin":
        try:
            from .window import field_window

            field_window(url)
            return
        except Exception:
            # The page is the tool. Keep it running when the small window cannot open.
            logging.getLogger("trakori").exception("The Field Tool window could not open.")
            _record_field_error()
    server.join()


def _wait_for_page(port: int, server: threading.Thread, seconds: float = 45) -> bool:
    """A first open on a Mac can be slow. Open the browser once the page can answer."""
    import socket
    import time

    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                return True
        except OSError:
            if not server.is_alive():
                return False
            time.sleep(0.1)
    return False


def _record_field_error() -> None:
    import traceback

    path = Path.home() / "Library" / "Logs" / "trakori-field-error.txt"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(traceback.format_exc(), encoding="utf-8")
    except OSError:
        logging.getLogger("trakori").info("The Field Tool error file could not be saved.")


def main() -> None:
    kind = launch_kind()
    if kind == "accounts":
        from .computers import report_accounts
        slot = sys.argv.index("--list-accounts")
        server = sys.argv[slot + 1] if slot + 1 < len(sys.argv) else ""
        raise SystemExit(report_accounts(server))
    _ensure_stdio()
    if kind == "scans":
        from .shareonce import main as share_main
        raise SystemExit(share_main())
    if kind == "service":
        from .winservice import run
        raise SystemExit(run())
    if kind == "field":
        _run_field()
        return
    _configure_logging()
    from .window import agent_window, claim_agent, reveal_running_agent
    if kind == "window":
        from .window import agent_window
        try:
            agent_window(_url())
        except Exception:
            logging.getLogger("trakori").exception("The TraKoRi window could not open.")
            if sys.platform == "darwin":
                import subprocess
                import webbrowser

                webbrowser.open(_url())
                subprocess.run(
                    [
                        "osascript", "-e",
                        'display dialog "TraKoRi is running. Open http://localhost:8080 in a browser." buttons {"OK"} with title "TraKoRi"',
                    ],
                    check=False,
                )
            else:
                raise
        return
    if kind in ("tray", "open"):
        if not claim_agent():
            reveal_running_agent()
            return
        agent_window(_url(), tray=True, start_hidden=kind == "tray")
        return
    import uvicorn
    from .web import create_app
    app = create_app()
    url = _url()
    if not show_window():
        uvicorn.run(app, host="0.0.0.0", port=port(), log_level="info")
        return
    server = threading.Thread(
        target=lambda: uvicorn.run(app, host="0.0.0.0", port=port(), log_level="info"),
        daemon=True,
    )
    server.start()
    try:
        agent_window(url)
    except Exception:
        logging.getLogger("trakori").exception("The agent window could not open. The agent keeps running in the background.")
        server.join()


if __name__ == "__main__":
    main()
