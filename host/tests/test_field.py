"""Field Tool: password-free profiles, same-brand push, and the local pages."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


class FieldProfileTests(unittest.TestCase):
    def setUp(self):
        os.environ["TRAKORI_SIMULATE"] = "1"

    def test_a_saved_profile_keeps_the_book_and_drops_passwords(self):
        from trakori import field

        pulled = field.pull("10.2.10.20", "Canon", "admin", "admin-secret")
        raw = field.profile_bytes(pulled)
        saved = json.loads(raw.decode("utf-8"))
        text = raw.decode("utf-8")
        self.assertEqual(saved["schema"], 1)
        self.assertEqual(saved["source"]["brand"], "Canon")
        self.assertTrue(saved["contacts"])
        self.assertEqual(saved["smtp"]["server"], "smtp.example.com")
        self.assertNotIn("password", saved["smtp"])
        self.assertNotIn("must-not-be-saved", text)
        self.assertNotIn("admin-secret", text)
        self.assertNotIn("smb_password", text)
        folder = next(row["folder"] for row in saved["contacts"] if row.get("folder"))
        self.assertEqual(folder["host"], "10.2.10.10")
        self.assertNotIn("password", folder)

    def test_opening_a_file_strips_secrets_that_someone_added(self):
        from trakori import field

        dirty = {
            "schema": 1,
            "source": {"brand": "Ricoh", "model": "MP 5055", "serial": "ABC"},
            "contacts": [{
                "name": "Pat",
                "email": "pat@example.com",
                "folder": {"host": "10.0.0.8", "path": "scans", "username": "scan", "password": "folder-secret"},
                "smb_password": "folder-secret",
            }],
            "smtp": {
                "server": "smtp.example.com",
                "port": "587",
                "encryption": "STARTTLS",
                "auth": "On",
                "username": "scans@example.com",
                "from_address": "scans@example.com",
                "password": "smtp-secret",
            },
        }
        opened = field.load_profile(json.dumps(dirty))
        text = field.profile_bytes(opened).decode("utf-8")
        self.assertNotIn("smtp-secret", text)
        self.assertNotIn("folder-secret", text)
        self.assertEqual(opened["contacts"][0]["folder"]["username"], "scan")

    def test_a_newer_schema_asks_for_an_update(self):
        from trakori import field

        with self.assertRaises(field.FieldError) as raised:
            field.load_profile(json.dumps({"schema": 99, "contacts": [], "smtp": {}}))
        self.assertIn("newer Field Tool", str(raised.exception))

    def test_push_asks_for_the_smtp_password_the_file_cannot_carry(self):
        from trakori import field

        profile = field.pull("10.2.10.20", "Canon", "admin", "")
        with self.assertRaises(field.FieldError) as raised:
            field.push(profile, "10.2.10.21", "Canon", "admin", "", smtp_password="")
        self.assertIn("SMTP password", str(raised.exception))

    def test_same_brand_push_reads_back_in_simulate(self):
        from trakori import field

        profile = field.pull("10.2.10.20", "Canon", "admin", "")
        result = field.push(
            profile, "10.2.10.21", "Canon", "admin", "",
            smtp_password="smtp-secret", folder_password="folder-secret",
        )
        self.assertTrue(result["ok"])
        self.assertIn("read back", result["verify"])
        self.assertNotIn("smtp-secret", result["verify"])
        self.assertNotIn("folder-secret", result["verify"])

    def test_a_ricoh_profile_does_not_push_to_a_canon(self):
        from trakori import field

        profile = field.pull("10.2.10.75", "Ricoh", "admin", "")
        with self.assertRaises(field.FieldError) as raised:
            field.push(profile, "10.2.10.20", "Canon", "admin", "", smtp_password="smtp-secret")
        self.assertIn("same brand", str(raised.exception))

    def test_the_launch_flag_starts_the_field_tool(self):
        from trakori.__main__ import launch_kind

        self.assertEqual(launch_kind(["python", "-m", "trakori", "--field"], frozen=False), "field")
        self.assertEqual(launch_kind(["TraKoRiField.exe", "--field"], frozen=True), "field")

    def test_the_field_tool_uses_another_port_when_the_office_has_8080(self):
        from unittest.mock import patch
        from trakori.fieldweb import field_port

        previous = os.environ.pop("TRAKORI_FIELD_PORT", None)
        try:
            with patch("trakori.fieldweb._port_taken", side_effect=lambda port: port == 8080):
                self.assertEqual(field_port(), 8081)
            with patch("trakori.fieldweb._port_taken", return_value=False):
                self.assertEqual(field_port(), 8080)
            os.environ["TRAKORI_FIELD_PORT"] = "8092"
            self.assertEqual(field_port(), 8092)
        finally:
            if previous is None:
                os.environ.pop("TRAKORI_FIELD_PORT", None)
            else:
                os.environ["TRAKORI_FIELD_PORT"] = previous


class FieldPageTests(unittest.TestCase):
    def setUp(self):
        os.environ["TRAKORI_SIMULATE"] = "1"
        from fastapi.testclient import TestClient
        from trakori.fieldweb import create_app

        from trakori.fieldweb import reset_agreement

        self._folder = tempfile.TemporaryDirectory()
        self._previous_data = os.environ.get("TRAKORI_DATA_DIR")
        os.environ["TRAKORI_DATA_DIR"] = self._folder.name
        reset_agreement()
        self.client = TestClient(create_app())
        self.client.post("/api/clear")
        self.client.post("/api/agree")

    def tearDown(self):
        from trakori.fieldweb import close_db

        close_db()
        self._folder.cleanup()
        if self._previous_data is None:
            os.environ.pop("TRAKORI_DATA_DIR", None)
        else:
            os.environ["TRAKORI_DATA_DIR"] = self._previous_data

    def test_the_page_is_the_three_step_tool(self):
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn("Find copiers", page.text)
        self.assertIn("Address book", page.text)
        self.assertIn("Scan to email", page.text)
        self.assertIn("Save to file", page.text)
        self.assertIn("Name the file", page.text)
        self.assertIn("Push to another copier", page.text)
        self.assertIn("Pull address book", page.text)
        self.assertIn("running on this PC", page.text)
        self.assertIn("Pulling and sending need internet and a Field Tool key", page.text)
        self.assertIn("You may not reverse engineer the Software except where the law allows it", page.text)
        self.assertIn("trakori-logo.svg", page.text)
        self.assertIn("Field Tool agreement", page.text)
        self.assertIn("This copier needs an admin login", page.text)
        self.assertIn('id="srcBrandWrap" class="hide"', page.text)
        self.assertIn('id="srcLogin" class="grid2 hide"', page.text)
        self.assertNotIn('class="hero-art"', page.text)
        self.assertIn('class="brand"', page.text)
        self.assertIn("Fully supported machines", page.text)
        self.assertIn('id="fieldNotices"', page.text)
        self.assertIn("Leave us feedback", page.text)
        self.assertIn("Leave feedback", page.text)
        self.assertIn('id="page-feedback"', page.text)
        self.assertIn('data-page="feedback"', page.text)
        self.assertIn("Send feedback", page.text)
        self.assertIn("Kyocera", page.text)
        self.assertIn("FUJIFILM", page.text)
        self.assertIn("Open profile", page.text)
        self.assertNotIn("Recover saved data", page.text)
        self.assertIn("Test SMTP", page.text)
        self.assertIn("Open relay", page.text)
        self.assertIn("Use TraKoRi SMTP", page.text)
        self.assertIn("Save TraKoRi SMTP", page.text)
        self.assertNotIn("Closed relay", page.text)
        self.assertNotIn("Save closed relay", page.text)
        self.assertNotIn(">TraKoRi sending<", page.text)
        self.assertIn("Check this PC", page.text)
        self.assertIn("Send a test scan", page.text)
        self.assertIn("Resend SMTP", page.text)
        self.assertIn("smtp.resend.com", page.text)
        self.assertIn("TraKoRi sending address", page.text)
        self.assertIn("Office sending domain", page.text)
        self.assertIn("Check this address", page.text)
        self.assertIn("From name", page.text)
        self.assertIn("Approved outside addresses", page.text)
        self.assertIn("Outside sends per copier per day", page.text)
        self.assertIn("You can add more than one email. Separate each address with a comma.", page.text)
        self.assertIn("Add a person", page.text)
        self.assertNotIn("Create it on a Windows PC", page.text)
        self.assertNotIn("cdn.tailwindcss.com", page.text)
        self.assertNotIn("fonts.googleapis.com", page.text)
        self.assertNotIn("claude:search", page.text)

    def test_connect_save_open_and_push_stay_on_this_computer(self):
        pulled = self.client.post("/api/connect", data={
            "ip": "10.2.10.20", "brand": "Canon", "username": "admin", "password": "admin-secret",
        })
        self.assertEqual(pulled.status_code, 200)
        body = pulled.json()
        self.assertTrue(body["ok"])
        self.assertTrue(body["needs_smtp_password"])
        self.assertTrue(body["has_folders"])
        self.assertEqual(body["password_note"], "not stored by copier — re-enter on push")
        self.assertNotIn("admin-secret", pulled.text)
        self.assertNotIn("must-not-be-saved", pulled.text)

        saved = self.client.get("/api/save")
        self.assertEqual(saved.status_code, 200)
        self.assertIn(".trakori", saved.headers.get("content-disposition", ""))
        named = self.client.get("/api/save", params={"name": "Office copier"})
        self.assertEqual(named.status_code, 200)
        self.assertIn('filename="Office copier.trakori"', named.headers.get("content-disposition", ""))
        traveled = self.client.get("/api/save", params={"name": "..\\office.trakori"})
        self.assertEqual(traveled.status_code, 200)
        self.assertIn('filename="office.trakori"', traveled.headers.get("content-disposition", ""))
        self.assertNotIn("admin-secret", saved.text)
        self.assertNotIn("must-not-be-saved", saved.text)
        profile = json.loads(saved.text)
        self.assertNotIn("password", profile["smtp"])

        self.client.post("/api/clear")
        opened = self.client.post("/api/open", files={"upload": ("office.trakori", saved.content, "application/json")})
        self.assertEqual(opened.status_code, 200)
        self.assertEqual(opened.json()["profile"]["source"]["brand"], "Canon")

        refused = self.client.post("/api/push", data={
            "ip": "10.2.10.21", "brand": "Canon", "username": "admin", "password": "",
            "smtp_password": "", "folder_password": "", "move_book": "1", "move_smtp": "1",
        })
        self.assertEqual(refused.status_code, 400)
        self.assertIn("SMTP password", refused.json()["message"])

        pushed = self.client.post("/api/push", data={
            "ip": "10.2.10.21", "brand": "Canon", "username": "admin", "password": "admin-secret",
            "smtp_password": "smtp-secret", "folder_password": "folder-secret",
            "move_book": "1", "move_smtp": "1",
        })
        self.assertEqual(pushed.status_code, 200)
        self.assertIn("read back", pushed.json()["verify"])
        self.assertNotIn("smtp-secret", pushed.text)
        self.assertNotIn("admin-secret", pushed.text)

    def test_find_lists_copiers_without_leaving_the_laptop(self):
        found = self.client.post("/api/find")
        self.assertEqual(found.status_code, 200)
        rows = found.json()["copiers"]
        self.assertTrue(rows)
        self.assertIn("ip", rows[0])
        self.assertIn("brand", rows[0])

    def test_the_agreement_comes_before_the_copier(self):
        from fastapi.testclient import TestClient
        from trakori.fieldweb import create_app, reset_agreement

        reset_agreement()
        client = TestClient(create_app())
        page = client.get("/")
        self.assertIn("Agree before you connect", page.text)
        blocked = client.post("/api/connect", data={
            "ip": "10.2.10.20", "brand": "Canon", "username": "admin", "password": "",
        })
        self.assertEqual(blocked.status_code, 403)
        self.assertIn("agreement", blocked.json()["message"])
        accepted = client.post("/api/agree")
        self.assertEqual(accepted.status_code, 200)
        pulled = client.post("/api/connect", data={
            "ip": "10.2.10.20", "brand": "Canon", "username": "admin", "password": "",
        })
        self.assertEqual(pulled.status_code, 200)

    def test_saved_data_can_be_recovered_and_the_book_can_be_edited(self):
        import tempfile
        from pathlib import Path

        folder = tempfile.TemporaryDirectory()
        previous = os.environ.get("TRAKORI_DATA_DIR")
        os.environ["TRAKORI_DATA_DIR"] = folder.name
        try:
            pulled = self.client.post("/api/connect", data={
                "ip": "10.2.10.20", "brand": "Canon", "username": "admin", "password": "",
            })
            self.assertEqual(pulled.status_code, 200)
            added = self.client.post("/api/contacts", data={
                "name": "Jane Doe", "email": "jane@example.com", "pin": "1234",
                "destination": "email", "one_touch": "1",
            })
            self.assertEqual(added.status_code, 200)
            names = [row["name"] for row in added.json()["profile"]["contacts"]]
            self.assertIn("Jane Doe", names)
            self.client.post("/api/clear")
            recovered = self.client.post("/api/recover")
            self.assertEqual(recovered.status_code, 200)
            recovered_names = [row["name"] for row in recovered.json()["profile"]["contacts"]]
            self.assertIn("Jane Doe", recovered_names)
            saved = Path(folder.name, "field-last.trakori").read_text(encoding="utf-8")
            self.assertNotIn("smtp-secret", saved)
            self.assertNotIn('"password":', saved)
            csv_file = self.client.get("/api/contacts.csv")
            self.assertEqual(csv_file.status_code, 200)
            self.assertIn("Jane Doe", csv_file.text)
            smtp = self.client.post("/api/smtp", data={
                "server": "smtp.example.com", "port": "587", "encryption": "STARTTLS",
                "auth": "On", "username": "scans@example.com", "from_address": "scans@example.com",
                "password": "smtp-secret",
            })
            self.assertEqual(smtp.status_code, 200)
            self.assertNotIn("smtp-secret", smtp.text)
            tested = self.client.post("/api/smtp/test", data={"password": "smtp-secret"})
            self.assertEqual(tested.status_code, 200)
        finally:
            from trakori.fieldweb import close_db

            close_db()
            folder.cleanup()
            if previous is None:
                os.environ.pop("TRAKORI_DATA_DIR", None)
            else:
                os.environ["TRAKORI_DATA_DIR"] = previous

    def test_the_book_and_smtp_work_before_a_copier_is_found(self):
        self.client.post("/api/clear")
        added = self.client.post("/api/contacts", data={
            "name": "Jane Doe", "email": "jane@example.com", "pin": "",
            "destination": "email",
        })
        self.assertEqual(added.status_code, 200)
        self.assertEqual(added.json()["profile"]["contacts"][0]["name"], "Jane Doe")
        self.assertFalse(added.json()["connected"])
        csv_file = self.client.get("/api/contacts.csv")
        self.assertEqual(csv_file.status_code, 200)
        self.assertIn("Jane Doe", csv_file.text)
        smtp = self.client.post("/api/smtp", data={
            "server": "smtp.example.com", "port": "587", "encryption": "STARTTLS",
            "auth": "On", "username": "scans@example.com", "from_address": "scans@example.com",
            "password": "smtp-secret",
        })
        self.assertEqual(smtp.status_code, 200)
        tested = self.client.post("/api/smtp/test", data={"password": "smtp-secret"})
        self.assertEqual(tested.status_code, 200)
        blocked = self.client.post("/api/book/pull")
        self.assertEqual(blocked.status_code, 400)
        self.assertIn("Find a copier first", blocked.json()["message"])
        blocked_smtp = self.client.post("/api/smtp/push")
        self.assertEqual(blocked_smtp.status_code, 400)
        self.assertIn("Find a copier first", blocked_smtp.json()["message"])

    def test_closed_relay_can_be_saved_and_checked(self):
        saved = self.client.post("/api/closed", data={
            "receive": "resend", "port": "587", "office_kind": "general",
            "recipient_policy": "book", "outside_daily_cap": "100",
        })
        self.assertEqual(saved.status_code, 200)
        closed = saved.json()["closed"]
        self.assertEqual(closed["receive"], "resend")
        self.assertEqual(closed["port"], "587")
        self.assertEqual(closed["server"], "smtp.resend.com")
        self.assertEqual(closed["user"], "resend")
        if closed.get("password"):
            self.assertNotIn(closed["password"], json.dumps(saved.json()["profile"]))
        checked = self.client.post("/api/closed/check")
        self.assertEqual(checked.status_code, 200)
        self.assertIn("Resend SMTP", checked.json()["message"])
        preview = self.client.post("/api/closed/test", data={"test_email": "alex@office.local"})
        self.assertEqual(preview.status_code, 400)
        self.assertIn("does not send the test scan", preview.json()["message"])
        office = self.client.post("/api/closed", data={"receive": "office", "host": "", "port": "2525"})
        self.assertEqual(office.status_code, 400)
        self.assertIn("office TraKoRi PC", office.json()["message"])
        plus = self.client.post("/api/closed", data={
            "receive": "resend", "port": "587", "office_kind": "dental",
            "recipient_policy": "domain_plus", "office_domains": "@office.local",
            "approved_outside": "alex@example.com", "outside_daily_cap": "25",
            "scan_block": "nobody@example.com",
        })
        self.assertEqual(plus.status_code, 200)
        closed = plus.json()["closed"]
        self.assertEqual(closed["approved_outside"], "alex@example.com")
        self.assertEqual(closed["outside_daily_cap"], "25")
        refused = self.client.post("/api/closed/from/check", data={
            "managed_from": "scan@trakori.com", "from_display": "Front Desk",
        })
        self.assertEqual(refused.status_code, 400)
        self.assertIn("Enter only the name before @", refused.json()["message"])
        preview_from = self.client.post("/api/closed/from", data={
            "managed_from": "frontdesk", "from_display": "Front Desk",
        })
        self.assertEqual(preview_from.status_code, 400)
        self.assertIn("does not change the sending address", preview_from.json()["message"])
        preview_domain = self.client.post("/api/closed/domain", data={"domain": "office.local"})
        self.assertEqual(preview_domain.status_code, 400)
        self.assertIn("does not change the sending address", preview_domain.json()["message"])

    def test_the_dashboard_state_includes_update_notices(self):
        state = self.client.get("/api/state")
        self.assertEqual(state.status_code, 200)
        self.assertIsInstance(state.json().get("notices"), list)

    def test_feedback_needs_a_note_and_stays_off_the_copier(self):
        from unittest.mock import patch

        short = self.client.post("/api/feedback", data={"name": "Pat", "email": "", "message": "ok"})
        self.assertEqual(short.status_code, 400)
        self.assertIn("Write a little more", short.json()["message"])
        bad_email = self.client.post("/api/feedback", data={
            "name": "Pat", "email": "not-an-email", "message": "The Kyocera pull worked.",
        })
        self.assertEqual(bad_email.status_code, 400)
        self.assertIn("email address", bad_email.json()["message"])
        with patch("trakori.fieldweb.send_feedback", return_value="Thank you. Your feedback was sent.") as sent:
            saved = self.client.post("/api/feedback", data={
                "name": "Pat",
                "email": "pat@example.com",
                "message": "The Kyocera pull worked. Ricoh SMTP still needs a retry.",
            })
        self.assertEqual(saved.status_code, 200)
        self.assertTrue(saved.json()["ok"])
        self.assertIn("Thank you", saved.json()["message"])
        sent.assert_called_once_with("Pat", "pat@example.com", "The Kyocera pull worked. Ricoh SMTP still needs a retry.")
        self.assertNotIn("password", saved.text.lower())

    def test_the_field_install_id_stays_on_this_laptop(self):
        from trakori.appseen import field_install_id, report

        first = field_install_id()
        second = field_install_id()
        self.assertEqual(first, second)
        self.assertEqual(len(first), 32)
        self.assertTrue((Path(os.environ["TRAKORI_DATA_DIR"]) / "field-install-id").is_file())
        report("field")

    def test_a_public_address_is_refused(self):
        bad = self.client.post("/api/connect", data={
            "ip": "8.8.8.8", "brand": "Canon", "username": "admin", "password": "",
        })
        self.assertEqual(bad.status_code, 400)
        self.assertIn("this network", bad.json()["message"])


if __name__ == "__main__":
    unittest.main()
