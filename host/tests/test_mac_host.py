"""Mac office host: driver packages, saved keys, and the window process."""
import io
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("TRAKORI_SIMULATE", "1")
os.environ.setdefault("TRAKORI_DATA_DIR", tempfile.mkdtemp(prefix="trakori-mac-test-"))

PPD = b"""*PPD-Adobe: "4.3"
*Manufacturer: "Kyocera"
*NickName: "Kyocera TASKalfa 4054ci"
*ModelName: "Kyocera TASKalfa 4054ci"
*LanguageVersion: English
"""


class MacDriverTests(unittest.TestCase):
    def test_a_mac_ppd_zip_is_saved_and_chosen_for_that_copier(self):
        from trakori import driverstore

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as archive:
            archive.writestr("Kyocera/TASKalfa4054ci.ppd", PPD)
        info = driverstore.stage_upload("Kyocera-Mac.zip", buf.getvalue(), brand="Kyocera")
        self.assertIn("Saved", str(info["message"]))
        chosen = driverstore.choose_ppd({"brand": "Kyocera", "model": "TASKalfa 4054ci", "driver_file": ""})
        self.assertIsNotNone(chosen)
        assert chosen is not None
        self.assertIn("4054", str(chosen["driver_name"]))
        labels = [row["label"] for row in driverstore.cached_packages()]
        self.assertTrue(any("4054" in label for label in labels))
        matched = driverstore.match_saved_ppd(Path(str(info["cached"])), {"brand": "Kyocera", "model": "TASKalfa 4054ci"})
        self.assertIsNotNone(matched)

    def test_a_bare_ppd_is_accepted(self):
        from trakori.macdrivers import extract_saved_ppds, looks_like_mac_driver

        folder = Path(tempfile.mkdtemp(prefix="trakori-ppd-"))
        source = folder / "driver.ppd"
        source.write_bytes(PPD)
        self.assertTrue(looks_like_mac_driver(source))
        found = extract_saved_ppds(source, folder / "out")
        self.assertEqual(len(found), 1)
        self.assertIn("Kyocera", found[0].manufacturer)


class MacSecretTests(unittest.TestCase):
    def test_a_mac_can_save_and_read_the_ai_key(self):
        from trakori import secretsbox

        with patch("trakori.secretsbox.is_windows", return_value=False):
            blob = secretsbox.protect("office-ai-key")
            self.assertTrue(blob)
            self.assertEqual(secretsbox.unprotect(blob), "office-ai-key")
            sealed = secretsbox.seal_text("folder-secret")
            self.assertTrue(sealed.startswith(secretsbox.LOCAL_PREFIX))
            self.assertEqual(secretsbox.open_text(sealed), "folder-secret")


class MacLaunchTests(unittest.TestCase):
    def test_the_mac_window_does_not_start_a_second_host(self):
        from trakori.__main__ import launch_kind

        self.assertEqual(launch_kind(["python", "-m", "trakori", "--window"], frozen=False), "window")

    def test_cups_defaults_are_read_from_lpoptions(self):
        from trakori.unixprint import parse_lpoptions

        shown = parse_lpoptions("copies=1 ColorModel=Gray sides=two-sided-long-edge media=Letter")
        self.assertEqual(shown["color_label"], "Black and white")
        self.assertEqual(shown["sides_label"], "Both sides, long edge")
        self.assertEqual(shown["paper_label"], "Letter")

    def test_the_mac_installer_opens_the_window_at_sign_in(self):
        from hostsetup.pack import _postinstall

        script = _postinstall()
        self.assertIn("com.trakori.host.window", script)
        self.assertIn("TRAKORI_NO_WINDOW", script)
        self.assertIn("x86_64", script)
        self.assertIn("arm64", script)
        self.assertIn("Python-$NATIVE.tgz", script)
        self.assertIn("runtime/bin/python3", script)
        self.assertNotIn("Python 3.11, 3.12, 3.13, or 3.14 is required", script)
        self.assertIn("/Applications/TraKoRi.app", script)
        self.assertIn("ditto", script)
        self.assertIn("/Applications/TraKoRi.app/Contents/MacOS/TraKoRi", script)
        self.assertIn("TraKoRi-Host-install.log", script)
        self.assertNotIn("CFBundleIconFile", script)
        signed = Path(__file__).resolve().parents[1] / "hostsetup" / "sign_mac.py"
        packed = signed.read_text(encoding="utf-8")
        self.assertIn("BundleIsRelocatable", packed)
        self.assertIn("--component-plist", packed)
        self.assertIn("/usr/bin/open", script)
        self.assertIn("com.trakori.host.window", script)
        source = Path(__file__).resolve().parents[1] / "installer" / "mac_launch.c"
        text = source.read_text(encoding="utf-8")
        self.assertIn("TRAKORI_FROM_APP", text)
        self.assertIn("--window", text)


if __name__ == "__main__":
    unittest.main(verbosity=1)
