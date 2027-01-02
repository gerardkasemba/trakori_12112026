"""Field Tool sign-in by email, and the warning after a license is revoked."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

LAPTOP = "TF-7K3M-9Q2W-ABCD-EFGH"
NEW = "TF-7K3M-9Q2W-ABCD-EFGJ"
REVOKED = {"state": "revoked", "email": "pat@example.com", "revoked_at": "2027-01-02T15:00:00Z", "reason": "Laptop lost or stolen"}


class _Site(BaseHTTPRequestHandler):
    """A stand-in for the TraKoRi website."""
    revoked: set[str] = set()

    def log_message(self, format, *args):  # noqa: A002
        return

    def do_POST(self):  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        key = (self.headers.get("Authorization") or "").removeprefix("Bearer ")
        if self.path == "/api/field/signin":
            self._answer(200, {"status": "ok", "message": "A code is on its way."})
        elif self.path == "/api/field/signin/code":
            if body.get("code") != "123456":
                self._answer(403, {"status": "bad_request", "message": "That code did not work."})
            else:
                found = REVOKED if LAPTOP in self.revoked else {"state": "ok", "email": body["email"]}
                self._answer(200, {"status": "ok", "key": LAPTOP, "license": found})
        elif key in self.revoked:
            self._answer(403, {"status": "revoked", "message": "This Field Tool license was revoked.", "license": REVOKED})
        elif key not in (LAPTOP, NEW):
            self._answer(403, {"status": "refused", "message": "That Field Tool key was not accepted."})
        else:
            self._answer(200, {"status": "ok", "email": "pat@example.com"})

    def _answer(self, status: int, payload: dict) -> None:
        raw = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class FieldLicenseTests(unittest.TestCase):
    def setUp(self):
        from fastapi.testclient import TestClient
        from trakori import field, fieldweb

        _Site.revoked = set()
        self.site = ThreadingHTTPServer(("127.0.0.1", 0), _Site)
        threading.Thread(target=self.site.serve_forever, daemon=True).start()
        self.addCleanup(self.site.server_close)
        self.addCleanup(self.site.shutdown)
        for patcher in (
            patch.dict(os.environ, {
                "TRAKORI_DATA_DIR": tempfile.mkdtemp(prefix="trakori-license-"),
                "TRAKORI_FIELD_THIN": "1",
                "TRAKORI_CLOUD_URL": f"http://127.0.0.1:{self.site.server_address[1]}",
            }),
            patch.object(field, "simulate", return_value=False),
            patch.object(field, "find_copiers", return_value=[]),
            patch.object(fieldweb, "field_notices", return_value=[]),
            patch.object(fieldweb, "_AGREED", True),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.web = TestClient(fieldweb.create_app())

    def sign_in(self, code: str = "123456"):
        return self.web.post("/api/signin/code", data={"email": "pat@example.com", "code": code})

    def test_a_technician_signs_in_with_an_email_and_a_code(self):
        self.assertTrue(self.web.get("/api/state").json()["needs_key"])
        self.assertEqual(self.web.post("/api/find").status_code, 403)
        sent = self.web.post("/api/signin", data={"email": "pat@example.com"})
        self.assertEqual(sent.json()["message"], "A code is on its way.")
        self.assertEqual(self.sign_in("000000").status_code, 400)
        self.assertTrue(self.web.get("/api/state").json()["needs_key"])
        self.assertEqual(self.sign_in().json()["license"]["state"], "ok")
        state = self.web.get("/api/state").json()
        self.assertFalse(state["needs_key"])
        self.assertEqual(state["license"]["email"], "pat@example.com")
        self.assertEqual(self.web.post("/api/find").status_code, 200)

    def test_a_revoked_license_warns_and_a_new_key_restores_it(self):
        self.sign_in()
        _Site.revoked = {LAPTOP}
        found = self.web.get("/api/license?refresh=1").json()["license"]
        self.assertEqual(found, REVOKED)
        # The dashboard still opens. Anything that reaches a copier is closed.
        self.assertFalse(self.web.get("/api/state").json()["needs_key"])
        for path in ("/api/find", "/api/connect", "/api/push", "/api/book/pull", "/api/book/push", "/api/smtp/pull",
                     "/api/smtp/push", "/api/smtp/test", "/api/closed/push", "/api/closed/check", "/api/closed/test"):
            answer = self.web.post(path)
            self.assertEqual(answer.status_code, 403, path)
            self.assertIn("new key", answer.json()["message"], path)
        self.assertEqual(self.web.get("/api/contacts.csv").status_code, 200)
        self.assertEqual(self.web.post("/api/contacts", data={"name": "Ana", "email": "ana@example.com"}).status_code, 200)
        # A revoked key does not replace anything. A new one does.
        self.assertEqual(self.web.post("/api/key", data={"key": LAPTOP}).status_code, 400)
        self.assertEqual(self.web.post("/api/key", data={"key": NEW}).json()["license"]["state"], "ok")
        self.assertEqual(self.web.post("/api/find").status_code, 200)

    def test_a_copier_job_is_enough_to_notice_a_revoked_license(self):
        from trakori import field, fieldlink

        self.sign_in()
        _Site.revoked = {LAPTOP}
        with self.assertRaises(field.FieldError):
            fieldlink.run("pull", {}, "10.2.10.20")
        self.assertEqual(self.web.get("/api/license").json()["license"]["state"], "revoked")

    def test_the_last_answer_stays_without_internet(self):
        self.sign_in()
        with patch.dict(os.environ, {"TRAKORI_CLOUD_URL": "http://127.0.0.1:1"}):
            self.assertEqual(self.web.get("/api/license?refresh=1").json()["license"]["state"], "ok")
            self.assertEqual(self.web.post("/api/find").status_code, 200)

    def test_a_revoked_email_still_opens_the_dashboard_with_the_warning(self):
        _Site.revoked = {LAPTOP}
        self.assertEqual(self.sign_in().json()["license"]["reason"], "Laptop lost or stolen")
        self.assertFalse(self.web.get("/api/state").json()["needs_key"])


if __name__ == "__main__":
    unittest.main()
