"""Mac office host: driver packages, saved keys, and the window process."""
import io
import os
import socket
import sys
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
        self.assertIn("relocate_field_data", packed)
        self.assertIn("Contents/Resources", packed)
        self.assertIn("/usr/bin/open", script)
        self.assertIn("com.trakori.host.window", script)
        source = Path(__file__).resolve().parents[1] / "installer" / "mac_launch.c"
        text = source.read_text(encoding="utf-8")
        self.assertIn("TRAKORI_FROM_APP", text)
        self.assertIn("--window", text)

    def test_the_mac_field_build_carries_the_window_files(self):
        from hostsetup import nuitka_field_mac

        with patch("hostsetup.nuitka_field_mac.subprocess.run") as ran:
            with self.assertRaises(SystemExit):
                nuitka_field_mac.build("arm64", Path("icon.icns"))
        self.assertIn("--enable-plugin=tk-inter", ran.call_args.args[0])

    def test_the_field_page_stays_up_when_the_mac_window_fails(self):
        import threading
        import urllib.request

        from trakori import __main__ as entry

        folder = tempfile.mkdtemp(prefix="trakori-field-window-")
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        opened = []
        failed = threading.Event()

        def browser(url):
            with urllib.request.urlopen(url, timeout=5) as answer:
                opened.append(answer.status)

        with patch.dict(os.environ, {"TRAKORI_DATA_DIR": folder, "TRAKORI_FIELD_PORT": str(port)}), \
                patch.object(entry, "sys", wraps=sys) as fake_sys, \
                patch.object(entry, "_configure_logging"), \
                patch.object(entry, "_start_field_seen"), \
                patch.object(entry, "show_window", return_value=True), \
                patch.object(entry, "_record_field_error", side_effect=failed.set), \
                patch("webbrowser.open", side_effect=browser), \
                patch("trakori.window.field_window", side_effect=RuntimeError("no init.tcl")):
            fake_sys.platform = "darwin"
            tool = threading.Thread(target=entry._run_field, daemon=True)
            tool.start()
            self.assertTrue(failed.wait(30))
            self.assertEqual(opened, [200])
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as answer:
                self.assertEqual(answer.status, 200)
            self.assertTrue(tool.is_alive())

    def test_field_mac_data_moves_out_of_the_program_folder(self):
        from hostsetup import sign_mac

        root = Path(tempfile.mkdtemp(prefix="trakori-field-mac-"))
        app = root / "TraKoRi Field.app"
        macos = app / "Contents" / "MacOS"
        static = macos / "trakori" / "static"
        static.mkdir(parents=True)
        (app / "Contents" / "Resources").mkdir(parents=True)
        (macos / "TraKoRiField").write_bytes(b"binary")
        (macos / "mod.so").write_bytes(b"lib")
        mixed = macos / "cryptography"
        mixed.mkdir()
        (mixed / "mod.so").write_bytes(b"crypto")
        (mixed / "hazmat.txt").write_text("data", encoding="utf-8")
        (static / "trakori-app-icon.svg").write_text("<svg></svg>", encoding="utf-8")
        (macos / "trakori" / "field_eula.txt").write_text("agreement", encoding="utf-8")
        # Nuitka leaves this folder in both places.
        for place in (macos, app / "Contents" / "Resources"):
            (place / "tcl-files" / "cookiejar0.2").mkdir(parents=True)
            (place / "tcl-files" / "cookiejar0.2" / "idna.tcl").write_text("same", encoding="utf-8")
        (macos / "tcl-files" / "init.tcl").write_text("init", encoding="utf-8")

        def fake_macho(path: Path) -> bool:
            return path.is_file() and not path.is_symlink() and path.name in {"TraKoRiField", "mod.so"}

        def fake_symlink(self: Path, target: str, target_is_directory: bool = False) -> None:
            self.write_text(str(target), encoding="utf-8")

        with patch("hostsetup.sign_mac.macho", side_effect=fake_macho), patch.object(Path, "symlink_to", fake_symlink):
            sign_mac.relocate_field_data(app)

        moved = app / "Contents" / "Resources" / "trakori" / "static" / "trakori-app-icon.svg"
        link = macos / "trakori"
        self.assertTrue((macos / "TraKoRiField").is_file())
        self.assertTrue((macos / "mod.so").is_file())
        self.assertTrue((macos / "cryptography" / "mod.so").is_file())
        self.assertTrue((app / "Contents" / "Resources" / "cryptography" / "hazmat.txt").is_file())
        self.assertTrue(moved.is_file())
        self.assertEqual(moved.read_text(encoding="utf-8"), "<svg></svg>")
        self.assertTrue(link.is_file())
        self.assertIn("trakori", link.read_text(encoding="utf-8"))
        self.assertEqual((app / "Contents" / "Resources" / "trakori" / "field_eula.txt").read_text(encoding="utf-8"), "agreement")
        tcl = app / "Contents" / "Resources" / "tcl-files"
        self.assertEqual((tcl / "init.tcl").read_text(encoding="utf-8"), "init")
        self.assertEqual((tcl / "cookiejar0.2" / "idna.tcl").read_text(encoding="utf-8"), "same")
        self.assertTrue((macos / "tcl-files").is_file())

    def test_field_mac_data_stops_on_a_different_copy(self):
        from hostsetup import sign_mac

        root = Path(tempfile.mkdtemp(prefix="trakori-field-mac-"))
        for name in ("a", "b"):
            (root / name).mkdir()
            (root / name / "init.tcl").write_text(name, encoding="utf-8")
        with self.assertRaises(SystemExit):
            sign_mac._merge_data(root / "a", root / "b", Path("tcl-files"))


if __name__ == "__main__":
    unittest.main(verbosity=1)
