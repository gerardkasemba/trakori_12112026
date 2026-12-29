"""TraKoRi designated-host tests. No network and no Windows spooler changes."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ["TRAKORI_SIMULATE"] = "1"
os.environ["TRAKORI_NO_HEAL"] = "1"
os.environ["TRAKORI_NO_IPP"] = "1"
os.environ["TRAKORI_DATA_DIR"] = tempfile.mkdtemp(prefix="trakori-test-")

from trakori.db import DB  # noqa: E402
from trakori.engine import Engine  # noqa: E402
from trakori.fingerprint import finishers_from_snmp, printer_id, profile, share_name, supplies_from_snmp  # noqa: E402
from trakori.web import create_app  # noqa: E402


class WakeLockTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_the_pc_stays_awake_only_while_the_lock_is_held(self):
        from trakori.power import WakeLock

        lock = WakeLock()
        self.assertTrue(lock.acquire())
        self.assertTrue(lock.active)
        from trakori.config import data_dir
        self.assertFalse((data_dir() / "config" / "sleep-before.json").exists())
        lock.release()
        self.assertFalse(lock.active)

    def test_a_saved_sleep_timer_is_not_replaced_by_the_live_one(self):
        from trakori.power import held_sleep_policy, remember_extra

        saved = remember_extra(
            {"ac_standby": 0, "dc_standby": 3600, "ac_hibernate": 0, "dc_hibernate": 2147483647},
            {"dc_standby": 0, "ac_unattended": 120, "dc_unattended": 120, "ac_lid": 1, "dc_lid": 1,
             "ac_away": 0, "dc_away": 0, "ac_wake": 2, "dc_wake": 0,
             "ac_sleep_button": 1, "dc_sleep_button": 1},
        )
        self.assertEqual(saved["dc_standby"], 3600)
        self.assertEqual(saved["ac_unattended"], 120)
        held = held_sleep_policy(saved)
        self.assertEqual(held["ac_unattended"], 0)
        self.assertEqual(held["ac_lid"], 0)
        self.assertEqual(held["dc_standby"], 0)
        self.assertEqual(held["ac_away"], 1)
        self.assertEqual(held["dc_away"], 1)
        self.assertEqual(held["ac_wake"], 1)
        self.assertEqual(held["ac_sleep_button"], 4)
        self.assertEqual(held["dc_sleep_button"], 4)

    def test_a_mac_stays_up_with_the_screen_off_and_wakes_if_it_still_sleeps(self):
        from datetime import datetime

        from trakori.power import (
            mac_cancel_lines,
            mac_hold_lines,
            mac_restore_lines,
            mac_saved_settings,
            mac_script,
            mac_wake_stamps,
        )

        custom = """
Battery Power:
 displaysleep         2
 sleep                1
 disksleep            10
AC Power:
 displaysleep         10
 sleep                15
 disksleep            10
"""
        saved = mac_saved_settings(custom, "System-wide power settings:\n SleepDisabled          0\n")
        self.assertEqual(saved["sources"]["battery"]["sleep"], 1)
        self.assertEqual(saved["sources"]["ac"]["sleep"], 15)
        self.assertNotIn("displaysleep", saved["sources"]["ac"])
        stamps = mac_wake_stamps(datetime(2026, 12, 14, 4, 10, 0), count=3, step=2)
        self.assertEqual(stamps, ["12/14/26 04:10:02", "12/14/26 04:10:04", "12/14/26 04:10:06"])
        held = mac_script(mac_hold_lines(saved, stamps))
        self.assertIn("pmset -b sleep 0 disksleep 0", held)
        self.assertIn("pmset -c sleep 0 disksleep 0", held)
        self.assertIn("pmset -a disablesleep 1", held)
        self.assertIn("wakeorpoweron '12/14/26 04:10:02' TraKoRi", held)
        self.assertNotIn("displaysleep", held)
        self.assertNotIn("cancelall", held)
        desktop = mac_saved_settings("AC Power:\n sleep                10\n disksleep            10\n", "")
        desktop_held = mac_script(mac_hold_lines(desktop, []))
        self.assertNotIn("pmset -b", desktop_held)
        self.assertIn("pmset -c sleep 0 disksleep 0", desktop_held)
        restored = mac_script(mac_restore_lines(saved, stamps))
        self.assertIn("pmset -b sleep 1 disksleep 10", restored)
        self.assertIn("pmset -c sleep 15 disksleep 10", restored)
        self.assertIn("pmset -a disablesleep 0", restored)
        self.assertIn("schedule cancel wakeorpoweron '12/14/26 04:10:06' TraKoRi", restored)
        overlap = mac_cancel_lines(stamps, keep=stamps[:1])
        self.assertEqual(len(overlap), 2)
        self.assertNotIn("04:10:02", overlap[0])


class ReachTests(unittest.TestCase):
    def test_a_copier_on_another_subnet_is_not_on_this_network(self):
        import ipaddress
        from trakori.reach import on_network

        nets = [ipaddress.IPv4Network("10.0.0.0/24")]
        self.assertFalse(on_network("10.5.0.136", nets))
        self.assertTrue(on_network("10.0.0.178", nets))
        from trakori.reach import usable_adapter
        self.assertFalse(usable_adapter("NordLynx Tunnel"))
        self.assertTrue(usable_adapter("Intel(R) Wi-Fi 6 AX201 160MHz"))
        from trakori.reach import describe, tone
        self.assertEqual(describe("Sleeping...", 3, 2), "SLEEPING")
        self.assertEqual(describe("Ready.", 3, 2), "ONLINE")
        self.assertEqual(describe("Tray 3 empty: Plain, Letter", 3, 3), "Tray 3 empty: Plain, Letter")
        self.assertEqual(describe("", 4, 2), "Printing")
        self.assertEqual(describe("", 5, 2), "Warming up")
        self.assertEqual(describe("", None, None, "running"), "ONLINE")
        self.assertEqual(describe("", None, None, "sleep"), "SLEEPING")
        self.assertEqual(describe("", 1, 2), "ONLINE")
        self.assertEqual(describe("", None, 5), "OFFLINE")
        self.assertEqual(tone("SLEEPING"), "sleeping")
        self.assertEqual(tone("ONLINE"), "online")
        self.assertEqual(tone("OFFLINE"), "offline")
        self.assertEqual(tone("Tray 3 empty: Plain, Letter"), "error")
        self.assertEqual(describe("Warning: door open", 3, 2), "Warning: door open")
        from unittest.mock import patch
        reach = __import__("trakori.reach", fromlist=["condition"])
        panel = "1.3.6.1.2.1.43.16.5.1.2.1.1"
        printer = "1.3.6.1.2.1.25.3.5.1.1.1"
        device = "1.3.6.1.2.1.25.3.2.1.5.1"
        reach._cached.clear()
        with patch("trakori.reach.simulate", return_value=False), \
                patch("trakori.reach.on_network", return_value=True), \
                patch("trakori.reach.answers", return_value=True) as opened, \
                patch("printhub.snmp.get", return_value={panel: "Add paper.", printer: 3, device: 2}), \
                patch("printhub.snmp.walk", return_value=[]):
            self.assertEqual(reach.condition("10.2.10.30", fresh=True), "Add paper")
        opened.assert_not_called()
        reach._cached.clear()
        with patch("trakori.reach.simulate", return_value=False), \
                patch("trakori.reach.on_network", return_value=True), \
                patch("printhub.snmp.get", side_effect=TimeoutError()), \
                patch("trakori.canonslp.facts", return_value={}), \
                patch("trakori.reach._ipp_word", return_value=""):
            self.assertEqual(reach.condition("10.2.10.31", fresh=True), "OFFLINE")


class UnixHostTests(unittest.TestCase):
    def test_cups_queue_text_becomes_jobs(self):
        from trakori.unixprint import parse_lpq, parse_lpstat
        from trakori.winnet import arp_table

        queues = parse_lpstat(
            "printer TraKoRi-Brother is idle.  enabled since Sun Dec 6 22:00:00 2026\n"
            "printer Lab disabled since Sun Dec 6 22:00:00 2026 -\n"
        )
        self.assertEqual(queues[0]["name"], "TraKoRi-Brother")
        self.assertEqual(queues[0]["status"], "Ready")
        self.assertTrue(queues[1]["paused"])
        jobs = parse_lpq(
            "TraKoRi-Brother is ready\n"
            "Rank    Owner   Job     File(s)                         Total Size\n"
            "active  alex    12      notes.pdf                       2048 bytes\n"
        )
        self.assertEqual(jobs["TraKoRi-Brother"][0]["user"], "alex")
        self.assertEqual(jobs["TraKoRi-Brother"][0]["document"], "notes.pdf")
        self.assertEqual(jobs["TraKoRi-Brother"][0]["status"], "Printing")
        sample = "? (10.0.0.16) at 4c:eb:bd:1c:e7:65 on en0 ifscope [ethernet]\n"
        # The parser is inside arp_table, so cover the same pattern directly.
        import re
        match = re.search(r"\((\d+\.\d+\.\d+\.\d+)\)\s+at\s+((?:[0-9a-fA-F]{2}[:-]){5}[0-9a-fA-F]{2})", sample)
        self.assertEqual(match.group(1), "10.0.0.16")
        self.assertIsInstance(arp_table(), dict)

    def test_reopen_listens_instead_of_sweeping_the_subnet(self):
        from unittest.mock import patch
        from trakori import discover
        with patch("trakori.discover.discovery.discover", return_value=[]) as called:
            self.assertEqual(discover.scan(None, ["public"], full=False), [])
        self.assertFalse(called.call_args.kwargs["do_sweep"])
        self.assertEqual(called.call_args.kwargs["extra_hosts"], [])

    def test_desktop_click_has_a_stdout_uvicorn_can_use(self):
        import sys
        from trakori.__main__ import _ensure_stdio
        saved_out, saved_err = sys.stdout, sys.stderr
        try:
            sys.stdout = None
            sys.stderr = None
            _ensure_stdio()
            self.assertIsNotNone(sys.stdout)
            self.assertIsNotNone(sys.stderr)
            sys.stdout.isatty()
        finally:
            current = sys.stdout
            sys.stdout, sys.stderr = saved_out, saved_err
            if current is not saved_out and current is not saved_err:
                current.close()

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_console_programs_stay_hidden(self):
        import subprocess
        from unittest.mock import patch
        from trakori.hidden import run
        with patch("trakori.hidden.subprocess.run") as called:
            called.return_value = subprocess.CompletedProcess([], 0)
            run(["sc", "query", "Spooler"], capture_output=True, text=True)
        flags = called.call_args.kwargs["creationflags"]
        self.assertTrue(flags & subprocess.CREATE_NO_WINDOW)
        self.assertEqual(called.call_args.kwargs["startupinfo"].wShowWindow, subprocess.SW_HIDE)
        done = run(["sc", "query", "Spooler"], capture_output=True, text=True, timeout=8)
        self.assertIn("RUNNING", (done.stdout or "").upper())

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_system_name_is_windows_here(self):
        from trakori.config import system_name
        self.assertEqual(system_name(), "Windows")


class ScanBookTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        os.environ["TRAKORI_DATA_DIR"] = str(self.tmp)
        os.environ["TRAKORI_SCAN_SEND"] = "0"
        self.engine = Engine(DB(self.tmp / "config.db"))
        from fastapi.testclient import TestClient
        self.client = TestClient(create_app(self.engine))

    def test_a_person_gets_a_scan_folder_and_mail_stays_there(self):
        from trakori.scans import folder_name, scans_root
        from trakori.smtprelay import accept_message, build_test_message
        self.assertEqual(folder_name("Alice Henderson"), "Alice_Henderson")
        created = self.client.post("/api/address-book", json={
            "full_name": "Alice Henderson", "email": "alice@example.com", "pin_code": "1234",
        })
        self.assertEqual(created.status_code, 201)
        folder = created.json()["smb_folder_name"]
        self.assertTrue((scans_root() / folder).is_dir())
        page = self.client.get("/address-book")
        self.assertIn("Alice Henderson", page.text)
        self.assertIn("Scans", page.text)
        self.assertNotIn("ProgramData", page.text)
        self.assertIn("Select all", page.text)
        self.assertIn("Unselect all", page.text)
        pdf = b"%PDF-1.1\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"
        saved = accept_message(build_test_message("alice@example.com", pdf), self.engine.db)
        self.assertTrue(saved.endswith(".pdf"))
        listed = self.client.get("/api/scans", params={"folder": folder})
        self.assertEqual(listed.json()["files"][0]["name"], "scan.pdf")
        downloaded = self.client.get(f"/api/scans/download/{folder}/scan.pdf")
        self.assertEqual(downloaded.status_code, 200)
        self.assertTrue(downloaded.content.startswith(b"%PDF"))
        with self.assertRaises(ValueError):
            accept_message(build_test_message("stranger@example.com", pdf), self.engine.db)
        inbox = self.client.get("/scans")
        self.assertEqual(inbox.status_code, 200)
        self.assertIn("Alice Henderson", inbox.text)
        self.assertIn("scan.pdf", inbox.text)
        self.assertIn("Sending", inbox.text)
        self.assertIn("Find a scan, person, or file", inbox.text)
        self.assertIn("Every status", inbox.text)
        self.assertIn("Sent to the mail service", inbox.text)
        self.assertNotIn("waiting", inbox.text)
        self.assertNotIn("ProgramData", inbox.text)
        self.assertNotIn("No scans yet", inbox.text)
        mail = self.engine.db.scan_mail_rows(1)[0]
        self.engine.db.x("UPDATE scan_mail SET status='SUCCESS', mail_event='delivered' WHERE id=?", (int(mail["id"]),))
        if mail.get("log_id"):
            self.engine.db.x("UPDATE scan_logs SET status='SUCCESS' WHERE id=?", (int(mail["log_id"]),))
        delivered = self.client.get("/scans")
        self.assertIn("Delivered", delivered.text)
        self.assertNotIn("waiting", delivered.text)
        self.engine.db.set_setting("scan_share_error", "Copiers cannot save scans to this PC yet.")
        blocked = self.client.get("/scans")
        self.assertNotIn("Copier folder", blocked.text)
        self.assertNotIn("Allow copiers to save scans", blocked.text)
        shared = self.client.post("/scans/share", follow_redirects=False)
        self.assertEqual(shared.status_code, 303)
        self.assertFalse(self.engine.db.setting("scan_share_error"))
        from trakori.smtprelay import unstuff
        from trakori.copiersync import office_address
        from trakori import gate
        self.assertEqual(unstuff([b"..line\r\n", b"keep\r\n"]), b".line\r\nkeep\r\n")
        self.assertTrue(office_address("10.0.0.178"))
        self.assertFalse(office_address("8.8.8.8"))
        gate.set_password(self.engine.db, "office-host")
        self.assertFalse(gate.password_matches(self.engine.db, "nope"))
        self.assertTrue(gate.password_matches(self.engine.db, "office-host"))
        self.engine.db.set_setting("mail_provider", "none")
        from trakori.smtprelay import configure_mail
        with self.assertRaises(ValueError):
            configure_mail(self.engine.db, {
                "provider": "smtp", "smtp_port": "nope", "smtp_host": "smtp.gmail.com",
                "smtp_user": "a@gmail.com", "smtp_password": "abcdefghijklmnop", "mail_from": "a@gmail.com",
            })
        self.assertEqual(self.engine.db.setting("mail_provider"), "none")

    def test_an_emailed_scan_is_not_also_listed_as_a_folder_scan(self):
        from trakori.scans import library_rows, note_new_files
        from trakori.smtprelay import accept_message, build_test_message
        self.client.post("/api/address-book", json={
            "full_name": "Gipsi Maye", "email": "gipsi.maye@example.com",
        })
        self.client.post("/api/address-book", json={
            "full_name": "Gipsi K Maye", "email": "gipsi.k.maye@example.com",
        })
        again = self.client.post("/api/address-book", json={
            "full_name": "Other Person", "email": "gipsi.maye@example.com",
        })
        self.assertEqual(again.status_code, 400)
        pdf = b"%PDF-1.1\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"
        accept_message(build_test_message("gipsi.maye@example.com", pdf), self.engine.db)
        accept_message(build_test_message("gipsi.k.maye@example.com", pdf), self.engine.db)
        note_new_files(self.engine.db)
        rows = library_rows(self.engine.db)
        people = sorted(str(row["person"]) for row in rows)
        self.assertEqual(people, ["Gipsi K Maye", "Gipsi Maye"])
        self.assertEqual({row["method"] for row in rows}, {"Email"})
        self.assertNotIn("Folder", {row["method"] for row in rows})
        page = self.client.get("/scans")
        self.assertIn("Gipsi Maye", page.text)
        self.assertIn("Gipsi K Maye", page.text)
        self.assertNotIn('data-method="folder"', page.text)
        self.assertIn('data-method="email"', page.text)
        gone = next(row for row in self.engine.db.contacts() if row["full_name"] == "Gipsi K Maye")
        self.engine.db.delete_contact(int(gone["id"]))
        left = library_rows(self.engine.db)
        kept = [row for row in left if row["folder"] == gone["smb_folder_name"]]
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]["person"], "Gipsi K Maye")
        self.assertEqual(kept[0]["method"], "Email")
        self.assertEqual([row["person"] for row in left if row["person"] == "Gipsi Maye"], ["Gipsi Maye"])

    def test_a_folder_scan_on_another_computer_is_listed(self):
        from unittest.mock import patch
        from trakori.scans import library_rows
        self.client.post("/api/address-book", json={
            "full_name": "Folder Person", "destination": "smb",
            "smb_host": "FRONT-DESK", "smb_path": "Folder Person",
            "smb_username": "folder", "smb_password": "folder-pass-9",
        })
        found = [{
            "person": "Folder Person",
            "place": r"\\FRONT-DESK\Folder Person",
            "filename": "scan.pdf",
            "size": 1200,
            "modified": 1_700_000_000,
        }]
        with patch("trakori.scans._network_entries", return_value=found):
            rows = library_rows(self.engine.db)
            page = self.client.get("/scans")
        folder_rows = [row for row in rows if row["method"] == "Folder"]
        self.assertEqual(len(folder_rows), 1)
        self.assertEqual(folder_rows[0]["person"], "Folder Person")
        self.assertEqual(folder_rows[0]["filename"], "scan.pdf")
        self.assertEqual(folder_rows[0]["status_label"], "Saved to folder")
        self.assertIn("Folder Person", page.text)
        self.assertIn("scan.pdf", page.text)
        self.assertIn('data-method="folder"', page.text)
        self.assertIn(r"\\FRONT-DESK\Folder Person", page.text)
        self.assertNotIn("folder-pass-9", page.text)

    def test_a_scan_for_several_people_is_saved_for_each_and_retried(self):
        from trakori.scans import scans_root
        from trakori.smtprelay import accept_message, build_test_message, deliver_pending
        pdf = b"%PDF-1.1\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"
        self.client.post("/api/address-book", json={
            "full_name": "Alice Henderson", "email": "alice@example.com", "pin_code": "1234",
        })
        bob = self.client.post("/api/address-book", json={
            "full_name": "Bob Nguyen", "email": "bob@example.com", "pin_code": "1234",
        })
        saved = accept_message(
            build_test_message("alice@example.com, stranger@example.com", pdf),
            self.engine.db,
            ["bob@example.com", "alice@example.com"],
        )
        self.assertTrue(saved.endswith(".pdf"))
        self.assertTrue((scans_root() / "Alice_Henderson" / "scan.pdf").is_file())
        self.assertTrue((scans_root() / bob.json()["smb_folder_name"] / "scan.pdf").is_file())
        self.assertFalse((scans_root() / "stranger").exists())
        self.assertEqual(deliver_pending(self.engine.db), 0)
        inbox = self.client.get("/scans")
        self.assertIn("Alice Henderson", inbox.text)
        self.assertIn("Bob Nguyen", inbox.text)
        self.assertIn("scan.pdf", inbox.text)
        self.assertIn("Sending", inbox.text)
        self.assertNotIn("waiting", inbox.text)
        self.assertNotIn("Mail that did not send", inbox.text)
        self.assertNotIn("Office mailbox", inbox.text)

    def test_a_closed_gmail_sign_in_asks_for_an_app_password(self):
        import smtplib
        from trakori.smtprelay import sign_in_failure
        text = sign_in_failure(smtplib.SMTPServerDisconnected("Connection unexpectedly closed"))
        self.assertIn("closed the connection", text)
        from trakori.smtprelay import _password_for_server
        with self.assertRaises(ValueError) as caught:
            _password_for_server("smtp.gmail.com", "normalpw")
        self.assertIn("16 letters", str(caught.exception))
        self.assertEqual(_password_for_server("smtp.gmail.com", "abcd efgh ijkl mnop"), "abcdefghijklmnop")

    def test_address_csv_uses_the_scan_share(self):
        from trakori.copiersync import address_csv
        text = address_csv([{
            "full_name": "Jane Doe", "email": "jane@example.com", "smb_folder_name": "Jane_Doe",
        }], "10.0.0.16").decode()
        self.assertIn("Jane Doe", text)
        self.assertIn("\\\\10.0.0.16\\Scans\\Jane_Doe", text)
        self.assertIn("Username", text)

    def test_the_address_book_is_sent_only_to_the_chosen_copier(self):
        from unittest.mock import patch
        self.engine.db.upsert_printer({
            "id": "prn_hp", "brand": "HP", "model": "ColorLaserJet M253-M254",
            "serial_number": "HP1", "mac_address": "aa:bb:cc:dd:ee:11", "ip_address": "10.5.0.159",
            "driver_name": "Windows V4 Universal Driver", "shared_name": "HP", "status": "DISCOVERED",
        })
        self.engine.db.upsert_printer({
            "id": "prn_lex", "brand": "Universal", "model": "Lexmark CX950se",
            "serial_number": "LX1", "mac_address": "aa:bb:cc:dd:ee:22", "ip_address": "10.5.0.136",
            "driver_name": "Xerox Global Print Driver PCL6", "shared_name": "Lexmark", "status": "DISCOVERED",
        })
        self.client.post("/address-book", data={"full_name": "Ada", "email": "ada@example.com"})
        with patch("trakori.copiersync.push", return_value="Sent to the copier.") as pushed:
            page = self.client.post("/address-book/sync", data={
                "printer_id": "prn_hp", "admin_user": "admin", "admin_password": "secret",
            }, follow_redirects=True)
        self.assertEqual(pushed.call_count, 1)
        self.assertEqual(pushed.call_args.args[0]["id"], "prn_hp")
        self.assertIn("Sent to the copier.", page.text)
        self.assertNotIn("does not have an address-book push", page.text)
        blank = self.client.post("/address-book/sync", data={
            "printer_id": "", "admin_user": "admin", "admin_password": "secret",
        }, follow_redirects=True)
        self.assertIn("Choose the copier", blank.text)

    def test_a_lexmark_address_book_is_written_on_the_copier(self):
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from unittest.mock import patch
        from urllib.parse import parse_qs

        from trakori.copiersync import push

        seen = []
        reads = {"count": 0}

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path.startswith("/webglue/content"):
                    reads["count"] += 1
                    rows = []
                    if reads["count"] > 1 and seen:
                        email = seen[0]["fields"]["ContactEmail"]
                        rows = [{"email": email, "primaryEmail": email}]
                    self._ok({"nodes": {"settings": {"CONTACT_LIST": {"data": rows, "total": len(rows)}}}})
                    return
                self.send_response(404)
                self.end_headers()

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                fields = parse_qs(self.rfile.read(length).decode())
                if self.path.startswith("/webglue/session/create"):
                    data = json.loads(fields["data"][0])
                    self._ok({"status": 0, "sessionId": "sid", "sessionKey": "skey", "sessionName": "admin",
                              "user": data["creds"]["username"]})
                    return
                if self.path.startswith("/webglue/content"):
                    data = json.loads(fields["data"][0])
                    seen.append({
                        "node": fields["c"][0],
                        "new": fields.get("tableEditId", [""])[0],
                        "fields": data,
                        "token": self.headers.get("X-Csrf-Token"),
                        "cookie": self.headers.get("Cookie"),
                    })
                    self._ok({
                        "CONTACT_EMAIL": {"newValue": data["ContactEmail"], "status": 0},
                        "QueryParams": {"tableEditId": 4},
                        "RC": {"error": [""], "status": 0},
                    })
                    return
                self.send_response(404)
                self.end_headers()

            def _ok(self, payload):
                body = json.dumps(payload).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format, *args):
                return

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            def url(ip, path, scheme="http"):
                return f"http://127.0.0.1:{port}{path}"

            with patch("trakori.copiersync._device_url", side_effect=url):
                message = push({
                    "brand": "Universal", "model": "Lexmark CX950se", "ip_address": "10.5.0.136",
                }, [{"full_name": "Ada Lovelace", "email": "ada@example.com"}], "10.5.0.131", "admin", "secret")
        finally:
            server.shutdown()
        self.assertEqual(message, "Sent 1 person to the Lexmark address book.")
        self.assertEqual(seen[0]["node"], "EditContactContainer")
        self.assertEqual(seen[0]["new"], "new")
        self.assertEqual(seen[0]["fields"]["FirstName"], "Ada")
        self.assertEqual(seen[0]["fields"]["LastName"], "Lovelace")
        self.assertEqual(seen[0]["fields"]["ContactEmail"], "ada@example.com")
        self.assertEqual(seen[0]["token"], "skey")
        self.assertIn("sessionId=sid", seen[0]["cookie"])

    def test_a_lexmark_reply_is_not_success_until_the_name_is_listed(self):
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from unittest.mock import patch

        from trakori.copiersync import push

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                body = json.dumps({"nodes": {"settings": {"CONTACT_LIST": {"data": [], "total": 0}}}}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                self.rfile.read(length)
                if self.path.startswith("/webglue/session/create"):
                    body = json.dumps({"status": 0, "sessionId": "sid", "sessionKey": "skey"}).encode()
                else:
                    body = json.dumps({
                        "QueryParams": {"tableEditId": 4},
                        "RC": {"error": [""], "status": 0},
                    }).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format, *args):
                return

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            def url(ip, path, scheme="http"):
                return f"http://127.0.0.1:{port}{path}"

            with patch("trakori.copiersync._device_url", side_effect=url):
                with self.assertRaises(ValueError) as caught:
                    push({
                        "brand": "Universal", "model": "Lexmark CX950se", "ip_address": "10.5.0.136",
                    }, [{"full_name": "Ada Lovelace", "email": "ada@example.com"}], "10.5.0.131", "admin", "secret")
        finally:
            server.shutdown()
        self.assertIn("address book", str(caught.exception))
        self.assertNotIn("Sent", str(caught.exception))

    def test_pull_brings_the_copier_address_book_here(self):
        from unittest.mock import patch
        from trakori.scans import scans_root
        self.engine.db.upsert_printer({
            "id": "prn_lex", "brand": "Universal", "model": "Lexmark CX950se",
            "serial_number": "LX1", "mac_address": "aa:bb:cc:dd:ee:22", "ip_address": "10.5.0.136",
            "driver_name": "Xerox Global Print Driver PCL6", "shared_name": "Lexmark", "status": "DISCOVERED",
        })
        self.engine.db.add_contact("Gerard Kasemba", "gerard@example.com", "Gerard_Kasemba", None)
        rows = [
            {"firstname": "Gerard", "lastname": "Kasemba", "email": "gerard@example.com"},
            {"firstname": "Ada", "lastname": "Lovelace", "email": "ada@example.com", "primaryEmail": ""},
            {"firstname": "Same", "lastname": "Person", "email": "ada@example.com"},
            {"firstname": "No", "lastname": "Mail", "email": ""},
        ]
        with patch("trakori.copiersync._lexmark_login", return_value=("sid", "skey", "http")), \
                patch("trakori.copiersync._lexmark_rows", return_value=rows), \
                patch("trakori.copiersync._lexmark_shortcut_rows", return_value=[]):
            page = self.client.post("/address-book/pull", data={
                "printer_id": "prn_lex", "admin_user": "admin", "admin_password": "secret",
            }, follow_redirects=True)
        self.assertIn("Pulled 1 person from the Lexmark address book.", page.text)
        self.assertIn("1 was already here.", page.text)
        self.assertIn("1 person on the copier has no email", page.text)
        brought = self.engine.db.contact_by_email("ada@example.com")
        self.assertIsNotNone(brought)
        self.assertEqual(brought["full_name"], "Ada Lovelace")
        self.assertTrue((scans_root() / brought["smb_folder_name"]).is_dir())
        self.assertEqual(len(self.engine.db.contacts()), 2)
        page = self.client.get("/address-book")
        self.assertIn("Pull address book", page.text)
        from unittest.mock import patch as patch_login
        with patch_login("trakori.copiersync._lexmark_login", side_effect=ValueError("The copier refused that admin user or password.")), \
                patch_login("trakori.copiersync._lexmark_rows") as rows:
            blocked = self.client.post("/address-book/pull", data={
                "printer_id": "prn_lex", "admin_user": "admin", "admin_password": "wrong",
            }, follow_redirects=True)
        rows.assert_not_called()
        self.assertIn("refused that admin user or password", blocked.text)
        self.assertNotIn("Pulled", blocked.text)

    def test_a_toshiba_address_book_can_be_pulled(self):
        from unittest.mock import patch
        from trakori.copiersync import _toshiba_parse
        self.engine.db.upsert_printer({
            "id": "prn_toshiba", "brand": "Universal", "model": "TOSHIBA e-STUDIO3025AC",
            "serial_number": "TB1", "mac_address": "aa:bb:cc:dd:ee:33", "ip_address": "172.18.0.70",
            "driver_name": "Windows V4 Universal Driver", "shared_name": "Toshiba", "status": "DISCOVERED",
        })
        self.engine.db.add_contact("Katy", "katy@example.com", "Katy", None)
        book = """
        <DeviceInformationModel><CommandLib><SearchContact><AddressBook><View><ContactList>
        <maxPage>1</maxPage>
        <Contact id="0001"><MetaData><fullName>Katy</fullName><firstName>Katy</firstName><lastName/>
        <eMailAddress>katy@example.com</eMailAddress></MetaData></Contact>
        <Contact id="0002"><MetaData><fullName>Ada Lovelace</fullName><firstName>Ada</firstName>
        <lastName>Lovelace</lastName><eMailAddress>ada@example.com</eMailAddress></MetaData></Contact>
        <Contact id="0003"><MetaData><fullName>Front Desk</fullName><firstName>Front Desk</firstName>
        <lastName/><eMailAddress/></MetaData></Contact>
        </ContactList></View></AddressBook></SearchContact></CommandLib></DeviceInformationModel>
        """
        with patch("trakori.copiersync._toshiba_rows", return_value=_toshiba_parse(book.encode())[0]):
            page = self.client.post("/address-book/pull", data={
                "printer_id": "prn_toshiba", "admin_user": "admin", "admin_password": "secret",
            }, follow_redirects=True)
        self.assertIn("Pulled 1 person from the Toshiba address book.", page.text)
        self.assertIn("1 was already here.", page.text)
        self.assertIn("1 person on the copier has no email", page.text)
        self.assertNotIn("cannot share its address book", page.text)
        from trakori.copiersync import _toshiba_accepted
        self.assertTrue(_toshiba_accepted("<Result>STATUS_OK</Result>"))
        self.assertFalse(_toshiba_accepted("<Result>STATUS_FAILED</Result>"))
        self.assertFalse(_toshiba_accepted("MODULE_ERROR"))
        brought = self.engine.db.contact_by_email("ada@example.com")
        self.assertEqual(brought["full_name"], "Ada Lovelace")

    def test_select_all_can_remove_everyone(self):
        self.client.post("/api/address-book", json={"full_name": "Ada Lovelace", "email": "ada@example.com"})
        self.client.post("/api/address-book", json={"full_name": "Jane Doe", "email": "jane@example.com"})
        page = self.client.get("/address-book")
        self.assertIn("Remove all", page.text)
        self.assertIn('aria-expanded="false">Edit</button>', page.text)
        empty = self.client.post("/address-book/remove", follow_redirects=True)
        self.assertIn("Select people before removing them.", empty.text)
        self.assertEqual(len(self.engine.db.contacts()), 2)
        people = self.engine.db.contacts()
        gone = self.client.post(
            "/address-book/remove",
            content=f"contact_id={people[0]['id']}&contact_id={people[1]['id']}",
            headers={"content-type": "application/x-www-form-urlencoded"},
            follow_redirects=True,
        )
        self.assertIn("Removed 2 people. Their scan folders were kept.", gone.text)
        self.assertEqual(self.engine.db.contacts(), [])

    def test_a_person_can_have_email_and_a_network_folder(self):
        from urllib.parse import urlencode
        body = urlencode([
            ("full_name", "Ada Lovelace"),
            ("destination", "email"),
            ("destination", "smb"),
            ("email", "ada@example.com"),
            ("pin_code", "42"),
            ("smb_host", "ADA-PC"),
            ("smb_path", "Scans"),
            ("smb_username", "ada"),
            ("smb_password", "folder-secret"),
        ])
        added = self.client.post(
            "/address-book",
            content=body,
            headers={"content-type": "application/x-www-form-urlencoded"},
            follow_redirects=True,
        )
        self.assertIn("Scans are emailed to ada@example.com.", added.text)
        self.assertIn(r"\\ADA-PC\Scans", added.text)
        self.assertIn('value="folder-secret"', added.text)
        self.assertIn(">Show<", added.text)
        person = self.engine.db.contacts()[0]
        self.assertEqual(person["destination"], "both")
        self.assertEqual(person["email"], "ada@example.com")
        self.assertEqual(person["pin_code"], "42")
        self.assertEqual(person["smb_host"], "ADA-PC")
        self.assertEqual(person["smb_path"], "Scans")
        self.assertIn("Email ada@example.com", added.text)
        self.assertIn("Network folder", added.text)
        saved = self.client.post(
            f"/address-book/{person['id']}/edit",
            content=urlencode([
                ("full_name", "Ada Lovelace"),
                ("destination", "email"),
                ("email", "ada@example.com"),
            ]),
            headers={"content-type": "application/x-www-form-urlencoded"},
            follow_redirects=True,
        )
        self.assertIn("Saved Ada Lovelace.", saved.text)
        person = self.engine.db.contact(person["id"])
        self.assertEqual(person["destination"], "email")
        self.assertEqual(person["smb_host"], "")
        self.assertNotIn('form="copier-send" checked', added.text)

    def test_a_windows_user_gets_a_folder_on_their_pc(self):
        from unittest.mock import patch
        from urllib.parse import urlencode
        from trakori.scanplace import Made
        computer = self.engine.db.remember_computer("FRONT-DESK", "10.0.0.40")
        account = self.engine.db.remember_account(computer, "Jane")
        page = self.client.get("/address-book")
        self.assertIn("The folder is already there", page.text)
        self.assertIn("Create it on a Windows PC", page.text)
        self.assertIn("This is a Mac", page.text)
        self.assertIn("Make Alias", page.text)
        self.assertIn("File Sharing", page.text)
        self.assertIn("Jane on FRONT-DESK", page.text)
        made = Made(host="FRONT-DESK", path="Jane Doe", local_path=r"C:\Users\Jane\Jane Doe", placed_shortcut=True)
        with patch("trakori.scanplace.create_on_windows", return_value=made) as called:
            added = self.client.post(
                "/address-book",
                content=urlencode([
                    ("full_name", "Jane Doe"),
                    ("destination", "smb"),
                    ("folder_mode", "windows"),
                    ("account_id", str(account)),
                    ("win_username", "Administrator"),
                    ("win_password", "desk-secret"),
                ]),
                headers={"content-type": "application/x-www-form-urlencoded"},
                follow_redirects=True,
            )
        self.assertEqual(called.call_args.args[:3], ("FRONT-DESK", "10.0.0.40", "Jane"))
        self.assertEqual(called.call_args.args[3:], ("Administrator", "desk-secret", "C", "Jane Doe"))
        self.assertIn('name="drive_letter"', page.text)
        self.assertIn("Choose a drive", page.text)
        self.assertNotIn("desk-secret", added.text)
        self.assertIn(r"\\FRONT-DESK\Jane Doe", added.text)
        self.assertIn(r"C:\Users\Jane\Jane Doe", added.text)
        self.assertIn("shortcut named Jane Doe on the desktop", added.text)
        person = self.engine.db.contacts()[0]
        self.assertEqual(person["smb_host"], "FRONT-DESK")
        self.assertEqual(person["smb_path"], "Jane Doe")
        self.assertEqual(person["smb_username"], "Administrator")
        self.assertEqual(person["smb_password"], "desk-secret")
        missing = self.client.post(
            "/address-book",
            content=urlencode([
                ("full_name", "Nobody"),
                ("destination", "smb"),
                ("folder_mode", "windows"),
                ("win_username", "Administrator"),
                ("win_password", "desk-secret"),
            ]),
            headers={"content-type": "application/x-www-form-urlencoded"},
            follow_redirects=True,
        )
        self.assertIn("Choose a Windows account", missing.text)
        self.assertEqual(len(self.engine.db.contacts()), 1)

    def test_removing_a_person_removes_the_folder_trakori_created(self):
        from unittest.mock import patch
        from urllib.parse import urlencode
        added = urlencode([
            ("full_name", "Jane Doe"),
            ("destination", "smb"),
            ("smb_host", "FRONT-DESK"),
            ("smb_path", "Jane Doe"),
            ("smb_username", "Administrator"),
            ("smb_password", "desk-secret"),
        ])
        self.client.post(
            "/address-book", content=added,
            headers={"content-type": "application/x-www-form-urlencoded"}, follow_redirects=True,
        )
        person = self.engine.db.contacts()[0]
        cleared = "The folder, the share, and the desktop shortcut were removed from FRONT-DESK."
        with patch("trakori.scanplace.remove_created", return_value=cleared) as called:
            gone = self.client.post(f"/address-book/{person['id']}/delete", follow_redirects=True)
        self.assertEqual(called.call_args.args, ("FRONT-DESK", "Jane Doe", "Administrator", "desk-secret"))
        self.assertIn(cleared, gone.text)
        self.assertNotIn("desk-secret", gone.text)
        self.assertNotIn("scan folder was kept", gone.text)
        self.assertEqual(self.engine.db.contacts(), [])

    def test_a_folder_stays_while_another_person_uses_it(self):
        from unittest.mock import patch
        from urllib.parse import urlencode
        for name in ("Jane Doe", "Ada Lovelace"):
            self.client.post(
                "/address-book",
                content=urlencode([
                    ("full_name", name),
                    ("destination", "smb"),
                    ("smb_host", "FRONT-DESK"),
                    ("smb_path", "Shared"),
                    ("smb_username", "Administrator"),
                    ("smb_password", "desk-secret"),
                ]),
                headers={"content-type": "application/x-www-form-urlencoded"},
                follow_redirects=True,
            )
        people = self.engine.db.contacts()
        with patch("trakori.scanplace.remove_created") as called:
            gone = self.client.post(f"/address-book/{people[0]['id']}/delete", follow_redirects=True)
        called.assert_not_called()
        self.assertIn("someone else", gone.text)
        self.assertEqual(len(self.engine.db.contacts()), 1)
        with patch("trakori.scanplace.remove_created", return_value="The share Shared was already gone from FRONT-DESK.") as called:
            gone = self.client.post(f"/address-book/{people[1]['id']}/delete", follow_redirects=True)
        called.assert_called_once()
        self.assertEqual(self.engine.db.contacts(), [])

    def test_turning_off_the_network_folder_removes_it_from_that_pc(self):
        from unittest.mock import patch
        from urllib.parse import urlencode
        self.client.post(
            "/address-book",
            content=urlencode([
                ("full_name", "Jane Doe"),
                ("destination", "email"),
                ("destination", "smb"),
                ("email", "jane@example.com"),
                ("smb_host", "FRONT-DESK"),
                ("smb_path", "Jane Doe"),
                ("smb_username", "Administrator"),
                ("smb_password", "desk-secret"),
            ]),
            headers={"content-type": "application/x-www-form-urlencoded"},
            follow_redirects=True,
        )
        person = self.engine.db.contacts()[0]
        cleared = "The folder, the share, and the desktop shortcut were removed from FRONT-DESK."
        with patch("trakori.scanplace.remove_created", return_value=cleared) as called:
            saved = self.client.post(
                f"/address-book/{person['id']}/edit",
                content=urlencode([
                    ("full_name", "Jane Doe"),
                    ("destination", "email"),
                    ("email", "jane@example.com"),
                ]),
                headers={"content-type": "application/x-www-form-urlencoded"},
                follow_redirects=True,
            )
        self.assertEqual(called.call_args.args, ("FRONT-DESK", "Jane Doe", "Administrator", "desk-secret"))
        self.assertIn(cleared, saved.text)
        self.assertNotIn("desk-secret", saved.text)
        person = self.engine.db.contact(person["id"])
        self.assertEqual(person["destination"], "email")
        self.assertEqual(person["smb_host"], "")

    def test_a_mac_keeps_the_steps_for_that_person(self):
        from urllib.parse import urlencode
        added = self.client.post(
            "/address-book",
            content=urlencode([
                ("full_name", "Jane Doe"),
                ("destination", "smb"),
                ("folder_mode", "mac"),
                ("mac_name", "JANE-MAC"),
                ("mac_account", "jane"),
                ("mac_username", "jane"),
                ("mac_password", "mac-secret"),
            ]),
            headers={"content-type": "application/x-www-form-urlencoded"},
            follow_redirects=True,
        )
        self.assertIn(r"\\JANE-MAC\jane\Public\Jane Doe", added.text)
        self.assertIn("turn on File Sharing", added.text)
        self.assertIn("alias", added.text)
        self.assertNotIn("mac-secret", added.text)
        person = self.engine.db.contacts()[0]
        self.assertEqual(person["smb_host"], "JANE-MAC")
        self.assertEqual(person["smb_path"], r"jane\Public\Jane Doe")
        refused = self.client.post(
            "/address-book",
            content=urlencode([
                ("full_name", "Bad Mac"),
                ("destination", "smb"),
                ("folder_mode", "mac"),
                ("mac_name", "JANE-MAC"),
                ("mac_account", "../jane"),
                ("mac_username", "jane"),
                ("mac_password", "mac-secret"),
            ]),
            headers={"content-type": "application/x-www-form-urlencoded"},
            follow_redirects=True,
        )
        self.assertIn("short name", refused.text)
        self.assertEqual(len(self.engine.db.contacts()), 1)

    def test_an_office_email_ending_is_added_to_each_new_person(self):
        from trakori.copiersync import finish_email, local_from_name
        self.assertEqual(local_from_name("Jane Mary Doe", "initial_last"), "jdoe")
        self.assertEqual(local_from_name("Jane Mary Doe", "first_dot_last"), "jane.doe")
        self.assertEqual(local_from_name("Jane Mary Doe", "initial_dot_last"), "j.doe")
        self.assertEqual(finish_email("Jane Doe", "other@place.com", "trakori.com", "initial_last", from_name=True), "other@place.com")
        page = self.client.get("/address-book")
        self.assertIn("Email for new people", page.text)
        self.assertIn("First letter, then the last name", page.text)
        self.assertIn("First name, a dot, then the last name", page.text)
        self.assertIn("First letter, a dot, then the last name", page.text)
        self.assertIn('addEventListener("input", fillAddress)', page.text)
        missing = self.client.post("/address-book/email-style", data={
            "email_domain": "", "email_pattern": "initial_last",
        }, follow_redirects=True)
        self.assertIn("Enter the email ending, such as trakori.com.", missing.text)
        saved = self.client.post("/address-book/email-style", data={
            "email_domain": "@Trakori.com", "email_pattern": "initial_last",
        }, follow_redirects=True)
        self.assertIn("New contacts will use that ending and that name pattern.", saved.text)
        self.assertIn("This fills in as you type the name.", saved.text)
        self.assertIn('value="trakori.com"', saved.text)
        added = self.client.post("/address-book", data={
            "full_name": "Jane Doe", "destination": "email", "email": "",
        }, follow_redirects=True)
        self.assertIn("Scans are emailed to jdoe@trakori.com.", added.text)
        typed = self.client.post("/address-book", data={
            "full_name": "John Smith", "destination": "email", "email": "john@other.com",
        }, follow_redirects=True)
        self.assertIn("Scans are emailed to john@other.com.", typed.text)
        local = self.client.post("/address-book", data={
            "full_name": "Ann Lee", "destination": "email", "email": "ann",
        }, follow_redirects=True)
        self.assertIn("Scans are emailed to ann@trakori.com.", local.text)
        person = next(item for item in self.engine.db.contacts() if item["full_name"] == "Jane Doe")
        edited = self.client.post(f"/address-book/{person['id']}/edit", data={
            "full_name": "Janet Doe", "destination": "email", "email": "jdoe@trakori.com",
        }, follow_redirects=True)
        self.assertIn("Saved Janet Doe.", edited.text)
        self.assertEqual(self.engine.db.contact(person["id"])["email"], "jdoe@trakori.com")

    def test_a_pulled_folder_joins_the_person_who_already_has_email(self):
        from trakori.copiersync import _take_email, _take_folder, _toshiba_refusal
        self.engine.db.add_contact("Jane Doe", "jane@example.com", "Jane_Doe", "42")
        self.assertEqual(
            _take_folder(self.engine.db, "Jane Doe", "JANE-PC", r"Users\Jane\Scans", "jane"),
            "joined",
        )
        people = self.engine.db.contacts()
        self.assertEqual(len(people), 1)
        self.assertEqual(people[0]["destination"], "both")
        self.assertEqual(people[0]["email"], "jane@example.com")
        self.assertEqual(people[0]["smb_host"], "JANE-PC")
        self.assertEqual(_take_email(self.engine.db, "Jane Doe", "jane@example.com"), "already")
        self.assertEqual(
            _take_folder(self.engine.db, "Jane Doe", "JANE-PC", r"Users\Jane\Scans", "jane", "folder-secret"),
            "already",
        )
        jane = self.engine.db.contacts()[0]
        self.assertEqual(jane["smb_username"], "jane")
        self.assertEqual(jane["smb_password"], "folder-secret")
        self.engine.db.add_contact("Gipsi Maye", "gipsi@example.com", "Gipsi_Maye", None)
        self.assertEqual(
            _take_folder(self.engine.db, "Gipsi K Maye", "GIPSI-PC", r"Users\Gipsi\Scans", "gipsi", "folder-secret"),
            "added",
        )
        pulled = next(row for row in self.engine.db.contacts() if row["full_name"] == "Gipsi K Maye")
        self.assertEqual(pulled["smb_password"], "folder-secret")
        page = self.client.get("/address-book")
        self.assertIn("password saved", page.text)
        self.assertIn('value="folder-secret"', page.text)
        self.assertIn(">Show<", page.text)
        gipsi = [row for row in self.engine.db.contacts() if str(row["full_name"]).startswith("Gipsi")]
        self.assertEqual(sorted(row["full_name"] for row in gipsi), ["Gipsi K Maye", "Gipsi Maye"])
        self.assertEqual(sorted(row["destination"] for row in gipsi), ["email", "smb"])
        self.assertIn("did not understand that sign-in", _toshiba_refusal("<Result>MODULE_ERROR</Result>"))
        self.assertEqual(
            _toshiba_refusal("<Result>STATUS_FAILED</Result>"),
            "The copier refused that admin user or password.",
        )
        from trakori.copierbook import (
            _HP_LOCK, _RICOH_LOCK, _canon_entries, _hp_locked, _kyocera_add_fields, _kyocera_failed, _login_failure, _ricoh_locked,
        )
        self.assertTrue(_ricoh_locked(b"You do not have privileges to access here"))
        self.assertIn("address book is locked", _RICOH_LOCK)
        self.assertEqual(
            _canon_entries('{id:2,tp:2,nm:"Ada Lovelace",ad:"ada@example.com"}'),
            [{"name": "Ada Lovelace", "email": "ada@example.com"}],
        )
        self.assertTrue(_hp_locked(b'<input name="PasswordTextBox"><input name="signInOk">'))
        self.assertFalse(_hp_locked(b'<a href="/hp/device/SignIn/Index">Sign In</a><h1>Address Book</h1>'))
        self.assertFalse(_hp_locked(b'<input name="PasswordTextBox" type="password"><h1>Address Book</h1>'))
        self.assertIn("address book is locked", _HP_LOCK)
        from trakori.copierbook import _HP_MAIL, _RICOH_MAIL, _canon_smtp_view, _kyocera_mail_links, _ricoh_mail_locked, _ricoh_smtp
        from unittest.mock import patch
        with patch("trakori.copierbook._confirm_sign_in") as signed:
            with patch("trakori.copierbook._request", side_effect=OSError("down")):
                with self.assertRaises(ValueError):
                    _ricoh_smtp("10.0.0.40", "admin", "secret")
            signed.assert_called_once()
            from trakori import copierbook as book
            book._FACTORY_MISSED.clear()
            signed.reset_mock()
            with patch("trakori.copierbook._request", side_effect=OSError("down")):
                with self.assertRaises(ValueError):
                    _ricoh_smtp("10.0.0.40", "", "")
            signed.assert_called_once()
            self.assertEqual(signed.call_args.args[2:], ("admin", "", "ricoh"))
        self.assertTrue(_ricoh_mail_locked(b"<script>smtpSendPort</script>"))
        self.assertFalse(_ricoh_mail_locked(b'<input name="smtpSendPort" value="25">smtp'))
        self.assertIn("mail settings are locked", _RICOH_MAIL)
        self.assertIn("mail page is locked", _HP_MAIL)
        canon_mail = _canon_smtp_view(
            '<input type="hidden" name="SMTP" value="mail.example.com">'
            '<input name="EMAIL" value="scan@example.com">'
            '<input name="SmtpAuthUrName" value="scanner">'
            '<input name="SmtpAuthUse" value="1">'
            '<input type="password" name="SmtpAuthPasswd" value="">'
        )
        self.assertEqual(canon_mail["host"], "mail.example.com")
        self.assertEqual(canon_mail["reply"], "scan@example.com")
        self.assertEqual(canon_mail["auth"], "On")
        self.assertTrue(canon_mail["password_set"])
        canon_secure = _canon_smtp_view(
            '<input type="hidden" name="SMTP" value="mail.example.com">'
            '<input type="hidden" name="SmtpAuthEncryp" value="0">'
            '<input name="SmtpAuthUse" value="1">'
        )
        self.assertEqual(canon_secure["security"], "Off")
        self.assertEqual(
            _kyocera_mail_links('<a href="/basic/AddrBook_Addr.htm">Book</a><a href="/basic/Netwk_SMTP.htm">Mail</a>'),
            ["/basic/Netwk_SMTP.htm"],
        )
        self.assertEqual(
            _kyocera_mail_links(
                "CheckId('../funcset/email/FuncSet_Email_EmailSet.htm',mes()[253])"
            ),
            ["../funcset/email/FuncSet_Email_EmailSet.htm"],
        )
        self.assertTrue(_kyocera_failed(b"<title>P048_Contact_BasicErr</title>"))
        filled = _kyocera_add_fields(
            '<form><input name="arg07_Name" value="name"><input name="hidden" value="hiddenvalue"></form>',
            {"full_name": "Ada Lovelace", "email": "ada@example.com"},
            "0031",
        )
        self.assertEqual(filled["arg08_Email"], "ada@example.com")
        self.assertEqual(filled["arg06_sID"], "0031")
        self.assertEqual(filled["hidden"], "")
        self.assertIn("did not show a sign-in page", _login_failure(404, b" 404 Page Not Found"))
        self.assertIn("did not show a sign-in page", _login_failure(500, b" 500 Internal Server Error"))
        self.assertEqual(_login_failure(200, b"<title>Home</title>"), "")
        self.assertIn("refused that admin", _login_failure(409, b'<p class="message message-error"></p>'))
        self.assertIn("refused that admin", _login_failure(200, b"Login failed. Check the password."))

    def test_a_kyocera_menu_click_opens_the_mail_model(self):
        from unittest.mock import patch
        from trakori.copierbook import _kyocera_smtp
        model = (
            "_pp.smtp_server_name = 'smtp.example.com';\n"
            "_pp.smtp_port_number = '587';\n"
            "_pp.smtp_server_timeout = '30';\n"
            "_pp.smtp_auth_protocol = 'On';\n"
            "_pp.smtp_auth_account = '2';\n"
            "_pp.smtp_login_user_name = 'scanner';\n"
            "_pp.sender_address = 'scan@example.com';\n"
            "_pp.smtp_security = 'STARTTLS';\n"
            "_pp.smtp_login_password = 'secret-value';\n"
        ).encode()

        def answer(_opener, url, *_args, **_kwargs):
            if "Start_Wlm.htm" in url:
                return 200, b"CheckId('../funcset/email/FuncSet_Email_EmailSet.htm',mes()[253])"
            if url.endswith("FuncSet_Email_EmailSet.model.htm"):
                return 200, model
            if "FuncSet_Email_EmailSet.htm" in url:
                return 200, (
                    b'<html><script src="../../../js/jssrc/model/funcset/email/'
                    b'FuncSet_Email_EmailSet.model.htm"></script></html>'
                )
            return 404, b""

        with patch("trakori.copierbook._confirm_sign_in"), \
                patch("trakori.copierbook._kyocera_origin", return_value="https://10.0.0.50"), \
                patch("trakori.copierbook._request", side_effect=answer):
            view = _kyocera_smtp("10.0.0.50", "Admin", "secret")
        self.assertEqual(view["host"], "smtp.example.com")
        self.assertEqual(view["port"], "587")
        self.assertEqual(view["user"], "scanner")
        self.assertEqual(view["reply"], "scan@example.com")
        self.assertEqual(view["security"], "STARTTLS")
        self.assertEqual(view["auth"], "On")
        self.assertEqual(view["password"], "secret-value")
        self.assertNotEqual(view["port"], "30")

        def locked(_opener, url, *_args, **_kwargs):
            if "Start_Wlm.htm" in url:
                return 200, b"CheckId('../funcset/email/FuncSet_Email_EmailSet.htm',mes()[253])"
            if "FuncSet_Email_EmailSet.htm" in url:
                return 200, b"<html><title>Logout</title>forced to logout</html>"
            return 404, b""

        with patch("trakori.copierbook._confirm_sign_in"), \
                patch("trakori.copierbook._kyocera_origin", return_value="https://10.0.0.50"), \
                patch("trakori.copierbook._request", side_effect=locked):
            with self.assertRaises(ValueError) as missed:
                _kyocera_smtp("10.0.0.50", "", "")
        self.assertIn("admin name and password", str(missed.exception))

    def test_kyocera_smtp_sends_the_password_in_both_fields(self):
        import urllib.parse
        from unittest.mock import patch
        from trakori.copierbook import (
            _KYO_PW_MASK, _kyocera_certificate_value, _kyocera_protocol_body,
            _kyocera_protocol_rejected, _kyocera_protocol_set_smtp, _kyocera_smtp_email,
            _kyocera_smtp_fields, write_smtp,
        )

        unchanged = _kyocera_smtp_fields("1", "smtp.example.com", "25", "scanner", None, "scan@example.com")
        self.assertIn(("arg07_SMTPLoginPwd", _KYO_PW_MASK), unchanged)
        self.assertIn(("SMTPLoginPwd", _KYO_PW_MASK), unchanged)
        self.assertIn(("SMTPProxyLoginPwd ", _KYO_PW_MASK), unchanged)
        opened = _kyocera_smtp_email("1", "10.0.0.8", "25", auth=False, account="scanner", smtp_password="mail-pass", sender="scan@example.com")
        self.assertIn(("arg05_SMTPAuthAs", "0"), opened)
        self.assertIn(("arg06_SMTPUserName", ""), opened)
        self.assertIn(("arg07_SMTPLoginPwd", _KYO_PW_MASK), opened)
        self.assertIn(("SMTPLoginPwd", _KYO_PW_MASK), opened)
        signed = _kyocera_smtp_email("1", "smtp.example.com", "587", auth=True, account="scanner", smtp_password="mail-pass", sender="scan@example.com")
        self.assertIn(("arg05_SMTPAuthAs", "3"), signed)
        self.assertIn(("SMTPLoginPwd", "mail-pass"), signed)
        protocol = _kyocera_protocol_set_smtp(
            [("arg01_TCPIP", "1"), ("arg19_SMTPEmail", "0"), ("arg20_SMTPSecurity", "9"), ("arg21_Other", "7"), ("hidden", "99")],
            on=True, security="off",
        )
        self.assertEqual(protocol, [
            ("arg01_TCPIP", "1"), ("arg19_SMTPEmail", "1"), ("arg20_SMTPSecurity", "2"),
            ("arg21_Other", "7"), ("hidden", "99"),
        ])
        echoed = (
            b"<form><input name='func' value='setProtocolSettings'>"
            b"<input name='okhtmfile' value='/nwkset/proset/NwkSet_ProSet_Rslt.htm'>"
            b"<input name='failhtmfile' value='/nwkset/proset/NwkSet_ProSet_Err.htm'>"
            b"<input type='radio' name='arg19_SMTPEmail' value='0' checked></form>"
        )
        self.assertTrue(_kyocera_protocol_rejected(echoed))
        self.assertFalse(_kyocera_protocol_rejected(b"NwkSet_ProSet_Rslt.htm"))
        self.assertTrue(_kyocera_protocol_rejected(b"NwkSet_ProSet_Err.htm"))
        self.assertFalse(_kyocera_protocol_rejected(b"MngSet_Rslt.htm"))
        self.assertTrue(_kyocera_protocol_rejected(b"MngSet_Err.htm"))
        self.assertEqual(_kyocera_certificate_value("1/0/2", ""), "1/0/2")
        self.assertEqual(_kyocera_certificate_value("1/0/2", "5"), "5/0/2")
        self.assertEqual(_kyocera_certificate_value("", "0"), "0/0/2")
        self.assertIn(
            "arg105_SMTPAutoCert=5%2F0%2F2",
            _kyocera_protocol_body("99", certificate="5/0/2").decode(),
        )

        protocol_page = (
            b"<html><form>"
            b'<input name="func" value="setProtocolSettings">'
            b'<input name="hidden" value="">'
            b'<input type="radio" name="arg01_TCPIP" value="1">'
            b'<input type="radio" name="arg01_TCPIP" value="0">'
            b'<input type="radio" name="arg19_SMTPEmail" value="1">'
            b'<input type="radio" name="arg19_SMTPEmail" value="0">'
            b'<select name="arg20_SMTPSecurity" id="arg20_SMTPSecurity">'
            b'<option value="0">STARTTLS</option>'
            b'<option value="1">TLS</option>'
            b'<option value="2">Off</option>'
            b'</select>'
            b'<input name="arg21_Other" value="">'
            b'<input name="submit001" value="Submit">'
            b'<script src="../../../js/jssrc/model/nwkset/proset/NwkSet_ProSet_ProSet.model.htm"></script>'
            b'<script src="../../../js/jssrc/view_model/nwkset/proset/NwkSet_ProSet_ProSet.viewmodel.js"></script>'
            b"</form></html>"
        )
        protocol_model = (
            b"_pp.hiddenvalue = '99';\n"
            b"_pp.arg01_TCPIP = '1';\n"
            b"_pp.arg19_SMTPEmail = '0';\n"
            b"_pp.arg20_SMTPSecurity = '0';\n"
            b"_pp.arg21_Other = '7';\n"
        )
        page = (
            b'<html><script src="../../../js/jssrc/model/funcset/email/'
            b'FuncSet_Email_EmailSet.model.htm"></script></html>'
        )
        menu = b"CheckId('../funcset/email/FuncSet_Email_EmailSet.htm',mes()[253])"
        before = (
            "_pp.hiddenvalue = '4821';\n"
            "_pp.smtp_server_name = 'old.example';\n"
            "_pp.smtp_port_number = '25';\n"
            "_pp.smtp_server_timeout = '30';\n"
            "_pp.smtp_login_user_name = 'scanner';\n"
            "_pp.sender_address = 'scan@example.com';\n"
            "_pp.smtp_login_password = '****************';\n"
        ).encode()
        after = before.replace(b"old.example", b"smtp.example.com").replace(
            b"_pp.smtp_port_number = '25';", b"_pp.smtp_port_number = '587';",
        ).replace(
            b"_pp.smtp_login_password = '****************';",
            b"_pp.smtp_login_password = 'mail-pass';\n"
            b"_pp.pop3_login_password = 'other-box';",
        )
        posted = {}

        def answer(_opener, url, _user, _password, data=None, *_args, **kwargs):
            if data and "nwkset/proset/set.cgi" in url:
                body = data.decode()
                posted["protocol"] = body
                posted["protocol_referer"] = kwargs.get("referer", "")
                posted.setdefault("protocols", []).append(body)
                if posted.get("protocol_fail"):
                    return 200, b"NwkSet_ProSet_Err.htm"
                if posted.get("protocol_security_fail") and "arg20_SMTPSecurity=1" in body:
                    return 200, b"NwkSet_ProSet_Err.htm"
                return 200, b"NwkSet_ProSet_Rslt.htm"
            if data:
                posted["url"] = url
                posted["body"] = data.decode()
                posted["referer"] = kwargs.get("referer", "")
                posted["origin"] = (kwargs.get("extra") or {}).get("Origin", "")
                if posted.get("fail"):
                    return 200, b"FuncSet_Email_Err.htm"
                return 200, (
                    b"<html>FuncSet_Email_Rslt.htm"
                    b"<input name='failhtmfile' value='/funcset/email/FuncSet_Email_Err.htm'>"
                    b"</html>"
                )
            if url.endswith("NwkSet_ProSet_ProSet.viewmodel.js"):
                return 200, (
                    b'a.arg20_SMTPSecurity=ko.observable("0");'
                    b'a.list=[{name:a.mes()[12],value:"0"},{name:a.mes()[871],value:"1"},'
                    b'{name:a.mes()[870],value:"3"}];'
                )
            if "NwkSet_ProSet_ProSet.model.htm" in url:
                if posted.get("cert_choice"):
                    return 200, protocol_model + b"_pp.arg105_SMTPAutoCert = '1/0/2';\n"
                return 200, protocol_model
            if url.endswith("NwkSet_ProSet_ProSet.htm"):
                return 200, protocol_page
            if "Start_Wlm.htm" in url:
                return 200, menu
            if url.endswith("FuncSet_Email_EmailSet.model.htm"):
                return 200, after if posted else before
            if "FuncSet_Email_EmailSet.htm" in url:
                return 200, page
            return 404, b""

        printer = {"brand": "Kyocera", "model": "TASKalfa 4054ci", "ip_address": "10.0.0.50"}
        changes = {
            "host": "smtp.example.com", "port": "587", "user": "scanner",
            "reply": "scan@example.com", "password": "mail-pass",
        }
        with patch("trakori.copierbook._confirm_sign_in"), \
                patch("trakori.copierbook._kyocera_origin", return_value="https://10.0.0.50"), \
                patch("trakori.copierbook._request", side_effect=answer):
            view = write_smtp(printer, "Admin", "", changes)
        pairs = urllib.parse.parse_qsl(posted["body"], keep_blank_values=True)
        self.assertEqual(posted["protocol"], _kyocera_protocol_body("99", on=True, security="off").decode())
        protocol_pairs = urllib.parse.parse_qsl(posted["protocol"], keep_blank_values=True)
        self.assertEqual(protocol_pairs.count(("arg19_SMTPEmail", "1")), 1)
        self.assertEqual(protocol_pairs.count(("arg20_SMTPSecurity", "2")), 1)
        self.assertIn(("hidden", "99"), protocol_pairs)
        self.assertIn(("func", "setProtocolSettings"), protocol_pairs)
        self.assertIn(("okhtmfile", "/nwkset/proset/MngSet_Rslt.htm"), protocol_pairs)
        self.assertIn(("arg08_LPD", "1"), protocol_pairs)
        self.assertTrue(posted["protocol_referer"].endswith("/nwkset/proset/NwkSet_ProSet_ProSet.htm"))
        self.assertTrue(posted["url"].endswith("/funcset/email/set.cgi"))
        self.assertIn("FuncSet_Email_EmailSet.htm", posted["referer"])
        self.assertEqual(posted["origin"], "https://10.0.0.50")
        self.assertEqual(pairs.count(("arg07_SMTPLoginPwd", "mail-pass")), 1)
        self.assertEqual(pairs.count(("SMTPLoginPwd", "mail-pass")), 1)
        self.assertIn(("SMTPProxyLoginPwd ", _KYO_PW_MASK), pairs)
        saved = dict(pairs)
        self.assertEqual(saved["func"], "setEmailSettings")
        self.assertEqual(saved["hidden"], "4821")
        self.assertEqual(saved["arg01_SMTPSrvName"], "smtp.example.com")
        self.assertEqual(saved["arg02_SMTPPortNum"], "587")
        self.assertEqual(saved["arg03_SMTPTimeout"], "30")
        self.assertEqual(saved["arg04_SMTPAuthProtocol"], "0")
        self.assertEqual(saved["arg05_SMTPAuthAs"], "3")
        self.assertEqual(saved["arg06_SMTPUserName"], "scanner")
        self.assertEqual(saved["arg13_SenderAddress"], "scan@example.com")
        self.assertNotIn(("SMTPProxyLoginPwd ", "mail-pass"), pairs)
        self.assertEqual(view["host"], "smtp.example.com")
        self.assertEqual(view["port"], "587")
        self.assertEqual(view["password"], "mail-pass")

        posted.clear()
        posted["cert_choice"] = True
        with patch("trakori.copierbook._confirm_sign_in"), \
                patch("trakori.copierbook._kyocera_origin", return_value="https://10.0.0.50"), \
                patch("trakori.copierbook._request", side_effect=answer):
            chosen = write_smtp(printer, "Admin", "", dict(changes, certificate="5"))
        self.assertEqual(chosen["host"], "smtp.example.com")
        chosen_pairs = urllib.parse.parse_qsl(posted["protocol"], keep_blank_values=True)
        self.assertIn(("arg105_SMTPAutoCert", "5/0/2"), chosen_pairs)
        self.assertIn(("arg19_SMTPEmail", "1"), chosen_pairs)
        self.assertIn(("arg08_LPD", "1"), chosen_pairs)

        posted.clear()
        with patch("trakori.copierbook._confirm_sign_in"), \
                patch("trakori.copierbook._kyocera_origin", return_value="https://10.0.0.50"), \
                patch("trakori.copierbook._request", side_effect=answer):
            secured = write_smtp(printer, "Admin", "", dict(changes, security="STARTTLS"))
        self.assertEqual(secured["host"], "smtp.example.com")
        self.assertEqual(len(posted["protocols"]), 1)
        self.assertEqual(
            posted["protocols"][0],
            _kyocera_protocol_body("99", on=True, security="starttls").decode(),
        )
        secured_pairs = urllib.parse.parse_qsl(posted["protocols"][0], keep_blank_values=True)
        self.assertIn(("arg20_SMTPSecurity", "0"), secured_pairs)
        self.assertIn(("arg19_SMTPEmail", "1"), secured_pairs)
        from trakori.copierbook import _kyocera_security_codes
        listed = (
            '<select name="arg20_SMTPSecurity">'
            '<option value="0">STARTTLS</option>'
            '<option value="1">TLS</option>'
            '<option value="2">Off</option></select>'
        )
        self.assertEqual(
            _kyocera_security_codes(listed),
            {"starttls": "0", "tls": "1", "off": "2"},
        )
        self.assertEqual(
            _kyocera_security_codes(
                'a.arg20_SMTPSecurity=1; a.list=[{value:"1",name:a.mes()[871]},{value:"3",name:a.mes()[870]}];'
            ),
            {"tls": "1", "starttls": "3", "off": "2"},
        )

        posted.clear()
        posted["protocol_fail"] = True
        with patch("trakori.copierbook._confirm_sign_in"), \
                patch("trakori.copierbook._kyocera_origin", return_value="https://10.0.0.50"), \
                patch("trakori.copierbook._request", side_effect=answer):
            with self.assertRaises(ValueError) as turned:
                write_smtp(printer, "Admin", "", changes)
        self.assertIn("did not turn SMTP on", str(turned.exception))
        self.assertTrue(posted["url"].endswith("/funcset/email/set.cgi"))

        posted.clear()
        posted["fail"] = True
        with patch("trakori.copierbook._confirm_sign_in"), \
                patch("trakori.copierbook._kyocera_origin", return_value="https://10.0.0.50"), \
                patch("trakori.copierbook._request", side_effect=answer):
            with self.assertRaises(ValueError) as caught:
                write_smtp(printer, "Admin", "", changes)
        self.assertIn("did not keep the SMTP password", str(caught.exception))

    def test_xerox_reads_the_management_service(self):
        import base64
        from unittest.mock import patch
        from trakori.copierbook import _xerox_addresses, _xerox_people, _xerox_smtp, _xerox_view, read_smtp

        book = (
            b'<GetAddressResponse>'
            b'<Address><Identifier>1</Identifier><AddressType>mail</AddressType>'
            b'<Name>Ada Lovelace</Name><Mail><GivenName>Ada</GivenName>'
            b'<Address>ada@example.com</Address></Mail></Address>'
            b'<Address><Identifier>2</Identifier><AddressType>server</AddressType>'
            b'<Name>Scans</Name><Server><Type>SMB</Type>'
            b'<Address>files.example</Address><Volume>share</Volume>'
            b'<UserName>scanner</UserName><Password>folder-secret</Password></Server></Address>'
            b'</GetAddressResponse>'
        )
        people = _xerox_addresses(book)
        self.assertEqual(people[0]["name"], "Ada Lovelace")
        self.assertEqual(people[0]["email"], "ada@example.com")
        self.assertEqual(people[1]["smb_host"], "files.example")
        self.assertEqual(people[1]["smb_path"], "share")
        self.assertEqual(people[1]["smb_username"], "scanner")
        self.assertEqual(people[1]["smb_password"], "folder-secret")
        view = _xerox_view({
            "SMTPServerAddress": "smtp.example.com",
            "MailAddress": "scan@example.com",
            "SMTPSSLMode": "STARTTLS",
            "SMTPAuthMode": "SMTPAuth",
            "SMTPAuthUser": "scanner",
            "SMTPAuthPassword": "mail-pass",
        }, "587")
        self.assertEqual(view["host"], "smtp.example.com")
        self.assertEqual(view["port"], "587")
        self.assertEqual(view["security"], "STARTTLS")
        self.assertEqual(view["auth"], "On")
        self.assertEqual(view["password"], "mail-pass")
        self.assertTrue(view["password_set"])

        config = (
            b'<GetAttributeResponse><Object name="mailProtocol">'
            b'<Attribute name="SMTPServerAddress" type="string">smtp.example.com</Attribute>'
            b'<Attribute name="MailAddress" type="string">scan@example.com</Attribute>'
            b'<Attribute name="SMTPSSLMode" type="string">OFF</Attribute>'
            b'<Attribute name="SMTPAuthMode" type="string">None</Attribute>'
            b'<Attribute name="SMTPAuthUser" type="string"></Attribute>'
            b'<Attribute name="SMTPAuthPassword" type="string">****</Attribute>'
            b'</Object></GetAttributeResponse>'
        )
        resource = (
            b'<GetSystemResourceResponse><Resource><Label>SmtpInfoPortNum</Label>'
            b'<Value><UnsignedIntValue>25</UnsignedIntValue></Value></Resource>'
            b'</GetSystemResourceResponse>'
        )
        posted = {}

        def answer(_opener, url, _user, _password, data=None, *_args, **_kwargs):
            posted.setdefault("urls", []).append(url)
            if url.endswith("/LOGIN.cmd"):
                posted["login"] = data.decode()
                return 200, b'{"result":"0"}'
            if "StatusConfig" in url:
                return 200, config
            if "SystemResource" in url:
                return 200, resource
            if "AddressBook" in url:
                return 200, book
            return 404, b""

        printer = {"brand": "Xerox", "model": "VersaLink C7125", "ip_address": "10.0.0.95"}
        with patch("trakori.copierbook._request", side_effect=answer):
            pulled = read_smtp(printer, "admin", "1111")
            listed = _xerox_people("10.0.0.95")
        self.assertEqual(pulled["host"], "smtp.example.com")
        self.assertEqual(pulled["port"], "25")
        self.assertEqual(pulled["security"], "Off")
        self.assertEqual(pulled["auth"], "Off")
        self.assertTrue(pulled["password_set"])
        import urllib.parse
        login = dict(urllib.parse.parse_qsl(posted["login"]))
        self.assertEqual(login["NAME"], base64.b64encode(b"admin").decode())
        self.assertEqual(login["PSW"], base64.b64encode(b"1111").decode())
        self.assertTrue(any(url.endswith("/ssm/Management/StatusConfig") for url in posted["urls"]))
        self.assertEqual(listed[0]["email"], "ada@example.com")

        def refuse(_opener, url, _user, _password, data=None, *_args, **_kwargs):
            if url.endswith("/LOGIN.cmd"):
                return 200, b'{"result":"1"}'
            return 404, b""

        with patch("trakori.copierbook._request", side_effect=refuse):
            with self.assertRaises(ValueError) as refused:
                read_smtp(printer, "admin", "nope")
        self.assertIn("refused that admin user or password", str(refused.exception))

        def shell(_opener, url, _user, _password, data=None, *_args, **_kwargs):
            return 200, b"<html>address book</html>"

        with patch("trakori.copierbook._request", side_effect=shell):
            with self.assertRaises(ValueError) as hidden:
                _xerox_people("10.0.0.95")
        self.assertIn("did not show an address book", str(hidden.exception))

    def test_versalink_reads_smtp_from_mail_protocol(self):
        from unittest.mock import patch
        from trakori.copierbook import _xerox_attributes, read_smtp

        captured = (
            '<env:Envelope xmlns:env="http://schemas.xmlsoap.org/soap/envelope/"><env:Body>'
            '<GetAttributeResponse xmlns="http://www.fujixerox.co.jp/2003/12/ssm/management/statusConfig">'
            '<Object name="urn:fujixerox:names:ssm:1.0:management:mailProtocol">'
            '<Attribute name="OutgoingStatus" type="boolean">true</Attribute>'
            '<Attribute name="MailAddress" type="string">xerox@speiserorg.com</Attribute>'
            '<Attribute name="SMTPServerAddress" type="string">smtp.office365.com</Attribute>'
            '<Attribute name="SMTPServerPort" type="nonNegativeInteger">587</Attribute>'
            '<Attribute name="SMTPAuthMode" type="string">SMTPAuth</Attribute>'
            '<Attribute name="SMTPAuthUser" type="string">xerox@speiserorg.com</Attribute>'
            '<Attribute name="SMTPSSLMode" type="string">STARTTLS_REQ</Attribute>'
            "</Object></GetAttributeResponse></env:Body></env:Envelope>"
        ).encode()
        attrs = _xerox_attributes(captured)
        self.assertEqual(attrs["SMTPServerAddress"], "smtp.office365.com")
        self.assertEqual(attrs["SMTPServerPort"], "587")
        self.assertEqual(attrs["SMTPSSLMode"], "STARTTLS_REQ")
        self.assertEqual(attrs["SMTPAuthMode"], "SMTPAuth")
        self.assertEqual(attrs["MailAddress"], "xerox@speiserorg.com")
        self.assertEqual(attrs["SMTPAuthUser"], "xerox@speiserorg.com")

        posted = {}

        def answer(_opener, url, _user, _password, data=None, *_args, **_kwargs):
            posted.setdefault("urls", []).append(url)
            if url.endswith("/LOGIN.cmd"):
                return 200, b'{"result":"0"}'
            if "StatusConfig" in url:
                posted["config"] = (data or b"").decode("utf-8", "replace")
                return 200, captured
            return 404, b""

        printer = {"brand": "Xerox", "model": "VersaLink C7125", "ip_address": "10.0.0.95"}
        with patch("trakori.copierbook._request", side_effect=answer):
            pulled = read_smtp(printer, "admin", "1111")
        self.assertEqual(pulled["host"], "smtp.office365.com")
        self.assertEqual(pulled["port"], "587")
        self.assertEqual(pulled["security"], "STARTTLS")
        self.assertEqual(pulled["auth"], "On")
        self.assertEqual(pulled["user"], "xerox@speiserorg.com")
        self.assertEqual(pulled["reply"], "xerox@speiserorg.com")
        self.assertTrue(any(url.endswith("/ssm/Management/StatusConfig") for url in posted["urls"]))
        self.assertIn("urn:fujixerox:names:ssm:1.0:management:mailProtocol", posted["config"])
        self.assertIn("GetAttribute", posted["config"])
        self.assertFalse(any("NetworkUtility/SMTP" in url for url in posted["urls"]))

    def test_versalink_writes_smtp_to_mail_protocol(self):
        from unittest.mock import patch
        from trakori.copierbook import write_smtp

        current = (
            '<GetAttributeResponse xmlns="http://www.fujixerox.co.jp/2003/12/ssm/management/statusConfig">'
            '<Object name="urn:fujixerox:names:ssm:1.0:management:mailProtocol">'
            '<Attribute name="MailAddress" type="string">xerox@speiserorg.com</Attribute>'
            '<Attribute name="SMTPServerAddress" type="string">smtp.office365.com</Attribute>'
            '<Attribute name="SMTPServerPort" type="nonNegativeInteger">587</Attribute>'
            '<Attribute name="SMTPAuthMode" type="string">SMTPAuth</Attribute>'
            '<Attribute name="SMTPAuthUser" type="string">xerox@speiserorg.com</Attribute>'
            '<Attribute name="SMTPSSLMode" type="string">STARTTLS_REQ</Attribute>'
            "</Object></GetAttributeResponse>"
        ).encode()
        saved = (
            '<GetAttributeResponse xmlns="http://www.fujixerox.co.jp/2003/12/ssm/management/statusConfig">'
            '<Object name="urn:fujixerox:names:ssm:1.0:management:mailProtocol">'
            '<Attribute name="MailAddress" type="string">scans@example.com</Attribute>'
            '<Attribute name="SMTPServerAddress" type="string">10.0.0.20</Attribute>'
            '<Attribute name="SMTPServerPort" type="nonNegativeInteger">2525</Attribute>'
            '<Attribute name="SMTPAuthMode" type="string">SMTPAuth</Attribute>'
            '<Attribute name="SMTPAuthUser" type="string">trakori</Attribute>'
            '<Attribute name="SMTPSSLMode" type="string">OFF</Attribute>'
            "</Object></GetAttributeResponse>"
        ).encode()
        posted = {"gets": 0}

        def answer(_opener, url, _user, _password, data=None, *_args, **_kwargs):
            posted.setdefault("urls", []).append(url)
            text = (data or b"").decode("utf-8", "replace")
            if url.endswith("/LOGIN.cmd"):
                return 200, b'{"result":"0"}'
            if "StatusConfig" in url and "SetAttribute" in text:
                posted["set"] = text
                return 200, b'<SetAttributeResponse><SetAttributeResult status="success"/></SetAttributeResponse>'
            if "StatusConfig" in url:
                posted["gets"] += 1
                return 200, saved if posted.get("set") else current
            return 404, b""

        printer = {"brand": "Xerox", "model": "VersaLink C7125", "ip_address": "10.0.0.95"}
        changes = {
            "host": "10.0.0.20",
            "port": "2525",
            "security": "none",
            "reply": "scans@example.com",
            "user": "trakori",
            "password": "mail-secret",
            "auth": "SMTP",
        }
        with patch("trakori.copierbook._request", side_effect=answer):
            written = write_smtp(printer, "admin", "1111", changes)
        self.assertEqual(written["host"], "10.0.0.20")
        self.assertEqual(written["port"], "2525")
        self.assertEqual(written["security"], "Off")
        self.assertEqual(written["auth"], "On")
        self.assertEqual(written["user"], "trakori")
        self.assertEqual(written["reply"], "scans@example.com")
        self.assertTrue(written["password_set"])
        self.assertIn("SetAttribute", posted["set"])
        self.assertIn("urn:fujixerox:names:ssm:1.0:management:mailProtocol", posted["set"])
        self.assertIn("10.0.0.20", posted["set"])
        self.assertIn("2525", posted["set"])
        self.assertIn(">OFF<", posted["set"])
        self.assertIn(">SMTPAuth<", posted["set"])
        self.assertNotIn("/properties/protocols/smtp", "".join(posted["urls"]))

    def test_xerox_stores_a_contact_with_add_contact(self):
        from unittest.mock import patch
        from trakori.copierbook import _xerox_add_soap, push_people

        person = {
            "full_name": "Ada Lovelace",
            "email": "ada@example.com",
            "destination": "both",
            "smb_host": "files.example",
            "smb_path": "scans",
            "smb_username": "scanner",
            "smb_password": "folder-secret",
        }
        soap = _xerox_add_soap(person)
        self.assertIn(">Ada Lovelace<", soap)
        self.assertIn(">Lovelace<", soap)
        self.assertIn(">Ada<", soap)
        self.assertIn(">ada@example.com<", soap)
        self.assertIn(">SMB<", soap)
        self.assertIn(">files.example<", soap)
        self.assertIn(">445<", soap)
        self.assertIn(">scanner<", soap)
        self.assertIn(">folder-secret<", soap)
        self.assertIn(">//files.example<", soap)
        self.assertIn(">/scans<", soap)
        self.assertIn("AddContact", soap)
        posted = {}

        def answer(_opener, url, _user, _password, data=None, *_args, **kwargs):
            posted.setdefault("urls", []).append(url)
            if url.endswith("/LOGIN.cmd"):
                return 200, b'{"result":"0"}'
            if url.endswith("/ssm/Management/Contact"):
                posted["soap"] = data.decode()
                posted["action"] = (kwargs.get("extra") or {}).get("SOAPAction", "")
                posted["referer"] = kwargs.get("referer", "")
                if posted.get("fault"):
                    return 200, b"<soap:Fault><faultstring>no</faultstring></soap:Fault>"
                if posted.get("missing"):
                    return 404, b""
                return 200, b"<AddContactResponse/>"
            return 404, b""

        printer = {"brand": "Xerox", "model": "VersaLink C7125", "ip_address": "10.0.0.95"}
        with patch("trakori.copierbook._request", side_effect=answer):
            message = push_people(printer, [person], "admin", "secret")
        self.assertEqual(message, "Sent 1 person to the Xerox address book.")
        self.assertTrue(posted["urls"][0].endswith("/LOGIN.cmd"))
        self.assertTrue(posted["urls"][1].endswith("/ssm/Management/Contact"))
        self.assertNotIn("/addressbook", posted["urls"][1])
        self.assertIn("#AddContact", posted["action"])
        self.assertTrue(posted["referer"].endswith("/addressbook/index.html"))
        self.assertEqual(posted["soap"], soap)
        posted["fault"] = True
        with patch("trakori.copierbook._request", side_effect=answer):
            with self.assertRaises(ValueError) as faulted:
                push_people(printer, [person], "admin", "secret")
        self.assertIn("did not store Ada Lovelace", str(faulted.exception))
        posted["fault"] = False
        posted["missing"] = True
        with patch("trakori.copierbook._request", side_effect=answer):
            with self.assertRaises(ValueError) as missing:
                push_people(printer, [person], "admin", "secret")
        self.assertIn("did not store Ada Lovelace", str(missing.exception))
        self.assertNotIn("HTTP 404", str(missing.exception))

    def test_a_kyocera_sign_in_uses_the_menu_form(self):
        import http.cookiejar
        from unittest.mock import patch
        from trakori.copierbook import _kyocera_sign_in, _rtl_opener, _smtp_role
        from trakori.copierbook import _kyocera_view
        self.assertEqual(_smtp_role("arg07_SMTPLoginPwd"), "password")
        self.assertEqual(_smtp_role("smtpServerName"), "host")
        self.assertEqual(_smtp_role("smtpUserName"), "user")
        coded = _kyocera_view(
            b"_pp.smtp_server_name = 'smtp.example.com';"
            b"_pp.smtp_security = '_smtp_tls';"
            b"_pp.smtp_auth_protocol = '_mode_on';"
        )
        self.assertEqual(coded["security"], "STARTTLS")
        self.assertEqual(coded["auth"], "On")
        from trakori.copierbook import smtp_from_document
        page = (
            b'<input name="smtpServer" value="smtp.example.com">'
            b'<input type="password" name="arg07_SMTPLoginPwd" value="full">'
            b'<input type="password" name="arg08_SMTPLoginPass" value="full&#39;word&amp;more">'
        )
        self.assertEqual(smtp_from_document(page)["password"], "full'word&more")
        script = b"_pp.smtp_server_name = 'smtp.example.com';\n_pp.smtpLoginPassword = 'ab\\'cd';"
        self.assertEqual(smtp_from_document(script)["password"], "ab'cd")
        from trakori.copiersmtp import describe
        omitted = {
            "host": "smtp.example.com", "port": "587", "user": "scanner",
            "reply": "scan@example.com", "security": "STARTTLS", "auth": "On",
            "password": "", "password_set": False,
        }
        self.assertIn("does not send its mail password", describe(omitted, pulled=True))
        posted = {}

        def answer(opener, url, _user, _password, data=None, content_type=None, basic=True, referer=""):
            if data:
                posted["body"] = data.decode()
                posted["referer"] = referer
                for handler in opener.handlers:
                    jar = getattr(handler, "cookiejar", None)
                    if jar is None:
                        continue
                    jar.set_cookie(http.cookiejar.Cookie(
                        version=0, name="level", value="1", port=None, port_specified=False,
                        domain="10.0.0.50", domain_specified=True, domain_initial_dot=False,
                        path="/", path_specified=True, secure=False, expires=None,
                        discard=True, comment=None, comment_url=None, rest={},
                    ))
            if url.endswith("Start_Wlm.model.htm"):
                return 200, b"_pp.f_getAuthModeIndex = '_mode_off';"
            return 200, b"<html></html>"

        opener = _rtl_opener("10.0.0.50")
        with patch("trakori.copierbook._kyocera_origin", return_value="https://10.0.0.50"), \
                patch("trakori.copierbook._request", side_effect=answer):
            _kyocera_sign_in(opener, "10.0.0.50", "Admin", "secret")
        self.assertIn("func=authLogin", posted["body"])
        self.assertIn("arg03_LoginType=_mode_off", posted["body"])
        self.assertIn("arg04_LoginFrom=_wlm_login", posted["body"])
        self.assertIn("arg01_UserName=Admin", posted["body"])
        self.assertEqual(posted["referer"], "https://10.0.0.50/startwlm/Start_Wlm.htm")

        def refused(opener, url, _user, _password, data=None, content_type=None, basic=True, referer=""):
            if url.endswith("Start_Wlm.model.htm"):
                return 200, b"_pp.f_getAuthModeIndex = '_mode_off';"
            return 200, b"<html></html>"

        with patch("trakori.copierbook._kyocera_origin", return_value="https://10.0.0.50"), \
                patch("trakori.copierbook._request", side_effect=refused):
            with self.assertRaises(ValueError) as missed:
                _kyocera_sign_in(_rtl_opener("10.0.0.50"), "10.0.0.50", "Admin", "secret")
        self.assertIn("refused that admin", str(missed.exception))

    def test_a_kyocera_address_list_is_not_the_blank_template(self):
        from trakori.copierbook import _kyocera_contact, _kyocera_rows, _kyocera_slots, _kyocera_token
        listed = _kyocera_rows(
            b'{"dataList":[{"AddrNumber":"11","AddrType":"O\\\'Hara"},'
            b'{"AddrNumber":"12","AddrType":"Ada Lovelace"},]}'
        )
        self.assertEqual([row["name"] for row in listed], ["O'Hara", "Ada Lovelace"])
        template = _kyocera_rows(
            b'{"dataList":[{"AddrNumber":"0","AddrType":"x"},{"AddrNumber":"0","AddrType":"y"}]}'
        )
        self.assertEqual(template, [])
        self.assertEqual(_kyocera_slots("_pp.emptyMemoryId = '0007/0008/0010';"), ["0007", "0008", "0010"])
        self.assertEqual(
            _kyocera_contact("_pp.name = 'Ada Lovelace';\n_pp.emailAddress = 'ada@example.com';"),
            {"name": "Ada Lovelace", "email": "ada@example.com"},
        )
        folder = _kyocera_contact(
            "_pp.name = 'Scans';\n_pp.smbHostName = 'files.example';\n"
            "_pp.smbPathName = 'share';\n_pp.smbLoginName = 'scanner';\n"
            "_pp.smbPassword = 'folder-secret';"
        )
        self.assertEqual(folder["smb_host"], "files.example")
        self.assertEqual(folder["smb_password"], "folder-secret")
        self.assertEqual(_kyocera_token("_pp.hiddenvalue = '12345';"), "12345")
        self.assertEqual(_kyocera_token("_pp.hiddenvalue = 'hiddenvalue';"), "")
        from unittest.mock import patch
        from trakori.copierbook import _COPIER_ORIGIN, _kyocera_one, _origins, _remember_origin
        _COPIER_ORIGIN.clear()
        self.assertEqual(_origins("10.0.0.50", "hp"), ("https://10.0.0.50", "http://10.0.0.50"))
        _remember_origin("http://10.0.0.50/hp/device/AddressBook/Index")
        self.assertEqual(_origins("10.0.0.50", "hp"), ("http://10.0.0.50", "https://10.0.0.50"))
        _COPIER_ORIGIN.clear()
        seen = []

        def model_only(_opener, url, *_args, **_kwargs):
            seen.append(url)
            if url.endswith(".model.htm?arg1=1&arg2=0&arg3=&arg4=1&arg5=12&arg6=0&arg50=0"):
                return 200, b"_pp.name = 'Ada Lovelace';\n_pp.emailAddress = 'ada@example.com';"
            return 404, b""

        with patch("trakori.copierbook._request", side_effect=model_only):
            person = _kyocera_one(object(), "https://10.0.0.50", "https://10.0.0.50/basic/AddrBook_Addr.htm", "12")
        self.assertEqual(person["email"], "ada@example.com")
        self.assertEqual(len(seen), 1)
        self.assertIn(".model.htm", seen[0])

    def test_a_slow_kyocera_save_counts_when_the_name_lands(self):
        from unittest.mock import patch
        from trakori.copierbook import _kyocera_store

        def answer(opener, url, user, password, data=None, content_type=None, basic=True, referer="", timeout=8):
            if url.endswith("set.cgi"):
                raise TimeoutError("timed out")
            if "jsonmodel" in url:
                return 200, b'{"dataList":[{"AddrNumber":"20","AddrType":"Ada Lovelace"}]}'
            if url.endswith("NewCntct_Prpty.model.htm?arg1=1&arg2=0&arg3=&arg4=0&arg5=&arg6=&arg50=0"):
                return 200, b"_pp.emptyMemoryId = '0020/0021';\n_pp.hiddenvalue = '99';"
            return 200, b'<form><input name="hidden" value="hiddenvalue"></form>'

        with patch("trakori.copierbook._signed_opener", return_value=object()), \
                patch("trakori.copierbook._kyocera_origin", return_value="https://10.0.0.4"), \
                patch("trakori.copierbook._request", side_effect=answer):
            _kyocera_store(
                "10.0.0.4",
                [{"full_name": "Ada Lovelace", "email": "ada@example.com"}],
                "Admin", "secret",
            )

        def missed(opener, url, user, password, data=None, content_type=None, basic=True, referer="", timeout=8):
            if url.endswith("set.cgi"):
                raise TimeoutError("timed out")
            if "jsonmodel" in url:
                return 200, b'{"dataList":[{"AddrNumber":"20","AddrType":"Someone Else"}]}'
            if "NewCntct_Prpty.model" in url:
                return 200, b"_pp.emptyMemoryId = '0020/';\n_pp.hiddenvalue = '99';"
            return 200, b"<form></form>"

        with patch("trakori.copierbook._signed_opener", return_value=object()), \
                patch("trakori.copierbook._kyocera_origin", return_value="https://10.0.0.4"), \
                patch("trakori.copierbook._request", side_effect=missed):
            with self.assertRaises(ValueError) as failure:
                _kyocera_store(
                    "10.0.0.4",
                    [{"full_name": "Ada Lovelace", "email": "ada@example.com"}],
                    "Admin", "secret",
                )
        self.assertIn("did not store Ada Lovelace", str(failure.exception))

    def test_a_kyocera_one_touch_key_points_at_the_saved_address(self):
        from trakori.copierbook import _kyocera_one_touch_fields, _kyocera_slots
        fields = dict(_kyocera_one_touch_fields(3, "20", "Ada Lovelace", "81"))
        self.assertEqual(fields["func"], "setOneTouchKeyProperty")
        self.assertEqual(fields["arg02"], "3")
        self.assertEqual(fields["arg04"], "2")
        self.assertEqual(fields["arg05"], "20")
        self.assertEqual(fields["arg03_OneTouchName"], "Ada Lovelace")
        self.assertEqual(fields["hidden"], "81")
        self.assertEqual(_kyocera_slots("_pp.emptyMemoryId = '0003/0004';"), ["0003", "0004"])
        self.assertEqual(_kyocera_slots("no list"), [])

    def test_a_canon_save_opens_address_list_01_first(self):
        from unittest.mock import patch
        from trakori.copierbook import _canon_store

        posted = {}

        def answer(opener, url, user, password, data=None, content_type=None, basic=True, referer="", timeout=8):
            if "alframe.cgi" in url:
                posted["choose"] = (data or b"").decode()
                return 200, b"<html></html>"
            if url.endswith("albody.cgi"):
                return 200, (
                    b'<html>Address Book<form name="SUBMIT_FORM">'
                    b'<input name="Token" value="7"><input name="AID" value="1"></form></html>'
                )
            if "aprop.cgi" in url:
                posted["open"] = (data or b"").decode()
                return 200, (
                    b'<html>anewadrs.cgi<form name="SUBMIT_FORM">'
                    b'<input name="Token" value="7"><input name="AID" value="1">'
                    b'<input name="AIDX" value="0"></form></html>'
                )
            if "anewadrs.cgi" in url:
                return 200, b'{id:9,tp:2,nm:"Ada Lovelace",ad:"ada@example.com"}'
            return 200, (
                b'<form name="SUBMIT_FORM"><input name="AID" value="0">'
                b'<input name="FILTER_ID" value="0"></form>'
            )

        listed = 'address book {id:2,tp:2,nm:"Someone",ad:"someone@example.com"}'
        with patch("trakori.copierbook._canon_list", return_value=(object(), listed)), \
                patch("trakori.copierbook._request", side_effect=answer):
            _canon_store("10.2.10.20", [{"full_name": "Ada Lovelace", "email": "ada@example.com"}])
        self.assertIn("AID=1", posted["choose"])
        self.assertIn("AMOD=1", posted["open"])
        self.assertIn("ACLS=2", posted["open"])

        def refused(opener, url, user, password, data=None, content_type=None, basic=True, referer="", timeout=8):
            if "anewadrs.cgi" in url:
                return 200, b'<form name="ERR_SUBMIT_FORM"></form>'
            return answer(opener, url, user, password, data, content_type, basic, referer, timeout)

        with patch("trakori.copierbook._canon_list", return_value=(object(), listed)), \
                patch("trakori.copierbook._request", side_effect=refused):
            with self.assertRaises(ValueError) as failure:
                _canon_store("10.2.10.20", [{"full_name": "Ada Lovelace", "email": "ada@example.com"}])
        self.assertIn("did not store Ada Lovelace", str(failure.exception))

    def test_a_network_folder_can_be_edited_and_sent(self):
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from unittest.mock import patch
        from urllib.parse import parse_qs

        from trakori.copiersync import push

        self.engine.db.upsert_printer({
            "id": "prn_lex", "brand": "Universal", "model": "Lexmark CX950se",
            "serial_number": "LX1", "mac_address": "aa:bb:cc:dd:ee:22", "ip_address": "10.5.0.136",
            "driver_name": "Xerox Global Print Driver PCL6", "shared_name": "Lexmark", "status": "DISCOVERED",
        })
        added = self.client.post("/address-book", data={
            "full_name": "Jane Doe", "destination": "smb", "smb_host": "",
            "smb_path": r"\\JANE-PC\Users\Jane\Scans", "smb_username": "jane", "smb_password": "folder-secret",
        }, follow_redirects=True)
        self.assertIn(r"\\JANE-PC\Users\Jane\Scans", added.text)
        self.assertIn('value="folder-secret"', added.text)
        self.assertIn(">Show<", added.text)
        self.assertIn("Email scan", added.text)
        self.assertIn("Network folder (SMB)", added.text)
        person = self.engine.db.contacts()[0]
        self.assertEqual(person["destination"], "smb")
        self.assertEqual(person["smb_host"], "JANE-PC")
        self.assertEqual(person["smb_path"], r"Users\Jane\Scans")
        saved = self.client.post(f"/address-book/{person['id']}/edit", data={
            "full_name": "Jane Doe", "destination": "smb", "smb_host": "JANE-PC",
            "smb_path": r"Users\Jane\Desk", "smb_username": "jane", "smb_password": "",
        }, follow_redirects=True)
        self.assertIn("Saved Jane Doe.", saved.text)
        person = self.engine.db.contact(person["id"])
        self.assertEqual(person["smb_path"], r"Users\Jane\Desk")
        self.assertEqual(person["smb_password"], "folder-secret")
        listed = self.client.get("/api/address-book").json()
        self.assertTrue(listed[0]["password_set"])
        self.assertNotIn("smb_password", listed[0])
        seen = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if "EditShortcutNetworkFolder" in self.path:
                    html = """
                    <div panel-data-node="EditShortcutNetworkFolder">
                    <li data-node="ShortcutName"><span class="translated">Shortcut name</span></li>
                    <li data-node="ShareAddress"><span class="translated">Address</span></li>
                    <li data-node="SharePath"><span class="translated">Share path</span></li>
                    <li data-node="Login"><span class="translated">User name</span></li>
                    <li data-node="Secret"><span class="translated">Password</span></li>
                    </div>
                    """
                    self._ok({"html": html, "nodes": {}})
                    return
                if "ShortcutList" in self.path:
                    rows = [{"id": 7, "name": "Jane Doe"}] if seen else []
                    self._ok({"nodes": {"settings": {"SHORTCUT_LIST": {"data": rows, "total": len(rows)}}}})
                    return
                self._ok({"nodes": {"settings": {"CONTACT_LIST": {"data": [], "total": 0}}}})

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                fields = parse_qs(self.rfile.read(length).decode())
                if self.path.startswith("/webglue/session/create"):
                    self._ok({"status": 0, "sessionId": "sid", "sessionKey": "skey"})
                    return
                data = json.loads(fields["data"][0])
                seen.append({"node": fields["c"][0], "new": fields["tableEditId"][0], "fields": data})
                self._ok({"QueryParams": {"tableEditId": 7}, "RC": {"error": [""], "status": 0}})

            def _ok(self, payload):
                body = json.dumps(payload).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format, *args):
                return

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            def url(ip, path, scheme="http"):
                return f"http://127.0.0.1:{port}{path}"

            with patch("trakori.copiersync._device_url", side_effect=url):
                message = push({
                    "brand": "Universal", "model": "Lexmark CX950se", "ip_address": "10.5.0.136",
                }, [person], "10.5.0.131", "admin", "secret")
        finally:
            server.shutdown()
        self.assertEqual(message, "Sent 1 person to the Lexmark address book.")
        self.assertEqual(seen[0]["node"], "EditShortcutNetworkFolder")
        self.assertEqual(seen[0]["new"], "new")
        self.assertEqual(seen[0]["fields"]["ShortcutName"], "Jane Doe")
        self.assertEqual(seen[0]["fields"]["ShareAddress"], "JANE-PC")
        self.assertEqual(seen[0]["fields"]["SharePath"], r"Users\Jane\Desk")
        self.assertEqual(seen[0]["fields"]["Login"], "jane")
        self.assertEqual(seen[0]["fields"]["Secret"], "folder-secret")

    def test_smtp_can_be_pulled_from_and_sent_to_the_chosen_copier(self):
        from unittest.mock import patch
        from trakori.copiersmtp import _parse, _view, describe, push_smtp
        self.engine.db.upsert_printer({
            "id": "prn_lex", "brand": "Universal", "model": "Lexmark CX950se",
            "serial_number": "LX1", "mac_address": "aa:bb:cc:dd:ee:22", "ip_address": "10.5.0.136",
            "driver_name": "Xerox Global Print Driver PCL6", "shared_name": "Lexmark", "status": "ONLINE",
        })
        scans = self.client.get("/scans")
        self.assertIn("Find a scan, person, or file", scans.text)
        self.assertIn("Every person", scans.text)
        self.assertIn("Last 7 days", scans.text)
        self.assertIn("Copier username", scans.text)
        self.assertIn('name="admin_password"', scans.text)
        self.assertIn("They are not the mail account.", scans.text)
        self.assertIn("Fully supported machines", scans.text)
        self.assertIn("Open relay", scans.text)
        self.assertIn("Closed relay", scans.text)
        self.assertIn("Copier mail settings", scans.text)
        self.assertIn("saving it here, and emailing it", scans.text)
        self.assertIn("Office sending domain", scans.text)
        self.assertIn("TraKoRi sending address", scans.text)
        self.assertIn('name="managed_from"', scans.text)
        self.assertIn("Check this address", scans.text)
        self.assertIn('name="from_display"', scans.text)
        self.assertIn("From name", scans.text)
        self.assertIn("Send a test scan", scans.text)
        self.assertIn('name="test_email"', scans.text)
        self.assertIn("You can add more than one email. Separate each address with a comma.", scans.text)
        self.assertIn("data-mail-list", scans.text)
        self.assertNotIn("Office mailbox", scans.text)
        self.assertNotIn("The copier scans on its own", scans.text)
        self.assertNotIn("TraKoRi offers two kinds of scanning", scans.text)
        self.assertIn("Kyocera", scans.text)
        self.assertIn("Toshiba", scans.text)
        self.assertIn("Xerox", scans.text)
        for brand in ("Copystar", "UTAX", "Triumph-Adler", "Savin", "Lanier", "Gestetner", "Nashuatec", "Rex-Rotary", "Infotec", "FUJIFILM"):
            self.assertIn(brand, scans.text)
        book = self.client.get("/address-book")
        self.assertIn("Fully supported machines", book.text)
        self.assertIn("Xerox", book.text)
        for brand in ("Copystar", "UTAX", "Triumph-Adler", "Savin", "Lanier", "Gestetner", "Nashuatec", "Rex-Rotary", "Infotec", "FUJIFILM"):
            self.assertIn(brand, book.text)
        self.assertIn("One Touch keys are written on a Kyocera.", book.text)
        self.assertIn("Copier username", book.text)
        self.assertIn('name="admin_password"', book.text)
        self.assertIn("Leave blank when this copier has no password", book.text)
        html = """
        <div panel-data-node="EmailSmtpSettings">
        <li data-node="PrimaryGateway"><div data-setting-type="TextInput" data-setting="16510">
        <span class="translated">Primary SMTP Gateway</span></div></li>
        <li data-node="GatewayPort"><div data-setting-type="TextInput" data-setting="16511">
        <span class="translated">Primary SMTP Gateway Port</span></div></li>
        <li data-node="Ssl"><div data-setting-type="Dropdown" data-setting="16520">
        <span class="translated">Use SSL/TLS</span></div></li>
        <li data-node="Reply"><div data-setting-type="TextInput" data-setting="16515">
        <span class="translated">Reply Address</span></div></li>
        <li data-node="User"><div data-setting-type="TextInput" data-setting="16526">
        <span class="translated">Device Userid</span></div></li>
        <li data-node="Secret"><div data-setting-type="Password" data-setting="16527">
        <span class="translated">Device Password</span></div></li>
        </div>
        """
        settings = {
            "16510": {"val": "smtp.example.com"},
            "16511": {"val": 25},
            "16520": {"val": 2, "vallist": [{"str": "Disabled", "val": 0}, {"str": "Required", "val": 2}]},
            "16515": {"val": "scan@example.com"},
            "16526": {"val": "scanner"},
            "16527": {"val": "secret-value"},
        }
        view = _view(*_parse({"html": html, "nodes": {"settings": settings}}))
        self.assertEqual(view["host"], "smtp.example.com")
        self.assertEqual(view["port"], "25")
        self.assertEqual(view["security"], "Required")
        self.assertEqual(view["password"], "secret-value")
        self.assertTrue(view["password_set"])
        self.assertNotIn("secret-value", describe(view, pulled=True))
        self.assertIn("Password read.", describe(view, pulled=True))
        with patch("trakori.copiersmtp.pull_smtp", return_value=view):
            page = self.client.post("/scans/copier-smtp/pull", data={
                "printer_id": "prn_lex", "admin_user": "admin", "admin_password": "secret",
            }, follow_redirects=True)
        self.assertIn("Pulled the SMTP settings.", page.text)
        self.assertIn("smtp.example.com", page.text)
        self.assertIn("Password read.", page.text)
        self.assertIn('value="secret-value"', page.text)
        self.assertIn("data-toggle-secret", page.text)
        self.assertIn(">Show<", page.text)
        self.assertEqual(self.engine.db.setting("copier_smtp_host"), "smtp.example.com")
        self.assertEqual(self.engine.db.setting("copier_smtp_password"), "secret-value")
        self.assertEqual(self.engine.db.setting("copier_smtp_password_set"), "1")
        hidden = dict(view)
        hidden["password"] = ""
        hidden["password_set"] = True
        with patch("trakori.copiersmtp.pull_smtp", return_value=hidden):
            again = self.client.post("/scans/copier-smtp/pull", data={
                "printer_id": "prn_lex", "admin_user": "admin", "admin_password": "secret",
            }, follow_redirects=True)
        self.assertIn("A password is already on the copier.", again.text)
        self.assertIn('value="secret-value"', again.text)
        self.assertEqual(self.engine.db.setting("copier_smtp_password"), "secret-value")
        self.assertEqual(self.engine.db.setting("copier_smtp_password_set"), "1")
        saved = {}

        def record(printer, user, password, page_node, payload):
            saved["page"] = page_node
            saved["payload"] = payload

        confirmed = dict(view)
        confirmed["host"] = "smtp.new.example"
        confirmed["port"] = "587"
        confirmed["security"] = "Required"
        confirmed["password"] = "new-secret"
        with patch("trakori.copiersmtp._load", return_value=_parse({"html": html, "nodes": {"settings": settings}})), \
                patch("trakori.copiersmtp._save", side_effect=record), \
                patch("trakori.copiersmtp.pull_smtp", return_value=confirmed):
            message = push_smtp(
                {"brand": "Universal", "model": "Lexmark CX950se", "ip_address": "10.5.0.136"},
                "admin", "secret",
                {"host": "smtp.new.example", "port": "587", "security": "Required", "password": "new-secret",
                 "user": "scanner", "reply": "scan@example.com", "auth": ""},
            )
        self.assertTrue(message.startswith("Sent the SMTP settings"))
        self.assertEqual(saved["page"], "EmailSmtpSettings")
        self.assertEqual(saved["payload"]["PrimaryGateway"], "smtp.new.example")
        self.assertEqual(saved["payload"]["GatewayPort"], 587)
        self.assertEqual(saved["payload"]["Ssl"], 2)
        self.assertEqual(saved["payload"]["Secret"], "new-secret")
        self.assertNotIn("secret-value", message)

    def test_the_smtp_check_sends_one_message_and_hides_the_password(self):
        import smtplib
        from unittest.mock import patch
        secret = "secret-value"
        sent = {}

        class Fake:
            def __init__(self, host, port, timeout=20, context=None):
                sent["host"] = host
                sent["port"] = port

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def ehlo(self):
                return None

            def starttls(self, context=None):
                sent["tls"] = True

            def login(self, user, password):
                sent["user"] = user
                sent["password"] = password

            def send_message(self, message, from_addr=None):
                sent["to"] = message["To"]

        self.engine.db.set_setting("copier_smtp_password", secret)
        with patch("trakori.copiersmtp.smtplib.SMTP", Fake):
            page = self.client.post("/scans/copier-smtp/test", data={
                "smtp_host": "smtp.example.com",
                "smtp_port": "587",
                "smtp_security": "STARTTLS",
                "smtp_user": "scanner",
                "smtp_password": "",
                "smtp_reply": "scan@example.com",
                "smtp_auth": "SMTP",
            }, follow_redirects=True)
        self.assertEqual(sent["host"], "smtp.example.com")
        self.assertEqual(sent["port"], 587)
        self.assertTrue(sent["tls"])
        self.assertEqual(sent["user"], "scanner")
        self.assertEqual(sent["password"], secret)
        self.assertEqual(sent["to"], "scan@example.com")
        self.assertIn("accepted a test message to scan@example.com", page.text)
        self.assertIn("Test SMTP", page.text)
        flash = page.text.split('class="flash', 1)[1].split("</p>", 1)[0]
        self.assertNotIn(secret, flash)

        class Refused(Fake):
            def login(self, user, password):
                raise smtplib.SMTPAuthenticationError(535, b"secret-value refused")

        with patch("trakori.copiersmtp.smtplib.SMTP", Refused):
            failed = self.client.post("/scans/copier-smtp/test", data={
                "smtp_host": "smtp.example.com",
                "smtp_port": "587",
                "smtp_security": "Required",
                "smtp_user": "scanner",
                "smtp_password": secret,
                "smtp_reply": "scan@example.com",
            }, follow_redirects=True)
        self.assertIn("refused that username or password", failed.text)
        failed_flash = failed.text.split('class="flash', 1)[1].split("</p>", 1)[0]
        self.assertNotIn(secret, failed_flash)

    def test_a_toshiba_can_share_its_smtp_settings(self):
        from unittest.mock import patch
        from trakori.copiersmtp import _toshiba_commands, _toshiba_view, describe, push_smtp
        client = b"""
        <DeviceInformationModel><GetValue><Network><Protocols><SMTP><Client>
        <server>smtp.example.com</server><port>587</port>
        <Authentication><userName>scanner</userName><password>secret-value</password>
        <desiredType>Auto</desiredType></Authentication>
        <sslProtocol>STARTTLS</sslProtocol>
        </Client></SMTP></Protocols></Network></GetValue></DeviceInformationModel>
        """
        mail = b"""
        <DeviceInformationModel><GetValue><Controller><Settings><AdminSystemSettings><EMail>
        <fromAddr>scan@example.com</fromAddr>
        </EMail></AdminSystemSettings></Settings></Controller></GetValue></DeviceInformationModel>
        """
        view = _toshiba_view(client, mail)
        self.assertEqual(view["host"], "smtp.example.com")
        self.assertEqual(view["port"], "587")
        self.assertEqual(view["security"], "STARTTLS")
        self.assertEqual(view["auth"], "Auto")
        self.assertEqual(view["reply"], "scan@example.com")
        self.assertEqual(view["password"], "secret-value")
        self.assertTrue(view["password_set"])
        self.assertNotIn("secret-value", describe(view, pulled=True))
        self.assertIn("Password read.", describe(view, pulled=True))
        self.engine.db.upsert_printer({
            "id": "prn_toshiba", "brand": "Toshiba", "model": "e-STUDIO3025AC",
            "serial_number": "TB1", "mac_address": "aa:bb:cc:dd:ee:33", "ip_address": "172.18.0.70",
            "driver_name": "Toshiba Universal Printer Driver", "shared_name": "Toshiba", "status": "DISCOVERED",
        })
        with patch("trakori.copiersmtp.pull_smtp", return_value=view):
            page = self.client.post("/scans/copier-smtp/pull", data={
                "printer_id": "prn_toshiba", "admin_user": "admin", "admin_password": "secret",
            }, follow_redirects=True)
        self.assertIn("Pulled the SMTP settings.", page.text)
        self.assertIn("smtp.example.com", page.text)
        self.assertIn("Password read.", page.text)
        self.assertIn('value="secret-value"', page.text)
        self.assertIn("data-toggle-secret", page.text)
        self.assertIn(">Show<", page.text)
        self.assertNotIn("cannot share its SMTP", page.text)
        self.assertEqual(self.engine.db.setting("copier_smtp_password"), "secret-value")
        commands = _toshiba_commands({
            "host": "smtp.new.example", "port": "587", "security": "Required",
            "user": "scanner", "password": "new-secret", "auth": "Auto", "reply": "scan@example.com",
        })
        self.assertIn("<server>smtp.new.example</server>", commands[0])
        self.assertIn("<sslProtocol>STARTTLS</sslProtocol>", commands[0])
        self.assertIn("<password>new-secret</password>", commands[0])
        self.assertIn("<fromAddr>scan@example.com</fromAddr>", commands[1])
        confirmed = dict(view)
        confirmed["host"] = "smtp.new.example"
        confirmed["port"] = "587"
        confirmed["password"] = "new-secret"

        def record(ip, bodies, failure, **_extra):
            return [b"<DeviceInformationModel><statusOfOperation>STATUS_OK</statusOfOperation></DeviceInformationModel>"] * len(bodies)

        with patch("trakori.copiersmtp._toshiba_posts", side_effect=record), \
                patch("trakori.copiersmtp._toshiba_smtp", return_value=confirmed):
            message = push_smtp(
                {"brand": "Toshiba", "model": "e-STUDIO3025AC", "ip_address": "172.18.0.70"},
                "admin", "secret",
                {"host": "smtp.new.example", "port": "587", "security": "STARTTLS",
                 "user": "scanner", "password": "new-secret", "auth": "Auto", "reply": "scan@example.com"},
            )
        self.assertTrue(message.startswith("Sent the SMTP settings"))
        self.assertNotIn("new-secret", message)
        self.assertNotIn("secret-value", message)

    def test_other_copier_brands_can_share_an_address_book_and_smtp(self):
        from unittest.mock import patch
        from trakori.copierbook import family, people_from_document, smtp_from_document
        from trakori.copiersmtp import describe
        brands = {
            "Ricoh IM C7010": "ricoh",
            "Canon imageRUNNER": "canon",
            "Kyocera TASKalfa": "kyocera",
            "Xerox AltaLink": "xerox",
            "Konica Minolta bizhub": "konica",
            "HP LaserJet MFP": "hp",
            "Brother MFC": "brother",
            "Sharp MX-3071": "sharp",
            "Copystar CS 2554ci": "kyocera",
            "UTAX 2508ci": "kyocera",
            "Triumph-Adler 2508ci": "kyocera",
            "Savin MP C3004": "ricoh",
            "Lanier MP C3004": "ricoh",
            "Gestetner MP C3004": "ricoh",
            "Nashuatec MP C3004": "ricoh",
            "Rex-Rotary MP C3004": "ricoh",
            "Infotec MP C3004": "ricoh",
            "FUJIFILM Apeos C3070": "xerox",
        }
        for text, kind in brands.items():
            self.assertEqual(family({"brand": "Universal", "model": text}), kind, text)
        ricoh = b"""# Format Version: 5
Name,Display Name,Email Address
Ada Lovelace,Ada,ada@example.com
Front Desk,Front,
"""
        people = people_from_document(ricoh)
        self.assertEqual(people[0]["email"], "ada@example.com")
        self.assertEqual(people[1]["email"], "")
        kyocera = b"""<personal_address><name>Ada Lovelace</name>
        <mail_address>ada@example.com</mail_address>
        <login_password>secret-value</login_password></personal_address>"""
        people = people_from_document(kyocera)
        self.assertEqual(people[0]["name"], "Ada Lovelace")
        self.assertEqual(people[0]["email"], "ada@example.com")
        self.assertEqual(people[0]["smb_password"], "secret-value")
        konica = b"""<Abbr><Name>Ada Lovelace</Name><SendAddress>ada@example.com</SendAddress></Abbr>"""
        self.assertEqual(people_from_document(konica)[0]["email"], "ada@example.com")
        page = b"""<form action="/email">
        <input name="smtpServer" value="smtp.example.com">
        <input name="smtpPort" value="587">
        <input name="smtpUser" value="scanner">
        <input name="fromAddress" value="scan@example.com">
        <input name="smtpSecurity" value="STARTTLS">
        <input name="smtpAuth" value="Device">
        <input type="password" name="smtpPassword" value="secret-value">
        </form>"""
        view = smtp_from_document(page)
        self.assertEqual(view["host"], "smtp.example.com")
        self.assertEqual(view["port"], "587")
        self.assertEqual(view["security"], "STARTTLS")
        self.assertEqual(view["password"], "secret-value")
        self.assertTrue(view["password_set"])
        self.assertNotIn("secret-value", describe(view, pulled=True))
        self.assertIn("Password read.", describe(view, pulled=True))
        self.engine.db.upsert_printer({
            "id": "prn_ricoh", "brand": "Ricoh", "model": "IM C7010",
            "serial_number": "RC1", "mac_address": "aa:bb:cc:dd:ee:44", "ip_address": "10.0.0.40",
            "driver_name": "Ricoh Universal PCL6 Driver", "shared_name": "Ricoh", "status": "DISCOVERED",
        })
        with patch("trakori.copierbook.pull_people", return_value=[{"name": "Ada Lovelace", "email": "ada@example.com"}]):
            pulled = self.client.post("/address-book/pull", data={
                "printer_id": "prn_ricoh", "admin_user": "admin", "admin_password": "secret",
            }, follow_redirects=True)
        self.assertIn("Pulled 1 person from the Ricoh address book.", pulled.text)
        self.assertNotIn("cannot share its address book", pulled.text)
        with patch("trakori.copierbook.read_smtp", return_value=view):
            mail = self.client.post("/scans/copier-smtp/pull", data={
                "printer_id": "prn_ricoh", "admin_user": "admin", "admin_password": "secret",
            }, follow_redirects=True)
        self.assertIn("Pulled the SMTP settings.", mail.text)
        self.assertIn("smtp.example.com", mail.text)
        self.assertIn('value="secret-value"', mail.text)
        self.assertNotIn("cannot share its SMTP", mail.text)
        self.assertEqual(self.engine.db.setting("copier_smtp_password"), "secret-value")

    def test_other_brands_can_take_an_address_book_from_trakori(self):
        from unittest.mock import patch
        from trakori.copierbook import push_people
        from trakori.copiersync import push
        person = {"full_name": "Ada Lovelace", "email": "ada@example.com", "destination": "email"}
        saved = {}

        def deliver(ip, user, password, kind, payload):
            saved["kind"] = kind
            saved["csv"] = payload.decode()

        with patch("trakori.copierbook._ricoh_store", return_value="") as wizard, \
                patch("trakori.copierbook._deliver_book", side_effect=deliver) as delivered, \
                patch("trakori.copierbook.pull_people", return_value=[{"name": "Ada Lovelace", "email": "ada@example.com"}]):
            message = push_people(
                {"brand": "Ricoh", "model": "IM C7010", "ip_address": "10.0.0.40"},
                [person], "admin", "secret",
            )
        self.assertEqual(message, "Sent 1 person to the Ricoh address book.")
        wizard.assert_called_once()
        delivered.assert_not_called()
        with patch("trakori.copierbook._ricoh_store", return_value="") as named, \
                patch("trakori.copierbook.pull_people", return_value=[{"name": "Ada Lovelace", "email": "ada@example.com"}]):
            named_message = push_people(
                {"brand": "Ricoh", "model": "MP 5055", "ip_address": "10.2.10.75"},
                [person], "supervisor", "",
            )
        self.assertEqual(named_message, "Sent 1 person to the Ricoh address book.")
        self.assertEqual(named.call_args.args[2], "supervisor")
        self.assertEqual(named.call_args.args[3], "")
        with patch("trakori.copierbook._ricoh_store", return_value="") as open_book, \
                patch("trakori.copierbook.pull_people", return_value=[{"name": "Ada Lovelace", "email": "ada@example.com"}]):
            open_message = push_people(
                {"brand": "Ricoh", "model": "MP 5055", "ip_address": "10.2.10.75"},
                [person], "", "",
            )
        self.assertEqual(open_message, "Sent 1 person to the Ricoh address book.")
        self.assertEqual(open_book.call_args.args[2], "")
        self.assertEqual(open_book.call_args.args[3], "")
        import urllib.parse
        from trakori.copierbook import _ricoh_free_index, _ricoh_used_indexes, _ricoh_used_numbers, _ricoh_wizard_steps, _wim_token
        self.assertEqual(_wim_token('<input value="284729886" name="wimToken">'), "284729886")
        self.assertEqual(_wim_token('var wimToken = "284729886";'), "284729886")
        self.assertEqual(_wim_token("adrsList.cgi?wimToken=284729886"), "284729886")
        listed = '<input type="radio" name="entryIndex" value="00001,Ada Lovelace">'
        used = _ricoh_used_indexes(listed)
        self.assertEqual(used, {1})
        self.assertEqual(_ricoh_free_index(used), "00002")
        self.assertEqual(
            _ricoh_used_numbers('<input type="radio" name="entryIndex" value="00001,Ada Lovelace">'),
            {"00001"},
        )
        from trakori.copierbook import _ricoh_entry_rows, _ricoh_row_person
        captured = (
            "[[4,1,'00001','Gerard','','1797524678#Dec 17,2026 11:24 AM','','','\\\\GERARDKASEMBA\\\\MADILU'],"
            "[5,1,'00002','Ledoux Ipanga','','1797530492#Dec 17,2026 01:01 PM','','ledoux@gmail.com','']]"
        )
        rows = _ricoh_entry_rows(captured)
        folder = _ricoh_row_person(rows[0])
        mail = _ricoh_row_person(rows[1])
        self.assertEqual(folder["index"], "00001")
        self.assertEqual(folder["name"], "Gerard")
        self.assertEqual(folder["email"], "")
        self.assertTrue(folder["folder"].startswith("\\"))
        self.assertEqual(mail["index"], "00002")
        self.assertEqual(mail["email"], "ledoux@gmail.com")
        steps = _ricoh_wizard_steps("284729886", "Ledoux Ipnaga", "gerard@gmail.clm", "00002")
        self.assertEqual(steps[0], [
            ("mode", "ADDUSER"), ("step", "BASE"), ("wimToken", "284729886"),
            ("entryIndexIn", "00002"), ("entryNameIn", "Ledoux Ipnaga"), ("entryDisplayNameIn", ""),
            ("entryTagInfoIn", "1"), ("entryTagInfoIn", "1"), ("entryTagInfoIn", "1"), ("entryTagInfoIn", "1"),
        ])
        self.assertEqual(urllib.parse.urlencode(steps[0]).count("entryTagInfoIn=1"), 4)
        self.assertEqual(steps[1], [
            ("mode", "ADDUSER"), ("step", "MAIL"), ("wimToken", "284729886"), ("mailAddressIn", "gerard@gmail.clm"),
        ])
        self.assertEqual(
            [value for key, value in steps[2] if key == "stepListIn"],
            ["BASE", "MAIL"],
        )
        self.assertIn("stepListIn=BASE&stepListIn=MAIL", urllib.parse.urlencode(steps[2]))
        self.assertEqual(wizard.call_args.args[1][0]["email"], "ada@example.com")
        with patch("trakori.copierbook._deliver_book"), \
                patch("trakori.copierbook.pull_people", return_value=[]):
            with self.assertRaises(ValueError) as missed:
                push_people(
                    {"brand": "Xerox", "model": "AltaLink", "ip_address": "10.0.0.41"},
                    [person], "admin", "secret",
                )
        self.assertIn("did not store Ada Lovelace", str(missed.exception))
        bodies = []
        reads = {"n": 0}

        def post(ip, xmls, failure, **_extra):
            bodies.extend(xmls)
            return [b"<DeviceInformationModel><statusOfOperation>STATUS_OK</statusOfOperation></DeviceInformationModel>"]

        def after_save(printer, user, password):
            reads["n"] += 1
            if reads["n"] == 1:
                return []
            return [{"name": "Ada Lovelace", "email": "ada@example.com"}]

        with patch("trakori.copiersync._toshiba_posts", side_effect=post), \
                patch("trakori.copierbook.pull_people", side_effect=after_save):
            message = push(
                {"brand": "Toshiba", "model": "e-STUDIO3025AC", "ip_address": "172.18.0.70"},
                [person], "10.0.0.16", "admin", "secret",
            )
        self.assertEqual(message, "Sent 1 person to the Toshiba address book.")
        self.assertIn("<eMailAddress>ada@example.com</eMailAddress>", bodies[0])
        self.assertIn("<CreateContact>", bodies[0])

    def test_a_printer_without_a_screen_book_is_not_told_to_import_a_csv(self):
        from trakori.copiersync import push
        people = [{"full_name": "Ada Lovelace", "email": "ada@example.com"}]
        with self.assertRaises(ValueError) as hp:
            push({
                "brand": "HP", "model": "ColorLaserJet M253-M254", "ip_address": "10.5.0.159",
            }, people, "10.5.0.131", "admin", "secret")
        self.assertIn("no address book", str(hp.exception))
        self.assertNotIn("CSV", str(hp.exception))
        with self.assertRaises(ValueError) as brother:
            push({
                "brand": "Universal", "model": "Brother HL-L3270CDW series", "ip_address": "10.0.0.178",
            }, people, "10.5.0.131", "admin", "secret")
        self.assertIn("no address book", str(brother.exception))


class FingerprintTests(unittest.TestCase):
    def test_brands_map_to_windows_packages(self):
        ricoh = profile("RICOH IM C7010")
        self.assertEqual(ricoh["brand"], "Ricoh")
        self.assertIn("PCL6", ricoh["driver_name"])
        self.assertEqual(profile("Canon imagePRESS C710")["brand"], "Canon")
        self.assertEqual(profile("Kyocera ECOSYS")["brand"], "Kyocera")
        self.assertIn("Global", profile("Xerox AltaLink C8155")["driver_name"])
        self.assertEqual(profile("HP Color LaserJet")["driver_name"], "Windows V4 Universal Driver")
        canon = profile("iR-ADV C255/355")
        self.assertEqual(canon["brand"], "Canon")
        self.assertIn("iR-ADV", canon["model"])
        force = profile("imageFORCE C5150")
        self.assertEqual(force["brand"], "Canon")
        self.assertEqual(force["model"], "imageFORCE C5150")
        from trakori.fingerprint import identify
        named = identify("Unknown printer", "dc:c2:c9:75:e2:98")
        self.assertEqual(named["brand"], "Canon")
        self.assertEqual(named["model"], "Copier")
        self.assertIn("UFR", named["driver_name"])
        toshiba = profile("TOSHIBA e-STUDIO3025AC")
        self.assertEqual(toshiba["brand"], "Toshiba")
        self.assertEqual(toshiba["model"], "e-STUDIO3025AC")
        self.assertEqual(profile("Copystar CS 2554ci")["brand"], "Kyocera")
        self.assertEqual(profile("UTAX 2508ci")["brand"], "Kyocera")
        self.assertEqual(profile("Triumph-Adler 2508ci")["brand"], "Kyocera")
        self.assertEqual(profile("Gestetner MP C3004")["brand"], "Ricoh")
        self.assertEqual(profile("Nashuatec MP C3004")["brand"], "Ricoh")
        self.assertEqual(profile("Rex-Rotary MP C3004")["brand"], "Ricoh")
        self.assertEqual(profile("Infotec MP C3004")["brand"], "Ricoh")
        self.assertEqual(profile("FUJIFILM Apeos C3070")["brand"], "Xerox")

    def test_a_found_copier_links_to_its_own_driver_download(self):
        from trakori.fingerprint import driver_download
        ricoh = driver_download("Ricoh", "IM C7010")
        self.assertIn("ricoh-usa.com", ricoh["url"])
        self.assertIn("IM C7010", ricoh["label"])
        brother = driver_download("Brother", "HL-L3270CDW series")
        self.assertIn("hll3270cdw_us_eu_as", brother["url"])
        self.assertIn("support.brother.com", brother["url"])
        lexmark = driver_download("Universal", "Lexmark CX950se")
        self.assertIn("support.lexmark.com", lexmark["url"])
        self.assertIn("CX950se", lexmark["label"])
        xerox = driver_download("Xerox", "AltaLink C8155")
        self.assertIn("global-printer-driver", xerox["url"])
        hp = driver_download("HP", "Color LaserJet Pro M254")
        self.assertIn("support.hp.com", hp["url"])
        self.assertNotIn("xerox.com", hp["url"])
        toshiba = driver_download("Toshiba", "e-STUDIO3025AC")
        self.assertIn("business.toshiba.com", toshiba["url"])
        self.assertEqual(driver_download("Universal", "Copier")["url"], "")

    def test_uploaded_xerox_driver_is_the_name_windows_lists(self):
        from trakori.driverstore import choose, read_printer_inf
        from trakori.spooler import setup_script
        folder = Path(os.environ["TRAKORI_DATA_DIR"]) / "DriverCache" / "Xerox" / "gpd"
        folder.mkdir(parents=True)
        inf = folder / "x3UNIVX.inf"
        inf.write_text(
            "[Manufacturer]\n\"Xerox\"=Models, NTamd64\n"
            "[Models.NTamd64]\n"
            "%Xerox_UPD_0% = Install, WSDPRINT\\Lexmark_Common_Mode\n"
            "[Strings]\n"
            "Xerox_UPD_0=\"Xerox Global Print Driver PCL6\"\n",
            encoding="utf-8",
        )
        parsed = read_printer_inf(inf)
        self.assertEqual(parsed["names"], ["Xerox Global Print Driver PCL6"])
        chosen = choose({
            "brand": "Universal",
            "model": "Lexmark CX950se",
            "driver_name": "Windows V4 Universal Driver",
        })
        self.assertEqual(chosen["driver_name"], "Xerox Global Print Driver PCL6")
        hp_only = choose({
            "brand": "HP",
            "model": "Color LaserJet FlowMFP M577",
            "driver_name": "Windows V4 Universal Driver",
        })
        self.assertIsNone(hp_only)
        ricoh_inf = folder / "ricoh.inf"
        ricoh_inf.write_text(
            "[Manufacturer]\n\"Ricoh\"=Models,NTamd64\n"
            "[Models.NTamd64]\n"
            "\"PCL6 Driver for Universal Print\"=Install,USBPRINT\\RICOHPCL6DriveforUP\n",
            encoding="utf-8",
        )
        from trakori.driverstore import _forget_packages
        _forget_packages()
        borrowed = choose({
            "brand": "HP",
            "model": "Color LaserJet FlowMFP M577",
            "driver_name": "Windows V4 Universal Driver",
        })
        self.assertIsNone(borrowed)
        ricoh = choose({"brand": "Ricoh", "model": "IM C6010", "driver_name": "Ricoh Universal PCL6 Driver"})
        self.assertEqual(ricoh["driver_name"], "PCL6 Driver for Universal Print")
        kyocera = folder / "kyocera.inf"
        kyocera.write_text(
            "[Manufacturer]\n\"Kyocera\"=Models,NTamd64\n"
            "[Models.NTamd64]\n"
            "\"Kyocera FS-C5150DN KX\"=Install,USB\\KYOCERAFS_C5150\n",
            encoding="utf-8",
        )
        canon = folder / "canon.inf"
        canon.write_text(
            "[Manufacturer]\n\"Canon\"=Models,NTamd64\n"
            "[Models.NTamd64]\n"
            "\"Canon Generic Plus PCL6\"=Install,USBPRINT\\CanonimageFORCE_C5150\n",
            encoding="utf-8",
        )
        etc = folder / "x64" / "etc"
        etc.mkdir(parents=True)
        (etc / "CNP60MA64.INF").write_text(
            "[Manufacturer]\n\"Canon\"=Models,NTamd64\n"
            "[Models.NTamd64]\n"
            "\"Canon Generic Plus PCL6 V350\"=Install,USBPRINT\\CanonimageFORCE_C5150\n",
            encoding="utf-8",
        )
        _forget_packages()
        imageforce = choose({
            "brand": "Canon",
            "model": "imageFORCE C5150",
            "driver_name": "Canon UFR II / PCL6 Driver",
        })
        self.assertEqual(imageforce["driver_name"], "Canon Generic Plus PCL6")
        self.assertNotIn("V350", imageforce["driver_name"])
        self.assertNotIn("/etc/", str(imageforce["path"]).replace("\\", "/"))
        self.assertNotIn("Kyocera", imageforce["driver_name"])
        script = setup_script(
            {"ip_address": "10.5.0.136", "port_number": 9100, "driver_name": chosen["driver_name"]},
            "TraKoRi-Kyocera-TASKalfa-5053ci",
            str(inf),
        )
        self.assertIn("-Shared:$true", script)
        self.assertNotIn("-Shared $true", script)
        self.assertIn("Xerox Global Print Driver PCL6", script)
        self.assertIn("-InfPath", script)
        self.assertNotIn("-PortNumber", script)
        self.assertIn("Windows did not add the driver", script)
        self.assertIn("$ErrorActionPreference = 'Continue'", script)
        self.assertLess(script.index("Get-PrinterDriver"), script.index("pnputil.exe"))
        import shutil
        shutil.rmtree(folder, ignore_errors=True)
        _forget_packages()

    def test_a_64_bit_driver_is_chosen_over_the_32_bit_copy(self):
        import shutil
        from trakori.config import data_dir
        from trakori.driverstore import choose, _forget_packages
        from trakori.spooler import setup_script
        root = data_dir() / "DriverCache" / "ToshibaArch" / "pkg"
        text = (
            "[Manufacturer]\n\"Toshiba\"=Models,NTamd64\n"
            "[Models.NTamd64]\n"
            "\"TOSHIBA Universal Printer 2\"=Install,USB\\TOSHIBA\n"
        )
        for folder in (root / "32bit", root / "64bit"):
            folder.mkdir(parents=True)
            (folder / "toshiba.inf").write_text(text, encoding="utf-8")
        _forget_packages()
        try:
            chosen = choose({
                "brand": "Toshiba",
                "model": "e-STUDIO3025AC",
                "driver_name": "Toshiba Universal Printer Driver",
            })
            self.assertIn("64bit", str(chosen["path"]).replace("\\", "/"))
            script = setup_script(
                {"ip_address": "172.18.0.70", "port_number": 9100, "driver_name": chosen["driver_name"]},
                "TraKoRi-Universal-TOSHIBA-e-STUDIO3025AC",
                str(chosen["path"]),
            )
            self.assertIn("-InfPath", script)
            self.assertIn("64bit", script.replace("\\", "/"))
        finally:
            shutil.rmtree(data_dir() / "DriverCache" / "ToshibaArch", ignore_errors=True)
            _forget_packages()

    def test_a_saved_share_name_stays_when_the_copier_is_found_again(self):
        from trakori.fingerprint import clean_share_name, share_name
        folder = Path(tempfile.mkdtemp())
        engine = Engine(DB(folder / "config.db"))
        engine.db.upsert_printer({
            "id": "prn_name",
            "brand": "Kyocera",
            "model": "TASKalfa 5053ci",
            "serial_number": "SN-NAME",
            "mac_address": "aa:bb:cc:dd:ee:01",
            "ip_address": "10.5.0.136",
            "driver_name": "Kyocera KX Print Driver",
            "shared_name": share_name("Kyocera", "TASKalfa 5053ci"),
            "status": "DISCOVERED",
        })
        self.assertEqual(engine.save_share_name("prn_name", "  Floor copier  "), "Floor copier")
        engine.db.upsert_printer({
            "id": "prn_other",
            "brand": "Universal",
            "model": "Lexmark CX950se",
            "serial_number": "SN-NAME",
            "mac_address": "aa:bb:cc:dd:ee:01",
            "ip_address": "10.5.0.136",
            "driver_name": "Windows V4 Universal Driver",
            "shared_name": share_name("Universal", "Lexmark CX950se"),
            "status": "DISCOVERED",
        })
        self.assertEqual(engine.db.printer("prn_name")["shared_name"], "Floor copier")
        with self.assertRaises(ValueError):
            clean_share_name(r"bad\name")

    def test_snmp_finishers_and_toner(self):
        self.assertIn("Hole Punch", finishers_from_snmp({"finisher.1": 8, "tray.1": 550}))
        levels = supplies_from_snmp({"name.1": "Black", "level.1": 82, "capacity.1": 100})
        self.assertEqual(levels["black_toner"], 82)
        from trakori.fingerprint import merge_supplies, present_features, present_supplies
        merged = merge_supplies([
            {"name": "BK", "level": 50, "capacity": 100},
            {"name": "C", "level": 10, "capacity": 100},
            {"name": "Y", "level": 0, "capacity": 100},
            {"name": "Yellow Toner Cartridge", "level": 0, "capacity": None},
            {"name": "Belt Unit", "level": 39004, "capacity": 50000},
        ])
        self.assertEqual(merged["black_toner"], 50)
        self.assertEqual(merged["cyan_toner"], 10)
        self.assertEqual(merged["yellow_toner"], 0)
        self.assertNotIn("y_toner", merged)
        shown = [item["label"] for item in present_supplies({"c_toner": 10, "y_toner": 0, "yellow_toner": 0, "black_toner": 50})]
        self.assertEqual(shown[:3], ["Black", "Cyan", "Yellow"])
        tiles = present_features({
            "color": True, "duplex": True, "staple": False, "punch": False,
            "finisher": "None", "fax": False,
            "trays": [{"name": "Tray 1", "capacity": 250}], "outputs": ["Face down"],
        }, [])
        self.assertEqual(tiles["staple"], "No")
        self.assertEqual(tiles["duplex"], "Yes")
        self.assertEqual(tiles["trays"], ["Tray 1, 250 sheets"])
        from trakori.fingerprint import features_from
        machine = features_from({
            "in_name.1": "MP Tray", "in_desc.1": "Multipurpose Feeder", "in_max.1": 150, "in_type.1": 4,
            "in_name.2": "Manual Envelope", "in_desc.2": "Manual Envelope", "in_max.2": 1, "in_type.2": 5,
            "in_name.3": "Manual Paper", "in_desc.3": "Manual Paper", "in_max.3": 1, "in_type.3": 5,
            "in_name.4": "Tray 1", "in_desc.4": "Tray 1", "in_max.4": 550, "in_type.4": 3,
            "in_name.5": "Tray 2", "in_desc.5": "Tray 2", "in_max.5": 550, "in_type.5": 3,
        }, {}, [])
        self.assertEqual(present_features(machine, [])["trays"], [
            "Multipurpose Feeder, 150 sheets",
            "Tray 1, 550 sheets",
            "Tray 2, 550 sheets",
        ])

    def test_share_name_is_a_windows_share(self):
        self.assertTrue(share_name("Ricoh", "IM C7010").startswith("TraKoRi-Ricoh-"))
        self.assertTrue(printer_id("Ricoh", "IM C7010", "W7892301984").startswith("prn_"))

    def test_a_share_name_with_an_apostrophe_stays_quoted(self):
        from trakori.connect import connect_script
        quiet = connect_script("OFFICE", "O'Brien", "prn_1", False)
        self.assertIn("$Share = 'O''Brien'", quiet)
        self.assertNotIn("RestrictDriverInstallationToAdministrators", quiet)
        self.assertIn("RestrictDriverInstallationToAdministrators", connect_script("OFFICE", "Front", "prn_1", True))

    def test_saved_passwords_are_encrypted_without_windows(self):
        from trakori.secretsbox import _open_local, _seal_local, is_sealed
        sealed = _seal_local("smtp-secret")
        self.assertTrue(sealed.startswith("local:v1:"))
        self.assertTrue(is_sealed(sealed))
        self.assertNotIn("smtp-secret", sealed)
        self.assertEqual(_open_local(sealed), "smtp-secret")

    def test_a_changed_copier_certificate_is_refused(self):
        import ssl
        from trakori.copierbook import _require_digest, allow_new_certificate
        allow_new_certificate("10.1.1.9")
        _require_digest("10.1.1.9", "a" * 64)
        _require_digest("10.1.1.9", "a" * 64)
        with self.assertRaises(ssl.SSLError):
            _require_digest("10.1.1.9", "b" * 64)
        allow_new_certificate("10.1.1.9")
        _require_digest("10.1.1.9", "b" * 64)


class HostApiTests(unittest.TestCase):
    def setUp(self):
        import shutil
        from trakori.config import data_dir
        from trakori.driverstore import _forget_packages
        shutil.rmtree(data_dir() / "DriverCache", ignore_errors=True)
        _forget_packages()
        self.tmp = Path(tempfile.mkdtemp())
        self.engine = Engine(DB(self.tmp / "config.db"))
        from fastapi.testclient import TestClient
        self.client = TestClient(create_app(self.engine))

    def _copier(self):
        return {
            "id": "prn_ricoh_01",
            "brand": "Ricoh",
            "model": "IM C7010",
            "serial_number": "W7892301984",
            "mac_address": "00:26:73:9a:bc:11",
            "ip_address": "192.168.1.150",
            "port_number": 9100,
            "driver_name": "Ricoh Universal PCL6 Driver",
            "shared_name": "TraKoRi-Ricoh-IMC7010",
            "finisher_capabilities": ["Hole Punch", "Booklet Finisher"],
            "supplies": {"black_toner": 88},
            "status": "DISCOVERED",
        }

    def test_copier_changes_ask_for_the_host_password(self):
        from unittest.mock import patch
        from trakori.web import needs_sign_in
        self.assertTrue(needs_sign_in("/printers/prn/remove", "POST"))
        self.assertTrue(needs_sign_in("/printers/prn", "GET"))
        self.assertTrue(needs_sign_in("/install", "GET"))
        self.assertTrue(needs_sign_in("/queue/clear", "POST"))
        self.assertTrue(needs_sign_in("/api/printers/provision", "POST"))
        self.assertFalse(needs_sign_in("/api/printers", "GET"))
        self.assertFalse(needs_sign_in("/api/client/TraKoRi-Connect.exe", "GET"))
        self.assertFalse(needs_sign_in("/setup", "GET"))
        self.engine.db.upsert_printer(self._copier())
        with patch("trakori.web.config.simulate", return_value=False):
            blocked = self.client.post("/printers/prn_ricoh_01/remove", follow_redirects=False)
        self.assertEqual(blocked.status_code, 303)
        self.assertIn("/setup", blocked.headers["location"])
        self.assertIsNotNone(self.engine.db.printer("prn_ricoh_01"))

    def test_the_office_sign_in_closes_the_pages(self):
        import re
        from unittest.mock import patch
        with patch("trakori.web.config.simulate", return_value=False):
            first = self.client.get("/", follow_redirects=False)
            self.assertEqual(first.status_code, 303)
            self.assertIn("/setup", first.headers["location"])
            made = self.client.post("/setup", data={
                "username": "Gerard", "password": "office-secret", "confirm": "office-secret", "company": "Northwind",
            })
            self.assertEqual(made.status_code, 200)
            self.assertIn("Write this down", made.text)
            code = re.search(r'class="recovery-code">([^<]+)', made.text).group(1).strip()
            home = self.client.get("/")
            self.assertEqual(home.status_code, 200)
            self.assertIn("Overview", home.text)
            self.assertIn("Users", home.text)
            self.assertIn('id="sidebar"', home.text)
            self.assertIn("md:ml-64", home.text)
            self.assertNotIn("md:static", home.text)
            self.assertIn("/static/trakori-logo-light-on-dark.svg", home.text)
            self.assertIn("Signed in", home.text)
            self.assertIn("Gerard", home.text)
            self.assertEqual(self.engine.db.setting("office_company"), "Northwind")
            self.assertIn("Menu", home.text)
            self.assertIn('href="/settings/account"', home.text)
            self.assertNotIn('href="/settings/account">Gerard', home.text)
            self.assertIn("Max-Age=43200", made.headers["set-cookie"])
            self.client.cookies.clear()
            blocked = self.client.get("/queue", follow_redirects=False)
            self.assertIn("/scans/unlock", blocked.headers["location"])
            self.assertEqual(self.client.get("/api/printers").status_code, 200)
            wrong = self.client.post("/scans/unlock", data={"username": "Gerard", "password": "nope"}, follow_redirects=False)
            self.assertEqual(wrong.status_code, 303)
            self.assertIn("does%20not%20match", wrong.headers["location"])
            reset = self.client.post("/recover", data={
                "username": "Gerard", "recovery": code,
                "password": "another-secret", "confirm": "another-secret",
            })
            self.assertEqual(reset.status_code, 200)
            self.assertIn("recovery-code", reset.text)
            self.client.cookies.clear()
            signed = self.client.post("/scans/unlock", data={"username": "Gerard", "password": "another-secret"}, follow_redirects=False)
            self.assertEqual(signed.status_code, 303)
            self.assertEqual(signed.headers["location"], "/")
            self.client.cookies.clear()
            page = self.client.get("/scans/unlock")
            self.assertNotIn("Replace the sign-in", page.text)
            self.assertNotIn('id="sidebar"', page.text)
            self.assertNotIn(">Copiers<", page.text)
            self.assertIn("Welcome to TraKoRi", page.text)
            self.assertNotIn("pages stay closed", page.text)
            blocked = self.client.post("/recover/local", data={
                "username": "Other", "password": "office-secret", "confirm": "office-secret",
            }, follow_redirects=False)
            self.assertEqual(blocked.status_code, 404)
            self.assertEqual(self.engine.db.setting("host_user"), "Gerard")
            import time
            from trakori import gate
            self.client.cookies.set(gate.COOKIE, gate.start_session(self.engine.db, now=time.time() - gate.SESSION_SECONDS - 5))
            stale = self.client.get("/", follow_redirects=False)
            self.assertEqual(stale.status_code, 303)
            self.assertIn("/scans/unlock", stale.headers["location"])
            self.client.cookies.clear()
            signed_again = self.client.post("/scans/unlock", data={"username": "Gerard", "password": "another-secret"}, follow_redirects=False)
            self.assertEqual(signed_again.status_code, 303)
            kept = self.client.cookies.get(gate.COOKIE)
            self.client.post("/sign-out", follow_redirects=False)
            self.client.cookies.set(gate.COOKIE, kept)
            copied = self.client.get("/", follow_redirects=False)
            self.assertEqual(copied.status_code, 303)
            self.assertIn("/scans/unlock", copied.headers["location"])

    def test_the_admin_site_opens_only_on_this_pc(self):
        from starlette.testclient import TestClient
        from unittest.mock import patch
        from trakori import gate
        from trakori.web import create_app, open_on_the_network
        self.assertTrue(gate.admin_local_only(self.engine.db))
        self.assertIsNone(self.engine.db.setting("admin_local_only"))
        self.assertTrue(open_on_the_network("/api/client/TraKoRi-Connect.exe", "GET"))
        self.assertTrue(open_on_the_network("/api/printers", "GET"))
        self.assertTrue(open_on_the_network("/api/status", "HEAD"))
        self.assertFalse(open_on_the_network("/api/printers", "POST"))
        self.assertTrue(open_on_the_network("/install", "GET"))
        self.assertFalse(open_on_the_network("/install", "POST"))
        self.assertFalse(open_on_the_network("/", "GET"))
        self.assertFalse(open_on_the_network("/scans/unlock", "POST"))
        self.assertFalse(open_on_the_network("/setup", "GET"))
        away = TestClient(create_app(self.engine), client=("10.9.9.9", 50000))
        here = TestClient(create_app(self.engine), client=("127.0.0.1", 50000))
        away.get("/api/status")
        here.get("/api/status")
        with patch("trakori.web.config.simulate", return_value=False):
            blocked = away.get("/", follow_redirects=False)
            self.assertEqual(blocked.status_code, 303)
            self.assertTrue(blocked.headers["location"].endswith("/install"))
            install = away.get("/install", follow_redirects=False)
            self.assertEqual(install.status_code, 200)
            self.assertIn("Download TraKoRi-Connect", install.text)
            self.assertIn("/api/client/TraKoRi-Connect.exe", install.text)
            from trakori import clientsign
            self.assertNotIn(clientsign.short_code(), install.text)
            self.assertNotIn('type="password"', install.text)
            self.assertNotIn("Welcome to TraKoRi", install.text)
            self.assertNotIn(">Copiers<", install.text)
            self.assertNotIn(">Users<", install.text)
            self.assertNotIn(">Account<", install.text)
            windows = away.get("/install", headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
            self.assertIn("/api/client/TraKoRi-Connect.exe", windows.text)
            self.assertNotIn("TraKoRi-Connect.pkg", windows.text)
            mac = away.get("/install", headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"})
            self.assertIn("/api/client/TraKoRi-Connect.pkg", mac.text)
            self.assertIn("/api/client/TraKoRi-Connect.dmg", mac.text)
            self.assertNotIn("TraKoRi-Connect.exe", mac.text)
            phone = away.get("/install", headers={"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)"})
            self.assertIn("print menu", phone.text)
            self.assertNotIn("TraKoRi-Connect.pkg", phone.text)
            posted = away.post("/scans/unlock", data={
                "username": "Gerard", "password": "office-secret",
            }, follow_redirects=False)
            self.assertEqual(posted.status_code, 403)
            self.assertNotIn("trakori_host", posted.headers.get("set-cookie", ""))
            self.assertEqual(away.get("/api/printers").status_code, 200)
            self.assertEqual(away.get("/api/status").status_code, 200)
            script = away.get("/api/client/TraKoRi-Connect.ps1")
            self.assertEqual(script.status_code, 200)
            self.assertIn("Add-Printer", script.text)
            discover = away.post("/api/discover", json={})
            self.assertEqual(discover.status_code, 403)
            local = here.get("/", follow_redirects=False)
            self.assertEqual(local.status_code, 303)
            self.assertIn("/setup", local.headers["location"])
            made = here.post("/setup", data={
                "username": "Gerard", "password": "office-secret", "confirm": "office-secret", "company": "Northwind",
            })
            self.assertEqual(made.status_code, 200)
            account = here.get("/settings/account")
            self.assertIn("Open the admin site only on this PC", account.text)
            self.assertIn("checked", account.text)
            self.assertIn("TraKoRi-Connect", here.get("/").text)
            refused = here.post("/settings/account/reach", data={"password": "wrong-secret"}, follow_redirects=True)
            self.assertIn("does not match", refused.text)
            self.assertTrue(gate.admin_local_only(self.engine.db))
            opened = here.post("/settings/account/reach", data={"password": "office-secret"}, follow_redirects=True)
            self.assertIn("another computer", opened.text)
            self.assertIn("The password crosses that network.", opened.text)
            self.assertFalse(gate.admin_local_only(self.engine.db))
            remote = away.get("/scans/unlock", follow_redirects=False)
            self.assertEqual(remote.status_code, 200)
            self.assertIn("Welcome to TraKoRi", remote.text)
            restored = here.post("/settings/account/reach", data={
                "local_only": "1", "password": "office-secret",
            }, follow_redirects=True)
            self.assertIn("only on this PC", restored.text)
            self.assertTrue(gate.admin_local_only(self.engine.db))
            home = away.get("/", follow_redirects=False)
            self.assertEqual(home.status_code, 303)
            self.assertTrue(home.headers["location"].endswith("/install"))

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_saved_passwords_are_not_stored_as_plain_text(self):
        import sqlite3
        from trakori import gate
        gate.set_password(self.engine.db, "office-secret")
        self.engine.db.set_setting("smtp_password", "mail-secret-value")
        self.engine.db.set_setting("smtp_host", "mail.example.com")
        self.engine.db.set_setting("scan_account_password", "scan-account-secret")
        self.engine.db.set_setting("scan_smtp_password", "scan-mail-secret")
        self.engine.db.set_setting("copier_smtp_password", "copier-mail-secret")
        contact_id = self.engine.db.add_contact(
            "Ada", "ada@example.com", "ada", None, smb_password="folder-secret",
        )
        raw = sqlite3.connect(self.engine.db.path)
        stored = dict(raw.execute("SELECT key, value FROM system_settings"))
        folder = raw.execute("SELECT smb_password FROM address_book WHERE id=?", (contact_id,)).fetchone()[0]
        raw.close()
        for key in ("host_lock_secret", "smtp_password", "scan_account_password", "scan_smtp_password", "copier_smtp_password"):
            self.assertTrue(stored[key].startswith("dpapi:m1:"), key)
        self.assertNotIn("office-secret", stored["host_lock_secret"])
        self.assertNotIn("mail-secret-value", stored["smtp_password"])
        self.assertNotIn("scan-account-secret", stored["scan_account_password"])
        self.assertNotIn("scan-mail-secret", stored["scan_smtp_password"])
        self.assertNotIn("copier-mail-secret", stored["copier_smtp_password"])
        self.assertEqual(stored["smtp_host"], "mail.example.com")
        self.assertFalse(stored["host_lock_hash"].startswith("dpapi:"))
        self.assertTrue(folder.startswith("dpapi:m1:"))
        self.assertNotIn("folder-secret", folder)
        self.assertEqual(self.engine.db.setting("smtp_password"), "mail-secret-value")
        self.assertEqual(self.engine.db.setting("copier_smtp_password"), "copier-mail-secret")
        self.assertEqual(self.engine.db.contact(contact_id)["smb_password"], "folder-secret")
        self.assertTrue(gate.password_matches(self.engine.db, "office-secret"))
        self.assertTrue(gate.allowed({gate.COOKIE: gate.start_session(self.engine.db)}, self.engine.db))
        plain = self.tmp / "plain.db"
        seed = sqlite3.connect(plain)
        seed.execute("CREATE TABLE system_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        import base64
        from trakori.secretsbox import _protect_bytes
        old = "dpapi:v1:" + base64.b64encode(_protect_bytes(b"old-user-secret", "TraKoRi", 0)).decode("ascii")
        seed.execute("INSERT INTO system_settings(key,value) VALUES('scan_smtp_password','left-as-text')")
        seed.execute("INSERT INTO system_settings(key,value) VALUES('smtp_password',?)", (old,))
        seed.commit()
        seed.close()
        opened = DB(plain)
        check = sqlite3.connect(plain)
        hidden = check.execute(
            "SELECT value FROM system_settings WHERE key='scan_smtp_password'"
        ).fetchone()[0]
        moved = check.execute("SELECT value FROM system_settings WHERE key='smtp_password'").fetchone()[0]
        check.close()
        self.assertTrue(hidden.startswith("dpapi:m1:"))
        self.assertNotIn("left-as-text", hidden)
        self.assertEqual(opened.setting("scan_smtp_password"), "left-as-text")
        self.assertTrue(moved.startswith("dpapi:m1:"))
        from trakori.secretsbox import _machine_flag
        self.assertTrue(_machine_flag(base64.b64decode(moved.split(":", 2)[-1])))
        self.assertEqual(opened.setting("smtp_password"), "old-user-secret")
        opened.close()

    def test_a_wrong_password_has_to_wait(self):
        from unittest.mock import patch
        from trakori import gate
        start = 1_000_000.0
        for _step in range(4):
            self.assertEqual(gate.note_failure(self.engine.db, now=start), 0)
        self.assertEqual(gate.lock_remaining(self.engine.db, now=start), 0)
        self.assertEqual(gate.note_failure(self.engine.db, now=start), 30)
        self.assertGreater(gate.lock_remaining(self.engine.db, now=start + 1), 0)
        self.assertIn("Wait", gate.lock_message(self.engine.db, now=start + 1))
        self.assertEqual(gate.lock_remaining(self.engine.db, now=start + 31), 0)
        self.assertEqual(gate.note_failure(self.engine.db, now=start + 31), 60)
        gate.note_success(self.engine.db)
        self.assertEqual(gate.lock_remaining(self.engine.db, now=start + 31), 0)
        with patch("trakori.web.config.simulate", return_value=False):
            self.client.post("/setup", data={
                "username": "Gerard", "password": "office-secret", "confirm": "office-secret", "company": "Northwind",
            })
            for _step in range(4):
                wrong = self.client.post("/scans/unlock", data={
                    "username": "Gerard", "password": "nope",
                }, follow_redirects=False)
                self.assertIn("does%20not%20match", wrong.headers["location"])
            blocked = self.client.post("/scans/unlock", data={
                "username": "Gerard", "password": "nope",
            }, follow_redirects=False)
            self.assertIn("Too%20many%20tries", blocked.headers["location"])
            during = self.client.post("/scans/unlock", data={
                "username": "Gerard", "password": "office-secret",
            }, follow_redirects=False)
            self.assertIn("Too%20many%20tries", during.headers["location"])
            self.engine.db.set_setting("host_lock_until", "0")
            self.engine.db.set_setting("host_lock_failures", "0")
            signed = self.client.post("/scans/unlock", data={
                "username": "Gerard", "password": "office-secret",
            }, follow_redirects=False)
            self.assertEqual(signed.headers["location"], "/")

    def test_the_data_folder_is_not_opened_to_every_windows_user(self):
        cmd = Path("installer/install_host.cmd").read_text(encoding="utf-8")
        script = Path("installer/lock_data.ps1").read_text(encoding="utf-8")
        self.assertNotIn("S-1-5-32-545:(OI)(CI)M", cmd)
        self.assertIn("lock_data.ps1", cmd)
        self.assertIn("TraKoRiService", cmd)
        self.assertIn("TraKoRiEngine.exe", cmd)
        self.assertIn("--service", cmd)
        self.assertIn("--tray", cmd)
        self.assertNotIn("pythonw.exe", cmd)
        self.assertNotIn("service_main.py", cmd)
        self.assertNotIn("tray_main.py", cmd)
        self.assertNotIn('schtasks /Create /TN "TraKoRi Host"', cmd)
        self.assertIn("TraKoRi Tray", cmd)
        self.assertIn("remoteip=localsubnet", cmd)
        self.assertIn("if errorlevel 1 exit /b 1", cmd)
        self.assertNotIn("localport=445", cmd)
        iss = Path("installer/TraKoRi-Host-Setup.iss").read_text(encoding="utf-8")
        self.assertIn("DeinitializeSetup", iss)
        self.assertIn("InstallFinished", iss)
        self.assertIn("lock_data.ps1", iss)
        self.assertNotIn("{commonstartup}", iss)
        self.assertIn("*S-1-5-32-545", script)
        self.assertIn("*S-1-5-32-544", script)
        self.assertIn(":(RX)", script)
        self.assertIn("DriverCache", script)
        self.assertNotIn("S-1-5-32-545:(OI)(CI)M", script)

    def test_the_office_account_can_be_updated(self):
        import re
        from unittest.mock import patch
        from trakori import gate
        with patch("trakori.web.config.simulate", return_value=False):
            made = self.client.post("/setup", data={
                "username": "Gerard", "password": "office-secret", "confirm": "office-secret", "company": "Northwind",
            })
            first_code = re.search(r'class="recovery-code">([^<]+)', made.text).group(1).strip()
            page = self.client.get("/settings/account")
            self.assertEqual(page.status_code, 200)
            self.assertIn("Account", page.text)
            self.assertIn("Gerard", page.text)
            self.assertIn("12 hours", page.text)
            self.assertNotIn("office-secret", page.text)
            refused = self.client.post("/settings/account/name", data={
                "username": "Someone else", "password": "wrong-secret",
            }, follow_redirects=True)
            self.assertIn("does not match", refused.text)
            self.assertEqual(self.engine.db.setting("host_user"), "Gerard")
            renamed = self.client.post("/settings/account/name", data={
                "username": "Office Admin", "password": "office-secret",
            }, follow_redirects=True)
            self.assertIn("Username saved.", renamed.text)
            self.assertEqual(self.engine.db.setting("host_user"), "Office Admin")
            mismatch = self.client.post("/settings/account/password", data={
                "password": "office-secret", "new_password": "newer-secret", "confirm": "different",
            }, follow_redirects=False)
            self.assertIn("same%20password", mismatch.headers["location"])
            self.assertTrue(gate.password_matches(self.engine.db, "office-secret"))
            changed = self.client.post("/settings/account/password", data={
                "password": "office-secret", "new_password": "newer-secret", "confirm": "newer-secret",
            }, follow_redirects=True)
            self.assertIn("Password saved.", changed.text)
            self.assertFalse(gate.password_matches(self.engine.db, "office-secret"))
            self.assertTrue(gate.password_matches(self.engine.db, "newer-secret"))
            self.assertEqual(self.client.get("/settings/account").status_code, 200)
            fresh = self.client.post("/settings/account/recovery", data={"password": "newer-secret"})
            self.assertIn("Write this down", fresh.text)
            new_code = re.search(r'class="recovery-code">([^<]+)', fresh.text).group(1).strip()
            self.assertNotEqual(new_code, first_code)
            self.client.cookies.clear()
            old = self.client.post("/recover", data={
                "username": "Office Admin", "recovery": first_code,
                "password": "third-secret", "confirm": "third-secret",
            }, follow_redirects=False)
            self.assertIn("do%20not%20match", old.headers["location"])
            self.assertTrue(gate.password_matches(self.engine.db, "newer-secret"))

    def test_the_queue_page_groups_ongoing_and_history_by_copier(self):
        from unittest.mock import patch
        self.engine.db.upsert_printer(self._copier())
        waiting = {
            "id": 3, "document": "Budget.pdf", "user": "ada", "computer": "FRONT",
            "status": "Printing", "stopped": False, "priority": 1, "pages": 2, "printed": 0,
            "submitted": "2026-12-09 09:04",
        }
        finished = {
            "id": 4, "document": "Old.pdf", "user": "ada", "computer": "",
            "status": "Printed", "stopped": False, "priority": 1, "pages": 1, "printed": 1,
            "submitted": "2026-12-09 08:01",
        }
        fake = [{
            "name": "TraKoRi-Ricoh-IMC7010",
            "share": "TraKoRi-Ricoh-IMC7010",
            "status": "Ready",
            "paused": False,
            "jobs": [waiting, finished],
        }]
        with patch("trakori.engine.spooler.list_queues", return_value=fake):
            page = self.client.get("/queue")
        self.assertIn('data-tab="ongoing"', page.text)
        self.assertIn('data-tab="history"', page.text)
        self.assertLess(page.text.find("Budget.pdf"), page.text.find("Old.pdf"))
        history = page.text[page.text.find("Old.pdf"):]
        self.assertNotIn(">Remove<", history)
        self.assertNotIn('value="cancel"', history)
        ongoing = page.text[:page.text.find("Old.pdf")]
        self.assertIn(">Pause<", ongoing)
        self.assertIn(">Remove<", ongoing)
        self.assertIn(">Print next<", ongoing)
        self.assertIn(">Normal<", ongoing)
        self.assertIn("This PC – TraKoRi-Ricoh-IMC7010", page.text)
        self.assertIn("Waiting in", page.text)
        self.assertIn("Print jobs", page.text)
        self.assertIn("Delete the job waiting on TraKoRi-Ricoh-IMC7010?", page.text)
        self.assertIn("Last updated", page.text)
        self.assertIn('hx-get="/queue/live"', page.text)
        self.assertNotIn("Stop queue", page.text)
        self.assertNotIn("On the copier", page.text)
        self.assertIn("Dec 09, 9:04 AM", page.text)
        self.assertIn('class="paged"', page.text)
        self.assertIn("15 at a time", page.text)
        from trakori.spooler import plain_error
        from trakori.engine import _merge_sending
        from printhub.ipp import supported_job_actions, OP_CANCEL_JOB, OP_SET_JOB_ATTRIBUTES
        denied = "Remove-PrintJob : Access is denied.\n    + CategoryInfo          : PermissionDenied\n    + FullyQualifiedErrorId : AccessDenied"
        self.assertEqual(plain_error(denied), "TraKoRi needs administrator rights for this.")
        self.assertEqual(plain_error("That job is no longer in the queue."), "That job has already finished.")
        self.assertEqual(plain_error("That queue is not on this PC."), "That printer is not on this PC.")
        from subprocess import TimeoutExpired
        from trakori.spooler import SpoolerError, list_queues
        captured = {}

        def hang(cmd, **kwargs):
            captured["script"] = cmd[-1]
            raise TimeoutExpired(cmd, kwargs.get("timeout") or 12)

        with patch("trakori.spooler.simulate", return_value=False), \
                patch("trakori.spooler.is_windows", return_value=True), \
                patch("trakori.spooler.hidden_run", side_effect=hang):
            with self.assertRaises(SpoolerError) as timed:
                list_queues(["TraKoRi-Canon-Printer"])
        self.assertIn("Get-PrintJob", captured["script"])
        self.assertNotIn("Win32_PrintJob", captured["script"])
        self.assertNotIn("powershell", str(timed.exception).lower())
        self.assertIn("did not answer", str(timed.exception))
        sent = _merge_sending(
            [{"document": "Budget.pdf", "submitted": "Dec 09, 9:04 AM", "status": "Printing", "kind": "windows"}],
            [{"document": "Budget.pdf", "submitted": "Dec 09, 9:04 AM", "status": "Printing", "kind": "copier"},
             {"document": "Other.pdf", "submitted": "Dec 09, 9:10 AM", "status": "Waiting", "kind": "copier"}],
        )
        self.assertEqual(len(sent), 2)
        self.assertEqual(sent[0]["status"], "Sending to copier")
        self.assertEqual(sent[1]["document"], "Other.pdf")
        allowed = supported_job_actions([OP_CANCEL_JOB, OP_SET_JOB_ATTRIBUTES])
        self.assertTrue(allowed["cancel"])
        self.assertTrue(allowed["priority"])
        self.assertFalse(allowed["pause"])
        self.assertFalse(allowed["resume"])
        self.engine.db.set_reachable("prn_ricoh_01", False)
        with patch("trakori.engine.config.simulate", return_value=False), \
             patch("trakori.engine.spooler.list_queues", return_value=[]), \
             patch("trakori.engine._copier_job_lists") as jobs:
            result = self.engine.print_queues()
        jobs.assert_not_called()
        self.assertTrue(result["copiers"][0]["offline"])
        self.assertIn("did not wait", result["copiers"][0]["note"])

    def test_pages_and_the_status_poll_use_the_last_copier_reading(self):
        from unittest.mock import patch
        self.engine.db.upsert_printer(self._copier())
        self.engine._device_state["prn_ricoh_01"] = "SLEEPING"
        with patch("trakori.engine.Engine.note_presence") as presence, \
                patch("trakori.reach.condition") as condition:
            shown = self.engine.shown_printers()
            one = self.engine.shown_printer("prn_ricoh_01")
            status = self.engine.copier_status()
            reported = self.engine.report_printers()
        presence.assert_not_called()
        condition.assert_not_called()
        self.assertEqual(next(row["status"] for row in shown if row["id"] == "prn_ricoh_01"), "SLEEPING")
        self.assertEqual(one["status"], "SLEEPING")
        self.assertEqual(next(row["status"] for row in status if row["id"] == "prn_ricoh_01"), "SLEEPING")
        self.assertEqual(next(row["status"] for row in reported if row["id"] == "prn_ricoh_01"), "SLEEPING")

    def test_the_queue_reuses_a_recent_copier_job_list(self):
        from unittest.mock import patch
        import trakori.engine as engine_mod
        self.engine.db.upsert_printer(self._copier())
        reading = {"ongoing": [], "history": [], "note": "", "machine": None, "actions": {}}
        engine_mod._device_jobs.clear()
        with patch("trakori.engine.config.simulate", return_value=False), \
                patch("trakori.engine.spooler.list_queues", return_value=[]), \
                patch("trakori.engine._copier_job_lists", return_value=reading) as jobs:
            self.engine.print_queues()
            self.engine.print_queues()
        self.assertEqual(jobs.call_count, 1)
        engine_mod._device_jobs.clear()

    def test_a_computer_only_receives_drivers_it_is_assigned(self):
        self.engine.db.set_groups_enabled(True)
        self.engine.db.upsert_printer(self._copier())
        open_list = {row["shared_name"] for row in self.client.get("/api/printers").json()}
        self.assertIn("TraKoRi-Ricoh-IMC7010", open_list)
        hidden = self.client.get("/api/printers", params={"computer": "FRONT-DESK"})
        self.assertEqual(hidden.json(), [])
        computer = self.engine.db.remember_computer("FRONT-DESK", "10.0.0.50", "")
        alice = self.engine.db.remember_account(computer, "alice")
        bob = self.engine.db.remember_account(computer, "bob")
        group = self.engine.db.create_group("Front office")
        self.engine.db.set_group_members(group, [alice])
        self.engine.db.set_share_access("TraKoRi-Ricoh-IMC7010", group_ids=[group], computer_ids=[])
        self.engine.db.save_queue_profile(
            "prn_ricoh_01", "TraKoRi-Ricoh-Mono",
            color_mode="MONOCHROME", sides="SIMPLEX", paper="LETTER", auth_mode="", auth_code="",
        )
        sales = self.engine.db.create_group("Sales")
        self.engine.db.set_group_members(sales, [bob])
        self.engine.db.set_share_access("TraKoRi-Ricoh-Mono", group_ids=[sales], computer_ids=[])
        from starlette.testclient import TestClient
        from trakori.web import create_app, needs_sign_in
        own = TestClient(create_app(self.engine), client=("10.0.0.50", 50000))
        shown = {row["shared_name"] for row in own.get(
            "/api/printers", params={"computer": "someone-else", "user": "alice"},
        ).json()}
        self.assertEqual(shown, {"TraKoRi-Ricoh-IMC7010"})
        bob_shown = {row["shared_name"] for row in own.get(
            "/api/printers", params={"computer": "FRONT-DESK", "user": "bob"},
        ).json()}
        self.assertEqual(bob_shown, {"TraKoRi-Ricoh-Mono"})
        self.engine.db.x("UPDATE printers SET status='ONLINE' WHERE id=?", ("prn_ricoh_01",))
        unidentified = self.client.get("/install")
        self.assertNotIn("TraKoRi-Ricoh-IMC7010", unidentified.text)
        self.assertNotIn("TraKoRi-Ricoh-Mono", unidentified.text)
        from unittest.mock import patch
        with patch("trakori.computers.signed_in_account", return_value="alice"):
            alice_page = own.get("/install")
        self.assertIn("TraKoRi-Ricoh-IMC7010", alice_page.text)
        self.assertNotIn("TraKoRi-Ricoh-Mono", alice_page.text)
        self.assertIn("alice", alice_page.text)
        with patch("trakori.computers.signed_in_account", return_value="bob"):
            bob_page = own.get("/install")
        self.assertIn("TraKoRi-Ricoh-Mono", bob_page.text)
        self.assertNotIn("TraKoRi-Ricoh-IMC7010", bob_page.text)
        denied = own.get("/api/client/windows-connect/TraKoRi-Ricoh-Mono", params={"computer": "FRONT-DESK", "user": "alice"})
        self.assertEqual(denied.status_code, 404)
        allowed = own.get("/api/client/windows-connect/TraKoRi-Ricoh-IMC7010", params={"computer": "FRONT-DESK", "user": "alice"})
        self.assertEqual(allowed.status_code, 200)
        blocked = own.get("/api/client/driver/prn_ricoh_01", params={"computer": "FRONT-DESK", "user": "cara"})
        self.assertEqual(blocked.status_code, 404)
        other = TestClient(create_app(self.engine), client=("10.0.0.99", 50000))
        self.assertEqual(other.get("/api/printers", params={"computer": "FRONT-DESK", "user": "alice"}).json(), [])
        self.assertEqual(other.get("/api/printers").json(), [])
        page = self.client.get("/users")
        self.assertEqual(page.status_code, 200)
        self.assertIn("Front office", page.text)
        self.assertIn("FRONT-DESK", page.text)
        self.assertIn("alice", page.text)
        self.assertIn("bob", page.text)
        created = self.client.post("/users/groups", data={"name": "Empty room"})
        self.assertIn("No users in this group yet", created.text)
        self.assertIn("No printers yet", created.text)
        self.assertNotIn("checked", created.text)
        self.assertNotIn("Empty room", self.engine.db.access_names("TraKoRi-Ricoh-IMC7010"))
        self.assertNotIn("All computers", page.text)
        self.assertIn("one or more groups", page.text)
        self.assertIn("one or more printers", page.text)
        self.assertIn("One computer can have several users", page.text)
        self.engine.db.remember_computer("QUIET-PC", "10.0.0.60", "")
        quiet = self.client.get("/users")
        self.assertIn("did not share its user list", quiet.text)
        self.assertIn("Groups: Front office", page.text)
        self.assertIn("Printers: TraKoRi-Ricoh-IMC7010", page.text)
        self.assertIn("Users", self.client.get("/").text)
        self.assertTrue(needs_sign_in("/users", "GET"))
        numbered = self.engine.db.remember_computer("172.18.0.9", "172.18.0.9", "")
        stored = self.engine.db.computer(numbered)
        self.assertEqual(stored["name"], "172.18.0.9")
        twin = self.engine.db.remember_computer("FRONT-DESK", "10.0.0.77", "")
        self.assertNotEqual(twin, computer)
        self.assertEqual(len(self.engine.db.computers_named("FRONT-DESK")), 2)
        self.engine.db.copy_share_access("TraKoRi-Ricoh-IMC7010", "TraKoRi-Ricoh-Copy")
        self.assertIn("Front office", self.engine.db.access_names("TraKoRi-Ricoh-Copy"))
        self.engine.db.remember_account(twin, "alice")
        self.assertTrue(self.engine.db.computer_can_use("TraKoRi-Ricoh-Copy", "FRONT-DESK", "10.0.0.50", "alice"))
        self.assertFalse(self.engine.db.computer_can_use("TraKoRi-Ricoh-Copy", "FRONT-DESK", "10.0.0.50", "bob"))
        self.assertFalse(self.engine.db.computer_can_use("TraKoRi-Ricoh-Copy", "FRONT-DESK", "10.0.0.77", "alice"))

    def test_groups_are_off_until_they_are_turned_on(self):
        self.assertFalse(self.engine.db.groups_enabled())
        self.engine.db.upsert_printer(self._copier())
        self.engine.db.x("UPDATE printers SET status='ONLINE' WHERE id=?", ("prn_ricoh_01",))
        computer = self.engine.db.remember_computer("FRONT-DESK", "10.0.0.50", "")
        self.engine.db.remember_account(computer, "alice")
        page = self.client.get("/users")
        self.assertIn("Groups are off", page.text)
        self.assertIn("Turn groups on", page.text)
        self.assertNotIn("Turn groups off", page.text)
        self.assertIn("icons.svg?v=69#search", page.text)
        self.assertIn("icons.svg?v=69#user", page.text)
        self.assertIn("icons.svg?v=69#group", page.text)
        self.assertIn("icons.svg?v=69#pc", page.text)
        self.assertIn("icons.svg?v=69#trash", page.text)
        from starlette.testclient import TestClient
        from trakori.web import create_app
        own = TestClient(create_app(self.engine), client=("10.0.0.50", 50000))
        names = {row["shared_name"] for row in own.get(
            "/api/printers", params={"computer": "FRONT-DESK", "user": "alice"},
        ).json()}
        self.assertEqual(names, {"TraKoRi-Ricoh-IMC7010"})
        install = self.client.get("/install")
        self.assertIn("TraKoRi-Ricoh-IMC7010", install.text)
        self.assertIn("Groups are off", install.text)
        detail = self.client.get("/printers/prn_ricoh_01")
        self.assertNotIn("No group has this printer yet", detail.text)
        turned = self.client.post("/users/groups/activation", data={"enabled": "1"}, follow_redirects=False)
        self.assertEqual(turned.status_code, 303)
        self.assertTrue(self.engine.db.groups_enabled())
        on = self.client.get("/users")
        self.assertIn("Groups are on", on.text)
        self.assertIn("Turn groups off", on.text)
        self.assertIn("No group has this printer yet", self.client.get("/printers/prn_ricoh_01").text)
        self.assertIn("one or more groups", on.text)
        self.assertEqual(own.get("/api/printers", params={"computer": "FRONT-DESK", "user": "alice"}).json(), [])
        hidden = self.client.get("/install")
        self.assertNotIn("TraKoRi-Ricoh-IMC7010", hidden.text)
        script = self.client.get("/api/client/TraKoRi-Connect.ps1")
        self.assertIn("put this user in a group", script.text)
        self.client.post("/users/groups/activation", data={"enabled": "0"})
        self.assertFalse(self.engine.db.groups_enabled())
        quiet = self.client.get("/api/client/TraKoRi-Connect.ps1")
        self.assertIn("No shared printer is ready", quiet.text)
        self.assertNotIn("put this user in a group", quiet.text)

    def test_the_copier_page_groups_meters_alerts_and_scans(self):
        self.engine.db.upsert_printer(self._copier())
        page = self.client.get("/printers/prn_ricoh_01")
        self.assertEqual(page.status_code, 200)
        self.assertIn("Notices", page.text)
        self.assertIn("Warnings, errors, and other facts", page.text)
        self.assertNotIn(">Meters<", page.text)
        self.assertNotIn("No page count yet.", page.text)
        self.assertIn("Days left use office days", page.text)
        self.assertIn("Service dates", page.text)
        self.assertIn("/static/trakori-logo-light-on-dark.svg", page.text)
        self.assertIn("/static/trakori-app-icon.svg", page.text)
        saved = self.client.post("/printers/prn_ricoh_01/prediction", data={
            "which": "specs",
            "lifetime_pages": "500000",
            "monthly_pages": "8000",
            "fuser": "nope",
        })
        self.assertIn("whole numbers of pages", saved.text)
        kept = self.client.post("/printers/prn_ricoh_01/prediction", data={
            "which": "specs",
            "lifetime_pages": "500000",
            "monthly_pages": "8000",
            "fuser": "200000",
        })
        self.assertIn("Saved the rated figures", kept.text)
        self.assertIn('value="500000"', kept.text)
        self.assertIn('value="200000"', kept.text)
        dates = self.client.post("/printers/prn_ricoh_01/prediction", data={
            "which": "dates",
            "in_service": "2022-12-10",
            "lease_end": "2027-06-01",
        })
        self.assertIn("Saved the dates.", dates.text)
        self.assertIn('value="2022-12-10"', dates.text)
        self.assertIn("data-open=\"predict\"", dates.text)

    def test_a_network_scan_covers_the_subnet_and_skips_builtin_accounts(self):
        from trakori.computers import addresses_in, keep_account
        hosts = addresses_in("10.5.0.16", 8)
        self.assertEqual(len(hosts), 253)
        self.assertIn("10.5.0.1", hosts)
        self.assertNotIn("10.5.0.16", hosts)
        self.assertNotIn("10.5.1.1", hosts)
        self.assertFalse(keep_account("Administrator"))
        self.assertFalse(keep_account("Guest"))
        self.assertFalse(keep_account("WDAGUtilityAccount"))
        self.assertTrue(keep_account("alice"))
        self.assertTrue(keep_account("AzureAD\\JohnSmith"))
        self.assertTrue(keep_account("FRONT-DESK\\alice"))
        self.assertFalse(keep_account("AzureAD\\Guest"))
        self.assertFalse(keep_account("\\alice"))
        self.assertFalse(keep_account("DOMAIN\\"))

    def test_a_remote_account_read_does_not_start_the_host(self):
        import io
        import subprocess
        from unittest.mock import patch
        from trakori import computers
        command = computers._account_reader("FRONT-DESK")
        self.assertIn("--list-accounts", command)
        self.assertNotIn("-c", command)
        self.assertEqual(command[-1], "FRONT-DESK")
        fake = subprocess.CompletedProcess(
            command, 0, stdout="OK\nAlice\nGuest\nAzureAD\\JohnSmith\n", stderr="",
        )
        with patch.object(computers, "simulate", return_value=False), \
             patch.object(computers, "is_windows", return_value=True), \
             patch.object(computers, "hidden_run", return_value=fake) as started:
            ok, names = computers.accounts_on("FRONT-DESK")
        self.assertTrue(ok)
        self.assertEqual(names, ["Alice", "AzureAD\\JohnSmith"])
        started_with = started.call_args.args[0]
        self.assertIn("--list-accounts", started_with)
        self.assertNotIn("-c", started_with)
        buf = io.StringIO()
        with patch.object(computers, "_enum_accounts", return_value=(True, ["alice"])), \
             patch("sys.stdout", buf):
            self.assertEqual(computers.report_accounts("FRONT-DESK"), 0)
        self.assertEqual(buf.getvalue().splitlines()[0], "OK")
        if sys.platform == "win32":
            from trakori.hidden import run as hidden_run
            done = hidden_run(
                [sys.executable, "-m", "trakori", "--list-accounts"],
                cwd=str(Path(__file__).resolve().parents[1]),
                capture_output=True, text=True, timeout=20,
                env={**os.environ, "TRAKORI_NO_WINDOW": "1"},
            )
            self.assertEqual(done.returncode, 0)
            self.assertEqual((done.stdout or "").splitlines()[:1], ["OK"])

    def test_a_reported_account_waits_until_it_is_added_to_a_group(self):
        self.engine.db.upsert_printer(self._copier())
        self.engine.db.x("UPDATE printers SET status='ONLINE' WHERE id=?", ("prn_ricoh_01",))
        from starlette.testclient import TestClient
        from trakori.web import create_app
        pc = TestClient(create_app(self.engine), client=("10.0.0.80", 50000))
        params = {"computer": "LAPTOP", "user": "AzureAD\\JohnSmith"}
        open_names = {row["shared_name"] for row in pc.get("/api/printers", params=params).json()}
        self.assertIn("TraKoRi-Ricoh-IMC7010", open_names)
        quiet = self.client.get("/users")
        self.assertIn("AzureAD\\JohnSmith", quiet.text)
        self.assertIn("LAPTOP", quiet.text)
        self.assertNotIn("New, not in a group yet", quiet.text)
        script = self.client.get("/api/client/TraKoRi-Connect.ps1").text
        self.assertIn("$userName = $console", script)
        self.assertNotIn("Split(", script)
        self.engine.db.set_groups_enabled(True)
        self.assertEqual(pc.get("/api/printers", params=params).json(), [])
        waiting = self.client.get("/users")
        self.assertIn("New, not in a group yet", waiting.text)
        self.assertIn("The name is what that computer sent", waiting.text)
        account = self.engine.db.account_on(
            int(self.engine.db.computer_by_ip("10.0.0.80")["id"]), "AzureAD\\JohnSmith",
        )
        group = self.engine.db.create_group("Front office")
        self.engine.db.set_share_access("TraKoRi-Ricoh-IMC7010", group_ids=[group], computer_ids=[])
        added = self.client.post(
            f"/users/accounts/{account['id']}/group", data={"group": str(group)},
        )
        self.assertIn("Added that user to the group", added.text)
        shown = {row["shared_name"] for row in pc.get("/api/printers", params=params).json()}
        self.assertEqual(shown, {"TraKoRi-Ricoh-IMC7010"})
        stranger = TestClient(create_app(self.engine), client=("10.0.0.81", 50000))
        stolen = stranger.get("/api/printers", params=params).json()
        self.assertEqual(stolen, [])
        self.engine.db.set_groups_enabled(False)

    def test_a_company_account_survives_a_local_account_list(self):
        computer = self.engine.db.remember_computer("FRONT-DESK", "10.0.0.50", "")
        self.engine.db.remember_account(computer, "alice")
        self.engine.db.remember_account(computer, "AzureAD\\JohnSmith")
        self.engine.db.replace_accounts(computer, ["bob"])
        names = {row["name"] for row in self.engine.db.accounts_for(computer)}
        self.assertEqual(names, {"bob", "AzureAD\\JohnSmith"})

    def test_a_scan_reports_timeouts_and_skips_devices_with_no_accounts(self):
        from unittest.mock import patch
        found = {
            "computers": [
                {
                    "name": "FRONT-DESK", "ip": "10.0.0.50", "mac": "",
                    "accounts": ["alice"], "accounts_read": True, "local": False,
                },
                {
                    "name": "Living-Room-TV", "ip": "10.0.0.70", "mac": "",
                    "accounts": [], "accounts_read": True, "local": False,
                },
            ],
            "answered": 12,
            "timed_out": 241,
            "unfinished": 2,
        }
        with patch("trakori.computers.scan_network", return_value=found):
            page = self.client.post("/users/scan", follow_redirects=True)
        self.assertIn("12 addresses answered", page.text)
        self.assertIn("241 addresses timed out", page.text)
        self.assertIn("2 that answered did not finish", page.text)
        self.assertIn("alice", page.text)
        self.assertNotIn("Living-Room-TV", page.text)

    def test_a_copier_off_this_network_is_not_shown_online(self):
        import trakori.reach as reach
        self.engine.db.upsert_printer(self._copier())
        self.engine.db.mark_provisioned(
            "prn_ricoh_01", queue_name="TraKoRi-Ricoh-IMC7010", port_name="IP_192.168.1.150",
            driver_name="Ricoh Universal PCL6 Driver", shared_name="TraKoRi-Ricoh-IMC7010",
        )
        original = reach.condition
        try:
            reach.condition = lambda ip, port=9100, brand="", nets=None, fresh=False, community="public": "OFFLINE"
            self.engine.note_presence(fresh=True)
            page = self.client.get("/")
            self.assertIn('data-copier-status="prn_ricoh_01">OFFLINE</span>', page.text)
            self.assertIn("Needs attention", page.text)
            self.assertIn("This copier cannot be reached right now.", page.text)
            self.assertIn("Show the copier message", page.text)
            detail = self.client.get("/printers/prn_ricoh_01")
            self.assertIn("OFFLINE", detail.text)
            self.assertEqual(self.engine.db.printer("prn_ricoh_01")["status"], "ONLINE")
            reach.condition = lambda ip, port=9100, brand="", nets=None, fresh=False, community="public": "SLEEPING"
            self.engine.note_presence(fresh=True)
            asleep = self.client.get("/")
            self.assertIn('data-copier-status="prn_ricoh_01">SLEEPING</span>', asleep.text)
            self.assertIn("Connected", asleep.text)
            asleep_detail = self.client.get("/printers/prn_ricoh_01")
            self.assertIn("SLEEPING", asleep_detail.text)
            self.assertNotIn("back on the network", asleep_detail.text)
            self.assertEqual(self.engine.db.printer("prn_ricoh_01")["status"], "ONLINE")
            reach.condition = lambda ip, port=9100, brand="", nets=None, fresh=False, community="public": "ONLINE"
            self.engine.note_presence(fresh=True)
            back = self.client.get("/")
            self.assertIn('data-copier-status="prn_ricoh_01">ONLINE</span>', back.text)
            self.assertIn("Connected", back.text)
            reach.condition = lambda ip, port=9100, brand="", nets=None, fresh=False, community="public": "Paper jam in tray 2"
            self.engine.note_presence(fresh=True)
            jammed = self.client.get("/")
            self.assertIn("Show the copier message", jammed.text)
            self.assertIn("Needs attention", jammed.text)
            self.assertIn("hidden>Paper jam in tray 2</span>", jammed.text)
            detail = self.client.get("/printers/prn_ricoh_01?tab=notices")
            self.assertIn("Notices", detail.text)
            self.assertIn("Paper jam in tray 2", detail.text)
            self.assertIn(">Error</span>", detail.text)
            live = self.client.get("/api/copiers/status")
            self.assertEqual(live.status_code, 200)
            payload = live.json()
            self.assertGreaterEqual(payload["attention"], 1)
            jammed_row = next(row for row in payload["copiers"] if row["id"] == "prn_ricoh_01")
            self.assertEqual(jammed_row["note"], "Paper jam in tray 2")
            notices = self.client.get("/api/printers/prn_ricoh_01/notices")
            self.assertEqual(notices.status_code, 200)
            self.assertIn("Paper jam in tray 2", [row["text"] for row in notices.json()["notices"]])
            self.assertIn("/api/printers/", detail.text)
            self.assertIn("/notices", detail.text)
        finally:
            reach.condition = original

    def test_a_canon_keeps_its_name_and_does_not_borrow_a_saved_driver(self):
        from trakori.discover import _identity_text
        self.engine.db.upsert_printer({
            "id": "prn_canon_unknown",
            "brand": "Universal",
            "model": "Unknown printer",
            "serial_number": "unknown-10.2.10.99",
            "mac_address": "dc:c2:c9:75:e2:98",
            "ip_address": "10.2.10.99",
            "driver_name": "Windows V4 Universal Driver",
            "shared_name": "TraKoRi-Universal-Unknown-printer",
            "status": "DISCOVERED",
        })
        self.engine.db.upsert_printer({
            "id": "prn_canon_ir",
            "brand": "Universal",
            "model": "iR-ADV C255/355",
            "serial_number": "unknown-10.2.10.20",
            "mac_address": "84:ba:3b:4e:38:ee",
            "ip_address": "10.2.10.20",
            "driver_name": "Windows V4 Universal Driver",
            "shared_name": "TraKoRi-Universal-iR-ADV-C255-355",
            "status": "DISCOVERED",
        })
        page = self.client.get("/")
        self.assertIn("Canon Copier", page.text)
        self.assertIn("Canon iR-ADV C255/355", page.text)
        self.assertNotIn("Universal Unknown printer", page.text)
        self.assertEqual(page.text.count("Driver: missing"), 2)
        self.assertNotIn("saved on this PC", page.text)
        self.assertEqual(self.engine.db.printer("prn_canon_ir")["shared_name"], "TraKoRi-Universal-iR-ADV-C255-355")
        detail = self.client.get("/printers/prn_canon_unknown")
        self.assertIn("Serial not read — check SNMP", detail.text)
        self.assertNotIn("unknown-10.2.10.99", detail.text)
        from unittest.mock import patch
        self.engine._slp_miss.clear()
        def _only_the_quiet_canon(host, timeout=1.5):
            if host == "10.2.10.99":
                return {"model": "imageFORCE C5150"}
            return {}
        with patch("trakori.canonslp.facts", side_effect=_only_the_quiet_canon):
            named = self.client.get("/")
        self.assertIn("Canon imageFORCE C5150", named.text)
        self.assertEqual(self.engine.db.printer("prn_canon_unknown")["shared_name"], "TraKoRi-Universal-Unknown-printer")
        packet = (
            b"(x-can-PdInfoProductName=imageFORCE C5150),"
            b"(x-can-MarkerLifeCount=699),"
        )
        from trakori.canonslp import _attributes
        self.assertEqual(_attributes(packet)["x-can-PdInfoProductName"], "imageFORCE C5150")

        class Found:
            make_model = "Unknown printer"
            ipp_attrs = {"printer-device-id": "MFG:Canon;MDL:iR-ADV C5560;"}

        self.assertEqual(_identity_text(Found(), {}), "Canon iR-ADV C5560")

    def test_a_test_page_waits_for_the_shared_printer_when_the_copier_has_no_direct_page(self):
        from unittest.mock import patch
        self.engine.db.upsert_printer(self._copier())
        with patch("trakori.engine.config.simulate", return_value=False), \
             patch("trakori.engine.spooler.queue_installed", return_value=False), \
             patch("trakori.engine.driverstore.choose", return_value={"driver_name": "Canon Generic Plus PCL6"}):
            with self.assertRaises(ValueError) as saved:
                self.engine.test_print("prn_ricoh_01")
        self.assertIn("Create the shared printer", str(saved.exception))
        self.assertNotIn("did not accept", str(saved.exception))
        with patch("trakori.engine.config.simulate", return_value=False), \
             patch("trakori.engine.spooler.queue_installed", return_value=False), \
             patch("trakori.engine.driverstore.choose", return_value=None), \
             patch("printhub.ipp.find_ipp_path", return_value=None):
            with self.assertRaises(ValueError) as missing:
                self.engine.test_print("prn_ricoh_01")
        self.assertIn("Save the driver", str(missing.exception))
        self.assertNotIn("did not accept", str(missing.exception))
        with patch("trakori.engine.config.simulate", return_value=False), \
             patch("trakori.engine.spooler.queue_installed", return_value=True), \
             patch("trakori.engine.spooler.print_test_page") as printed:
            sent = self.engine.test_print("prn_ricoh_01", "TraKoRi-Ricoh-IMC7010")
        printed.assert_called_once_with("TraKoRi-Ricoh-IMC7010", mono=False)
        self.assertIn("in color", sent)
        self.assertIn("Sent a test page", sent)

    def test_a_found_copier_without_a_driver_says_so(self):
        self.engine.db.upsert_printer(self._copier())
        page = self.client.get("/")
        self.assertIn("Driver: missing", page.text)
        found = self.client.get("/discovery")
        self.assertNotIn("IM C7010", found.text)
        self.assertNotIn("Driver: missing", found.text)
        self.assertIn("A scan lists only new ones", found.text)
        detail = self.client.get("/printers/prn_ricoh_01")
        self.assertIn("missing", detail.text)
        self.assertIn("create the shared printer", detail.text)
        self.assertIn("ricoh-usa.com/en/support-and-download", detail.text)
        self.engine.db.mark_provisioned(
            "prn_ricoh_01", queue_name="TraKoRi-Ricoh-IMC7010", port_name="IP_192.168.1.150",
            driver_name="Ricoh Universal PCL6 Driver", shared_name="TraKoRi-Ricoh-IMC7010",
        )
        ready = self.client.get("/printers/prn_ricoh_01")
        self.assertNotIn("Driver: missing", ready.text)
        self.assertIn("Ricoh Universal PCL6 Driver", ready.text)
        self.assertIn("often an .exe", detail.text)

    def test_a_saved_driver_is_no_longer_called_missing(self):
        import shutil
        from trakori.config import data_dir
        from trakori import driverstore
        folder = data_dir() / "DriverCache" / "Ricoh" / "sample"
        folder.mkdir(parents=True)
        (folder / "ricoh.inf").write_text(
            "[Manufacturer]\n\"Ricoh\"=Models,NTamd64\n"
            "[Models.NTamd64]\n"
            "\"Ricoh Universal PCL6 Driver\"=Install,USB\\RICOH\n",
            encoding="utf-8",
        )
        driverstore._forget_packages()
        try:
            self.engine.db.upsert_printer(self._copier())
            page = self.client.get("/")
            self.assertNotIn("Driver: missing", page.text)
            self.assertIn("Ricoh Universal PCL6 Driver", page.text)
            self.assertIn("Create the shared printer", page.text)
            detail = self.client.get("/printers/prn_ricoh_01")
            self.assertNotIn("Driver: missing", detail.text)
            self.assertNotIn(">missing<", detail.text)
            self.assertNotIn("often an .exe", detail.text)
            self.assertIn("saved on this PC", detail.text)
            found = self.client.get("/discovery")
            self.assertNotIn("Driver: missing", found.text)
            self.assertNotIn("Download the Ricoh", found.text)
        finally:
            shutil.rmtree(data_dir() / "DriverCache" / "Ricoh", ignore_errors=True)
            driverstore._forget_packages()

    def test_a_copier_file_does_not_replace_the_trakori_driver(self):
        import shutil
        from trakori.config import data_dir
        from trakori.driverstore import _forget_packages, choose
        root = data_dir() / "DriverCache" / "Ricoh"
        (root / "trakori").mkdir(parents=True)
        (root / "copier-prn_one").mkdir(parents=True)
        (root / "sample").mkdir(parents=True)
        (root / "trakori" / "pool.inf").write_text(
            "[Manufacturer]\n\"Ricoh\"=Models,NTamd64\n"
            "[Models.NTamd64]\n"
            "\"TraKoRi Universal PCL6\"=Install,USB\\RICOH\n",
            encoding="utf-8",
        )
        (root / "copier-prn_one" / "own.inf").write_text(
            "[Manufacturer]\n\"Ricoh\"=Models,NTamd64\n"
            "[Models.NTamd64]\n"
            "\"Office PCL6\"=Install,USB\\RICOH\n",
            encoding="utf-8",
        )
        (root / "sample" / "old.inf").write_text(
            "[Manufacturer]\n\"Ricoh\"=Models,NTamd64\n"
            "[Models.NTamd64]\n"
            "\"Old PCL6\"=Install,USB\\RICOH\n",
            encoding="utf-8",
        )
        _forget_packages()
        try:
            shared = choose({"brand": "Ricoh", "model": "IM C7010", "driver_name": ""})
            self.assertEqual(shared["source"], "pool")
            self.assertEqual(shared["driver_name"], "TraKoRi Universal PCL6")
            mine = choose({
                "brand": "Ricoh", "model": "IM C7010", "driver_file": "Ricoh/copier-prn_one",
            })
            self.assertEqual(mine["source"], "copier")
            self.assertEqual(mine["driver_name"], "Office PCL6")
            other = choose({"brand": "Ricoh", "model": "IM C4510", "driver_name": ""})
            self.assertEqual(other["source"], "pool")
            self.assertNotEqual(other["driver_name"], "Office PCL6")
            shutil.rmtree(root / "trakori")
            _forget_packages()
            saved = choose({"brand": "Ricoh", "model": "IM C7010", "driver_name": ""})
            self.assertEqual(saved["source"], "saved")
            self.assertEqual(saved["driver_name"], "Old PCL6")
        finally:
            shutil.rmtree(root, ignore_errors=True)
            _forget_packages()

    def test_an_exe_driver_is_unpacked_when_the_files_are_inside(self):
        import io
        import zipfile
        inf = (
            "[Manufacturer]\n\"Brother\"=Models,NTamd64\n"
            "[Models.NTamd64]\n"
            "\"Brother HL-L3270CDW series\"=Install,USB\\BROTHER\n"
        )
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as archive:
            archive.writestr("driver/BROTHER.inf", inf)
            archive.writestr("driver/BROTHER.dll", b"MZ")
        saved = self.client.post("/drivers/upload", files={
            "file": ("Y14B_C1-hostm-A1.EXE", b"MZ\x90\x00stub" + buf.getvalue(), "application/octet-stream"),
        })
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertIn("Saved", saved.text)
        self.assertIn('class="result ok"', saved.text)
        self.assertNotIn("did not unpack", saved.text)
        home = self.client.get("/drivers")
        self.assertIn("An .exe, .zip, .inf, .ppd, .dmg, or .pkg is fine", home.text)
        self.assertIn(".exe,.msi,.zip,.inf,.ppd,.gz,.dmg,.pkg", home.text)
        self.assertIn('class="drop"', home.text)
        self.assertIn("icons.svg?v=61#driver", home.text)
        bare = self.client.post("/drivers/upload", files={
            "file": ("setup.exe", b"MZ\x90\x00not-a-driver", "application/octet-stream"),
        })
        self.assertEqual(bare.status_code, 400)
        self.assertIn("did not unpack", bare.text)
        self.assertIn('class="result bad"', bare.text)
        detail = self.client.get("/drivers")
        self.assertIn(".exe", detail.text)

    def test_saving_a_driver_does_not_ask_windows_to_install_it(self):
        import io
        import shutil
        import zipfile
        from pathlib import Path
        from unittest.mock import patch
        from trakori.config import data_dir
        from trakori import driverstore, web
        print_inf = (
            "[Version]\nClass=Printer\n"
            "[Manufacturer]\n\"Kyocera\"=Models,NTamd64\n"
            "[Models.NTamd64]\n"
            "\"Kyocera TASKalfa 6053ci KX\"=Install,USB\\KYOCERA\n"
        )
        fax_inf = (
            "[Version]\nClass=Fax\n"
            "[Manufacturer]\n\"Kyocera\"=Models,NTamd64\n"
            "[Models.NTamd64]\n"
            "\"Kyocera FAX\"=Install,USB\\FAX\n"
        )
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as archive:
            archive.writestr("64bit/kyocera-kx.inf", print_inf)
            archive.writestr("extra/oem0.inf", fax_inf)
        try:
            with patch("trakori.driverstore.simulate", return_value=False), \
                 patch("trakori.driverstore.is_windows", return_value=True), \
                 patch("trakori.driverstore._pnputil") as pnputil:
                info = driverstore.stage_upload("kyocera-kx.zip", buf.getvalue())
            pnputil.assert_not_called()
            self.assertIn("Saved", str(info["message"]))
            self.assertNotIn("administrator", str(info["message"]).lower())
            self.assertFalse(info["installed"])
            matched = driverstore.match_saved(Path(str(info["cached"])), {
                "brand": "Kyocera", "model": "TASKalfa 6053ci",
            })
            self.assertIsNotNone(matched)
            assert matched is not None
            self.assertEqual(matched[0], "Kyocera TASKalfa 6053ci KX")
            self.assertNotIn("FAX", Path(matched[1]).read_text(encoding="utf-8"))
            copier = self._copier()
            copier["brand"] = "Kyocera"
            copier["model"] = "TASKalfa 6053ci"
            copier["driver_name"] = "Old Driver"
            copier["shared_name"] = "TraKoRi-Kyocera-TASKalfa-6053ci"
            copier["status"] = "ONLINE"
            self.engine.db.upsert_printer(copier)
            self.engine.db.save_queue_profile(
                "prn_ricoh_01", "TraKoRi-Kyocera-Copy",
                color_mode="MONOCHROME", sides="SIMPLEX", paper="LETTER",
                auth_mode="", auth_code="",
            )
            seen: dict[str, str] = {}

            def _capture(script: str, cancelled: str = "") -> tuple[bool, str]:
                seen["script"] = script
                seen["cancelled"] = cancelled
                return True, "ok"

            with patch("trakori.web.config.simulate", return_value=False), \
                 patch("trakori.web.config.is_windows", return_value=True), \
                 patch("trakori.web.spooler.queue_installed", return_value=True), \
                 patch("trakori.web.driverstore.is_admin", return_value=False), \
                 patch("trakori.web.driverstore.run_elevated", side_effect=_capture):
                note, bad = web.update_saved_driver(self.engine.db, str(info["cached"]), "Kyocera")
            script = seen["script"]
            self.assertFalse(bad)
            self.assertIn("TraKoRi-Kyocera-TASKalfa-6053ci", note)
            self.assertIn("TraKoRi-Kyocera-Copy", note)
            self.assertIn("Kyocera TASKalfa 6053ci KX", script)
            self.assertIn("TraKoRi-Kyocera-Copy", script)
            self.assertIn("pnputil.exe", script)
            self.assertNotIn("Old Driver", script)
            self.assertEqual(script.count("pnputil.exe"), 1)
            self.assertEqual(
                self.engine.db.printer("prn_ricoh_01")["driver_name"],
                "Kyocera TASKalfa 6053ci KX",
            )
            self.engine.db.x(
                "UPDATE printers SET driver_name=? WHERE id=?",
                ("Old Driver", "prn_ricoh_01"),
            )
            with patch("trakori.web.config.simulate", return_value=False), \
                 patch("trakori.web.config.is_windows", return_value=True), \
                 patch("trakori.web.spooler.queue_installed", return_value=True), \
                 patch("trakori.web.driverstore.is_admin", return_value=False), \
                 patch("trakori.web.driverstore.run_elevated", return_value=(False, "Windows did not add the driver.")):
                failed, failed_bad = web.update_saved_driver(self.engine.db, str(info["cached"]), "Kyocera")
            self.assertTrue(failed_bad)
            self.assertIn("did not add the driver", failed)
            self.assertEqual(self.engine.db.printer("prn_ricoh_01")["driver_name"], "Old Driver")
            page = self.client.post("/drivers/upload", files={
                "file": ("kyocera-kx.zip", buf.getvalue(), "application/zip"),
            })
            self.assertEqual(page.status_code, 200, page.text)
            self.assertIn("Saved", page.text)
            self.assertIn('class="result ok"', page.text)
            self.assertNotIn("administrator", page.text.lower())
            self.assertNotIn("Windows needs", page.text)
        finally:
            shutil.rmtree(data_dir() / "DriverCache" / "Kyocera", ignore_errors=True)
            driverstore._forget_packages()

    def test_a_long_driver_list_starts_with_four(self):
        import shutil
        from trakori.config import data_dir
        from trakori import driverstore
        root = data_dir() / "DriverCache" / "Sample"
        try:
            for index in range(6):
                folder = root / f"driver-{index}"
                folder.mkdir(parents=True)
                (folder / "driver.inf").write_text(
                    "[Manufacturer]\n\"Sample\"=Models,NTamd64\n"
                    "[Models.NTamd64]\n"
                    f"\"Sample Driver {index}\"=Install,USB\\SAMPLE{index}\n",
                    encoding="utf-8",
                )
            driverstore._forget_packages()
            rows = driverstore.cached_packages()
            page = self.client.get("/drivers")
            self.assertIn(f"Show all {len(rows)} drivers", page.text)
            self.assertIn("icons.svg?v=61#driver", page.text)
            for index, row in enumerate(rows):
                if row["brand"] != "Sample":
                    continue
                marker = f'data-find="{row["label"]} {row["brand"]}"'
                if index >= 4:
                    self.assertIn(marker + " hidden", page.text)
                else:
                    self.assertNotIn(marker + " hidden", page.text)
        finally:
            shutil.rmtree(data_dir() / "DriverCache" / "Sample", ignore_errors=True)
            driverstore._forget_packages()

    def test_a_long_copier_list_starts_with_four(self):
        for index in range(6):
            row = self._copier()
            row["id"] = f"prn_ricoh_{index}"
            row["serial_number"] = f"SER{index}"
            row["mac_address"] = f"00:26:73:9a:bc:{index:02x}"
            row["ip_address"] = f"192.168.1.{index + 10}"
            row["model"] = f"IM C70{index}"
            self.engine.db.upsert_printer(row)
        page = self.client.get("/")
        self.assertIn("Show all 6 copiers", page.text)
        self.assertIn('id="copier-list"', page.text)
        import re
        rows = re.findall(r'<li class="copier"[^>]*>', page.text)
        self.assertEqual(len(rows), 6)
        self.assertEqual(sum(1 for row in rows if row.endswith("hidden>")), 2)

    def test_a_second_scan_lists_only_new_copiers(self):
        import time
        from unittest.mock import patch
        self.engine.db.upsert_printer(self._copier())
        new = self._copier()
        new["id"] = "prn_ricoh_02"
        new["serial_number"] = "NEW123"
        new["mac_address"] = "00:26:73:9a:bc:22"
        new["ip_address"] = "192.168.1.151"
        new["model"] = "IM C6010"
        with patch("trakori.engine.discover.scan", return_value=[self._copier(), new]):
            started = self.engine.start_discovery("192.168.1.0/24", ["public"])
            job = self.engine.jobs[started["job_id"]]
            for _ in range(50):
                if job["status"] in ("DONE", "ERROR"):
                    break
                time.sleep(0.02)
        self.assertEqual(job["status"], "DONE")
        self.assertEqual(job["found"], 1)
        self.assertEqual(job["already"], 1)
        self.assertEqual(job["fresh"][0]["model"], "IM C6010")
        page = self.client.get(f"/discovery?job={started['job_id']}")
        self.assertIn("IM C6010", page.text)
        self.assertNotIn("IM C7010", page.text)
        self.assertIn("1 was already on this host", page.text)
        self.assertIsNone(self.engine.db.printer("prn_ricoh_02"))
        added = self.client.post(
            "/discovery/add",
            data={"job": started["job_id"], "pick": "prn_ricoh_02"},
            follow_redirects=True,
        )
        self.assertIn("Added 1 copier", added.text)
        self.assertEqual(self.engine.db.printer("prn_ricoh_02")["model"], "IM C6010")

    def test_a_scan_moves_a_shared_copier_and_keeps_the_old_address_when_the_port_cannot_change(self):
        import time
        from unittest.mock import patch
        import trakori.spooler as spooler
        self.engine.db.upsert_printer(self._copier())
        self.engine.db.mark_provisioned(
            "prn_ricoh_01", queue_name="TraKoRi-Ricoh-IMC7010", port_name="IP_192.168.1.150",
            driver_name="Ricoh Universal PCL6 Driver", shared_name="TraKoRi-Ricoh-IMC7010",
        )
        moved = self._copier()
        moved["ip_address"] = "192.168.1.41"
        shares = []
        previous = spooler.update_port
        spooler.update_port = lambda share, ip, port: shares.append(share) or f"IP_{ip}"
        try:
            with patch("trakori.engine.discover.scan", return_value=[moved]):
                with patch.object(self.engine.advertiser, "publish", return_value=True):
                    started = self.engine.start_discovery(None, ["public"])
                    job = self.engine.jobs[started["job_id"]]
                    for _ in range(50):
                        if job["status"] in ("DONE", "ERROR"):
                            break
                        time.sleep(0.02)
        finally:
            spooler.update_port = previous
        self.assertEqual(job["status"], "DONE")
        saved = self.engine.db.printer("prn_ricoh_01")
        self.assertEqual(saved["ip_address"], "192.168.1.41")
        self.assertEqual(saved["port_name"], "IP_192.168.1.41")
        self.assertIn("TraKoRi-Ricoh-IMC7010", shares)
        notes = " ".join(row["message"] for row in self.engine.db.events(20))
        self.assertIn("Ricoh IM C7010 moved from .150 to .41", notes)

        self.engine.db.update_ip("prn_ricoh_01", "192.168.1.150", "IP_192.168.1.150")
        def refused(share, ip, port):
            raise spooler.SpoolerError("access denied")
        spooler.update_port = refused
        try:
            with patch("trakori.engine.discover.scan", return_value=[moved]):
                with patch.object(self.engine.advertiser, "publish", return_value=True):
                    started = self.engine.start_discovery(None, ["public"])
                    job = self.engine.jobs[started["job_id"]]
                    for _ in range(50):
                        if job["status"] in ("DONE", "ERROR"):
                            break
                        time.sleep(0.02)
        finally:
            spooler.update_port = previous
        kept = self.engine.db.printer("prn_ricoh_01")
        self.assertEqual(kept["ip_address"], "192.168.1.150")
        detail = self.client.get("/printers/prn_ricoh_01")
        self.assertIn("could not change the Windows port", detail.text)

    def test_a_weak_serial_does_not_match_another_copier_and_a_uuid_does(self):
        first = self._copier()
        first["serial_number"] = "unknown-192.168.1.150"
        first["mac_address"] = "pending-192-168-1-150"
        first["device_uuid"] = ""
        self.engine.db.upsert_printer(first)
        stranger = {
            "serial_number": "unknown-192.168.1.150",
            "mac_address": "pending-192-168-1-150",
            "ip_address": "192.168.1.150",
            "device_uuid": "",
        }
        self.assertIsNone(self.engine.db.find_existing_printer(stranger))
        named = self._copier()
        named["id"] = "prn_uuid"
        named["serial_number"] = "uuid:abc-123"
        named["mac_address"] = "pending-10-0-0-8"
        named["device_uuid"] = "abc-123"
        named["ip_address"] = "10.0.0.8"
        self.engine.db.upsert_printer(named)
        self.assertEqual(
            self.engine.db.find_existing_printer({"device_uuid": "ABC-123", "serial_number": "unread-other", "mac_address": "pending-1-2-3-4"}),
            "prn_uuid",
        )

    def test_a_typed_subnet_is_the_only_scan_and_a_bad_one_never_starts(self):
        from unittest.mock import patch
        from printhub.discovery import Device
        from trakori import discover
        with patch("trakori.discover.discovery.discover", return_value=[]) as called:
            with patch("trakori.discover.winnet.subnet_hosts", return_value=["192.168.5.1"]) as hosts:
                self.assertEqual(discover.scan("192.168.5.0/24", ["public", "office"]), [])
        self.assertTrue(called.call_args.kwargs["hosts_only"])
        self.assertEqual(called.call_args.kwargs["extra_hosts"], ["192.168.5.1"])
        self.assertEqual(called.call_args.kwargs["snmp_communities"], ["public", "office"])
        hosts.assert_called_once_with("192.168.5.0/24")
        desk = Device(host="192.168.5.9", make_model="HP DeskJet 2700", snmp_community="", snmp_facts={})
        copier = Device(
            host="192.168.5.10", make_model="Ricoh IM C6010", serial="ABC999",
            mac="00:26:73:11:22:33", uuid="uuid-1", snmp_community="office",
            snmp_facts={"serial": "ABC999"},
        )
        seen = []
        with patch("trakori.discover.discovery.discover", return_value=[desk, copier]):
            with patch("trakori.discover.winnet.mac_for", return_value=""):
                with patch("trakori.discover.snmp.get", side_effect=lambda *args, **kwargs: seen.append(kwargs.get("community")) or {}):
                    rows = discover.scan(None, ["public", "office"], full=False)
        by_ip = {row["ip_address"]: row for row in rows}
        self.assertFalse(by_ip["192.168.5.9"]["suggested"])
        self.assertTrue(by_ip["192.168.5.10"]["suggested"])
        self.assertEqual(by_ip["192.168.5.10"]["snmp_community"], "office")
        self.assertEqual(by_ip["192.168.5.10"]["serial_number"], "ABC999")
        self.assertTrue(seen)
        self.assertEqual(set(seen), {"office"})
        self.assertTrue(by_ip["192.168.5.9"]["serial_number"].startswith("unread-"))
        page = self.client.post("/discover", data={"subnet": "not-a-network", "community": "public"}, follow_redirects=True)
        self.assertIn("is not an IPv4 network", page.text)
        self.assertEqual(self.engine.jobs, {})
        self.engine.jobs["disc_live"] = {"id": "disc_live", "status": "RUNNING", "events": [], "found": 0}
        again = self.engine.start_discovery(None, ["public"])
        self.assertEqual(again["job_id"], "disc_live")

    def test_scan_progress_names_how_many_addresses_are_checked(self):
        from unittest.mock import patch
        from printhub import discovery
        messages = []

        def fake_sweep(hosts, ports=discovery.SWEEP_PORTS, timeout=0.4, workers=128, on_progress=None):
            if on_progress:
                on_progress(120, 254)
            return {}

        with patch("printhub.discovery.sweep", side_effect=fake_sweep):
            discovery.discover(
                do_sweep=True, mdns_seconds=0, extra_hosts=["192.0.2.1"], hosts_only=True,
                progress=messages.append,
            )
        self.assertIn("Checked 120 of 254 addresses · 0 copiers so far", messages)

    def test_finished_discovery_scans_are_forgotten(self):
        import time
        now = time.time()
        for index in range(9):
            self.engine.jobs[f"disc_old_{index}"] = {
                "id": f"disc_old_{index}", "status": "DONE", "events": [], "found": 0,
                "finished_at": now,
            }
        self.engine.jobs["disc_live"] = {"id": "disc_live", "status": "RUNNING", "events": [], "found": 0}
        self.engine._trim_jobs()
        self.assertNotIn("disc_old_0", self.engine.jobs)
        self.assertIn("disc_old_8", self.engine.jobs)
        self.assertIn("disc_live", self.engine.jobs)
        self.engine.jobs["disc_old_8"]["finished_at"] = now - 31 * 60
        self.engine._trim_jobs()
        self.assertNotIn("disc_old_8", self.engine.jobs)
        self.assertIn("disc_live", self.engine.jobs)

    def test_the_dashboard_banners_use_icons(self):
        from datetime import date
        from trakori import license
        self.engine.db.set_setting(license.UPDATE_VERSION, "9.9.9")
        self.engine.db.set_setting(license.UPDATE_URL, "https://example.com/TraKoRi-Host-Setup.exe")
        self.engine.db.set_setting(license.CHOICE, "dealer")
        self.engine.db.set_setting(license.CHOICE_ON, date.today().isoformat())
        page = self.client.get("/")
        self.assertIn("message-banner ready", page.text)
        self.assertIn('href="/static/icons.svg?v=85#download"', page.text)
        self.assertIn("TraKoRi 9.9.9 is ready.", page.text)
        self.assertIn("Download it", page.text)
        self.assertIn("message-banner bad", page.text)
        self.assertIn('href="/static/icons.svg?v=85#alert"', page.text)
        self.assertIn("Enter the dealer code.", page.text)

    def test_a_second_office_pc_shows_the_other_computer(self):
        self.engine._office_other = "FRONT-DESK"
        page = self.client.get("/")
        self.assertIn("message-banner warn", page.text)
        self.assertIn('href="/static/icons.svg?v=85#pc"', page.text)
        self.assertIn("already running on FRONT-DESK", page.text)
        self.assertIn("TraKoRi-Connect", page.text)
        self.engine.db.upsert_printer(self._copier())
        refused = self.client.post("/api/printers/provision", json={"printer_id": "prn_ricoh_01"})
        self.assertEqual(refused.status_code, 404)
        self.assertIn("FRONT-DESK", refused.text)
        with self.assertRaises(ValueError):
            self.engine.start_discovery(None, ["public"])
        paired = self.client.post(
            "/settings/dealer/connect", data={"code": "TK-TEST-TEST-TEST"}, follow_redirects=False,
        )
        self.assertEqual(paired.status_code, 303)
        self.assertIn("FRONT-DESK", paired.headers["location"])
        self.assertIn("bad=1", paired.headers["location"])

    def test_status_and_provision_and_connect(self):
        status = self.client.get("/api/status")
        self.assertEqual(status.status_code, 200)
        body = status.json()
        from trakori.config import host_name, port
        self.assertEqual(body["mdns_hostname"], host_name())
        self.assertEqual(body["host_name"], host_name())
        self.assertEqual(body["port"], port())
        self.assertNotEqual(body["mdns_hostname"], "trakori.local")
        self.assertIn("spooler_running", body)
        self.engine.db.upsert_printer(self._copier())
        listed = self.client.get("/api/printers").json()
        self.assertEqual(set(listed[0]), {"id", "status", "shared_name", "driver_revision"})
        self.assertNotIn("finishers", listed[0])
        self.assertNotIn("supplies", listed[0])
        self.assertNotIn("ip_address", listed[0])
        self.assertNotIn("serial_number", listed[0])
        self.assertNotIn("mac_address", listed[0])
        self.assertEqual(listed[0]["driver_revision"], "none")
        result = self.client.post("/api/printers/provision", json={
            "printer_id": "prn_ricoh_01",
            "target_share_name": "TraKoRi-Ricoh-IM-C7010",
            "enable_airprint": True,
        }).json()
        self.assertEqual(result["status"], "SUCCESS")
        self.assertEqual(result["port_created"], "IP_192.168.1.150")
        self.assertEqual(result["driver_staged"], "Ricoh Universal PCL6 Driver")
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn("Ricoh", page.text)
        self.assertIn("Overview", page.text)
        script = self.client.get("/api/client/windows-connect/prn_ricoh_01?policy=1")
        self.assertEqual(script.status_code, 200)
        self.assertIn("pnputil.exe", script.text)
        self.assertIn("Add-Printer", script.text)
        self.assertNotIn("RestrictDriverInstallationToAdministrators", script.text)
        self.engine.db.set_setting("point_and_print", "1")
        allowed = self.client.get("/api/client/windows-connect/prn_ricoh_01")
        self.assertIn("RestrictDriverInstallationToAdministrators", allowed.text)
        detail = self.client.get("/printers/prn_ricoh_01")
        self.assertIn("Create shared printer", detail.text)
        self.assertIn("About Create shared printer", detail.text)
        self.assertIn("This creates the shared printer on this office PC", detail.text)
        self.assertIn("Send test print", detail.text)
        printed = self.client.post("/printers/prn_ricoh_01/test")
        self.assertEqual(printed.status_code, 200)
        self.assertIn("Sent a test page", printed.text)
        queue = self.client.get("/queue")
        self.assertEqual(queue.status_code, 200)
        self.assertIn("Print queue", queue.text)
        stopped = self.client.post("/queue/job", data={"printer": "Test", "job_id": "3", "action": "pause"}, follow_redirects=False)
        self.assertEqual(stopped.status_code, 303)
        install = self.client.get("/install")
        self.assertIn("Download TraKoRi-Connect", install.text)
        self.assertIn("Employees do not install", install.text)
        self.assertIn("Printers &amp; scanners", install.text)
        self.assertIn("TraKoRi-Connect.exe", install.text)
        self.assertIn("does not stay running", install.text)
        self.assertIn("sign in", install.text)
        from trakori import clientsign
        self.assertIn(clientsign.short_code(), install.text)
        self.assertIn("USB stick", install.text)
        self.assertIn("SHA-256", install.text)
        self.assertNotIn("<D>", clientsign.public_material())
        refresh = self.client.get("/api/client/TraKoRi-Connect.ps1")
        self.assertIn("driver_revision", refresh.text)
        self.assertIn("AtLogOn", refresh.text)
        self.assertIn("TRAKORI_QUIET", refresh.text)
        self.assertIn("Add-Printer", refresh.text)
        from trakori.config import host_name, port
        self.assertIn(host_name(), refresh.text)
        self.assertIn(f":{port()}/", refresh.text)
        self.assertNotIn("trakori.local", refresh.text)
        self.assertNotIn("Select-Object -First 1", refresh.text)
        self.assertIn("Win32_ComputerSystem", refresh.text)
        self.assertIn("trakori-driver.txt", refresh.text)
        self.assertIn("Verb RunAs", refresh.text)
        self.assertIn("Signing in cannot install a driver", refresh.text)
        self.assertNotIn("picked up the next time you sign in", refresh.text)
        runner = refresh.text.split("Set-Content", 1)[1].split("Start-Process", 1)[0]
        self.assertIn("pnputil.exe", runner)
        self.assertNotIn("Add-Printer", runner)
        self.assertNotIn("Invoke-RestMethod", runner)
        self.assertIn("trust\\public.xml", refresh.text)
        self.assertIn("check.ps1", refresh.text)
        self.assertIn("X-TraKoRi-Signature", refresh.text)
        self.assertNotIn("iex ((Invoke-RestMethod", refresh.text)
        signature = refresh.headers.get("x-trakori-signature")
        self.assertTrue(signature)
        clientsign.verify(refresh.content, signature)
        flipped = bytearray(refresh.content)
        flipped[40] ^= 1
        with self.assertRaises(clientsign.SignError):
            clientsign.verify(bytes(flipped), signature)
        package = self.client.get("/api/client/driver/prn_ricoh_01")
        self.assertEqual(package.status_code, 200)
        clientsign.verify(package.content, package.headers["x-trakori-signature"])

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_the_connect_program_is_built_on_windows(self):
        helper = self.client.get("/api/client/TraKoRi-Connect.exe")
        self.assertEqual(helper.status_code, 200)
        self.assertIn("filename=TraKoRi-Connect.exe", helper.headers.get("content-disposition", ""))
        self.assertTrue(helper.content.startswith(b"MZ"))
        self.assertIn(b"asInvoker", helper.content)
        self.assertNotIn(b"requireAdministrator", helper.content)
        from trakori import clientsign
        from trakori.config import data_dir
        self.assertIn("RSAKeyValue".encode("utf-16le"), helper.content)
        self.assertIn("X-TraKoRi-Signature".encode("utf-16le"), helper.content)
        self.assertIn(clientsign.short_code().encode("utf-16le"), helper.content)
        clientsign.verify(helper.content, helper.headers["x-trakori-signature"])
        key = data_dir() / "config" / "client-sign.key"
        try:
            stored = key.read_text(encoding="utf-8")
        except PermissionError:
            stored = ""
        else:
            self.assertTrue(stored.startswith("dpapi:m1:"))
            self.assertNotIn("PRIVATE", stored)
        import subprocess
        listed = subprocess.run(["icacls", str(key)], capture_output=True, text=True, timeout=20)
        self.assertEqual(listed.returncode, 0, listed.stdout + listed.stderr)
        self.assertIn("SYSTEM", listed.stdout)
        self.assertIn("Administrators", listed.stdout)
        self.assertNotIn("\\Users:", listed.stdout)
        import tempfile
        folder = Path(tempfile.mkdtemp())
        body = b"trakori-signature-check"
        (folder / "body.bin").write_bytes(body)
        (folder / "key.xml").write_text(clientsign.public_material(), encoding="ascii")
        (folder / "sig.txt").write_text(clientsign.sign(body), encoding="ascii")
        (folder / "check.ps1").write_text(
            "$ErrorActionPreference = 'Stop'\n"
            "$xml = [IO.File]::ReadAllText($env:TRAKORI_XML).Trim()\n"
            "$bytes = [IO.File]::ReadAllBytes($env:TRAKORI_BODY)\n"
            "$sig = [IO.File]::ReadAllText($env:TRAKORI_SIG).Trim()\n"
            "$rsa = New-Object Security.Cryptography.RSACryptoServiceProvider\n"
            "$rsa.PersistKeyInCsp = $false\n"
            "$rsa.FromXmlString($xml)\n"
            "$check = New-Object Security.Cryptography.RSAPKCS1SignatureDeformatter $rsa\n"
            "$check.SetHashAlgorithm('SHA256')\n"
            "$sha = [Security.Cryptography.SHA256]::Create()\n"
            "if (-not $check.VerifySignature($sha.ComputeHash($bytes), [Convert]::FromBase64String($sig))) { exit 1 }\n"
            "$bytes[0] = $bytes[0] -bxor 1\n"
            "if ($check.VerifySignature($sha.ComputeHash($bytes), [Convert]::FromBase64String($sig))) { exit 2 }\n"
            "exit 0\n",
            encoding="ascii",
        )
        env = os.environ.copy()
        env["TRAKORI_XML"] = str(folder / "key.xml")
        env["TRAKORI_BODY"] = str(folder / "body.bin")
        env["TRAKORI_SIG"] = str(folder / "sig.txt")
        checked = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-File", str(folder / "check.ps1")],
            env=env, capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(checked.returncode, 0, checked.stderr)

    def test_a_mac_download_is_a_pkg_and_a_dmg(self):
        from trakori.clientos import client_platform
        self.assertEqual(client_platform("Mozilla/5.0 (Windows NT 10.0)"), "windows")
        self.assertEqual(client_platform("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"), "mac")
        self.assertEqual(client_platform("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)"), "mobile")
        self.engine.db.upsert_printer(self._copier())
        self.engine.db.mark_provisioned(
            "prn_ricoh_01", queue_name="TraKoRi-Ricoh-IMC7010", port_name="IP_192.168.1.150",
            driver_name="Ricoh Universal PCL6 Driver", shared_name="TraKoRi-Ricoh-IMC7010",
        )
        script = self.client.get("/api/client/TraKoRi-Connect-mac.sh")
        self.assertEqual(script.status_code, 200)
        self.assertIn("lpadmin", script.text)
        self.assertIn("lpstat -v", script.text)
        self.assertIn("left a printer that was already on this Mac", script.text)
        self.assertNotIn("cupsctl", script.text)
        self.assertNotIn("launchctl", script.text)
        self.assertIn("ipp://", script.text)
        self.assertIn("TraKoRi-Ricoh-IMC7010", script.text)
        self.assertIn("does not stay running", script.text)
        from trakori import clientsign
        clientsign.verify(script.content, script.headers["x-trakori-signature"])
        pkg = self.client.get("/api/client/TraKoRi-Connect.pkg")
        self.assertEqual(pkg.status_code, 200)
        clientsign.verify(pkg.content, pkg.headers["x-trakori-signature"])
        self.assertTrue(pkg.content.startswith(b"xar!"))
        self.assertIn(b"BOMStore", pkg.content)
        self.assertIn("filename=TraKoRi-Connect.pkg", pkg.headers.get("content-disposition", ""))
        self.assertIn(b'install-location="/Library/Application Support/TraKoRi"', pkg.content)
        self.assertNotIn(b"./Library/Application Support", pkg.content)
        image = self.client.get("/api/client/TraKoRi-Connect.dmg")
        self.assertEqual(image.status_code, 200)
        self.assertIn("filename=TraKoRi-Connect.dmg", image.headers.get("content-disposition", ""))
        self.assertTrue(image.content.endswith(b"\x00" * 4) or image.content[-512:-508] == b"koly")
        clientsign.verify(image.content, image.headers["x-trakori-signature"])
        self.assertEqual(image.content[-512:-508], b"koly")
        self.assertIn(b"CD001", image.content)
        self.assertIn(b"xar!", image.content)
        from trakori.macconnect import dmg_file_names
        self.assertEqual(dmg_file_names(image.content), ["TRAKORI.PKG"])

    def test_an_employee_receives_the_same_driver_as_the_host_queue(self):
        import io
        import shutil
        import zipfile
        from trakori.config import data_dir
        from trakori import driverstore
        root = data_dir() / "DriverCache"
        good = root / "Windows" / "windows-cnp60m"
        (good / "x64" / "Driver").mkdir(parents=True)
        (good / "x64" / "other").mkdir(parents=True)
        (good / "x64" / "etc").mkdir(parents=True)
        fax = root / "Canon" / "fax-pack"
        fax.mkdir(parents=True)
        other = root / "Windows" / "windows-other"
        (other / "x64").mkdir(parents=True)
        print_inf = (
            "[Version]\nClass=Printer\n"
            "[Manufacturer]\n\"Canon\"=Models,NTamd64\n"
            "[Models.NTamd64]\n"
            "\"Canon Generic Plus PCL6\"=Install,USB\\CANON\n"
        )
        etc_inf = (
            "[Version]\nClass=Printer\n"
            "[Manufacturer]\n\"Canon\"=Models,NTamd64\n"
            "[Models.NTamd64]\n"
            "\"Canon Generic Plus PCL6\"=Install,USB\\CANONETC\n"
        )
        fax_inf = (
            "[Version]\nClass=Fax\n"
            "[Manufacturer]\n\"Canon\"=Models,NTamd64\n"
            "[Models.NTamd64]\n"
            "\"Canon FAX\"=Install,USB\\FAX\n"
        )
        other_inf = (
            "[Version]\nClass=Printer\n"
            "[Manufacturer]\n\"Canon\"=Models,NTamd64\n"
            "[Models.NTamd64]\n"
            "\"Canon Other Model\"=Install,USB\\OTHER\n"
        )
        (good / "x64" / "Driver" / "CNP60MA64.INF").write_text(print_inf, encoding="utf-8")
        (good / "x64" / "other" / "note.txt").write_text("neighbour", encoding="utf-8")
        (good / "x64" / "etc" / "CNP60MA64.INF").write_text(etc_inf, encoding="utf-8")
        (fax / "kyofax.inf").write_text(fax_inf, encoding="utf-8")
        (other / "x64" / "other.inf").write_text(other_inf, encoding="utf-8")
        driverstore._forget_packages()
        try:
            copier = self._copier()
            copier["brand"] = "Canon"
            copier["model"] = "imageFORCE C5150"
            copier["driver_name"] = "Canon Generic Plus PCL6"
            copier["status"] = "ONLINE"
            self.engine.db.upsert_printer(copier)
            before = driverstore.revision_for_printer(self.engine.db.printer("prn_ricoh_01"))
            (other / "x64" / "extra.dll").write_bytes(b"MZ")
            driverstore._forget_packages()
            self.assertEqual(driverstore.revision_for_printer(self.engine.db.printer("prn_ricoh_01")), before)
            (good / "x64" / "other" / "note.txt").write_text("neighbour-2", encoding="utf-8")
            changed = driverstore.revision_for_printer(self.engine.db.printer("prn_ricoh_01"))
            self.assertNotEqual(changed, before)
            self.assertNotEqual(changed, "none")
            listed = self.client.get("/api/printers").json()
            self.assertEqual(listed[0]["driver_revision"], changed)
            packed = self.client.get("/api/client/driver/prn_ricoh_01")
            self.assertEqual(packed.status_code, 200)
            archive = zipfile.ZipFile(io.BytesIO(packed.content))
            names = archive.namelist()
            self.assertIn("trakori-driver.txt", names)
            self.assertIn("x64/other/note.txt", names)
            self.assertNotIn("kyofax.inf", names)
            marker = archive.read("trakori-driver.txt").decode("utf-8")
            self.assertEqual(marker, "x64/Driver/CNP60MA64.INF")
            self.assertNotIn("etc/", marker)
        finally:
            shutil.rmtree(root / "Windows", ignore_errors=True)
            shutil.rmtree(root / "Canon", ignore_errors=True)
            driverstore._forget_packages()

    def test_a_long_activity_log_stays_on_pages(self):
        long_line = "Provision failed: " + ("x" * 500)
        for n in range(45):
            self.engine.db.log(f"Scan note {n}")
        self.engine.db.log(long_line, level="error")
        home = self.client.get("/")
        self.assertEqual(home.status_code, 200)
        self.assertIn("All activity", home.text)
        summary = home.text.split("<summary>", 1)[1].split("</summary>", 1)[0]
        self.assertIn("…", summary)
        self.assertLess(len(summary), len(long_line))
        self.assertIn(long_line, home.text)
        first = self.client.get("/activity")
        self.assertIn("Page 1 of", first.text)
        self.assertRegex(first.text, r"\d{1,2}:\d{2} (AM|PM)")
        self.assertIn("Scan note 44", first.text)
        self.assertNotIn("Scan note 0", first.text)
        older = self.client.get("/activity?page=2")
        self.assertEqual(older.status_code, 200)
        self.assertIn("Scan note 0", older.text)
        self.assertIn("Newer", older.text)

    def test_ip_heal_updates_the_port_when_the_mac_moves(self):
        self.engine.db.upsert_printer(self._copier())
        self.engine.db.mark_provisioned(
            "prn_ricoh_01", queue_name="TraKoRi-Ricoh-IMC7010", port_name="IP_192.168.1.150",
            driver_name="Ricoh Universal PCL6 Driver", shared_name="TraKoRi-Ricoh-IMC7010",
        )
        import trakori.winnet as winnet
        import trakori.spooler as spooler
        previous_arp, previous_port = winnet.arp_table, spooler.update_port
        winnet.arp_table = lambda: {"192.168.1.185": "00:26:73:9a:bc:11"}
        self.engine.db.x(
            "INSERT INTO queue_profiles(printer_id, share_name) VALUES(?, ?)",
            ("prn_ricoh_01", "Office-Copy"),
        )
        shares = []
        spooler.update_port = lambda share, ip, port: shares.append(share) or f"IP_{ip}"
        try:
            self.engine.heal_once()
        finally:
            winnet.arp_table, spooler.update_port = previous_arp, previous_port
        moved = self.engine.db.printer("prn_ricoh_01")
        self.assertEqual(moved["ip_address"], "192.168.1.185")
        self.assertEqual(moved["port_name"], "IP_192.168.1.185")
        self.assertEqual(set(shares), {"TraKoRi-Ricoh-IMC7010", "Office-Copy"})

    def test_ip_heal_scans_when_the_arp_cache_misses_the_copier(self):
        from unittest.mock import patch
        import trakori.winnet as winnet
        self.engine.db.upsert_printer(self._copier())
        other = self._copier()
        other["id"] = "prn_ricoh_02"
        other["mac_address"] = "00:26:73:9a:bc:22"
        other["serial_number"] = "W7892301999"
        other["ip_address"] = "192.168.1.151"
        other["shared_name"] = "TraKoRi-Ricoh-Second"
        self.engine.db.upsert_printer(other)
        self.engine.db.mark_provisioned(
            "prn_ricoh_01", queue_name="TraKoRi-Ricoh-IMC7010", port_name="IP_192.168.1.150",
            driver_name="Ricoh Universal PCL6 Driver", shared_name="TraKoRi-Ricoh-IMC7010",
        )
        self.engine.db.mark_provisioned(
            "prn_ricoh_02", queue_name="TraKoRi-Ricoh-Second", port_name="IP_192.168.1.151",
            driver_name="Ricoh Universal PCL6 Driver", shared_name="TraKoRi-Ricoh-Second",
        )
        previous_arp = winnet.arp_table
        winnet.arp_table = lambda: {}
        found = [
            {"mac_address": "00:26:73:9a:bc:11", "serial_number": "other", "ip_address": "192.168.1.190"},
            {"mac_address": "aa:bb:cc:dd:ee:ff", "serial_number": "W7892301999", "ip_address": "192.168.1.191"},
        ]
        try:
            with patch.object(self.engine, "_find_moved", return_value=found) as found_moved, \
                    patch("trakori.discover.scan") as scanned:
                self.engine.heal_once()
            self.assertEqual(found_moved.call_count, 1)
            scanned.assert_not_called()
        finally:
            winnet.arp_table = previous_arp
        self.assertEqual(self.engine.db.printer("prn_ricoh_01")["ip_address"], "192.168.1.190")
        self.assertEqual(self.engine.db.printer("prn_ricoh_02")["ip_address"], "192.168.1.191")

    def test_one_copier_can_have_a_color_driver_and_a_black_and_white_driver(self):
        from trakori.devmode import PRIVATE
        import trakori.spooler as spooler

        self.engine.db.upsert_printer(self._copier())
        page = self.client.get("/printers/prn_ricoh_01")
        self.assertIn("Edit printer settings", page.text)
        self.assertIn("/job?driver=", page.text)
        self.assertNotIn("Keep what is saved", page.text)
        self.assertNotIn("Open driver window", page.text)
        self.assertNotIn("Add printer with different settings", page.text)
        self.assertIn("Main printer", page.text)
        self.assertNotIn("New share name", page.text)
        self.assertNotIn("Require a code", page.text)
        created = []
        original = spooler.create_port

        def trap(*args, **kwargs):
            created.append(args)
            raise AssertionError("a second queue must reuse the existing port")

        spooler.create_port = trap
        try:
            saved = self.client.post("/api/printers/prn_ricoh_01/configure-defaults", json={
                "launch_ui": False,
                "overrides": {
                    "color_mode": "MONOCHROME",
                    "duplex": "DUPLEX_LONG_EDGE",
                    "paper_size": "LETTER",
                },
            })
            self.assertEqual(saved.status_code, 200)
            body = saved.json()
            self.assertEqual(body["status"], "SUCCESS")
            self.assertGreater(body["devmode_size_bytes"], 220)
            self.assertGreaterEqual(body["registry_keys_captured"], 1)
            self.assertTrue(body["synced_to_spooler_level_8"])
            primary = self.engine.db.queue_profile_by_share("TraKoRi-Ricoh-IMC7010")
            blob = bytes(primary["devmode_blob"])
            self.assertTrue(blob.endswith(PRIVATE))
            self.assertEqual(int.from_bytes(blob[96:98], "little"), 1)
            cloned = self.client.post("/api/printers/prn_ricoh_01/duplicate", json={
                "new_shared_name": "Office-Ricoh-Color",
                "overrides": {"color_mode": "COLOR", "duplex": "SIMPLEX"},
            })
        finally:
            spooler.create_port = original
        self.assertEqual(created, [])
        self.assertEqual(cloned.status_code, 201)
        copy = cloned.json()
        self.assertEqual(copy["status"], "CREATED")
        self.assertEqual(copy["parent_printer_id"], "prn_ricoh_01")
        self.assertEqual(copy["shared_name"], "Office-Ricoh-Color")
        self.assertEqual(copy["port_name"], "IP_192.168.1.150")
        self.assertTrue(copy["accessories_cloned"])
        self.assertTrue(copy["cloned_printer_id"].startswith("prn_ricoh_01_var"))
        color = self.engine.db.queue_profile_by_share("Office-Ricoh-Color")
        cloned_blob = bytes(color["devmode_blob"])
        self.assertEqual(len(cloned_blob), len(blob))
        self.assertTrue(cloned_blob.endswith(PRIVATE))
        self.assertEqual(int.from_bytes(cloned_blob[96:98], "little"), 2)
        self.assertEqual(int.from_bytes(cloned_blob[98:100], "little"), 1)
        names = {row["shared_name"] for row in self.client.get("/api/printers").json()}
        self.assertEqual(names, {"TraKoRi-Ricoh-IMC7010", "Office-Ricoh-Color"})
        self.assertTrue(all(row["id"] == "prn_ricoh_01" for row in self.client.get("/api/printers").json()))
        self.assertTrue(all(row["driver_revision"] != "none" for row in self.client.get("/api/printers").json()))
        pushed = self.client.post("/api/printers/prn_ricoh_01/push-defaults")
        self.assertEqual(pushed.status_code, 200)
        record = pushed.json()["zeroconf_txt_record"]
        self.assertEqual(record["Color"], "F")
        self.assertEqual(record["Duplex"], "T")
        again = self.client.get("/printers/prn_ricoh_01")
        self.assertIn("Black and white", again.text)
        self.assertIn("Office-Ricoh-Color", again.text)
        self.assertEqual(self.client.get("/").text.count("<strong>Ricoh IM C7010</strong>"), 1)

    def test_edit_defaults_stays_on_the_page_when_the_queue_is_missing(self):
        import trakori.config as config
        import trakori.spooler as spooler
        import trakori.web as web

        self.engine.db.upsert_printer(self._copier())
        self.client.get("/printers/prn_ricoh_01")
        original = (config.simulate, config.is_windows, spooler.queue_installed, web.needs_sign_in)
        config.simulate = lambda: False
        config.is_windows = lambda: True
        spooler.queue_installed = lambda share: False
        web.needs_sign_in = lambda path, method: False
        try:
            page = self.client.post("/printers/prn_ricoh_01/drivers/0/defaults")
        finally:
            config.simulate, config.is_windows, spooler.queue_installed, web.needs_sign_in = original
        self.assertEqual(page.status_code, 200)
        self.assertIn("Create the shared printer first", page.text)
        self.assertIn("Edit printer settings", page.text)
        self.assertNotIn("Internal Server Error", page.text)

    def test_defaults_and_copies_say_what_was_actually_chosen(self):
        import trakori.config as config
        import trakori.devmode as devmode
        import trakori.web as web

        self.engine.db.upsert_printer(self._copier())
        page = self.client.get("/printers/prn_ricoh_01")
        self.assertIn("Edit printer settings", page.text)
        self.assertNotIn('name="color_mode"', page.text)
        self.assertNotIn("Keep what is saved", page.text)
        self.assertNotIn("Open driver window on this PC", page.text)
        untouched = self.client.post("/printers/prn_ricoh_01/drivers/0/defaults")
        self.assertIn("Choose color, sides, or paper", untouched.text)
        self.assertNotIn("Saved ", untouched.text)
        same = self.client.post("/printers/prn_ricoh_01/drivers/0/duplicate", data={
            "new_shared_name": "Office-Copy",
        })
        self.assertIn("same settings as the main printer", same.text)
        self.assertNotIn("these defaults", same.text)
        mono = self.client.post("/printers/prn_ricoh_01/drivers/0/duplicate", data={
            "new_shared_name": "Office-Color",
            "color_mode": "COLOR",
            "duplex": "SIMPLEX",
            "paper_size": "LETTER",
        })
        self.assertIn("color, one side, Letter", mono.text)
        self.assertNotIn("these defaults", mono.text)
        stored = bytes(self.engine.db.queue_profile_by_share("Office-Color")["devmode_blob"])
        self.assertEqual(int.from_bytes(stored[96:98], "little"), 2)
        self.assertEqual(int.from_bytes(stored[98:100], "little"), 1)
        called = []
        import trakori.spooler as spooler
        original = (config.simulate, web.needs_sign_in, devmode.edit_shared_defaults, spooler.queue_installed)
        config.simulate = lambda: False
        web.needs_sign_in = lambda path, method: False
        spooler.queue_installed = lambda share: True
        devmode.edit_shared_defaults = lambda share: called.append(share) or "ok"
        try:
            remote = self.client.post("/printers/prn_ricoh_01/drivers/0/defaults", data={"open_window": "1"})
        finally:
            config.simulate, web.needs_sign_in, devmode.edit_shared_defaults, spooler.queue_installed = original
        self.assertEqual(called, [])
        self.assertIn("Choose color, sides, or paper", remote.text)
        self.assertNotIn("Saved ", remote.text)

    def test_a_copier_or_one_of_its_drivers_can_be_removed(self):
        self.engine.db.upsert_printer(self._copier())
        cloned = self.client.post("/api/printers/prn_ricoh_01/duplicate", json={
            "new_shared_name": "Office-Ricoh-Color",
        })
        self.assertEqual(cloned.status_code, 201)
        page = self.client.get("/printers/prn_ricoh_01")
        self.assertIn("Remove copier", page.text)
        self.assertNotIn("/drivers/0/remove", page.text)
        kept = self.client.post("/printers/prn_ricoh_01/drivers/0/remove")
        self.assertIn("main printer stays", kept.text)
        self.assertEqual(self.engine.db.printer("prn_ricoh_01")["shared_name"], "TraKoRi-Ricoh-IMC7010")
        color = self.engine.db.queue_profile_by_share("Office-Ricoh-Color")
        gone = self.client.post(f"/printers/prn_ricoh_01/drivers/{color['id']}/remove")
        self.assertIn("Removed Office-Ricoh-Color", gone.text)
        self.assertIsNone(self.engine.db.queue_profile_by_share("Office-Ricoh-Color"))
        names = {row["shared_name"] for row in self.client.get("/api/printers").json()}
        self.assertEqual(names, {"TraKoRi-Ricoh-IMC7010"})
        removed = self.client.post("/printers/prn_ricoh_01/remove", follow_redirects=False)
        self.assertEqual(removed.status_code, 303)
        home = self.client.get(removed.headers["location"])
        self.assertIn("Removed Ricoh IM C7010", home.text)
        self.assertNotIn("/printers/prn_ricoh_01", home.text)
        self.engine.db.upsert_printer(self._copier())
        self.assertIsNone(self.engine.db.printer("prn_ricoh_01"))
        found = self.client.get("/discovery")
        self.assertIn("Show again", found.text)
        self.assertIn("Hidden copiers", found.text)
        self.assertIn("It returns on the next scan", found.text)
        self.assertIn("Office network", found.text)
        self.assertIn("Only this network (optional)", found.text)
        self.assertIn("Leave empty to scan this PC's network", found.text)
        self.assertIn("SNMP password (community)", found.text)
        self.assertIn("Most copiers use public", found.text)
        self.assertNotIn("http-equiv=\"refresh\"", found.text)
        row = self.engine.db.removed_copiers()[0]
        self.client.post("/discovery/restore", data={"removed_id": str(row["id"])}, follow_redirects=False)
        self.engine.db.upsert_printer(self._copier())
        self.assertEqual(self.engine.db.printer("prn_ricoh_01")["model"], "IM C7010")


class JobSetupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.engine = Engine(DB(self.tmp / "config.db"))
        from fastapi.testclient import TestClient
        self.client = TestClient(create_app(self.engine))
        copier = {
            "id": "prn_ricoh_01",
            "brand": "Ricoh",
            "model": "IM C7010",
            "serial_number": "W7892301984",
            "mac_address": "00:26:73:9a:bc:11",
            "ip_address": "192.168.1.150",
            "port_number": 9100,
            "driver_name": "Ricoh Universal PCL6 Driver",
            "shared_name": "TraKoRi-Ricoh-IMC7010",
            "finisher_capabilities": ["Saddle Stitch"],
            "supplies": {"black_toner": 88},
            "status": "ONLINE",
        }
        self.engine.db.upsert_printer(copier)

    def test_only_settings_the_driver_offers_can_be_used(self):
        from trakori.printticket import build_ticket, fixture
        from trakori.aijobs import constrain, parse_model
        from trakori.web import needs_sign_in
        capability = fixture()
        self.assertNotIn("Manual", [option["name"] for feature in capability["features"] if feature["name"] == "JobInputBin" for option in feature["options"]])
        self.assertIn("Letter", capability["features"][0]["options"][0]["display_name"])
        rejected = parse_model('```json\n{"selected_features":[{"feature":"PageMediaSize","option":"NorthAmerica11x17","reason":"Folded bulletin."}],"unsupported_requests":["Tri-fold is not on this copier."],"human_summary":"11x17 booklet.","proposed_queue_name":"Sunday bulletin"}\n```')
        kept = constrain(rejected, capability)
        self.assertEqual(kept["selected"][0]["option"], "NorthAmerica11x17")
        self.assertIn("Tri-fold", kept["warnings"][0])
        ticket = build_ticket(capability, kept["selected"])
        self.assertIn("NorthAmerica11x17", ticket)
        self.assertNotIn("DEVMODE", ticket)
        invented = constrain({"selected_features": [{"feature": "JobFold", "option": "ZFold"}]}, capability)
        self.assertEqual(invented["selected"], [])
        self.assertTrue(invented["warnings"])
        with self.assertRaises(Exception):
            parse_model("<psf:PrintTicket><psf:Feature name='psk:JobStaple'/></psf:PrintTicket>")
        from trakori.printticket import describe_changes, job_level, present
        from trakori.aijobs import _prompt_for
        both = {
            "features": [
                {"name": "PageOutputColor", "display_name": "Color", "options": [{"name": "Color", "display_name": "Color"}]},
                {"name": "JobOutputColor", "display_name": "Color", "options": [{"name": "Monochrome", "display_name": "Black and white"}]},
            ]
        }
        shown = present(both)
        names = [item["name"] for item in shown["primary"] + shown["more"]]
        self.assertEqual(names, ["JobOutputColor"])
        self.assertEqual(job_level(both["features"])[0]["name"], "JobOutputColor")
        extras = [
            {"name": f"Extra{index}", "display_name": f"Extra {index}", "options": [{"name": "On", "display_name": "On"}]}
            for index in range(30)
        ]
        extras.append({"name": "JobStaple", "display_name": "Staple", "options": [{"name": "SaddleStitch", "display_name": "Saddle stitch"}]})
        prompt = _prompt_for({"features": extras}, "saddle stitch booklet", "")
        self.assertIn("Extra29", prompt)
        self.assertIn("SaddleStitch", prompt)
        self.assertEqual(len(present({"features": extras})["more"]), 30)
        grouped = present(fixture())
        self.assertEqual([group["label"] for group in grouped["groups"]], ["Paper", "Layout", "Color", "Finishing"])
        self.assertEqual([item["name"] for item in grouped["groups"][0]["features"]], ["PageMediaSize", "JobInputBin"])
        wrapped = (
            '<?xml version="1.0"?><psf:PrintTicket xmlns:psf="http://schemas.microsoft.com/windows/2003/08/printing/printschemaframework" '
            'xmlns:psk="http://schemas.microsoft.com/windows/2003/08/printing/printschemakeywords">{body}</psf:PrintTicket>'
        )
        base = wrapped.format(body='<psf:Feature name="psk:PageMediaSize"><psf:Option name="psk:NorthAmericaLetter"/></psf:Feature>')
        merged = wrapped.format(body=(
            '<psf:Feature name="psk:PageMediaSize"><psf:Option name="psk:NorthAmerica11x17"/></psf:Feature>'
            '<psf:Feature name="psk:JobStaple"><psf:Option name="psk:SaddleStitch"/></psf:Feature>'
        ))
        _kept, sentences = describe_changes(
            capability,
            [{"feature": "JobStaple", "option": "SaddleStitch", "feature_label": "Staple", "option_label": "Saddle stitch"}],
            base,
            merged,
        )
        self.assertIn("The driver changed Paper size from Letter to 11×17 so the booklet fits.", sentences)
        self.assertTrue(needs_sign_in("/settings/ai", "GET"))
        self.assertTrue(needs_sign_in("/api/printers/prn/ai-preview", "POST"))
        self.assertTrue(needs_sign_in("/api/printers/prn/print-sample", "POST"))

    def test_a_described_job_becomes_its_own_share_without_printing(self):
        from unittest.mock import patch
        answer = (
            '{"proposed_queue_name":"Sunday bulletin","human_summary":"11x17 saddle-stitched bulletin.",'
            '"selected_features":['
            '{"feature":"PageMediaSize","option":"NorthAmerica11x17","reason":"Folded letter pages."},'
            '{"feature":"JobStaple","option":"SaddleStitch","reason":"Staple on the fold."},'
            '{"feature":"JobFold","option":"ZFold","reason":"Not offered."}'
            '],"unsupported_requests":[]}'
        )
        with patch("trakori.aijobs.ask", return_value=answer):
            self.engine.db.save_ai_config("BYOK", "openai", "https://api.openai.com/v1", b"stored", "gpt-4o", "gpt-4o")
            with patch("trakori.aijobs._saved_secret", return_value="sk-test-key"):
                preview = self.client.post("/api/printers/prn_ricoh_01/ai-preview", json={
                    "prompt": "11x17 saddle stitched bulletin",
                    "target_queue_name": "Sunday bulletin",
                })
        self.assertEqual(preview.status_code, 200)
        body = preview.json()
        self.assertFalse(body["applied"])
        self.assertEqual(body["selected_features"][0]["option"], "NorthAmerica11x17")
        self.assertTrue(body["unsupported_requests"])
        self.assertIsNone(self.engine.db.queue_profile_by_share("Sunday bulletin"))
        created = self.client.post("/api/printers/prn_ricoh_01/ai-apply", json={
            "queue_name": "Sunday bulletin",
            "selected_features": body["selected_features"],
        })
        self.assertEqual(created.status_code, 201)
        self.assertEqual(created.json()["shared_name"], "Sunday bulletin")
        self.assertIsNotNone(self.engine.db.queue_profile_by_share("Sunday bulletin"))
        page = self.client.get("/printers/prn_ricoh_01/job?driver=Sunday+bulletin")
        self.assertEqual(page.status_code, 200)
        self.assertIn("Start from printer", page.text)
        self.assertNotIn("Use this printer", page.text)
        self.assertIn("New printer name", page.text)
        self.assertIn("Save these settings", page.text)
        self.assertIn("Save as a new printer", page.text)
        self.assertIn("Leave as is (Letter)", page.text)
        self.assertIn("Find a setting", page.text)
        self.assertIn('role="tab"', page.text)
        self.assertIn("Finishing", page.text)
        self.assertIn("Layout", page.text)
        self.assertIn("Some choices depend on paper size", page.text)
        self.assertIn('value="Sunday bulletin" selected', page.text)
        self.assertIn('name="source" value="Sunday bulletin"', page.text)
        copier = self.client.get("/printers/prn_ricoh_01")
        self.assertIn("driver-card", copier.text)
        self.assertIn("Edit printer settings", copier.text)
        self.assertIn("Paper size", page.text)
        self.assertIn("Print a test booklet (4 pages)", page.text)
        self.assertIn("which side is up", page.text)
        self.assertIn("Printer settings", page.text)
        self.assertIn("Back to this copier", page.text)
        paper = page.text.split("Check it on paper", 1)[1]
        self.assertIn("Sunday bulletin", paper)
        self.assertIn('name="source" value="Sunday bulletin"', paper)
        self.assertNotIn('name="share"', paper)
        stayed = self.client.post("/printers/prn_ricoh_01/job/sample", data={"source": "Sunday bulletin"})
        self.assertIn("Test mode: nothing was printed.", stayed.text)
        self.assertIn('value="Sunday bulletin" selected', stayed.text)
        self.assertIn("Sunday bulletin", stayed.text.split("Check it on paper", 1)[1])
        self.assertIn("Save these settings", stayed.text)
        changed = self.client.post("/printers/prn_ricoh_01/job/update", data={
            "source": "Sunday bulletin",
            "choice": ["PageMediaSize|ISOA4"],
        })
        self.assertIn("Updated Sunday bulletin.", changed.text)
        self.assertEqual(
            [row["share_name"] for row in self.engine.db.queue_profiles("prn_ricoh_01")].count("Sunday bulletin"),
            1,
        )
        main_saved = self.client.post("/printers/prn_ricoh_01/job/update", data={
            "source": "TraKoRi-Ricoh-IMC7010",
            "choice": ["PageMediaSize|NorthAmericaLegal"],
        })
        self.assertIn("Updated TraKoRi-Ricoh-IMC7010.", main_saved.text)
        self.assertEqual(self.engine.db.printer("prn_ricoh_01")["shared_name"], "TraKoRi-Ricoh-IMC7010")
        detail = self.client.get("/printers/prn_ricoh_01")
        self.assertIn('name="driver"', detail.text)
        self.assertIn("Sunday bulletin", detail.text)
        printed = self.client.post("/printers/prn_ricoh_01/test", data={"driver": "Sunday bulletin"})
        self.assertIn("Sent a test page", printed.text)
        self.assertIn("Sunday bulletin", printed.text)
        sample = self.client.post("/api/printers/prn_ricoh_01/print-sample", json={"share": "Sunday bulletin"})
        self.assertEqual(sample.status_code, 200)
        self.assertFalse(sample.json()["sent"])
        self.assertEqual(len(sample.json()["pages"]), 4)
        home = self.client.get("/")
        self.assertIn("AI connection", home.text)

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_the_api_key_is_encrypted_and_never_returned(self):
        from unittest.mock import patch
        secret = "sk-test-office-key"
        with patch("trakori.aijobs._handshake"):
            saved = self.client.post("/api/settings/ai", json={
                "mode": "BYOK",
                "provider_name": "anthropic",
                "api_key": secret,
                "text_model": "claude-3-5-haiku-latest",
                "vision_model": "claude-3-5-sonnet-latest",
            })
        self.assertEqual(saved.status_code, 200)
        shown = saved.json()
        self.assertEqual(shown["status"], "healthy")
        self.assertNotIn(secret, str(shown))
        self.assertTrue(shown["has_stored_key"])
        raw = Path(self.engine.db.path).read_bytes()
        self.assertNotIn(secret.encode(), raw)
        self.assertNotIn(b"sk-test-office-key", raw)
        managed = self.client.post("/api/settings/ai", json={"mode": "TRAKORI_MANAGED", "provider_name": "openai", "api_key": secret})
        self.assertEqual(managed.status_code, 400)
        self.assertIn("not connected", managed.text)
        page = self.client.get("/settings/ai")
        self.assertIn("Your own key", page.text)
        self.assertIn("A model on this network", page.text)
        self.assertIn("Filled in for you", page.text)
        self.assertIn("https://platform.openai.com/api-keys", page.text)
        self.assertIn("https://platform.claude.com/keys/api-keys", page.text)
        self.assertIn("https://aistudio.google.com/apikey", page.text)
        self.assertIn("https://openrouter.ai/keys", page.text)
        self.assertIn("https://ollama.com/download", page.text)
        self.assertNotIn('type="checkbox"', page.text)
        with patch("trakori.aijobs._handshake"):
            picked = self.client.post("/settings/ai", data={
                "mode": "BYOK",
                "provider_name": "gemini",
                "use_preset": "1",
                "base_url": "https://wrong.example",
                "api_key": "gemini-test-key",
                "text_model": "not-a-model",
                "vision_model": "not-a-model",
            }, follow_redirects=True)
        self.assertIn("Get a Gemini key", picked.text)
        self.assertIn("https://generativelanguage.googleapis.com/v1beta", picked.text)
        saved_row = self.engine.db.ai_config()
        self.assertEqual(saved_row["provider_name"], "gemini")
        self.assertEqual(saved_row["base_url"], "https://generativelanguage.googleapis.com/v1beta")
        self.assertEqual(saved_row["text_model"], "gemini-4-hydrogen")
        self.assertEqual(saved_row["vision_model"], "gemini-4-hydrogen")

    def test_a_refused_connection_is_a_sentence(self):
        import json
        from unittest.mock import patch

        class Reply:
            status_code = 400
            text = """{
  "error": {
    "code": 400,
    "message": "API key not valid. Please pass a valid API key.",
    "status": "INVALID_ARGUMENT"
  }
}"""

            def json(self):
                return json.loads(self.text)

        with patch("trakori.aijobs.httpx.post", return_value=Reply()):
            page = self.client.post("/settings/ai", data={
                "mode": "BYOK",
                "provider_name": "gemini",
                "use_preset": "1",
                "api_key": "AIzaSyTestKeyValue123456",
            }, follow_redirects=True)
        self.assertIn("That key was refused", page.text)
        flash = page.text.split('class="flash', 1)[1].split("</p>", 1)[0]
        self.assertNotIn("{", flash)
        self.assertNotIn("AIzaSyTestKeyValue123456", page.text)
        Reply.status_code = 404
        Reply.text = """{
  "error": {
    "message": "The model does not exist",
    "code": "model_not_found"
  }
}"""
        with patch("trakori.aijobs.httpx.post", return_value=Reply()):
            refused = self.client.post("/settings/ai", data={
                "mode": "BYOK",
                "provider_name": "openai",
                "use_preset": "1",
                "api_key": "sk-test-office-key",
            }, follow_redirects=True)
        self.assertIn("did not accept this model name", refused.text)
        refused_flash = refused.text.split('class="flash', 1)[1].split("</p>", 1)[0]
        self.assertNotIn("{", refused_flash)
        self.assertNotIn("sk-test-office-key", refused_flash)


class CopierAccessTests(unittest.TestCase):
    def setUp(self):
        from trakori import copierbook
        copierbook._FACTORY_MISSED.clear()
        copierbook._KYOCERA_ORIGIN.clear()

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_old_copiers_can_use_tls_1_0(self):
        import socket
        import ssl
        import subprocess
        import tempfile
        import threading
        from pathlib import Path

        from trakori.copierbook import copier_tls

        from shutil import which
        openssl = which("openssl") or ""
        if not openssl:
            git = Path(r"C:\Program Files\Git\usr\bin\openssl.exe")
            openssl = str(git) if git.exists() else ""
        if not openssl:
            self.fail("openssl is required to build the old copier certificate")
        folder = Path(tempfile.mkdtemp())
        key = folder / "key.pem"
        cert = folder / "cert.pem"
        made = subprocess.run(
            [openssl, "req", "-x509", "-newkey", "rsa:1024", "-keyout", str(key), "-out", str(cert),
             "-days", "1", "-nodes", "-subj", "/CN=localhost"],
            capture_output=True, text=True,
        )
        self.assertEqual(made.returncode, 0, made.stderr)
        server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        server.minimum_version = ssl.TLSVersion.TLSv1
        server.maximum_version = ssl.TLSVersion.TLSv1
        server.set_ciphers("DEFAULT:@SECLEVEL=0")
        server.load_cert_chain(cert, key)
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        sock.listen(1)
        port = sock.getsockname()[1]

        def serve():
            conn, _addr = sock.accept()
            try:
                with server.wrap_socket(conn, server_side=True) as wrapped:
                    wrapped.recv(16)
                    wrapped.send(b"ok")
            except OSError:
                pass
            finally:
                sock.close()

        threading.Thread(target=serve, daemon=True).start()
        old = ssl._create_unverified_context()
        with self.assertRaises(ssl.SSLError):
            with socket.create_connection(("127.0.0.1", port), 2) as raw:
                with old.wrap_socket(raw, server_hostname="localhost"):
                    pass
        sock2 = socket.socket()
        sock2.bind(("127.0.0.1", 0))
        sock2.listen(1)
        port2 = sock2.getsockname()[1]

        def serve2():
            conn, _addr = sock2.accept()
            try:
                with server.wrap_socket(conn, server_side=True) as wrapped:
                    wrapped.recv(16)
                    wrapped.send(b"ok")
            finally:
                sock2.close()

        threading.Thread(target=serve2, daemon=True).start()
        with socket.create_connection(("127.0.0.1", port2), 2) as raw:
            with copier_tls().wrap_socket(raw, server_hostname="localhost") as wrapped:
                wrapped.send(b"hi")
                self.assertEqual(wrapped.recv(8), b"ok")

    def test_no_answer_says_why(self):
        import ssl
        from trakori.copierbook import _no_answer
        self.assertIn("secure web page", _no_answer(ssl.SSLError("TLSV1_ALERT_PROTOCOL_VERSION")))
        self.assertIn("did not reply in time", _no_answer(TimeoutError("timed out")))
        self.assertIn("web page is turned off", _no_answer(ConnectionRefusedError("connection refused")))
        self.assertIn("cannot reach", _no_answer(OSError("host is unreachable")))

    def test_kyocera_falls_back_to_http(self):
        from unittest.mock import patch
        from trakori.copierbook import _kyocera_origin, _opener

        def request(_opener, url, *_args, **_kwargs):
            if url.startswith("https://"):
                raise OSError("TLSV1_ALERT_PROTOCOL_VERSION")
            return 200, b"menu"

        with patch("trakori.copierbook._request", side_effect=request):
            self.assertEqual(_kyocera_origin(_opener(), "10.9.9.8"), "http://10.9.9.8")

    def test_kyocera_that_never_answers_says_why(self):
        from unittest.mock import patch
        from trakori.copierbook import _kyocera_origin, _opener

        with patch("trakori.copierbook._request", side_effect=TimeoutError("timed out")):
            with self.assertRaises(ValueError) as caught:
                _kyocera_origin(_opener(), "10.9.9.7")
        self.assertIn("did not reply in time", str(caught.exception))

    def test_ricoh_address_page_shows_the_copier_sentence(self):
        from trakori.copierbook import _ricoh_entries, _ricoh_notice

        limit = (
            '<html><form><input type="hidden" name="wimToken" value="1418940728">'
            '<tr class="responseMessage"><td>Error</td></tr>'
            '<tr class="responseMessage"><td>No. of users accessing the server exceeds '
            "the maximum allowable limit. Please try again later.</td></tr></form></html>"
        )
        self.assertIn("maximum allowable limit", _ricoh_notice(limit))
        self.assertEqual(_ricoh_entries(limit), [])
        listed = (
            '<tr><td><input type="radio" name="entryIndex" value="00001,Ada Lovelace"></td>'
            "<td>Ada Lovelace</td><td>ada@example.com</td></tr>"
        )
        self.assertEqual(
            _ricoh_entries(listed),
            [{"name": "Ada Lovelace", "email": "ada@example.com"}],
        )
        self.assertEqual(_ricoh_notice("<html><input name=\"wimToken\" value=\"9\"></html>"), "")
        from unittest.mock import patch
        from trakori.copierbook import _ricoh_people

        def request(_opener, _url, *_args, **_kwargs):
            return 200, limit.encode()

        opener = type("Opener", (), {"trakori_signed_in": True})()
        with patch("trakori.copierbook._signed_opener", return_value=opener), \
                patch("trakori.copierbook._request", side_effect=request):
            with self.assertRaises(ValueError) as caught:
                _ricoh_people("10.2.10.75", "admin", "")
        self.assertIn("maximum allowable limit", str(caught.exception))

    def test_a_full_ricoh_session_stops_on_that_page(self):
        from unittest.mock import patch
        from trakori.copierbook import _ricoh_address_home

        calls = []
        page = (
            '<html><input type="hidden" name="wimToken" value="1418940728">'
            '<tr class="responseMessage"><td>No. of users accessing the server exceeds '
            "the maximum allowable limit. Please try again later.</td></tr></html>"
        ).encode()

        def request(_opener, url, *_args, **_kwargs):
            calls.append(url)
            return 200, page

        opener = type("Opener", (), {
            "trakori_signed_in": True,
            "trakori_ricoh_origin": "http://10.2.10.75",
        })()
        with patch("trakori.copierbook._request", side_effect=request):
            with self.assertRaises(ValueError) as caught:
                _ricoh_address_home(opener, "10.2.10.75")
        self.assertIn("maximum allowable limit", str(caught.exception))
        self.assertEqual(calls, ["http://10.2.10.75/web/entry/en/address/adrsList.cgi"])

    def test_hp_sign_in_posts_as_the_page_script_does(self):
        from unittest.mock import patch
        from trakori.copierbook import _hp_sign_in

        class Reply:
            def __init__(self, body: bytes):
                self.status = 200
                self._body = body

            def read(self, _size: int) -> bytes:
                return self._body

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

        seen = {}

        class Opener:
            def open(self, request, timeout=15):
                seen["header"] = request.get_header("X-requested-with")
                seen["timeout"] = timeout
                seen["body"] = request.data.decode()
                return Reply(b"<html>Signed in</html>")

        page = b'<input name="CSRFToken" value="tok123">'
        with patch("trakori.copierbook._request", return_value=(200, page)):
            _hp_sign_in(Opener(), "10.2.10.40", "secret")
        self.assertEqual(seen["header"], "XMLHttpRequest")
        self.assertIn("PasswordTextBox=secret", seen["body"])
        self.assertIn("CSRFToken=tok123", seen["body"])

        class Refused(Opener):
            def open(self, request, timeout=15):
                return Reply(b'<input name="PasswordTextBox"><input name="signInOk">')

        with patch("trakori.copierbook._request", return_value=(200, page)):
            with self.assertRaises(ValueError) as caught:
                _hp_sign_in(Refused(), "10.2.10.40", "secret")
        self.assertIn("refused that admin user or password", str(caught.exception))

    def test_a_username_with_no_password_is_sent_as_typed(self):
        from unittest.mock import patch
        from trakori.copierbook import _signed_opener

        calls = []

        def confirm(_opener, _ip, user, password, kind):
            calls.append((user, password, kind))

        with patch("trakori.copierbook._confirm_sign_in", side_effect=confirm), \
                patch("trakori.copierbook._factory_sign_in") as factory:
            _signed_opener("10.2.10.75", "supervisor", "", "ricoh")
        factory.assert_not_called()
        self.assertEqual(calls, [("supervisor", "", "ricoh")])

    def test_blank_password_tries_the_factory_account_once(self):
        from unittest.mock import patch
        from trakori.copierbook import _ricoh_smtp

        calls = []

        def confirm(_opener, _ip, user, password, kind):
            calls.append((user, password, kind))
            raise ValueError("The copier refused that admin user or password.")

        def request(_opener, url, *_args, **_kwargs):
            return 200, b"<html>smtp</html>"

        with patch("trakori.copierbook._confirm_sign_in", side_effect=confirm), \
                patch("trakori.copierbook._request", side_effect=request):
            with self.assertRaises(ValueError) as first:
                _ricoh_smtp("10.9.9.9", "", "")
            self.assertIn("factory account was tried and refused", str(first.exception))
            self.assertEqual(calls, [("admin", "", "ricoh")])
            calls.clear()
            with self.assertRaises(ValueError) as second:
                _ricoh_smtp("10.9.9.9", "", "")
            self.assertIn("factory account was tried and refused", str(second.exception))
            self.assertEqual(calls, [])

    def test_ricoh_reads_the_signed_in_page(self):
        from unittest.mock import patch
        from trakori.copierbook import _ricoh_smtp

        seen = []

        def request(_opener, url, *_args, **_kwargs):
            seen.append(url)
            if "/web/entry/" in url:
                return 200, (
                    b'<input name="smtpServer" value="smtp.example.com">'
                    b'<input name="smtpSendPort" value="25">smtp'
                )
            return 200, b"smtp guest"

        with patch("trakori.copierbook._confirm_sign_in"), \
                patch("trakori.copierbook._request", side_effect=request):
            view = _ricoh_smtp("10.9.9.6", "admin", "secret")
        self.assertTrue(any("/web/entry/" in url for url in seen))
        self.assertEqual(view["host"], "smtp.example.com")

    def test_hp_wizard_pairs_keep_every_checked_box(self):
        from trakori.copierbook import _hp_wizard_pairs

        page = """
        <form action="/hp/device/SmtpWizard/Save">
        <input type="radio" name="SmtpSelection" value="0">
        <input type="radio" name="SmtpSelection" value="1" checked>
        <input type="checkbox" name="Usage" value="email" checked disabled>
        <input type="checkbox" name="Usage" value="scan" checked>
        <input type="checkbox" name="Usage" value="fax" checked>
        <input type="checkbox" name="Usage" value="alerts">
        <select name="SmtpPort"><option value="25">25</option><option value="587" selected>587</option></select>
        </form>
        """
        pairs = _hp_wizard_pairs(page)
        self.assertEqual([value for name, value in pairs if name == "SmtpSelection"], ["1"])
        self.assertEqual([value for name, value in pairs if name == "Usage"], ["scan", "fax"])
        self.assertNotIn("email", [value for name, value in pairs if name == "Usage"])
        self.assertEqual([value for name, value in pairs if name == "SmtpPort"], ["587"])

    def test_hp_smtp_reads_the_server_table(self):
        from unittest.mock import patch
        from trakori.copierbook import _hp_smtp

        page = """
        <html>smtp
        <input type="checkbox" value="ALL" id="SmtpServerSelectAll" name="SmtpServerSelectAll"/>
        <table id="SmtpTable">
        <tr><th>Server Name</th><th>Port Number</th></tr>
        <tr>
        <td><input type="checkbox" value="guid-1" id="ContractId_0" name="SmtpServerContractId"/></td>
        <td id="SmtpServerName_0">smtp.gmail.com</td>
        <td id="SmtpPort_0">25</td>
        <td id="SmtpUsage_0">Send Email</td>
        </tr>
        </table>
        </html>
        """.encode()

        def request(_opener, url, *_args, **_kwargs):
            if "/hp/device/BasicSend/Edit" in url:
                return 200, page
            return 404, b""

        with patch("trakori.copierbook._confirm_sign_in"), \
                patch("trakori.copierbook._request", side_effect=request):
            view = _hp_smtp("10.2.10.94", "admin", "")
        self.assertEqual(view["host"], "smtp.gmail.com")
        self.assertEqual(view["port"], "25")

    def test_hp_smtp_pull_reads_the_wizard_and_cancels(self):
        from unittest.mock import patch
        from trakori.copierbook import _hp_smtp

        listed = """
        <html><form action="/hp/device/BasicSend/Save">
        <input name="CSRFToken" value="tok-list">
        <input name="EmailFromAddress" value="scanner@example.com">
        <table id="SmtpTable"><tr>
        <td><input type="checkbox" value="guid-1" name="SmtpServerContractId"></td>
        <td id="SmtpServerName_0">smtp.gmail.com</td>
        <td id="SmtpPort_0">587</td>
        </tr></table>
        <input type="submit" name="FormButtonEditSmtpServer" value="Edit...">
        </form></html>
        """.encode()
        server = """
        <html><form action="/hp/device/SmtpWizard/Save">
        <input name="CSRFToken" value="tok-server"><input name="StepId" value="4">
        <input name="SmtpServerAddress" value="smtp.gmail.com">
        <input name="SmtpServerPort" value="587">
        <input type="checkbox" name="UseSsl" value="on" checked>
        <input type="submit" name="FormButtonNext" value="Next">
        <input type="submit" name="FormButtonWizardCancel" value="Cancel">
        </form></html>
        """.encode()
        auth = """
        <html><form action="/hp/device/SmtpWizard/Save">
        <input name="CSRFToken" value="tok-auth"><input name="StepId" value="6">
        <input type="radio" name="SmtpAuthentication" value="0">
        <input type="radio" name="SmtpAuthentication" value="1" checked>
        <input type="submit" name="FormButtonNext" value="Next">
        <input type="submit" name="FormButtonWizardCancel" value="Cancel">
        </form></html>
        """.encode()
        finish = """
        <html><form action="/hp/device/SmtpWizard/Save">
        <input name="CSRFToken" value="tok-finish"><input name="StepId" value="8">
        <input name="CredentialUserName" value="mail.user@example.com">
        <input type="password" name="CredentialPassword" value="">
        <input type="submit" name="FormButtonFinish" value="Finish">
        <input type="submit" name="FormButtonWizardCancel" value="Cancel">
        </form></html>
        """.encode()
        posts = []
        wizard = [server, auth, finish]

        def request(_opener, url, _user, _password, data=None, *_args, **_kwargs):
            if data:
                posts.append(data.decode())
                if "FormButtonWizardCancel" in data.decode():
                    return 200, listed
                return 200, wizard[min(len(posts) - 1, len(wizard) - 1)]
            return 200, listed

        with patch("trakori.copierbook._confirm_sign_in"), \
                patch("trakori.copierbook._request", side_effect=request):
            view = _hp_smtp("10.2.10.94", "admin", "")
        self.assertEqual(view["host"], "smtp.gmail.com")
        self.assertEqual(view["port"], "587")
        self.assertEqual(view["reply"], "scanner@example.com")
        self.assertEqual(view["security"], "TLS")
        self.assertEqual(view["auth"], "On")
        self.assertEqual(view["user"], "mail.user@example.com")
        self.assertTrue(view["password_set"])
        self.assertEqual(view["password"], "")
        self.assertTrue(any("FormButtonEditSmtpServer" in post for post in posts))
        self.assertTrue(any("FormButtonWizardCancel" in post for post in posts))
        self.assertFalse(any("FormButtonFinish" in post for post in posts))

    def test_hp_smtp_pull_reads_default_from(self):
        from unittest.mock import patch
        from trakori.copierbook import _hp_smtp

        page = """
        <html><form action="/hp/device/BasicSend/Save">
        <select name="UseSignedInUserAsSender">
        <option value="True">User's address</option>
        <option value="False" selected>Default From:</option>
        </select>
        <input type="text" id="EmailFromAddress" name="EmailFromAddress" value="scanner@example.com"/>
        <table id="SmtpTable"><tr>
        <td><input type="checkbox" value="guid-1" name="SmtpServerContractId"></td>
        <td id="SmtpServerName_0">smtp.gmail.com</td>
        <td id="SmtpPort_0">587</td>
        </tr></table>
        </form></html>
        """.encode()

        def request(_opener, url, *_args, **_kwargs):
            if "/hp/device/BasicSend/Edit" in url:
                return 200, page
            return 404, b""

        with patch("trakori.copierbook._confirm_sign_in"), \
                patch("trakori.copierbook._request", side_effect=request):
            view = _hp_smtp("10.2.10.94", "admin", "")
        self.assertEqual(view["reply"], "scanner@example.com")

    def test_hp_smtp_pull_uses_the_mail_account_when_default_from_is_empty(self):
        from unittest.mock import patch
        from trakori.copierbook import _hp_smtp

        listed = """
        <html><form action="/hp/device/BasicSend/Save">
        <input name="CSRFToken" value="tok-list">
        <select name="UseSignedInUserAsSender">
        <option value="True">User's address</option>
        <option value="False" selected>Default From:</option>
        </select>
        <input type="text" id="EmailFromAddress" name="EmailFromAddress"/>
        <table id="SmtpTable"><tr>
        <td><input type="checkbox" value="guid-1" name="SmtpServerContractId"></td>
        <td id="SmtpServerName_0">smtp.gmail.com</td>
        <td id="SmtpPort_0">587</td>
        </tr></table>
        <input type="submit" name="FormButtonEditSmtpServer" value="Edit...">
        </form></html>
        """.encode()
        finish = """
        <html><form action="/hp/device/SmtpWizard/Save">
        <input name="CSRFToken" value="tok-finish"><input name="StepId" value="8">
        <input name="CredentialUserName" value="mail.user@example.com">
        <input type="submit" name="FormButtonFinish" value="Finish">
        <input type="submit" name="FormButtonWizardCancel" value="Cancel">
        </form></html>
        """.encode()

        def request(_opener, url, _user, _password, data=None, *_args, **_kwargs):
            if data and "FormButtonWizardCancel" in data.decode():
                return 200, listed
            if data:
                return 200, finish
            return 200, listed

        with patch("trakori.copierbook._confirm_sign_in"), \
                patch("trakori.copierbook._request", side_effect=request):
            view = _hp_smtp("10.2.10.94", "admin", "")
        self.assertEqual(view["user"], "mail.user@example.com")
        self.assertEqual(view["reply"], "mail.user@example.com")

    def test_hp_smtp_send_writes_the_sender_email(self):
        from unittest.mock import patch
        from trakori.copierbook import write_smtp

        listed = """
        <html><form action="/hp/device/BasicSend/Save">
        <input name="CSRFToken" value="tok-list">
        <select name="UseSignedInUserAsSender">
        <option value="True">User's address</option>
        <option value="False" selected>Default From:</option>
        </select>
        <input type="checkbox" id="FromEditable" name="FromEditable" checked="checked"/>
        <input type="text" id="EmailFromAddress" name="EmailFromAddress"/>
        <table id="SmtpTable"><tr>
        <td><input type="checkbox" value="guid-1" name="SmtpServerContractId"></td>
        <td id="SmtpServerName_0">smtp.gmail.com</td>
        <td id="SmtpPort_0">587</td>
        </tr></table>
        <input type="submit" name="FormButtonEditSmtpServer" value="Edit...">
        <input type="submit" name="FormButtonSubmit" value="Apply">
        </form></html>
        """.encode()
        server = """
        <html><form action="/hp/device/SmtpWizard/Save">
        <input name="CSRFToken" value="tok-server"><input name="StepId" value="4">
        <input name="SmtpServerAddress" value="smtp.gmail.com">
        <input name="SmtpServerPort" value="587">
        <input type="submit" name="FormButtonFinish" value="Finish">
        </form></html>
        """.encode()
        saved = listed.replace(
            b'<input type="text" id="EmailFromAddress" name="EmailFromAddress"/>',
            b'<input type="text" id="EmailFromAddress" name="EmailFromAddress" value="scanner@example.com"/>',
        )
        posts = []

        def request(_opener, url, _user, _password, data=None, *_args, **_kwargs):
            if data:
                posts.append(data.decode())
                if "EmailFromAddress=scanner%40example.com" in data.decode():
                    return 200, saved
                if "FormButtonFinish" in data.decode():
                    return 200, listed
                return 200, server
            if any("EmailFromAddress=scanner%40example.com" in post for post in posts):
                return 200, saved
            return 200, listed

        with patch("trakori.copierbook._confirm_sign_in"), \
                patch("trakori.copierbook._request", side_effect=request):
            view = write_smtp(
                {"brand": "HP", "model": "Color LaserJet MFP E87740", "ip_address": "10.2.10.94"},
                "admin", "",
                {"host": "smtp.gmail.com", "port": "587", "reply": "scanner@example.com"},
            )
        self.assertTrue(any("EmailFromAddress=scanner%40example.com" in post for post in posts))
        self.assertTrue(any("UseSignedInUserAsSender=False" in post for post in posts))
        self.assertTrue(any("FromEditable=" in post for post in posts))
        self.assertEqual(view["reply"], "scanner@example.com")

    def test_ricoh_smtp_pull_uses_the_scans_form_words(self):
        from trakori.copierbook import _ricoh_mail_view

        view = _ricoh_mail_view(
            b"<html>smtp"
            b'<input name="smtpServerName" value="smtp.example.com">'
            b'<input name="smtpSendPort" value="587">'
            b'<input name="smtpUserName" value="scan@example.com">'
            b'<input name="adminMailAddress" value="scan@example.com">'
            b'<input name="smtpOverSSL" value="false">'
            b'<input name="smtpAuth" value="true">'
            b"</html>"
        )
        self.assertIsNotNone(view)
        self.assertEqual(view["user"], "scan@example.com")
        self.assertEqual(view["reply"], "scan@example.com")
        self.assertEqual(view["security"], "Off")
        self.assertEqual(view["auth"], "On")
        self.assertTrue(view["password_set"])

    def test_hp_smtp_walks_the_wizard_until_finish(self):
        from unittest.mock import patch
        from trakori.copierbook import write_smtp

        listed = """
        <html><form action="/hp/device/SearchResult/Save">
        <input name="CSRFToken" value="tok">
        <input name="globalSearch">
        </form>
        <form action="&#47;hp&#47;device&#47;BasicSend&#47;Save">
        <input name="CSRFToken" value="tok">
        <input name="FilterUsage" value="SendToEmail">
        <input type="checkbox" value="ALL" name="SmtpServerSelectAll">
        <table id="SmtpTable"><tr>
        <td><input type="checkbox" value="guid-1" name="SmtpServerContractId"></td>
        <td id="SmtpServerName_0">old.example</td>
        <td id="SmtpPort_0">25</td>
        <td id="SmtpUsage_0">Send Email</td>
        </tr></table>
        <input type="submit" name="FormButtonEditSmtpServer" value="Edit...">
        <input type="submit" name="FormButtonAddSmtpServer" value="Add...">
        </form></html>
        """.encode()
        choice = """
        <html><form action="/hp/device/SmtpWizard/Save">
        <input name="CSRFToken" value="tok-choice"><input name="StepId" value="1">
        <input type="radio" id="KnowServer" name="SmtpServerChoice" value="Known">
        <label for="KnowServer">I know my SMTP server address or host name</label>
        <input type="radio" id="SearchServer" name="SmtpServerChoice" value="Search">
        <label for="SearchServer">Search the network</label>
        <input type="submit" name="FormButtonNext" value="Next">
        </form></html>
        """.encode()
        server = """
        <html><form action="/hp/device/SmtpWizard/Save">
        <input name="CSRFToken" value="tok-server"><input name="StepId" value="2">
        <input name="SmtpServerName" value="">
        <input name="SmtpPort" value="25">
        <input type="submit" name="FormButtonNext" value="Next">
        </form></html>
        """.encode()
        middle = """
        <html><form action="/hp/device/SmtpWizard/Save">
        <input name="CSRFToken" value="tok-middle"><input name="StepId" value="3">
        <select name="SmtpPort"><option value="25">25</option><option value="587" selected>587</option></select>
        <input type="submit" name="FormButtonBack" value="Back">
        <input type="submit" name="FormButtonNext" value="Next">
        </form></html>
        """.encode()
        finish = """
        <html><script>FormButtonNext</script>
        <form action="/hp/device/SmtpWizard/Save">
        <input name="CSRFToken" value="tok-finish"><input name="StepId" value="8">
        <input name="FilterUsage" value="SendToEmail">
        <input name="StepBackController" value="BasicSend">
        <input name="StepBackAction" value="Edit">
        <input name="StepBackAnchor" value="SmtpListSectionId">
        <input name="SmtpServerContractId" value="">
        <input name="SmtpTestEmailTo" value="">
        <input type="submit" name="FormButtonBack" value="Back">
        <input type="submit" name="FormButtonFinish" value="Finish">
        </form></html>
        """.encode()
        saved = listed.replace(b"old.example", b"smtp.new.example").replace(b">25<", b">587<")
        posts = []
        wizard = [choice, server, middle, finish]

        def request(_opener, url, _user, _password, data=None, *_args, **_kwargs):
            if data:
                posts.append((url, data.decode()))
                return 200, wizard[len(posts) - 1] if len(posts) <= len(wizard) else saved
            if posts:
                return 200, saved
            return 200, listed

        with patch("trakori.copierbook._confirm_sign_in"), \
                patch("trakori.copierbook._request", side_effect=request):
            view = write_smtp(
                {"brand": "HP", "model": "Color LaserJet MFP E87740", "ip_address": "10.2.10.94"},
                "admin", "",
                {"host": "smtp.new.example", "port": "587"},
            )
        self.assertIn("BasicSend/Save", posts[0][0])
        self.assertNotIn("SearchResult", posts[0][0])
        self.assertIn("FormButtonEditSmtpServer=Edit...", posts[0][1])
        self.assertIn("SmtpServerContractId=guid-1", posts[0][1])
        self.assertNotIn("SmtpServerSelectAll", posts[0][1])
        self.assertIn("SmtpServerChoice=Known", posts[1][1])
        self.assertIn("CSRFToken=tok-choice", posts[1][1])
        self.assertIn("SmtpServerName=smtp.new.example", posts[2][1])
        self.assertIn("SmtpPort=587", posts[2][1])
        self.assertIn("CSRFToken=tok-server", posts[2][1])
        self.assertIn("CSRFToken=tok-middle", posts[3][1])
        self.assertIn("SmtpPort=587", posts[3][1])
        self.assertNotIn("FormButtonBack", posts[3][1])
        self.assertIn("StepId=8", posts[4][1])
        self.assertIn("CSRFToken=tok-finish", posts[4][1])
        self.assertIn("FormButtonFinish=Finish", posts[4][1])
        self.assertNotIn("FormButtonNext", posts[4][1])
        self.assertNotIn("FormButtonBack", posts[4][1])
        self.assertIn("StepBackController=BasicSend", posts[4][1])
        self.assertNotIn("SmtpSendTestEmail", posts[4][1])
        self.assertEqual(view["host"], "smtp.new.example")
        self.assertEqual(view["port"], "587")

    def test_hp_smtp_keeps_the_server_from_the_first_wizard_step(self):
        from unittest.mock import patch
        from trakori.copierbook import write_smtp

        listed = """
        <html><form action="/hp/device/BasicSend/Save">
        <input name="CSRFToken" value="tok-list">
        <input name="FilterUsage" value="SendToEmail">
        <table id="SmtpTable"><tr>
        <td><input type="checkbox" value="guid-1" name="SmtpServerContractId"></td>
        <td id="SmtpServerName_0">old.server.com</td>
        <td id="SmtpPort_0">25</td>
        <td id="SmtpUsage_0">Send Email</td>
        </tr></table>
        <input type="submit" name="FormButtonEditSmtpServer" value="Edit...">
        </form></html>
        """.encode()
        server = """
        <html><form action="/hp/device/SmtpWizard/Save">
        <input type="hidden" name="CSRFToken" value="tok-step1">
        <input type="hidden" name="StepId" value="1">
        <input type="hidden" name="FilterUsage" value="SendToEmail">
        <input type="radio" name="SmtpSelection" value="1" checked>
        <input type="text" name="SmtpServerName" value="old.server.com">
        <input type="submit" name="FormButtonNext" value="Next">
        </form></html>
        """.encode()
        finish = """
        <html><form action="/hp/device/SmtpWizard/Save">
        <input type="hidden" name="CSRFToken" value="tok-step8">
        <input type="hidden" name="StepId" value="8">
        <input name="FilterUsage" value="SendToEmail">
        <input type="submit" name="FormButtonFinish" value="Finish">
        </form></html>
        """.encode()
        saved = listed.replace(b"old.server.com", b"10.2.10.71")
        posts = []
        wizard = [server, finish]

        def request(_opener, url, _user, _password, data=None, *_args, **_kwargs):
            if data:
                posts.append((url, data.decode()))
                return 200, wizard[len(posts) - 1] if len(posts) <= len(wizard) else saved
            if posts:
                return 200, saved
            return 200, listed

        with patch("trakori.copierbook._confirm_sign_in"), \
                patch("trakori.copierbook._request", side_effect=request):
            view = write_smtp(
                {"brand": "HP", "model": "Color LaserJet MFP E87740", "ip_address": "10.2.10.94"},
                "admin", "",
                {"host": "10.2.10.71", "password": "scan-secret"},
            )
        self.assertIn("FormButtonEditSmtpServer=Edit...", posts[0][1])
        self.assertIn("CSRFToken=tok-step1", posts[1][1])
        self.assertIn("SmtpServerName=10.2.10.71", posts[1][1])
        self.assertIn("SmtpSelection=1", posts[1][1])
        self.assertIn("FormButtonNext=Next", posts[1][1])
        self.assertIn("CSRFToken=tok-step8", posts[2][1])
        self.assertIn("FormButtonFinish=Finish", posts[2][1])
        self.assertEqual(view["host"], "10.2.10.71")

    def test_hp_smtp_wizard_keeps_port_and_skips_sign_in(self):
        from unittest.mock import patch
        from trakori.copierbook import write_smtp

        listed = """
        <html><form action="/hp/device/BasicSend/Save">
        <input name="CSRFToken" value="tok-list">
        <table id="SmtpTable"><tr>
        <td><input type="checkbox" value="guid-1" name="SmtpServerContractId"></td>
        <td id="SmtpServerName_0">old.example</td>
        <td id="SmtpPort_0">25</td>
        </tr></table>
        <input type="submit" name="FormButtonEditSmtpServer" value="Edit...">
        </form></html>
        """.encode()
        server = """
        <html><form action="/hp/device/SmtpWizard/Save">
        <input name="CSRFToken" value="tok-server"><input name="StepId" value="1">
        <input name="SmtpServerName" value="old.example">
        <select name="SmtpPort"><option value="25" selected>25</option><option value="587">587</option></select>
        <input type="submit" name="FormButtonNext" value="Next">
        </form></html>
        """.encode()
        auth = """
        <html><form action="/hp/device/SmtpWizard/Save">
        <input name="CSRFToken" value="tok-auth"><input name="StepId" value="4">
        <input type="radio" id="SmtpAuthentication_0" name="SmtpAuthentication" value="0">
        <label for="SmtpAuthentication_0">Server does not require authentication</label>
        <input type="radio" id="SmtpAuthentication_1" name="SmtpAuthentication" value="1">
        <label for="SmtpAuthentication_1">Server requires authentication</label>
        <input type="checkbox" id="VerifyAccess" name="VerifyAccess" value="on">
        <input type="submit" name="FormButtonNext" value="Next">
        </form></html>
        """.encode()
        finish = """
        <html><form action="/hp/device/SmtpWizard/Save">
        <input name="CSRFToken" value="tok-finish"><input name="StepId" value="8">
        <input type="submit" name="FormButtonFinish" value="Finish">
        </form></html>
        """.encode()
        saved = listed.replace(b"old.example", b"smtp.new.example").replace(b">25<", b">587<")
        posts = []
        wizard = [server, auth, finish]

        def request(_opener, url, _user, _password, data=None, *_args, **kwargs):
            if data:
                posts.append((url, data.decode(), kwargs.get("extra") or {}))
                return 200, wizard[len(posts) - 1] if len(posts) <= len(wizard) else saved
            if posts:
                return 200, saved
            return 200, listed

        with patch("trakori.copierbook._confirm_sign_in"), \
                patch("trakori.copierbook._request", side_effect=request):
            view = write_smtp(
                {"brand": "HP", "model": "Color LaserJet MFP E87740", "ip_address": "10.2.10.94"},
                "admin", "",
                {"host": "smtp.new.example", "port": "587", "auth": "Off"},
            )
        self.assertEqual(posts[1][2].get("CSRFToken"), "tok-server")
        self.assertIn("SmtpPort=587", posts[1][1])
        self.assertIn("SmtpAuthentication=0", posts[2][1])
        self.assertIn("VerifyAccess=on", posts[2][1])
        self.assertNotIn("SmtpSendTestEmail", posts[3][1])
        self.assertEqual(view["host"], "smtp.new.example")
        self.assertEqual(view["port"], "587")

    def test_hp_smtp_writes_the_e87740_server_port(self):
        from unittest.mock import patch
        from trakori.copierbook import write_smtp

        listed = """
        <html><form action="/hp/device/BasicSend/Save">
        <input name="CSRFToken" value="tok-list">
        <table id="SmtpTable"><tr>
        <td><input type="checkbox" value="guid-1" name="SmtpServerContractId"></td>
        <td id="SmtpServerName_0">smtp.gmail.com</td>
        <td id="SmtpPort_0">25</td>
        </tr></table>
        <input type="submit" name="FormButtonEditSmtpServer" value="Edit...">
        </form></html>
        """.encode()
        server = """
        <html><form novalidate="" action="/hp/device/SmtpWizard/Save" method="post">
        <input type="hidden" id="CSRFToken" name="CSRFToken" value="tok-step4">
        <span class="button action default FormButtonSubmitBaseFocus"><input type="submit" id="FormButtonSubmitBaseFocus" name="FormButtonNext" value="Apply"></span>
        <input type="hidden" id="StepId" name="StepId" value="4">
        <input type="hidden" id="FilterUsage" name="FilterUsage" value="SendToEmail">
        <input type="hidden" name="SmtpServerContractId" id="SmtpServerContractId" value="">
        <input type="text" value="smtp.gmail.com" id="SmtpServerAddress" name="SmtpServerAddress">
        <input type="text" value="25" id="SmtpServerPort" name="SmtpServerPort" maxlength="5">
        <input type="text" value="0" maxlength="6" name="SmtpSplitEmail" id="SmtpSplitEmail">
        <input type="checkbox" value="on" id="UseSsl" name="UseSsl">
        <input type="checkbox" value="on" id="ValidateServerCertificate" name="ValidateServerCertificate" checked="checked">
        <input type="submit" id="FormButtonPrevious" name="FormButtonPrevious" value="Previous">
        <input type="submit" id="FormButtonNext" name="FormButtonNext" value="Next">
        <input type="submit" id="FormButtonFinish" name="FormButtonFinish" value="Finish">
        <input type="submit" id="FormButtonWizardCancel" name="FormButtonWizardCancel" value="Cancel">
        </form></html>
        """.encode()
        finish = """
        <html><form action="/hp/device/SmtpWizard/Save">
        <input name="CSRFToken" value="tok-finish"><input name="StepId" value="8">
        <span class="button action default FormButtonSubmitBaseFocus"><input type="submit" id="FormButtonSubmitBaseFocus" name="FormButtonNext" value="Apply"></span>
        <input type="hidden" name="FilterUsage" value="SendToEmail">
        <input type="hidden" name="StepBackController" value="BasicSend">
        <input type="hidden" name="StepBackAction" value="Edit">
        <input type="hidden" name="StepBackId" value="">
        <input type="hidden" name="StepBackAnchor" value="SmtpListSectionId">
        <input type="hidden" name="SmtpServerContractId" value="">
        <input type="text" name="SmtpTestEmailTo" value="">
        <input type="text" name="CredentialUserName" value="">
        <input type="password" name="CredentialPassword" value="">
        <input type="checkbox" name="Usage" value="email" checked disabled>
        <input type="checkbox" name="Usage" value="scan" checked>
        <input type="checkbox" name="Usage" value="fax" checked>
        <input type="checkbox" name="Usage" value="alerts">
        <input type="submit" name="FormButtonPrevious" value="Previous">
        <input type="submit" name="FormButtonNext" value="Next" disabled>
        <input type="submit" name="FormButtonFinish" value="Finish">
        </form></html>
        """.encode()
        saved = (
            b'<div id="Summary" class="message message-success"><h2>The operation was completed successfully.</h2></div>'
            + listed.replace(b">25<", b">587<")
        )
        posts = []
        wizard = [server, finish]

        def request(_opener, url, _user, _password, data=None, *_args, **_kwargs):
            if data:
                posts.append((url, data.decode()))
                return 200, wizard[len(posts) - 1] if len(posts) <= len(wizard) else saved
            if posts:
                return 200, saved
            return 200, listed

        with patch("trakori.copierbook._confirm_sign_in"), \
                patch("trakori.copierbook._request", side_effect=request):
            view = write_smtp(
                {"brand": "HP", "model": "Color LaserJet MFP E87740", "ip_address": "10.2.10.94"},
                "admin", "",
                {"host": "smtp.gmail.com", "port": "587", "security": "TLS", "auth": "On",
                 "user": "mail.user@example.com", "password": "mail-secret"},
            )
        self.assertIn("SmtpServerAddress=smtp.gmail.com", posts[1][1])
        self.assertIn("SmtpServerPort=587", posts[1][1])
        self.assertIn("UseSsl=on", posts[1][1])
        self.assertIn("FormButtonNext=Next", posts[1][1])
        self.assertNotIn("FormButtonFinish", posts[1][1])
        self.assertNotIn("FormButtonNext=Apply", posts[1][1])
        self.assertNotIn("FormButtonPrevious", posts[1][1])
        self.assertNotIn("FormButtonWizardCancel", posts[1][1])
        self.assertIn("Usage=scan", posts[2][1])
        self.assertIn("Usage=fax", posts[2][1])
        self.assertNotIn("Usage=email", posts[2][1])
        self.assertNotIn("Usage=alerts", posts[2][1])
        self.assertIn("FormButtonFinish=Finish", posts[2][1])
        self.assertIn("CredentialUserName=mail.user%40example.com", posts[2][1])
        self.assertIn("CredentialPassword=mail-secret", posts[2][1])
        self.assertNotIn("FormButtonNext", posts[2][1])
        self.assertNotIn("FormButtonPrevious", posts[2][1])
        self.assertEqual(view["host"], "smtp.gmail.com")
        self.assertEqual(view["port"], "587")

    def test_ricoh_smtp_writes_the_smtp_server_field(self):
        from unittest.mock import patch
        from trakori.copierbook import write_smtp

        original = (
            b"<html>smtp"
            b'<input name="serverStatus" value="ready">'
            b'<input name="wimToken" value="99">'
            b'<input name="smtpServerName" value="old.example">'
            b'<input name="smtpPortNo" value="25">'
            b'<select name="smtpEncryption"><option value="0">Off</option>'
            b'<option value="1">STARTTLS</option></select>'
            b"</html>"
        )
        updated = original.replace(b"old.example", b"smtp.new.example").replace(b'value="25"', b'value="587"')
        posted = {}

        def request(_opener, url, _user, _password, data=None, *_args, **_kwargs):
            if data:
                posted["url"] = url
                posted["body"] = data.decode()
                return 200, b"ok"
            if posted:
                return 200, updated
            return 200, original

        with patch("trakori.copierbook._confirm_sign_in"), \
                patch("trakori.copierbook._request", side_effect=request):
            view = write_smtp(
                {"brand": "Ricoh", "model": "MP 5055 PS3", "ip_address": "10.2.10.75"},
                "admin", "",
                {"host": "smtp.new.example", "port": "587", "security": "STARTTLS"},
            )
        self.assertIn("mailConfSet.cgi", posted["url"])
        self.assertIn("smtpServerName=smtp.new.example", posted["body"])
        self.assertIn("smtpPortNo=587", posted["body"])
        self.assertIn("smtpEncryption=1", posted["body"])
        self.assertIn("serverStatus=ready", posted["body"])
        self.assertNotIn("serverStatus=smtp.new.example", posted["body"])
        self.assertEqual(view["host"], "smtp.new.example")
        self.assertEqual(view["port"], "587")

    def test_ricoh_smtp_password_stays_when_the_page_leaves_it_blank(self):
        from unittest.mock import patch
        from trakori.copierbook import write_smtp

        page = (
            b"<html>smtp"
            b'<input name="wimToken" value="1">'
            b'<input name="passwdKind" value="">'
            b'<input name="methodName" value="mailConfGet">'
            b'<input name="smtpServerName" value="old.example">'
            b'<input name="smtpSendPort" value="25">'
            b'<input name="smtpOverSSL" value="false">'
            b'<input name="smtpAuth" value="true">'
            b'<input name="smtpUserName" value="scan@example.com">'
            b'<input name="adminMailAddress" value="scan@example.com">'
            b'<input type="password" name="smtpPassword" value="">'
            b'<input type="password" name="smtpPassword2" value="">'
            b"</html>"
        )
        saved = page.replace(b"old.example", b"smtp.gmail.com").replace(b'value="25"', b'value="587"')
        saved = saved.replace(b'name="smtpOverSSL" value="false"', b'name="smtpOverSSL" value="true"')
        saved = saved.replace(
            b'name="smtpPassword" value=""',
            b'name="smtpPassword" value="not-the-password"',
        )
        posts = []

        def request(_opener, url, _user, _password, data=None, *_args, **_kwargs):
            if data:
                posts.append((url, data.decode()))
                return 200, b"ok"
            if posts:
                return 200, saved
            return 200, page

        with patch("trakori.copierbook._confirm_sign_in"), \
                patch("trakori.copierbook._request", side_effect=request):
            view = write_smtp(
                {"brand": "Ricoh", "model": "MP 5055 PS3", "ip_address": "10.2.10.75"},
                "admin", "",
                {
                    "host": "smtp.gmail.com", "port": "587", "security": "SSL",
                    "user": "scan@example.com", "password": "secret",
                },
            )
        dialog, main = posts[0], posts[1]
        coded = "c2VjcmV0"
        self.assertIn("mailConfSetPasswd.cgi", dialog[0])
        self.assertIn("passwdKind=SMTP", dialog[1])
        self.assertIn(f"passwd1={coded}", dialog[1])
        self.assertIn(f"passwd2={coded}", dialog[1])
        self.assertIn("passwd1wk=", dialog[1])
        self.assertIn("passwd2wk=", dialog[1])
        self.assertIn("title=PASSWD_CHANGE", dialog[1])
        self.assertIn("methodName=mailConfGetPasswd", dialog[1])
        self.assertIn("mailConfSet.cgi", main[0])
        self.assertIn("passwdKind=SMTP", main[1])
        self.assertIn("smtpServerName=smtp.gmail.com", main[1])
        self.assertIn("smtpSendPort=587", main[1])
        self.assertIn("smtpOverSSL=true", main[1])
        self.assertNotIn("smtpPassword=", main[1])
        self.assertNotIn(coded, main[1])
        self.assertEqual(view["host"], "smtp.gmail.com")
        self.assertEqual(view["port"], "587")
        self.assertTrue(view["password_set"])
        self.assertEqual(view["password"], "")

    def test_ricoh_smtp_says_when_the_session_limit_is_reached(self):
        from unittest.mock import patch
        from trakori.copierbook import _ricoh_smtp

        page = (
            b"<html><tr class=\"responseMessage\"><td>Error</td>"
            b"<td>No. of users accessing the server exceeds the maximum allowable limit. "
            b"Please try again later.</td></tr></html>"
        )
        seen = []

        def request(_opener, url, *_args, **_kwargs):
            seen.append(url)
            return 200, page

        with patch("trakori.copierbook._confirm_sign_in"), \
                patch("trakori.copierbook._request", side_effect=request):
            with self.assertRaises(ValueError) as caught:
                _ricoh_smtp("10.2.10.75", "admin", "")
        self.assertIn("maximum allowable limit", str(caught.exception))
        self.assertTrue(any(url.endswith("logout.cgi") for url in seen))

    def test_ricoh_smtp_reads_the_form_after_another_screen(self):
        from unittest.mock import patch
        from trakori.copierbook import _ricoh_smtp

        frame = b"<html><frameset></frameset></html>"
        form = (
            b"<html>smtp"
            b'<input name="smtpServerName" value="smtp.gmail.com">'
            b'<input name="smtpSendPort" value="587">'
            b"</html>"
        )
        seen = []

        def request(_opener, url, *_args, **_kwargs):
            seen.append(url)
            if url.endswith("mainFrame.cgi"):
                return 200, frame
            if sum(1 for item in seen if item.endswith("mailConfGet.cgi")) == 1:
                return 200, frame
            return 200, form

        with patch("trakori.copierbook._confirm_sign_in"), \
                patch("trakori.copierbook._request", side_effect=request):
            view = _ricoh_smtp("10.2.10.75", "admin", "")
        self.assertEqual(view["host"], "smtp.gmail.com")
        self.assertEqual(view["port"], "587")
        self.assertTrue(any(url.endswith("mainFrame.cgi") for url in seen))
        self.assertTrue(any(url.endswith("logout.cgi") for url in seen))

    def test_locked_ricoh_says_what_to_do(self):
        from unittest.mock import patch
        from trakori.copierbook import _ricoh_smtp

        def confirm(opener, *_args, **_kwargs):
            opener.trakori_signed_in = True
            opener.trakori_typed_password = False

        def request(_opener, _url, *_args, **_kwargs):
            return 200, b"<html>smtp</html>"

        with patch("trakori.copierbook._confirm_sign_in", side_effect=confirm), \
                patch("trakori.copierbook._request", side_effect=request):
            with self.assertRaises(ValueError) as caught:
                _ricoh_smtp("10.9.9.5", "", "")
        self.assertIn("mail settings are locked", str(caught.exception))
        self.assertIn("factory account signed in", str(caught.exception))
        self.assertIn("main administrator", str(caught.exception))

    def test_an_hp_address_book_page_with_a_password_field_is_read(self):
        from unittest.mock import patch
        from trakori.copierbook import _hp_web_people

        page = (
            b"<html><h1>Address Book</h1>"
            b'<a href="/hp/device/SignIn/Index">Sign In</a>'
            b'<input name="PasswordTextBox" type="password">'
            b"<table><tr><td>Ada Lovelace</td><td>ada@example.com</td></tr></table>"
            b"</html>"
        )

        def request(_opener, url, *_args, **_kwargs):
            if url.endswith("/AddressBook/Index"):
                return 200, page
            return 404, b""

        with patch("trakori.copierbook._confirm_sign_in"), \
                patch("trakori.copierbook._request", side_effect=request):
            people = _hp_web_people("10.9.9.4", "admin", "secret")
        self.assertEqual(people, [{"name": "Ada Lovelace", "email": "ada@example.com"}])

    def test_an_hp_address_book_shell_is_read_from_the_list_it_names(self):
        from unittest.mock import patch
        from trakori.copierbook import _hp_web_people

        page = (
            b"<html><h1>Address Book</h1>"
            b'<script src="/hp/device/Scripts/Views/AddressBookIndexView.vm.min.js"></script>'
            b"</html>"
        )
        script = b'function load(){var url="/hp/device/AddressBook/GetContacts";}'
        listed = b"Name,Email Address\nAda Lovelace,ada@example.com\n"

        def request(_opener, url, *_args, **_kwargs):
            if url.endswith("/AddressBook/Index"):
                return 200, page
            if url.endswith(".js"):
                return 200, script
            if url.endswith("/GetContacts"):
                return 200, listed
            return 404, b""

        with patch("trakori.copierbook._confirm_sign_in"), \
                patch("trakori.copierbook._request", side_effect=request):
            people = _hp_web_people("10.9.9.4", "admin", "secret")
        self.assertEqual(people[0]["email"], "ada@example.com")
        self.assertEqual(people[0]["name"], "Ada Lovelace")

    def test_an_hp_export_form_returns_the_address_book(self):
        from unittest.mock import patch
        from trakori.copierbook import _hp_web_people

        page = (
            b"<html><h1>Address Book</h1>"
            b'<form action="/hp/device/AddressBook/Export">'
            b'<input type="hidden" name="CSRFToken" value="tok">'
            b'<input type="checkbox" name="AddressBooks" value="true">'
            b'<input type="submit" name="Export" value="Export">'
            b"</form></html>"
        )
        posted = {}

        def request(_opener, url, _user, _password, data=None, *_args, **_kwargs):
            if url.endswith("/AddressBook/Index"):
                return 200, page
            if data:
                posted["body"] = data.decode()
                return 200, b"Name,Email Address\nAda Lovelace,ada@example.com\n"
            return 200, b"<html>Export</html>"

        with patch("trakori.copierbook._confirm_sign_in"), \
                patch("trakori.copierbook._request", side_effect=request):
            people = _hp_web_people("10.9.9.4", "admin", "secret")
        self.assertIn("AddressBooks=true", posted["body"])
        self.assertIn("CSRFToken=tok", posted["body"])
        self.assertEqual(people[0]["email"], "ada@example.com")

    def test_hp_send_posts_edit_contact_save(self):
        from unittest.mock import patch
        from trakori.copierbook import _hp_store, push_people

        page = (
            b"<html><h1>Address Book</h1>"
            b'<input type="hidden" name="CSRFToken" value="tok">'
            b'<script>var kinds = ["message-error", "message-success"];</script>'
            b"</html>"
        )
        saved = []

        def request(_opener, url, _user, _password, data=None, *_args, **kwargs):
            if data:
                saved.append({
                    "url": url,
                    "body": data.decode(),
                    "extra": kwargs.get("extra") or {},
                })
                banner = (
                    b'<div id="Summary" class="message message-success">'
                    b"The operation was completed successfully</div>"
                    b'<script>message-error</script>'
                )
                return 200, banner
            if url.endswith("/AddressBook/Index"):
                return 200, page
            return 404, b"missing"

        with patch("trakori.copierbook._confirm_sign_in"), \
                patch("trakori.copierbook._request", side_effect=request):
            _hp_store("10.9.9.4", [
                {"full_name": "Ledoux Ipanga", "email": "ledoux@gmail.com"},
                {"full_name": "Reception", "email": "desk@example.com"},
            ], "admin", "secret")
        self.assertEqual(len(saved), 2)
        self.assertTrue(saved[0]["url"].endswith("/hp/device/EditContact/Save"))
        self.assertNotIn("X-Requested-With", saved[0]["extra"])
        body = saved[0]["body"]
        self.assertIn("CSRFToken=tok", body)
        self.assertIn("DisplayName=Ledoux+Ipanga", body)
        self.assertIn("FirstName=Ledoux", body)
        self.assertIn("LastName=Ipanga", body)
        self.assertIn("Email=ledoux%40gmail.com", body)
        self.assertIn("NetworkFolder=NA", body)
        self.assertIn("FTPPort=21", body)
        self.assertIn("SelectedAddressBook=Local0", body)
        self.assertIn("Id=", body)
        self.assertIn("FormButtonSubmit=OK", body)
        self.assertIn("DisplayName=Reception", saved[1]["body"])
        self.assertIn("FirstName=Reception", saved[1]["body"])
        self.assertIn("LastName=Reception", saved[1]["body"])
        with patch("trakori.copierbook._hp_store") as store, \
                patch("trakori.copierbook.pull_people", return_value=[{"name": "Ledoux Ipanga", "email": "ledoux@gmail.com"}]):
            message = push_people(
                {"brand": "HP", "model": "Color LaserJet MFP E87740", "ip_address": "10.9.9.4"},
                [{"full_name": "Ledoux Ipanga", "email": "ledoux@gmail.com", "destination": "email"}],
                "admin", "secret",
            )
        self.assertEqual(message, "Sent 1 person to the HP address book.")
        self.assertEqual(store.call_args.args[1][0]["email"], "ledoux@gmail.com")

    def test_hp_save_reads_the_book_when_the_banner_is_missing(self):
        from unittest.mock import patch
        from trakori.copierbook import _hp_store

        page = b'<html><h1>Address Book</h1><input type="hidden" name="CSRFToken" value="tok"></html>'
        listed = b"<html><h1>Address Book</h1><tr><td>Ledoux Ipanga</td><td>ledoux@gmail.com</td></tr></html>"
        posts = []

        def request(_opener, url, _user, _password, data=None, *_args, **_kwargs):
            if data:
                posts.append(url)
                return 200, b"<html><script>message-error</script><p>saved</p></html>"
            if url.endswith("/AddressBook/Index") and posts:
                return 200, listed
            if url.endswith("/AddressBook/Index"):
                return 200, page
            return 404, b"missing"

        with patch("trakori.copierbook._confirm_sign_in"), \
                patch("trakori.copierbook._request", side_effect=request):
            _hp_store("10.9.9.4", [{"full_name": "Ledoux Ipanga", "email": "ledoux@gmail.com"}], "admin", "secret")
        self.assertEqual(len(posts), 1)
        self.assertTrue(posts[0].endswith("/hp/device/EditContact/Save"))

    def test_hp_save_reports_a_failed_banner(self):
        from unittest.mock import patch
        from trakori.copierbook import _hp_store

        page = b'<html><h1>Address Book</h1><input type="hidden" name="CSRFToken" value="tok"></html>'
        failed = (
            b'<div id="Summary" class="message message-error">The contact was not saved.</div>'
            b"<script>completed successfully</script>"
        )

        def request(_opener, url, _user, _password, data=None, *_args, **_kwargs):
            if data:
                return 200, failed
            if url.endswith("/AddressBook/Index"):
                return 200, page
            return 404, b"missing"

        with patch("trakori.copierbook._confirm_sign_in"), \
                patch("trakori.copierbook._request", side_effect=request):
            with self.assertRaises(ValueError) as raised:
                _hp_store("10.9.9.4", [{"full_name": "Ledoux Ipanga", "email": "ledoux@gmail.com"}], "admin", "secret")
        self.assertEqual(str(raised.exception), "The copier did not store Ledoux Ipanga.")

    def test_hp_save_skips_an_email_already_on_the_book(self):
        from unittest.mock import patch
        from trakori.copierbook import _hp_store

        page = (
            b"<html><h1>Address Book</h1>"
            b'<input type="hidden" name="CSRFToken" value="tok">'
            b"<tr><td>Ledoux Ipanga</td><td>ledoux@gmail.com</td></tr></html>"
        )
        posted = []

        def request(_opener, url, _user, _password, data=None, *_args, **_kwargs):
            if data:
                posted.append(url)
                return 200, b""
            if url.endswith("/AddressBook/Index"):
                return 200, page
            return 404, b"missing"

        with patch("trakori.copierbook._confirm_sign_in"), \
                patch("trakori.copierbook._request", side_effect=request):
            _hp_store("10.9.9.4", [{"full_name": "Ledoux Ipanga", "email": "ledoux@gmail.com"}], "admin", "secret")
        self.assertEqual(posted, [])

    def test_hp_send_stores_a_network_folder(self):
        import urllib.parse
        from unittest.mock import patch
        from trakori.copierbook import _hp_store, push_people

        page = b'<html><h1>Address Book</h1><input type="hidden" name="CSRFToken" value="tok"></html>'
        saved = []

        stored = (
            b"<html><h1>Address Book</h1><tr><td>Gerard Kasemba</td>"
            b"<td>gerard@example.com</td><td></td>"
            b"<td>\\\\GERARDKASEMBA\\MADILU</td></tr></html>"
        )

        def request(_opener, url, _user, _password, data=None, *_args, **_kwargs):
            if data:
                saved.append(data.decode())
                banner = (
                    b'<div id="Summary" class="message message-success">'
                    b"The operation was completed successfully</div>"
                )
                return 200, banner
            if url.endswith("/AddressBook/Index") and saved:
                return 200, stored
            if url.endswith("/AddressBook/Index"):
                return 200, page
            return 404, b"missing"

        person = {
            "full_name": "Gerard Kasemba", "email": "gerard@example.com",
            "smb_host": "GERARDKASEMBA", "smb_path": "MADILU",
            "smb_username": "gerar", "smb_password": "secret",
        }
        with patch("trakori.copierbook._confirm_sign_in"), \
                patch("trakori.copierbook._hp_share_host", side_effect=lambda host: host), \
                patch("trakori.copierbook._request", side_effect=request):
            _hp_store("10.9.9.4", [person], "admin", "secret")
        expected = urllib.parse.urlencode([
            ("CSRFToken", "tok"),
            ("DisplayName", "Gerard Kasemba"), ("LastName", "Kasemba"), ("FirstName", "Gerard"),
            ("Email", "gerard@example.com"), ("FaxNumber", ""), ("Notes", ""),
            ("NetworkFolder", "SharedFolder"),
            ("UNCFolderPath", r"\\GERARDKASEMBA\MADILU"), ("Domain", ""),
            ("UNCUsername", "gerar"), ("UNCPassword", "secret"),
            ("FTPServer", ""), ("FTPPort", "21"), ("FTPFolderPath", ""),
            ("FTPUsername", ""), ("FTPPassword", ""),
            ("SelectedAddressBook", "Local0"),
            ("Id", ""),
            ("FormButtonSubmit", "OK"),
        ])
        self.assertEqual(saved[0], expected)
        self.assertIn("NetworkFolder=SharedFolder", saved[0])
        self.assertIn("UNCFolderPath=%5C%5CGERARDKASEMBA%5CMADILU", saved[0])
        with patch("trakori.copierbook._hp_store") as store, \
                patch("trakori.copierbook.pull_people", return_value=[{
                    "name": "Gerard Kasemba", "email": "",
                    "smb_host": "GERARDKASEMBA", "smb_path": "MADILU",
                }]):
            message = push_people(
                {"brand": "HP", "model": "Color LaserJet MFP E87740", "ip_address": "10.9.9.4"},
                [{
                    "full_name": "Gerard Kasemba", "destination": "smb", "email": "",
                    "smb_host": "GERARDKASEMBA", "smb_path": "MADILU",
                    "smb_username": "gerar", "smb_password": "secret",
                }],
                "admin", "secret",
            )
        self.assertEqual(message, "Sent 1 person to the HP address book.")
        self.assertNotIn("cannot store a network folder", message)
        sent = store.call_args.args[1][0]
        self.assertEqual(sent["smb_host"], "GERARDKASEMBA")
        self.assertEqual(sent["smb_path"], "MADILU")
        self.assertEqual(sent["smb_username"], "gerar")

    def test_hp_send_counts_the_address_path_as_stored(self):
        from unittest.mock import patch
        from trakori.copierbook import push_people

        with patch("trakori.copierbook._hp_store"), \
                patch("trakori.copierbook._hp_share_host", return_value="10.2.10.8"), \
                patch("trakori.copierbook.pull_people", return_value=[{
                    "name": "Maye", "email": "",
                    "smb_host": "10.2.10.8", "smb_path": "Maye",
                }]):
            message = push_people(
                {"brand": "HP", "model": "Color LaserJet MFP E87740", "ip_address": "10.9.9.4"},
                [{
                    "full_name": "Maye", "destination": "smb", "email": "",
                    "smb_host": "GerardKasemba", "smb_path": "Maye",
                    "smb_username": "gerar", "smb_password": "secret",
                }],
                "admin", "secret",
            )
        self.assertEqual(message, "Sent 1 person to the HP address book.")

    def test_hp_folder_save_confirms_the_path_when_the_banner_is_missing(self):
        from unittest.mock import patch
        from trakori.copierbook import _hp_store

        page = b'<html><h1>Address Book</h1><input type="hidden" name="CSRFToken" value="tok"></html>'
        listed = (
            b"<html><h1>Address Book</h1><tr>"
            b"<td>Desk</td><td></td><td></td>"
            b"<td>\\\\GERARDKASEMBA\\MADILU</td></tr></html>"
        )
        posts = []

        def request(_opener, url, _user, _password, data=None, *_args, **_kwargs):
            if data:
                posts.append(url)
                return 200, b"<html><script>message-error</script></html>"
            if url.endswith("/AddressBook/Index") and posts:
                return 200, listed
            if url.endswith("/AddressBook/Index"):
                return 200, page
            return 404, b"missing"

        with patch("trakori.copierbook._confirm_sign_in"), \
                patch("trakori.copierbook._hp_share_host", side_effect=lambda host: host), \
                patch("trakori.copierbook._request", side_effect=request):
            _hp_store("10.9.9.4", [{
                "full_name": "Gerard Kasemba", "email": "",
                "smb_host": "GERARDKASEMBA", "smb_path": "MADILU",
                "smb_username": "gerar", "smb_password": "secret",
            }], "admin", "secret")
        self.assertEqual(len(posts), 1)

    def test_hp_folder_updates_the_existing_contact(self):
        import urllib.parse
        from unittest.mock import patch
        from trakori.copierbook import _hp_store

        page = (
            b"<html><h1>Address Book</h1>"
            b'<input type="hidden" name="CSRFToken" value="tok">'
            b'<input type="hidden" name="AddressBookPagination__itemsPerPage" value="25">'
            b'<input type="hidden" name="AddressBookPagination__totalNumberOfItems" value="1">'
            b'<table id="DeviceContactsTable"><tr class="contact">'
            b'<td><input type="checkbox" name="DeviceContactRecord" value="guid-ledoux"></td>'
            b"<td>Ledoux Ipanga</td><td>ledouxipanga@gmail.com</td><td></td><td></td>"
            b"</tr></table></html>"
        )
        saved = []

        after = (
            b'<table id="DeviceContactsTable"><tr class="contact">'
            b'<td><input name="DeviceContactRecord" value="guid-ledoux"></td>'
            b"<td>Ledoux Ipanga</td><td>ledouxipanga@gmail.com</td><td></td>"
            b"<td>\\\\GERARDKASEMBA\\MADILU</td></tr></table>"
        )

        def request(_opener, url, _user, _password, data=None, *_args, **_kwargs):
            if data:
                saved.append(data.decode())
                return 200, (
                    b'<div id="Summary" class="message message-success">'
                    b"The operation was completed successfully</div>"
                )
            if saved:
                return 200, after
            return 200, page

        with patch("trakori.copierbook._confirm_sign_in"), \
                patch("trakori.copierbook._hp_share_host", side_effect=lambda host: host), \
                patch("trakori.copierbook._request", side_effect=request):
            _hp_store("10.9.9.4", [{
                "full_name": "Ledoux Ipanga", "email": "ledouxipanga@gmail.com",
                "smb_host": "GERARDKASEMBA", "smb_path": "MADILU",
                "smb_username": "gerar", "smb_password": "secret",
            }], "admin", "secret")
        body = saved[0]
        self.assertIn("Id=guid-ledoux", body)
        self.assertIn("NetworkFolder=SharedFolder", body)
        self.assertIn("UNCFolderPath=%5C%5CGERARDKASEMBA%5CMADILU", body)
        self.assertIn("Email=ledouxipanga%40gmail.com", body)
        self.assertEqual(
            urllib.parse.parse_qs(body)["UNCUsername"],
            ["gerar"],
        )

    def test_hp_folder_save_is_not_success_until_the_folder_column_has_the_path(self):
        from unittest.mock import patch
        from trakori.copierbook import _hp_store, push_people

        page = (
            b"<html><h1>Address Book</h1>"
            b'<input type="hidden" name="CSRFToken" value="tok">'
            b'<table id="DeviceContactsTable"><tr class="contact">'
            b'<td><input name="DeviceContactRecord" value="guid-ledoux"></td>'
            b"<td>Ledoux Ipanga</td><td>ledouxipanga@gmail.com</td><td></td><td></td>"
            b"</tr></table>"
            b'<div id="Summary" class="message message-success">'
            b"The operation was completed successfully</div></html>"
        )

        def request(_opener, url, _user, _password, data=None, *_args, **_kwargs):
            return 200, page

        with patch("trakori.copierbook._confirm_sign_in"), \
                patch("trakori.copierbook._request", side_effect=request):
            with self.assertRaises(ValueError) as raised:
                _hp_store("10.9.9.4", [{
                    "full_name": "Ledoux Ipanga", "email": "ledouxipanga@gmail.com",
                    "smb_host": "GERARDKASEMBA", "smb_path": "MADILU",
                    "smb_username": "gerar", "smb_password": "secret",
                }], "admin", "secret")
        self.assertEqual(
            str(raised.exception),
            "The copier did not store the network folder for Ledoux Ipanga.",
        )
        with patch("trakori.copierbook._hp_store"), \
                patch("trakori.copierbook.pull_people", return_value=[{
                    "name": "Ledoux Ipanga", "email": "ledouxipanga@gmail.com",
                }]):
            with self.assertRaises(ValueError) as missed:
                push_people(
                    {"brand": "HP", "model": "Color LaserJet MFP E87740", "ip_address": "10.9.9.4"},
                    [{
                        "full_name": "Ledoux Ipanga", "destination": "both",
                        "email": "ledouxipanga@gmail.com",
                        "smb_host": "GERARDKASEMBA", "smb_path": "MADILU",
                        "smb_username": "gerar", "smb_password": "secret",
                    }],
                    "admin", "secret",
                )
        self.assertIn("did not store", str(missed.exception))

    def test_hp_sends_the_computer_address_so_the_folder_check_can_open_it(self):
        import urllib.parse
        from unittest.mock import patch
        from trakori.copierbook import _hp_store

        page = b'<html><input type="hidden" name="CSRFToken" value="tok"></html>'
        saved = []
        stored = (
            b"<html><tr><td>Gerard Kasemba</td><td>gerard@example.com</td><td></td>"
            b"<td>\\\\10.2.10.8\\MADILU</td></tr></html>"
        )

        def request(_opener, url, _user, _password, data=None, *_args, **_kwargs):
            if data:
                saved.append(data.decode())
                return 200, (
                    b'<div id="Summary" class="message message-success">'
                    b"The operation was completed successfully</div>"
                )
            if saved:
                return 200, stored
            return 200, page

        with patch("trakori.copierbook._confirm_sign_in"), \
                patch("trakori.copierbook._hp_share_host", return_value="10.2.10.8"), \
                patch("trakori.copierbook._request", side_effect=request):
            _hp_store("10.9.9.4", [{
                "full_name": "Gerard Kasemba", "email": "gerard@example.com",
                "smb_host": "GERARDKASEMBA", "smb_path": "MADILU",
                "smb_username": r"GERARDKASEMBA\gerar", "smb_password": "secret",
            }], "admin", "secret")
        fields = urllib.parse.parse_qs(saved[0])
        self.assertEqual(fields["UNCFolderPath"], [r"\\10.2.10.8\MADILU"])
        self.assertEqual(fields["Domain"], ["GERARDKASEMBA"])
        self.assertEqual(fields["UNCUsername"], ["gerar"])

    def test_hp_folder_error_is_the_copier_sentence(self):
        from unittest.mock import patch
        from trakori.copierbook import _hp_store

        page = b'<html><input type="hidden" name="CSRFToken" value="tok"></html>'

        def request(_opener, url, _user, _password, data=None, *_args, **_kwargs):
            if data:
                return 200, (
                    b'<div id="Summary" class="message message-error">'
                    b"The network folder path specified does not exist.</div>"
                    b"<script>message-error</script>"
                )
            return 200, page

        with patch("trakori.copierbook._confirm_sign_in"), \
                patch("trakori.copierbook._hp_share_host", side_effect=lambda host: host), \
                patch("trakori.copierbook._request", side_effect=request):
            with self.assertRaises(ValueError) as raised:
                _hp_store("10.9.9.4", [{
                    "full_name": "Gerard Kasemba", "email": "gerard@example.com",
                    "smb_host": "GERARDKASEMBA", "smb_path": "MADILU",
                    "smb_username": "gerar", "smb_password": "secret",
                }], "admin", "secret")
        self.assertEqual(str(raised.exception), "The network folder path specified does not exist.")

    def test_hp_share_host_uses_this_computer_address(self):
        from unittest.mock import patch
        from trakori.copierbook import _hp_share_host

        with patch("trakori.copierbook._hp_names_this_pc", return_value=True), \
                patch("trakori.copierbook._hp_office_ip", return_value="10.2.10.8"):
            self.assertEqual(_hp_share_host("GERARDKASEMBA"), "10.2.10.8")
        self.assertEqual(_hp_share_host("10.2.10.8"), "10.2.10.8")
        with patch("trakori.copierbook._hp_names_this_pc", return_value=False), \
                patch("trakori.copierbook.socket.getaddrinfo", side_effect=OSError):
            self.assertEqual(_hp_share_host("FILESERVER"), "FILESERVER")

    def test_hp_address_book_reads_the_page_after_the_first_twenty_five(self):
        from unittest.mock import patch
        from trakori.copierbook import _hp_web_people

        page = (
            b"<html><h1>Address Book</h1>"
            b'<input name="AddressBookPagination__itemsPerPage" value="25">'
            b'<input name="AddressBookPagination__totalNumberOfItems" value="26">'
            b'<input name="AddressBookPagination__currentPageNumber" value="1">'
            b'<table id="DeviceContactsTable"><tr class="contact">'
            b'<td><input name="DeviceContactRecord" value="guid-1"></td>'
            b"<td>Ada Lovelace</td><td>ada@example.com</td><td></td><td></td>"
            b"</tr></table></html>"
        )
        second = (
            b'<table id="DeviceContactsTable"><tr class="contact">'
            b'<td><input name="DeviceContactRecord" value="guid-2"></td>'
            b"<td>Ledoux Ipanga</td><td>ledouxipanga@gmail.com</td><td></td>"
            b"<td>\\\\GERARDKASEMBA\\MADILU</td></tr></table>"
        )

        def request(_opener, url, *_args, **_kwargs):
            if "currentPageNumber=2" in url:
                return 200, second
            if url.endswith("/AddressBook/Index"):
                return 200, page
            return 404, b""

        with patch("trakori.copierbook._confirm_sign_in"), \
                patch("trakori.copierbook._request", side_effect=request):
            people = _hp_web_people("10.9.9.4", "admin", "secret")
        folders = [person for person in people if person.get("smb_host") == "GERARDKASEMBA"]
        self.assertEqual(len(people), 2)
        self.assertEqual(folders[0]["smb_path"], "MADILU")
        self.assertEqual(folders[0]["email"], "ledouxipanga@gmail.com")

    def test_hp_pull_reads_the_folder_login_from_the_edit_page(self):
        from unittest.mock import patch
        from trakori.copierbook import _hp_web_people

        page = (
            b"<html><h1>Address Book</h1>"
            b'<table id="DeviceContactsTable"><tr class="contact">'
            b'<td><input name="DeviceContactRecord" value="guid-2"></td>'
            b"<td>Ledoux Ipanga</td><td>ledouxipanga@gmail.com</td><td></td>"
            b"<td>\\\\GERARDKASEMBA\\MADILU</td></tr></table></html>"
        )
        edit = (
            b'<input name="UNCFolderPath" value="\\\\GERARDKASEMBA\\MADILU">'
            b'<input name="UNCUsername" value="gerar">'
            b'<input name="UNCPassword" value="folder-secret">'
        )

        def request(_opener, url, *_args, **_kwargs):
            if "/AddressBook/Edit?" in url:
                return 200, edit
            if url.endswith("/AddressBook/Index"):
                return 200, page
            return 404, b""

        with patch("trakori.copierbook._confirm_sign_in"), \
                patch("trakori.copierbook._request", side_effect=request):
            people = _hp_web_people("10.9.9.4", "admin", "secret")
        self.assertEqual(people[0]["smb_username"], "gerar")
        self.assertEqual(people[0]["smb_password"], "folder-secret")

    def test_ricoh_pull_reads_the_folder_login_from_the_change_page(self):
        import base64
        from unittest.mock import patch
        from trakori.copierbook import _ricoh_web_people

        listing = b'<input type="hidden" name="wimToken" value="284729886">'
        rows = b"[[4,1,'00001','Gerard','','','','','\\\\GERARDKASEMBA\\\\MADILU'],[0]]"
        coded = base64.b64encode(b"folder-secret").decode()
        change = (
            f'<input name="wimToken" value="284729886">'
            f'<input name="folderPathNameIn" value="\\\\GERARDKASEMBA\\MADILU">'
            f'<input name="folderAuthUserNameIn" value="gerar">'
            f'<input name="wk_folderPasswordIn" value="">'
            f'<input name="folderPasswordIn" value="{coded}">'
        ).encode()

        def request(_opener, url, *_args, **_kwargs):
            if url.endswith("adrsList.cgi"):
                return 200, listing
            return 404, b""

        def get(_opener, url, _referer=""):
            if "adrsListLoadEntry.cgi" in url:
                return 200, rows
            return 404, b""

        def post(_opener, url, fields, _referer):
            if url.endswith("adrsGetUserWizard.cgi") and ("mode", "MODUSER") in fields:
                return 200, change
            return 404, b""

        with patch("trakori.copierbook._signed_opener", return_value=object()), \
                patch("trakori.copierbook._ricoh_address_home", return_value=("http://10.2.10.75", "entry")), \
                patch("trakori.copierbook._request", side_effect=request), \
                patch("trakori.copierbook._ricoh_get", side_effect=get), \
                patch("trakori.copierbook._ricoh_post", side_effect=post), \
                patch("trakori.copierbook._ricoh_logout"):
            people = _ricoh_web_people("10.2.10.75", "admin", "secret")
        self.assertEqual(people[0]["smb_username"], "gerar")
        self.assertEqual(people[0]["smb_password"], "folder-secret")

    def test_ricoh_pull_leaves_an_empty_folder_password_empty(self):
        from unittest.mock import patch
        from trakori.copierbook import _field, _ricoh_web_people
        from trakori.copiersync import _take_folder

        listing = b'<input type="hidden" name="wimToken" value="284729886">'
        rows = b"[[4,1,'00001','Gerard','','','','','\\\\GERARDKASEMBA\\\\MADILU'],[0]]"
        change = (
            b'<input type="hidden" name="wimToken" value="284729886"/>'
            b'<div class="listheader"><h5>User Information</h5></div>'
            b'<input name="folderAuthUserNameIn" value="gerar">'
            b'<input type="password" name="wk_folderPasswordIn" value="" size="40"/>'
            b'<input type="hidden" name="folderPasswordIn"/>'
        )
        self.assertEqual(_field(change.decode(), "folderPasswordIn"), "")
        self.assertEqual(_field(change.decode(), "wk_folderPasswordIn"), "")

        def request(_opener, url, *_args, **_kwargs):
            if url.endswith("adrsList.cgi"):
                return 200, listing
            return 404, b""

        def get(_opener, url, _referer=""):
            if "adrsListLoadEntry.cgi" in url:
                return 200, rows
            return 404, b""

        def post(_opener, url, fields, _referer):
            if url.endswith("adrsGetUserWizard.cgi") and ("mode", "MODUSER") in fields:
                return 200, change
            return 404, b""

        with patch("trakori.copierbook._signed_opener", return_value=object()), \
                patch("trakori.copierbook._ricoh_address_home", return_value=("http://10.2.10.75", "entry")), \
                patch("trakori.copierbook._request", side_effect=request), \
                patch("trakori.copierbook._ricoh_get", side_effect=get), \
                patch("trakori.copierbook._ricoh_post", side_effect=post), \
                patch("trakori.copierbook._ricoh_logout"):
            people = _ricoh_web_people("10.2.10.75", "admin", "secret")
        self.assertEqual(people[0]["smb_username"], "gerar")
        self.assertFalse(people[0].get("smb_password"))

        from trakori.db import DB
        book = DB(Path(tempfile.mkdtemp(prefix="trakori-folder-")) / "config.db")
        book.add_contact(
            "Gerard", "", "Gerard", None, "smb", "GERARDKASEMBA", "MADILU", "gerar",
            change.decode(),
        )
        _take_folder(book, "Gerard", "GERARDKASEMBA", "MADILU", "gerar", "")
        saved = next(row for row in book.contacts() if row["full_name"] == "Gerard")
        self.assertEqual(saved["smb_password"], "")

    def test_ricoh_wizard_opens_before_the_name_step(self):
        from unittest.mock import patch
        from trakori.copierbook import _ricoh_wizard_add

        confirm = (
            b"[[6,1,'00003','Gipsi Maye','','1797530492#Dec 17,2026 03:40 PM','','gipsi@trakori.com',''],[0]]"
        )
        calls = []

        def post(_opener, url, fields, _ref):
            calls.append((url, list(fields)))
            if url.endswith("adrsGetUserWizard.cgi"):
                return 200, b'<input type="hidden" name="wimToken" value="5551212">'
            if any(pair == ("step", "CONFIRM") for pair in fields):
                return 200, confirm
            if any(pair == ("step", "BASE") for pair in fields) or any(pair == ("step", "MAIL") for pair in fields):
                return 200, b"[14]"
            return 500, b""

        with patch("trakori.copierbook._ricoh_post", side_effect=post):
            stored = _ricoh_wizard_add(
                None, "http://10.2.10.75/web/entry/en/address/adrsSetUserWizard.cgi",
                "http://10.2.10.75/web/entry/en/address/adrsList.cgi",
                "111", "00003", {"full_name": "Gipsi Maye", "email": "gipsi@trakori.com"},
            )
        self.assertTrue(stored)
        self.assertTrue(calls[0][0].endswith("adrsGetUserWizard.cgi"))
        self.assertIn(("mode", "ADDUSER"), calls[0][1])
        self.assertIn(("outputSpecifyModeIn", "DEFAULT"), calls[0][1])
        self.assertIn(("wimToken", "111"), calls[0][1])
        self.assertIn(("step", "BASE"), calls[1][1])
        self.assertIn(("wimToken", "5551212"), calls[1][1])
        self.assertIn(("entryIndexIn", "00003"), calls[1][1])
        self.assertEqual(calls[1][1][calls[1][1].index(("entryDisplayNameIn", ""))], ("entryDisplayNameIn", ""))
        self.assertIn(("mailAddressIn", "gipsi@trakori.com"), calls[2][1])
        self.assertIn(("step", "CONFIRM"), calls[3][1])

        def missed(_opener, url, fields, _ref):
            if url.endswith("adrsGetUserWizard.cgi"):
                return 200, b'<input type="hidden" name="wimToken" value="5551212">'
            if any(pair == ("step", "CONFIRM") for pair in fields):
                return 200, b"[[6,1,'00001','Isaac Richo','','','','isaacricho@trakori.com',''],[0]]"
            return 200, b"[14]"

        with patch("trakori.copierbook._ricoh_post", side_effect=missed):
            self.assertFalse(_ricoh_wizard_add(
                None, "http://10.2.10.75/web/entry/en/address/adrsSetUserWizard.cgi",
                "http://10.2.10.75/web/entry/en/address/adrsList.cgi",
                "111", "00003", {"full_name": "Gipsi Maye", "email": "gipsi@trakori.com"},
            ))

    def test_ricoh_wizard_stores_a_network_folder(self):
        import base64
        from unittest.mock import patch
        from trakori.copierbook import _ricoh_wizard_add, push_people

        confirm = b"[[6,1,'00004','Gipsi Maye','','','','','\\\\JANE-PC\\\\Scans'],[0]]"
        calls = []

        def post(_opener, url, fields, _ref):
            calls.append((url, list(fields)))
            if url.endswith("adrsGetUserWizard.cgi"):
                return 200, b'<input type="hidden" name="wimToken" value="5551212">'
            if any(pair == ("step", "CONFIRM") for pair in fields):
                return 200, confirm
            return 200, b"[14]"

        person = {
            "full_name": "Gipsi Maye", "email": "", "smb_host": "JANE-PC",
            "smb_path": "Scans", "smb_username": "gipsi", "smb_password": "secret",
        }
        with patch("trakori.copierbook._ricoh_post", side_effect=post):
            self.assertTrue(_ricoh_wizard_add(
                None, "http://10.2.10.75/web/entry/en/address/adrsSetUserWizard.cgi",
                "http://10.2.10.75/web/entry/en/address/adrsList.cgi",
                "111", "00004", person,
            ))
        folder = next(fields for _url, fields in calls if ("step", "FOLDER") in fields)
        coded = base64.b64encode(b"secret").decode()
        self.assertIn(("folderProtocolIn", "SMB_O"), folder)
        self.assertIn(("folderPortNoIn", "445"), folder)
        self.assertIn(("folderPathNameIn", r"\\JANE-PC\Scans"), folder)
        self.assertIn(("folderAuthUserNameIn", "gipsi"), folder)
        self.assertIn(("folderPasswordUpdateIn", "ACCOUNTPWD_ON_RB"), folder)
        self.assertIn(("wk_folderPasswordIn", ""), folder)
        self.assertIn(("folderPasswordIn", coded), folder)
        self.assertIn(("wk_folderPasswordConfirmIn", ""), folder)
        self.assertIn(("folderPasswordConfirmIn", coded), folder)
        self.assertNotIn(("folderPasswordIn", "secret"), folder)
        self.assertNotIn(("wk_folderPasswordIn", "secret"), folder)
        confirm_fields = calls[-1][1]
        self.assertEqual(
            [value for key, value in confirm_fields if key == "stepListIn"],
            ["BASE", "FOLDER"],
        )
        with patch("trakori.copierbook._ricoh_store") as store, \
                patch("trakori.copierbook.pull_people", return_value=[{"name": "Gipsi Maye", "email": ""}]):
            message = push_people(
                {"brand": "Ricoh", "model": "MP 5055 PS3", "ip_address": "10.2.10.75"},
                [{
                    "full_name": "Gipsi Maye", "destination": "smb", "email": "",
                    "smb_host": "JANE-PC", "smb_path": "Scans",
                    "smb_username": "gipsi", "smb_password": "secret",
                }],
                "admin", "",
            )
        self.assertEqual(message, "Sent 1 person to the Ricoh address book.")
        self.assertNotIn("cannot store a network folder", message)
        self.assertEqual(store.call_args.args[1][0]["smb_host"], "JANE-PC")
        self.assertEqual(store.call_args.args[1][0]["smb_path"], "Scans")

    def test_folder_brands_use_the_address_the_copier_can_open(self):
        from unittest.mock import patch
        from trakori.copierbook import _canon_folder_body, _ricoh_unc, _xerox_add_soap

        person = {
            "full_name": "Maye", "email": "", "smb_host": "GerardKasemba",
            "smb_path": "Maye", "smb_username": "gerar", "smb_password": "secret",
        }
        with patch("trakori.copierbook._hp_share_host", return_value="10.0.0.16"):
            self.assertEqual(_ricoh_unc(person), r"\\10.0.0.16\Maye")
            canon = _canon_folder_body('<input name="AID" value="1"><input name="Token" value="tok">', person).decode()
            self.assertIn("AAD1=10.0.0.16", canon)
            self.assertIn("APATH=Maye", canon)
            soap = _xerox_add_soap(person)
            self.assertIn(">10.0.0.16<", soap)
            self.assertIn(">//10.0.0.16<", soap)
            self.assertIn(">/Maye<", soap)
            self.assertNotIn("GerardKasemba", canon)
            self.assertNotIn("GerardKasemba", soap)

    def test_newer_hp_web_page_is_named(self):
        from unittest.mock import patch
        from trakori.copierbook import _hp_guard

        with patch("trakori.copierbook._confirm_sign_in"), \
                patch("trakori.copierbook._request", return_value=(404, b"missing")):
            with self.assertRaises(ValueError) as caught:
                _hp_guard("10.9.9.4", "admin", "secret")
        self.assertIn("newer web page", str(caught.exception))
        self.assertNotIn("HTTP 404", str(caught.exception))


class BookletPageTests(unittest.TestCase):
    def test_the_finishing_check_stops_after_four_pages(self):
        import subprocess

        from trakori import booklet

        text = booklet.script("TraKoRi-Not-A-Printer")
        self.assertIn("$state['Index']", text)
        self.assertIn("$doc.PrinterSettings.Copies = 1", text)
        self.assertNotIn("$index += 1", text)
        text = text.replace(
            "if (-not $doc.PrinterSettings.IsValid) { throw 'That share is not on this computer.' }",
            "",
        )
        text = text.replace(
            "$doc.Print()",
            "\n".join([
                "$n = 0",
                "$more = $true",
                "while ($more -and $n -lt 10) {",
                "  $fake = New-Object psobject -Property @{ HasMorePages = $true; Graphics = $null }",
                "  & $handler $null $fake",
                "  $more = [bool]$fake.HasMorePages",
                "  $n += 1",
                "}",
                "Write-Output ('calls=' + $n + ' index=' + $state['Index'])",
                "if ($n -ne 4) { exit 1 }",
            ]),
        )
        done = subprocess.run(
            ["powershell", "-NoProfile", "-Command", text],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(done.returncode, 0, done.stderr or done.stdout)
        self.assertIn("calls=4", done.stdout)
        self.assertIn("index=4", done.stdout)


class ScanRelayTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        os.environ["TRAKORI_DATA_DIR"] = str(self.tmp)
        self.engine = Engine(DB(self.tmp / "config.db"))
        from fastapi.testclient import TestClient
        self.client = TestClient(create_app(self.engine))

    def test_the_scan_port_is_open_on_a_public_office_network(self):
        from trakori.scanmode import firewall_commands
        command = firewall_commands(25, True)[0]
        self.assertIn("profile=any", command)
        self.assertIn("localport=25", command)
        self.assertIn("remoteip=10.0.0.0/8,172.16.0.0/12,192.168.0.0/16", command)
        self.assertNotIn("profile=private", command)

    def test_connect_uses_the_address_on_the_copier_network(self):
        import ipaddress
        from unittest.mock import patch
        from trakori.scanmode import relay_changes, scan_server
        self.engine.db.upsert_printer({
            "id": "prn_kyo", "brand": "Kyocera", "model": "TASKalfa",
            "serial_number": "KYO1", "mac_address": "aa:bb:cc:dd:ee:84", "ip_address": "10.2.10.84",
            "driver_name": "Kyocera", "shared_name": "Kyocera", "status": "ONLINE",
        })
        self.engine.db.set_setting("scan_smtp_password", "scan-mail-secret")
        self.engine.db.set_setting("scan_port_active", "25")
        endpoints = [
            ("10.0.0.16", ipaddress.IPv4Network("10.0.0.0/24")),
            ("10.2.10.8", ipaddress.IPv4Network("10.2.10.0/24")),
        ]
        with patch("trakori.reach.local_endpoints", return_value=endpoints):
            self.assertEqual(scan_server(self.engine.db, "10.0.0.16"), "10.2.10.8")
            changes = relay_changes(self.engine.db, "10.0.0.16")
        self.assertEqual(changes["host"], "10.2.10.8")
        self.assertEqual(changes["port"], "25")
        self.assertEqual(changes["user"], "trakori")
        from trakori.scanmode import mailbox_address
        self.assertEqual(changes["reply"], mailbox_address(self.engine.db))
        self.assertEqual(changes["security"], "none")

    def test_connect_uses_the_trakori_mailbox_as_the_sender(self):
        from trakori.scanmode import mailbox_address, relay_changes
        self.engine.db.set_setting("scan_smtp_password", "scan-mail-secret")
        changes = relay_changes(self.engine.db, "10.0.0.16")
        self.assertEqual(changes["reply"], mailbox_address(self.engine.db))
        self.assertIn("@", changes["reply"])

    def test_the_copier_page_lists_the_scan_mail_settings(self):
        self.engine.db.upsert_printer({
            "id": "prn_kyo", "brand": "Kyocera", "model": "TASKalfa",
            "serial_number": "KYO1", "mac_address": "aa:bb:cc:dd:ee:84", "ip_address": "10.2.10.84",
            "driver_name": "Kyocera", "shared_name": "Kyocera", "status": "ONLINE",
        })
        self.engine.db.set_setting("scan_mode", "relay")
        self.engine.db.set_setting("scan_port", "25")
        self.engine.db.set_setting("scan_smtp_password", "scan-mail-secret")
        from trakori.scanmode import mailbox_address
        sender = mailbox_address(self.engine.db)
        page = self.client.get("/printers/prn_kyo?tab=scans")
        self.assertEqual(page.status_code, 200)
        self.assertIn("Sender email", page.text)
        self.assertIn(sender, page.text)
        self.assertIn(">trakori<", page.text)
        self.assertIn("Port", page.text)
        scans = self.client.get("/scans")
        self.assertIn("the username is trakori", scans.text)
        self.assertIn(sender, scans.text)
        self.assertNotIn("Office mailbox", scans.text)

    def test_checking_a_trakori_address_keeps_the_typed_name(self):
        checked = self.client.post(
            "/scans/managed-from/check",
            data={"managed_from": "frontdesk", "from_display": "Front Desk"},
            follow_redirects=True,
        )
        self.assertIn('value="frontdesk"', checked.text)
        self.assertIn('value="Front Desk"', checked.text)
        refused = self.client.post(
            "/scans/managed-from/check",
            data={"managed_from": "scan@trakori.com", "from_display": "Front Desk"},
            follow_redirects=True,
        )
        self.assertIn('value="scan@trakori.com"', refused.text)
        self.assertIn("Enter only the name before @", refused.text)

    def test_closed_relay_can_test_a_scan_email(self):
        page = self.client.get("/scans?tab=closed")
        self.assertIn("Send a test scan", page.text)
        bad = self.client.post("/scans/closed/test", data={"test_email": "not-an-email"}, follow_redirects=True)
        self.assertIn("Enter an email address", bad.text)
        preview = self.client.post("/scans/closed/test", data={"test_email": "alex@office.local"}, follow_redirects=True)
        self.assertIn("does not send the test scan", preview.text)

    def test_scan_mail_accepts_the_copier_sign_in(self):
        import asyncio
        import base64
        from trakori.smtprelay import _handle

        self.engine.db.set_setting("scan_smtp_password", "scan-mail-secret")
        self.engine.db.set_setting("accept_known_copier_ip", "0")

        async def talk(lines: list[bytes]) -> list[str]:
            replies: list[str] = []

            async def serve(reader, writer):
                await _handle(reader, writer, self.engine.db)

            server = await asyncio.start_server(serve, "127.0.0.1", 0)
            port = server.sockets[0].getsockname()[1]
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            replies.append((await reader.readline()).decode())
            for line in lines:
                writer.write(line)
                await writer.drain()
                reply = (await reader.readline()).decode()
                replies.append(reply)
                while reply.startswith("250-"):
                    reply = (await reader.readline()).decode()
                    replies.append(reply)
            writer.close()
            await writer.wait_closed()
            server.close()
            await server.wait_closed()
            return replies

        secret = base64.b64encode(b"scan-mail-secret").decode()
        user = base64.b64encode(b"trakori").decode()
        plain = base64.b64encode(b"\0trakori\0scan-mail-secret").decode()
        challenged = asyncio.run(talk([
            b"EHLO copier\r\n",
            b"AUTH LOGIN\r\n",
            user.encode() + b"\r\n",
            secret.encode() + b"\r\n",
            b"MAIL FROM:<scans@example.com>\r\n",
        ]))
        self.assertTrue(challenged[0].startswith("220"))
        self.assertTrue(any(item.startswith("235") for item in challenged))
        self.assertTrue(challenged[-1].startswith("250"))
        inline = asyncio.run(talk([
            b"EHLO copier\r\n",
            b"AUTH LOGIN " + user.encode() + b"\r\n",
            secret.encode() + b"\r\n",
            b"MAIL FROM:<scans@example.com>\r\n",
        ]))
        self.assertTrue(any(item.startswith("235") for item in inline))
        self.assertTrue(inline[-1].startswith("250"))
        blank_plain = asyncio.run(talk([
            b"EHLO copier\r\n",
            b"AUTH PLAIN\r\n",
            plain.encode() + b"\r\n",
            b"MAIL FROM:<scans@example.com>\r\n",
        ]))
        self.assertTrue(any(item.startswith("235") for item in blank_plain))
        self.assertTrue(blank_plain[-1].startswith("250"))
