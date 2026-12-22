"""Trial, grace and signed license rules. No network."""
import base64
import json
import unittest
from datetime import date, timedelta

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from trakori import license


class Memory:
    def __init__(self):
        self.values = {}

    def setting(self, key, default=None):
        return self.values.get(key, default)

    def set_setting(self, key, value):
        self.values[key] = value


def _token(private, claims):
    raw = json.dumps(claims, separators=(",", ":")).encode()
    payload = base64.urlsafe_b64encode(raw).decode().rstrip("=")
    sig = base64.urlsafe_b64encode(private.sign(payload.encode())).decode().rstrip("=")
    return f"TK1.{payload}.{sig}"


def _trial(private, claims):
    raw = json.dumps(claims, separators=(",", ":")).encode()
    payload = base64.urlsafe_b64encode(raw).decode().rstrip("=")
    sig = base64.urlsafe_b64encode(private.sign(payload.encode())).decode().rstrip("=")
    return f"TT1.{payload}.{sig}"


class LicenseTests(unittest.TestCase):
    def setUp(self):
        self.private = Ed25519PrivateKey.generate()
        self.public = self.private.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        ).decode()
        self.db = Memory()
        self.start = date(2026, 12, 11)

    def _access(self, today, **kwargs):
        return license.access(self.db, dealer_connected=kwargs.pop("dealer", False), today=today, pc=kwargs.pop("pc", "pc"), public_pem=self.public, **kwargs)

    def test_a_changed_key_is_rejected(self):
        token = _token(self.private, {"v": 1, "lic": "lic", "company": "Smith Dental", "plan": "Office", "limit": 5, "billing": "monthly", "until": "2027-01-25", "pc": "pc", "iat": "2026-12-11"})
        self.assertEqual(license.read_key(token, self.public)["company"], "Smith Dental")
        broken = token[:-4] + ("AAAA" if not token.endswith("AAAA") else "BBBB")
        self.assertIsNone(license.read_key(broken, self.public))

    def test_trial_warns_on_day_25_and_pauses_after_day_37(self):
        license.bind_window(self.db, self.start.isoformat(), (self.start + timedelta(days=29)).isoformat(), "pc")
        first = self._access(self.start)
        self.assertTrue(first["features"])
        self.assertIn("30 days left", first["note"])
        self.assertIn("through", first["note"])
        self.assertEqual(first["banner"], "")
        soon = self._access(self.start + timedelta(days=24))
        self.assertTrue(soon["features"])
        self.assertEqual(soon["tone"], "warn")
        grace = self._access(self.start + timedelta(days=30))
        self.assertTrue(grace["features"])
        self.assertIn("pause on", grace["banner"])
        paused = self._access(self.start + timedelta(days=37))
        self.assertFalse(paused["features"])
        self.assertIn("Printing", paused["banner"])

    def test_a_dealer_covers_the_office_and_disconnect_is_not_a_second_trial(self):
        self.db.set_setting(license.TRIAL_END, "2020-01-01")
        covered = self._access(self.start, dealer=True)
        self.assertTrue(covered["features"])
        self.assertEqual(covered["mode"], "dealer")
        self.db.set_setting(license.DEALER_ENDED, self.start.isoformat())
        during = license.access(self.db, dealer_connected=False, today=self.start, pc="pc", public_pem=self.public)
        self.assertTrue(during["features"])
        after = license.access(self.db, dealer_connected=False, today=self.start + timedelta(days=7), pc="pc", public_pem=self.public)
        self.assertFalse(after["features"])
        self.assertIn("no second free trial", after["banner"])

    def test_a_key_works_offline_until_its_date_plus_grace(self):
        token = _token(self.private, {"v": 1, "lic": "lic", "company": "Smith Dental", "plan": "Office", "limit": 5, "billing": "yearly", "until": "2027-01-25", "pc": "pc", "iat": "2026-12-11"})
        self.db.set_setting(license.KEY, token)
        self.db.set_setting(license.CHOICE, "license")
        live = self._access(date(2027, 1, 25))
        self.assertTrue(live["features"])
        self.assertEqual(live["company"], "Smith Dental")
        self.assertEqual(live["limit"], 5)
        grace = self._access(date(2027, 2, 1))
        self.assertTrue(grace["features"])
        paused = self._access(date(2027, 2, 2))
        self.assertFalse(paused["features"])

    def test_a_clock_set_back_more_than_two_days_pauses_until_refresh(self):
        self.db.set_setting(license.LATEST, "2026-12-11")
        token = _token(self.private, {"v": 1, "lic": "lic", "company": "Smith Dental", "plan": "Office", "limit": 5, "billing": "monthly", "until": "2027-02-01", "pc": "pc", "iat": "2026-12-01"})
        self.db.set_setting(license.KEY, token)
        held = self._access(date(2026, 12, 8))
        self.assertFalse(held["features"])
        self.assertEqual(held["mode"], "clock")

    def test_the_plan_limit_is_in_the_key_and_printing_is_not_a_feature_flag(self):
        token = _token(self.private, {"v": 1, "lic": "lic", "company": "Smith Dental", "plan": "Starter", "limit": 2, "billing": "monthly", "until": "2027-02-01", "pc": "pc", "iat": "2026-12-11"})
        self.db.set_setting(license.KEY, token)
        info = self._access(self.start)
        self.assertEqual(info["limit"], 2)
        self.assertTrue(info["features"])
        self.assertIn("Printing", license.PAUSED)

    def test_an_unpaid_office_keeps_one_copier_and_a_signed_trial_date(self):
        self.assertEqual(license.kept_id(["prn_b", "prn_a"]), "prn_a")
        self.assertFalse(license.request_locked("/printers/prn_a/drivers/3/defaults", "POST", features=False, kept="prn_a"))
        self.assertFalse(license.request_locked("/printers/prn_a", "GET", features=False, kept="prn_a"))
        self.assertTrue(license.request_locked("/printers/prn_b/drivers/3/defaults", "POST", features=False, kept="prn_a"))
        self.assertTrue(license.request_locked("/scans", "GET", features=False, kept="prn_a"))
        self.assertTrue(license.request_locked("/discover", "POST", features=False, kept="prn_a"))
        self.assertFalse(license.request_locked("/settings/license", "GET", features=False, kept="prn_a"))
        end = (self.start + timedelta(days=29)).isoformat()
        self.db.set_setting(license.TRIAL_RECEIPT, _trial(self.private, {"v": 1, "pc": "pc", "start": self.start.isoformat(), "end": end}))
        self.db.set_setting(license.TRIAL_START, self.start.isoformat())
        self.db.set_setting(license.TRIAL_END, "2099-01-01")
        self.db.set_setting(license.TRIAL_DAYS, "9999")
        live = self._access(self.start)
        self.assertTrue(live["features"])
        self.assertIn("30 days left", live["note"])
        paused = self._access(self.start + timedelta(days=37))
        self.assertFalse(paused["features"])
        broken = self.db.setting(license.TRIAL_RECEIPT)[:-4] + "AAAA"
        self.db.set_setting(license.TRIAL_RECEIPT, broken)
        self.assertIsNone(license.read_trial(broken, self.public))
        token = _token(self.private, {"v": 1, "lic": "lic", "company": "Smith Dental", "plan": "Office", "limit": None, "billing": "yearly", "until": "2027-06-01", "pc": "pc", "iat": "2026-12-11"})
        self.db.set_setting(license.KEY, token)
        self.db.set_setting(license.LATEST, "")
        self.db.set_setting(license.CLOCK_HOLD, "")
        paid = self._access(self.start)
        self.assertTrue(paid["features"])
        self.assertIsNone(paid["limit"])

    def test_a_local_edit_does_not_lengthen_grace_or_the_trial(self):
        self.db.set_setting(license.GRACE, "365")
        token = _token(self.private, {"v": 1, "lic": "lic", "company": "Smith Dental", "plan": "Office", "limit": None, "billing": "monthly", "until": "2026-12-01", "pc": "pc", "iat": "2026-12-01"})
        self.db.set_setting(license.KEY, token)
        self.assertFalse(self._access(date(2026, 12, 20))["features"])
        self.db.values.clear()
        end = (self.start + timedelta(days=29)).isoformat()
        license.bind_window(self.db, self.start.isoformat(), end, "pc")
        self.db.set_setting(license.TRIAL_RECEIPT, "")
        self.assertIn("30 days left", self._access(self.start)["note"])
        self.db.set_setting(license.TRIAL_END, "2099-01-01")
        edited = self._access(self.start)
        self.assertFalse(edited["features"])
        self.assertNotIn("2099", edited["note"])

    def test_an_unsealed_trial_that_already_started_is_not_over(self):
        self.db.set_setting(license.TRIAL_START, self.start.isoformat())
        self.db.set_setting(license.TRIAL_END, (self.start + timedelta(days=29)).isoformat())
        self.db.set_setting(license.CHOICE, "trial")
        self.assertFalse(self._access(self.start)["features"])
        license.adopt_unsealed_trial(self.db, today=self.start, pc="pc")
        kept = self._access(self.start)
        self.assertTrue(kept["features"])
        self.assertIn("30 days left", kept["note"])
        self.db.set_setting(license.TRIAL_END, "2099-01-01")
        self.assertFalse(self._access(self.start)["features"])
        self.assertEqual(license.chosen_printer(["prn_a", "prn_b"], "prn_b"), "prn_b")
        self.assertEqual(license.chosen_printer(["prn_a", "prn_b"], "missing"), "")

    def test_a_shorter_trial_replaces_the_day_count_on_the_account(self):
        end = (self.start + timedelta(days=29)).isoformat()
        token = _trial(self.private, {"v": 1, "pc": "pc", "start": self.start.isoformat(), "end": end})
        self.db.set_setting(license.TRIAL_RECEIPT, token)
        license.bind_window(self.db, self.start.isoformat(), end, "pc")
        self.assertIn("30 days left", self._access(self.start)["note"])
        shorter = (self.start + timedelta(days=4)).isoformat()
        self.db.set_setting(license.TRIAL_RECEIPT, _trial(self.private, {"v": 1, "pc": "pc", "start": self.start.isoformat(), "end": shorter}))
        license.bind_window(self.db, self.start.isoformat(), shorter, "pc")
        got = self._access(self.start)
        self.assertIn("5 days left", got["note"])
        self.assertEqual(got["until"], shorter)
        self.assertIn("through", got["note"])
        one = self._access(self.start + timedelta(days=4))
        self.assertIn("1 day left", one["note"])
        self.assertNotIn("days left", one["note"])

    def test_a_removed_key_returns_to_the_trial_that_already_started(self):
        end = (self.start + timedelta(days=29)).isoformat()
        license.bind_window(self.db, self.start.isoformat(), end, "pc")
        token = _token(self.private, {"v": 1, "lic": "lic", "company": "Smith Dental", "plan": "Office", "limit": None, "billing": "yearly", "until": "2027-06-01", "pc": "pc", "iat": "2026-12-11"})
        self.db.set_setting(license.KEY, token)
        self.db.set_setting(license.CHOICE, "license")
        licensed = self._access(self.start + timedelta(days=10))
        self.assertEqual(licensed["mode"], "licensed")
        license._return_to_trial(self.db)
        self.assertEqual(self.db.setting(license.KEY), "")
        self.assertEqual(self.db.setting(license.TRIAL_END), end)
        back = self._access(self.start + timedelta(days=10))
        self.assertTrue(back["features"])
        self.assertIn("20 days left", back["note"])
        paused = self._access(self.start + timedelta(days=37))
        self.assertFalse(paused["features"])
        self.assertIn("Printing", paused["banner"])

    def test_a_newer_published_version_is_offered_for_download(self):
        self.assertIsNone(license.update_offer(self.db))
        self.db.set_setting(license.UPDATE_VERSION, "1.0.0")
        self.db.set_setting(license.UPDATE_URL, "https://example.com/TraKoRi-Host-Setup.exe")
        self.assertIsNone(license.update_offer(self.db))
        self.db.set_setting(license.UPDATE_VERSION, "1.0.10")
        offer = license.update_offer(self.db)
        self.assertEqual(offer["version"], "1.0.10")
        self.assertTrue(offer["url"].startswith("https://"))
        self.db.set_setting(license.UPDATE_URL, "file:///secret")
        self.assertIsNone(license.update_offer(self.db))

    def test_a_new_trial_uses_the_length_the_admin_saved(self):
        from unittest.mock import patch
        with patch("trakori.license._fetch_trial_days", return_value=14):
            self.assertEqual(license.trial_length(self.db), 14)
        self.assertEqual(self.db.setting(license.OFFER), "14")
        with patch("trakori.license._fetch_trial_days", return_value=None):
            self.assertEqual(license.trial_length(self.db), 14)
        with patch("trakori.license._fetch_trial_days", return_value=0):
            self.assertEqual(license.trial_length(self.db), 0)


if __name__ == "__main__":
    unittest.main()
