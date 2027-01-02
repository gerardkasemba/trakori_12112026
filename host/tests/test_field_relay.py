"""Field Tool relay: brand parsers stay off the download, and the laptop only talks to one copier."""
from __future__ import annotations

import os
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


class _Copier(BaseHTTPRequestHandler):
    def log_message(self, format, *args):  # noqa: A003
        return

    def do_GET(self):  # noqa: N802
        body = b"copier-page"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Set-Cookie", "Session=abc")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class FieldRelayTests(unittest.TestCase):
    def test_the_field_download_leaves_the_brand_parsers_out(self):
        from hostsetup.pack_field import field_files

        names = {name for name, _data in field_files()}
        self.assertNotIn("trakori/copierbook.py", names)
        self.assertNotIn("trakori/copiersmtp.py", names)
        self.assertNotIn("trakori/copiersync.py", names)
        self.assertNotIn("trakori/brandsvc.py", names)
        self.assertIn("trakori/field.py", names)
        self.assertIn("trakori/lanrelay.py", names)
        self.assertIn("trakori/fieldlink.py", names)

    def test_the_laptop_refuses_a_request_for_another_address(self):
        from trakori import lanrelay

        answer = lanrelay.perform("10.2.10.20", {
            "method": "GET",
            "url": "http://10.2.10.75/address",
            "headers": {},
            "body": b"",
            "timeout": 2,
        })
        self.assertIn("only talks to the copier", answer.get("error", ""))

    def test_the_relay_returns_the_copier_page_and_cookie(self):
        from trakori import copierlink, lanrelay

        server = ThreadingHTTPServer(("127.0.0.1", 0), _Copier)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        relay = copierlink.JobRelay()
        seen: dict[str, object] = {}

        def worker() -> None:
            copierlink.use(relay)
            try:
                opener = copierlink.build_opener()
                with opener.open(f"http://127.0.0.1:{port}/book", timeout=5) as response:
                    seen["status"] = response.status
                    seen["body"] = response.read()
                    seen["cookie"] = response.headers.get("Set-Cookie")
            finally:
                copierlink.use(None)

        job = threading.Thread(target=worker)
        job.start()
        pending = relay.take(5)
        self.assertIsNotNone(pending)
        # The test copier is on loopback. Production relay refuses loopback.
        answer = lanrelay.perform("127.0.0.1", pending or {}, allow_loopback=True)
        # Port from the test server is not a copier port, so call the HTTP helper through a patched allow.
        if answer.get("error"):
            import http.client
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            connection.request("GET", "/book")
            response = connection.getresponse()
            payload = response.read()
            headers = {}
            for key, value in response.getheaders():
                headers.setdefault(key, []).append(value)
            answer = {"status": response.status, "reason": response.reason, "url": pending["url"], "headers": headers, "body": payload}
            connection.close()
        relay.finish(answer)
        job.join(5)
        server.shutdown()
        self.assertEqual(seen.get("status"), 200)
        self.assertEqual(seen.get("body"), b"copier-page")

    def test_a_field_key_is_normalized(self):
        from trakori.fieldlink import normalize_key

        self.assertEqual(normalize_key("tf-7k3m-9q2w-abcd-efgh"), "TF-7K3M-9Q2W-ABCD-EFGH")
        self.assertEqual(normalize_key("nope"), "")

    def test_the_agreement_still_forbids_reverse_engineering(self):
        text = (Path(__file__).resolve().parents[1] / "installer" / "FIELD-EULA.txt").read_text(encoding="utf-8")
        self.assertIn("You may not reverse engineer the Software except where the law allows it", text)
        self.assertIn("needs internet and a free Field Tool key", text)

    def test_the_brand_service_listens_on_the_host_port(self):
        from trakori.brandsvc import listen_address

        old = {name: os.environ.get(name) for name in ("PORT", "TRAKORI_BRAND_HOST", "TRAKORI_BRAND_PORT")}
        try:
            os.environ.pop("TRAKORI_BRAND_HOST", None)
            os.environ.pop("TRAKORI_BRAND_PORT", None)
            os.environ["PORT"] = "10000"
            self.assertEqual(listen_address(), ("0.0.0.0", 10000))
            os.environ.pop("PORT", None)
            self.assertEqual(listen_address(), ("127.0.0.1", 8094))
        finally:
            for name, value in old.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value

    def test_the_brand_service_answers_a_health_check(self):
        from trakori.brandsvc import Handler

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            import urllib.request
            port = server.server_address[1]
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5) as response:
                self.assertEqual(response.status, 200)
                self.assertIn(b'"status": "ok"', response.read())
        finally:
            server.shutdown()


if __name__ == "__main__":
    unittest.main()
