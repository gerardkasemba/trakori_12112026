"""
Receives jobs from Windows manufacturer drivers and hands them to CUPS unchanged.

Each full-feature printer listens on its own TCP port (9101 and up). The computer's
driver sends the finished print language there. CUPS then forwards those bytes to the copier.
"""
from __future__ import annotations

import logging
import select
import socket
import tempfile
import threading
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .hub import Hub

log = logging.getLogger("printhub.raw")

MAX_JOB = 100 * 1024 * 1024


class RawIngress(threading.Thread):
    def __init__(self, hub: Hub):
        super().__init__(daemon=True, name="printhub-raw")
        self.hub = hub
        self._lock = threading.Lock()
        self._wanted: dict[int, str] = {}
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._listening = False

    def sync(self, printers: list[dict]) -> None:
        wanted: dict[int, str] = {}
        for p in printers:
            if (p.get("client_mode") or "simple") == "full" and p.get("listen_port"):
                wanted[int(p["listen_port"])] = p["queue"]
        with self._lock:
            self._wanted = wanted
            start = bool(wanted) and not self._listening
            if start:
                self._listening = True
        if start:
            self.start()
        self._wake.set()

    def run(self) -> None:
        sockets: dict[int, socket.socket] = {}
        try:
            while not self._stop.is_set():
                with self._lock:
                    wanted = dict(self._wanted)
                for port, sock in list(sockets.items()):
                    if port not in wanted:
                        sock.close()
                        del sockets[port]
                for port in wanted:
                    if port not in sockets:
                        bound = self._bind(port)
                        if bound:
                            sockets[port] = bound
                if not sockets:
                    self._wake.wait(2.0)
                    self._wake.clear()
                    continue
                try:
                    readable, _, _ = select.select(list(sockets.values()), [], [], 1.0)
                except (OSError, ValueError):
                    continue
                by_sock = {sock: port for port, sock in sockets.items()}
                for sock in readable:
                    port = by_sock.get(sock)
                    queue = wanted.get(port) if port is not None else None
                    try:
                        conn, _addr = sock.accept()
                    except OSError:
                        continue
                    if queue:
                        threading.Thread(target=self._job, args=(conn, queue), daemon=True).start()
                    else:
                        conn.close()
        finally:
            for sock in sockets.values():
                sock.close()

    def _bind(self, port: int) -> socket.socket | None:
        host = "127.0.0.1" if self.hub.config.simulate else self.hub.config.host
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((host, port))
            sock.listen(8)
            sock.setblocking(False)
        except OSError as e:
            log.warning("full-feature port %s is not available: %s", port, e)
            sock.close()
            return None
        log.info("accepting manufacturer-driver jobs on %s:%s", host, port)
        return sock

    def _job(self, conn: socket.socket, queue: str) -> None:
        try:
            if self.hub.db.get_setting("disk_hold") == "1":
                return
            conn.settimeout(60)
            data = bytearray()
            while len(data) < MAX_JOB:
                try:
                    chunk = conn.recv(65536)
                except socket.timeout:
                    break
                if not chunk:
                    break
                data += chunk
            if not data:
                return
            if len(data) >= MAX_JOB:
                log.warning("dropped an oversized job for %s", queue)
                return
            with tempfile.NamedTemporaryFile(suffix=".bin", delete=False) as handle:
                handle.write(data)
                path = handle.name
            try:
                self.hub.cups.print_raw(queue, path, "TrakoRi passthrough")
            finally:
                Path(path).unlink(missing_ok=True)
        except Exception:
            log.exception("passthrough job failed for %s", queue)
        finally:
            conn.close()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
