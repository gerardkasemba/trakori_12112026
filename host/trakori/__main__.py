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
    is_frozen = getattr(sys, "frozen", False) if frozen is None else frozen
    if is_frozen:
        return "open"
    return "server"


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
    _configure_logging()
    from .window import agent_window, claim_agent, reveal_running_agent
    if kind == "window":
        from .window import agent_window
        agent_window(_url())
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
