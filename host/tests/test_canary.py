"""Integration canaries classify a read without writing to a copier."""
from __future__ import annotations

import unittest
from unittest.mock import patch

from trakori import canary


class CanaryTests(unittest.TestCase):
    def test_address_read_passes_when_the_book_is_a_list(self):
        result, detail = canary.classify("address_read", [{"email": "person@example.invalid"}])
        self.assertEqual(result, "pass")
        self.assertNotIn("person@example.invalid", detail)

    def test_smtp_read_needs_the_parsed_fields(self):
        result, _detail = canary.classify("smtp_read", {"host": "mail", "port": "25", "auth": "", "security": ""})
        self.assertEqual(result, "pass")
        missing, detail = canary.classify("smtp_read", {"host": "mail"})
        self.assertEqual(missing, "fail")
        self.assertIn("SMTP", detail)

    def test_a_parser_miss_is_drift_and_a_timeout_is_skipped(self):
        drift, _detail = canary.classify("address_read", None, "The copier did not show an address book TraKoRi could read.")
        skipped, _skip = canary.classify("address_read", None, "The copier did not answer before the timeout.")
        self.assertEqual(drift, "fail")
        self.assertEqual(skipped, "skip")

    def test_one_copier_is_kept_for_each_brand_and_firmware(self):
        printers = [
            {"id": "a", "brand": "Ricoh", "model": "MP 5055", "ip_address": "10.0.0.8", "status": "ONLINE", "monitor": {"firmware": "1.14"}},
            {"id": "b", "brand": "Savin", "model": "MP 5055", "ip_address": "10.0.0.9", "status": "ONLINE", "monitor": {"firmware": "1.14"}},
            {"id": "c", "brand": "HP", "model": "E87740", "ip_address": "10.0.0.10", "status": "OFFLINE", "monitor": {"firmware": "2.0"}},
        ]
        chosen = canary.chosen_printers(printers)
        self.assertEqual([row["id"] for row in chosen], ["a"])

    def test_the_check_reads_and_does_not_write(self):
        printer = {"id": "a", "brand": "HP", "model": "E87740", "ip_address": "10.0.0.10", "monitor": {"firmware": "2.0"}}
        with patch("trakori.copierbook.pull_people", return_value=[]) as pull, patch("trakori.copierbook.push_people") as push:
            row = canary.run_one(printer, "address_read", "admin", "")
        pull.assert_called_once()
        push.assert_not_called()
        self.assertEqual(row["result"], "pass")
        self.assertEqual(row["family"], "hp")
        self.assertEqual(row["firmware"], "2.0")


if __name__ == "__main__":
    unittest.main()
