"""Dealer connection: pairing, check-ins and disconnecting, with TraKoRi Cloud mocked."""
from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("TRAKORI_SIMULATE", "1")

from trakori import cloud  # noqa: E402
from trakori.db import DB  # noqa: E402


class FakeAnswer:
    def __init__(self, status: int, body: dict):
        self.status = status
        self._raw = json.dumps(body).encode()

    def read(self) -> bytes:
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def http_error(status: int, body: dict) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://x", status, "error", {}, io.BytesIO(json.dumps(body).encode()))


class CloudTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.db = DB(Path(self.folder.name) / "config.db")
        self.sent: list[tuple[str, dict, dict]] = []
        os.environ["TRAKORI_CLOUD_URL"] = "https://cloud.example.test"

    def tearDown(self):
        self.db.close()
        self.folder.cleanup()
        os.environ.pop("TRAKORI_CLOUD_URL", None)

    def answer(self, *replies):
        """Patch urlopen to record each request and answer in order."""
        queue = list(replies)

        def fake(request, timeout=None, context=None):
            self.sent.append((request.full_url, json.loads(request.data or b"{}"), dict(request.header_items())))
            reply = queue.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply

        return patch("trakori.cloud.urllib.request.urlopen", side_effect=fake)

    def pair(self):
        with self.answer(FakeAnswer(200, {
            "status": "ok", "token": "tkh_" + "a" * 43, "client_name": "Smith Dental",
            "dealer_name": "Acme Copiers", "check_in_seconds": 900,
        })):
            return cloud.pair(self.db, " tk-7q4m-2hxa-9pzc ")

    def test_health_report_does_not_need_a_dealer(self):
        checks = [{
            "family": "ricoh", "firmware": "1.14", "capability": "address_read",
            "result": "pass", "detail": "Address book read, 0 entries.", "device_ref": "a", "ran_at": 1,
        }]
        with self.answer(FakeAnswer(200, {"status": "ok"})):
            self.assertEqual(cloud.report_health(self.db, checks), "ok")
        url, body, headers = self.sent[0]
        self.assertTrue(url.endswith("/api/host/health"))
        self.assertEqual(len(body["pc_hash"]), 64)
        self.assertNotIn("Authorization", headers)
        self.assertEqual(body["checks"][0]["family"], "ricoh")

    def test_only_https_unless_this_pc(self):
        os.environ["TRAKORI_CLOUD_URL"] = "http://cloud.example.test"
        with self.assertRaises(cloud.CloudError):
            cloud.base_url()
        os.environ["TRAKORI_CLOUD_URL"] = "http://127.0.0.1:3000/"
        self.assertEqual(cloud.base_url(), "http://127.0.0.1:3000")

    def test_pairing_keeps_the_token_and_names(self):
        message = self.pair()
        self.assertIn("Acme Copiers", message)
        self.assertNotIn("replaced", message)
        url, body, _ = self.sent[0]
        self.assertEqual(url, "https://cloud.example.test/api/host/pair")
        self.assertEqual(body["code"], "tk-7q4m-2hxa-9pzc")
        self.assertIn("computer_name", body)
        state = cloud.state(self.db)
        self.assertTrue(state["connected"])
        self.assertEqual(state["dealer"], "Acme Copiers")
        self.assertEqual(state["client"], "Smith Dental")
        self.assertIn("cloud_token", __import__("trakori.db", fromlist=["SECRET_KEYS"]).SECRET_KEYS)

    def test_a_refused_code_keeps_this_pc_unpaired(self):
        with self.answer(http_error(400, {"status": "expired_code", "message": "That access code has expired."})):
            with self.assertRaises(cloud.CloudError) as caught:
                cloud.pair(self.db, "TK-0000-0000-0000")
        self.assertIn("expired", str(caught.exception))
        self.assertFalse(cloud.connected(self.db))

    def test_an_empty_code_is_not_sent(self):
        with self.assertRaises(cloud.CloudError):
            cloud.pair(self.db, "   ")
        self.assertEqual(self.sent, [])

    def test_check_in_sends_device_facts_only(self):
        self.pair()
        self.db.set_setting("smtp_password", "S3cret-smtp-value")
        self.db.set_setting("smtp_user", "alice@office.test")
        printer = {
            "id": "hp-e87740-cn123",
            "brand": "HP",
            "model": "E87740",
            "serial_number": "CN123",
            "ip_address": "10.0.0.40",
            "mac_address": "aa:bb:cc:dd:ee:ff",
            "shared_name": "Front Copier",
            "status": "Ready",
            "supplies": {"black_toner": 9, "cyan_toner": 4000, "_raw": 1},
            "monitor": json.dumps({
                "read_at": 1796900000,
                "meters": [{"label": "Total", "pages": 120000}],
                "alerts": [{"severity": "critical", "text": "Paper jam"}],
            }),
        }
        with self.answer(FakeAnswer(200, {"status": "ok", "copier_count": 1, "copier_limit": 2})):
            self.assertEqual(cloud.check_in(self.db, [printer]), "ok")
        url, body, headers = self.sent[-1]
        self.assertTrue(url.endswith("/api/host/check-in"))
        self.assertTrue(headers.get("Authorization", "").startswith("Bearer tkh_"))
        copier = body["copiers"][0]
        self.assertEqual(copier["local_id"], "hp-e87740-cn123")
        self.assertTrue(body["host"]["complete"])
        self.assertEqual(copier["supplies"], {"black_toner": 9, "cyan_toner": None})
        self.assertTrue(copier["needs_action"])
        text = json.dumps(body)
        for secret in ("S3cret-smtp-value", "tkh_" + "a" * 43, "alice@office.test"):
            self.assertNotIn(secret, text)
        self.assertEqual(
            set(copier),
            {"local_id", "serial_number", "brand", "model", "ip_address", "mac_address", "share_name", "status",
             "total_pages", "black_pages", "color_pages", "needs_action", "in_service", "lease_end", "supplies",
             "monitor", "prediction"},
        )
        self.assertEqual(cloud.state(self.db)["copier_limit"], 2)

    def test_a_revoked_pc_forgets_the_connection(self):
        self.pair()
        with self.answer(http_error(401, {"status": "revoked", "message": "The dealer connection was ended."})):
            self.assertEqual(cloud.check_in(self.db, []), "disconnected")
        self.assertFalse(cloud.connected(self.db))
        self.assertIn("ended", cloud.state(self.db)["last_error"])

    def test_a_paused_office_stays_connected(self):
        self.pair()
        with self.answer(http_error(403, {"status": "paused", "message": "Your dealer has paused copier monitoring for this office."})):
            self.assertEqual(cloud.check_in(self.db, []), "paused")
        self.assertTrue(cloud.connected(self.db))
        self.assertIn("paused", cloud.state(self.db)["last_error"])

    def test_a_replaced_office_is_named(self):
        with self.answer(FakeAnswer(200, {
            "status": "ok", "token": "tkh_" + "b" * 43, "client_name": "Smith Dental",
            "dealer_name": "Acme Copiers", "replaced_computer": "OLD-PC", "check_in_seconds": 900,
        })):
            message = cloud.pair(self.db, "TK-7Q4M-2HXA-9PZC")
        self.assertIn("OLD-PC", message)
        self.assertTrue(cloud.connected(self.db))

    def test_a_fast_repeat_stays_connected(self):
        self.pair()
        with self.answer(http_error(429, {"status": "rate_limited", "message": "This PC checked in a moment ago."})):
            self.assertEqual(cloud.check_in(self.db, []), "offline")
        self.assertTrue(cloud.connected(self.db))

    def test_offline_keeps_the_connection(self):
        self.pair()
        with self.answer(urllib.error.URLError("no route")):
            self.assertEqual(cloud.check_in(self.db, []), "offline")
        self.assertTrue(cloud.connected(self.db))
        self.assertIn("could not be reached", cloud.state(self.db)["last_error"])

    def test_disconnect_works_offline(self):
        self.pair()
        with self.answer(urllib.error.URLError("no route")):
            message = cloud.unpair(self.db)
        self.assertIn("Disconnected", message)
        self.assertFalse(cloud.connected(self.db))

    def test_check_in_spacing_has_limits(self):
        self.db.set_setting(cloud.EVERY, "5")
        self.assertEqual(cloud.every(self.db), 300)
        self.db.set_setting(cloud.EVERY, "999999")
        self.assertEqual(cloud.every(self.db), 6 * 3600)


class DealerPageTests(unittest.TestCase):
    def test_the_dealer_page_and_connect_form(self):
        from fastapi.testclient import TestClient
        from trakori.web import create_app

        with tempfile.TemporaryDirectory() as folder:
            with patch.dict(os.environ, {"TRAKORI_DATA_DIR": folder, "TRAKORI_SIMULATE": "1", "TRAKORI_CLOUD_URL": "https://cloud.example.test"}):
                client = TestClient(create_app())
                page = client.get("/settings/dealer")
                self.assertEqual(page.status_code, 200)
                self.assertIn("Connect to your dealer", page.text)
                with patch("trakori.cloud._request", return_value=(400, {"status": "unknown_code", "message": "That access code is not right."})):
                    answer = client.post("/settings/dealer/connect", data={"code": "TK-AAAA-BBBB-CCCC"}, follow_redirects=True)
                self.assertIn("That access code is not right.", answer.text)
                client.app.state.engine.db.close()


if __name__ == "__main__":
    unittest.main()
