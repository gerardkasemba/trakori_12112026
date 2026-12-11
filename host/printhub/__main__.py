"""Run TrakoRi:  python3 -m printhub"""
from __future__ import annotations

import logging
import os
import signal
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import tls
from .config import Config
from .cups import wait_for_cups
from .hub import Hub
from .monitor import Monitor
from .web import create_app


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        stream=sys.stdout)
    log = logging.getLogger("printhub")
    config = Config()
    if not config.simulate and not wait_for_cups(60):
        log.error("CUPS is not running. Start it with: sudo systemctl start cups")
        sys.exit(1)
    # A real hub encrypts the technician page unless PRINTHUB_TLS was set explicitly.
    cert = None
    if config.tls or (not config.simulate and "PRINTHUB_TLS" not in os.environ and tls.openssl_available()):
        cert = tls.ensure_certificate(config)
    config.tls = cert is not None
    hub = Hub(config)
    monitor = Monitor(hub)
    monitor.start()
    app = create_app(hub)

    def shutdown(*_: object) -> None:
        monitor.stop()
        hub.ingress.stop()
        hub.announcer.close()
        sys.exit(0)

    signal.signal(signal.SIGTERM, shutdown)
    if cert:
        _serve_https(app, config, cert, log)
    else:
        log.info("TrakoRi %s listening on http://%s:%s (simulate=%s)", hub.hub_status()["version"],
                 config.host, config.port, config.simulate)
        _serve_http(app, config, log)


def _serve_http(app, config: Config, log: logging.Logger) -> None:
    try:
        from waitress import serve
        serve(app, host=config.host, port=config.port, threads=8, ident="TrakoRi")
    except ImportError:
        log.warning("waitress not installed; using Flask's development server")
        app.run(host=config.host, port=config.port, threaded=True)


def _serve_https(app, config: Config, cert: tuple, log: logging.Logger) -> None:
    from werkzeug.serving import make_server
    if config.https_port != config.port:
        threading.Thread(target=_redirect_http, args=(config.host, config.port, config.https_port),
                         daemon=True, name="printhub-http-redirect").start()
    log.info("TrakoRi technician page on https://%s:%s (printing stays on port 631)", config.host, config.https_port)
    server = make_server(config.host, config.https_port, app, threaded=True,
                         ssl_context=(str(cert[0]), str(cert[1])))
    server.serve_forever()


def _redirect_http(host: str, port: int, https_port: int) -> None:
    class Handler(BaseHTTPRequestHandler):
        def _go(self) -> None:
            name = (self.headers.get("Host") or "trakori.local").split(":")[0]
            suffix = "" if https_port == 443 else f":{https_port}"
            self.send_response(308)
            self.send_header("Location", f"https://{name}{suffix}{self.path}")
            self.send_header("Content-Length", "0")
            self.end_headers()

        do_GET = do_POST = do_HEAD = _go

        def log_message(self, fmt: str, *args: object) -> None:
            return

    try:
        ThreadingHTTPServer((host, port), Handler).serve_forever()
    except OSError as e:
        logging.getLogger("printhub").warning("could not redirect port %s to HTTPS: %s", port, e)


if __name__ == "__main__":
    main()
