"""Where a new scan folder goes, without opening another computer."""
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("TRAKORI_SIMULATE", "1")

from trakori.scanplace import (  # noqa: E402
    _place_shortcut,
    _remove_folder,
    _remove_shortcuts,
    copier_host,
    create_on_windows,
    local_scan_path,
    scan_drive,
    mac_share,
    match_profile,
    pick_share,
    profile_candidates,
    remove_created,
    share_candidates,
)


class ScanPlaceTests(unittest.TestCase):
    def test_a_windows_account_matches_the_profile_folder(self):
        self.assertEqual(profile_candidates("Jane"), ["Jane"])
        self.assertEqual(profile_candidates(r"AZUREAD\JohnSmith"), ["JohnSmith", "JohnSmith.AZUREAD"])
        self.assertEqual(match_profile("Jane", ["Public", "jane", "Default"]), "jane")
        self.assertEqual(match_profile(r"CONTOSO\Jane", ["Jane.CONTOSO", "Public"]), "Jane.CONTOSO")
        with self.assertRaises(ValueError) as caught:
            match_profile("Jane", ["Public", "Default"])
        self.assertIn(r"C:\Users\Jane", str(caught.exception))

    def test_the_scan_folder_stays_inside_that_users_profile(self):
        self.assertEqual(local_scan_path("Jane"), r"C:\Users\Jane\Jane")
        self.assertEqual(scan_drive(""), "C")
        self.assertEqual(scan_drive("d:"), "D")
        self.assertEqual(local_scan_path("Jane", "D", "Jane Doe"), r"D:\Users\Jane\Jane Doe")
        with self.assertRaises(ValueError):
            scan_drive("C drive")
        with self.assertRaises(ValueError):
            local_scan_path(r"..\Windows")
        with self.assertRaises(ValueError):
            profile_candidates(r"bad\..\Jane")

    def test_a_second_person_on_the_same_pc_gets_another_share_name(self):
        self.assertEqual(share_candidates("Jane Doe")[0], "Jane Doe")
        name, ready = pick_share("Jane Doe", {}, r"C:\Users\Jane\Jane Doe")
        self.assertEqual((name, ready), ("Jane Doe", False))
        name, ready = pick_share("Jane Doe", {"Jane Doe": r"C:\Users\Jane\Jane Doe"}, r"C:\Users\Jane\Jane Doe")
        self.assertEqual((name, ready), ("Jane Doe", True))
        name, ready = pick_share("Bob", {"Jane Doe": r"C:\Users\Jane\Jane Doe"}, r"C:\Users\Bob\Bob")
        self.assertEqual((name, ready), ("Bob", False))

    def test_a_mac_uses_the_public_folder(self):
        self.assertEqual(mac_share("JANE-MAC", "jane", "Jane Doe"), ("JANE-MAC", r"jane\Public\Jane Doe"))
        with self.assertRaises(ValueError) as caught:
            mac_share("JANE MAC", "jane")
        self.assertIn("Mac's name", str(caught.exception))
        with self.assertRaises(ValueError):
            mac_share("JANE-MAC", "jane/public")

    def test_the_copier_uses_a_computer_name(self):
        self.assertEqual(copier_host("FRONT-DESK", "10.0.0.40"), "FRONT-DESK")
        self.assertEqual(copier_host("bad name", "10.0.0.40"), "10.0.0.40")

    def test_a_simulated_session_does_not_open_another_pc(self):
        with self.assertRaises(RuntimeError):
            create_on_windows("FRONT-DESK", "10.0.0.40", "Jane", "Administrator", "secret")

    def test_removing_a_mac_folder_stays_on_the_mac(self):
        text = remove_created("JANE-MAC", r"jane\Public\Jane Doe", "jane", "mac-secret")
        self.assertIn("left on JANE-MAC", text)
        self.assertNotIn("mac-secret", text)

    def test_a_created_share_is_removed_with_the_folder_and_shortcut(self):
        from unittest.mock import patch
        place = r"C:\Users\Jane\Jane Doe"
        with patch("trakori.scanplace.simulate", return_value=False), \
                patch("trakori.scanplace.same_pc", return_value=True), \
                patch("trakori.scanplace._share_info", return_value=(place, "TraKoRi scans")), \
                patch("trakori.scanplace._delete_share") as delete, \
                patch("trakori.scanplace._remove_shortcuts") as shortcuts, \
                patch("trakori.scanplace._remove_folder") as folder:
            text = remove_created("FRONT-DESK", "Jane Doe", "Administrator", "desk-secret")
        self.assertIn("removed from FRONT-DESK", text)
        self.assertNotIn("desk-secret", text)
        delete.assert_called_once_with(None, "Jane Doe")
        self.assertEqual(shortcuts.call_args.args[1], "Jane Doe")
        self.assertEqual(folder.call_args.args[0], Path(place))

    def test_a_folder_that_was_already_there_is_left_alone(self):
        from unittest.mock import patch
        with patch("trakori.scanplace.simulate", return_value=False), \
                patch("trakori.scanplace.same_pc", return_value=True), \
                patch("trakori.scanplace._share_info", return_value=(r"C:\Data\Finance", "Finance")), \
                patch("trakori.scanplace._delete_share") as delete:
            text = remove_created("FRONT-DESK", "Finance", "Administrator", "desk-secret")
        self.assertIn("left there", text)
        delete.assert_not_called()

    def test_a_missing_share_is_already_gone(self):
        from unittest.mock import patch
        with patch("trakori.scanplace.simulate", return_value=False), \
                patch("trakori.scanplace.same_pc", return_value=True), \
                patch("trakori.scanplace._share_info", return_value=None), \
                patch("trakori.scanplace._delete_share") as delete:
            text = remove_created("FRONT-DESK", "Jane Doe", "Administrator", "desk-secret")
        self.assertIn("already gone", text)
        delete.assert_not_called()

    def test_only_a_scan_folder_inside_a_user_profile_can_be_removed(self):
        with self.assertRaises(OSError):
            _remove_folder(Path(r"C:\Windows\System32"))

    def test_the_desktop_shortcut_is_removed_and_other_files_stay(self):
        with tempfile.TemporaryDirectory() as raw:
            profile = Path(raw) / "Jane"
            desktop = profile / "Desktop"
            desktop.mkdir(parents=True)
            link = desktop / "Jane Doe.lnk"
            link.write_bytes(b"lnk")
            kept = desktop / "other.txt"
            kept.write_text("keep", encoding="utf-8")
            _remove_shortcuts(profile, "Jane Doe")
            self.assertFalse(link.exists())
            self.assertTrue(kept.is_file())

    def test_a_long_name_is_still_placed_on_the_desktop(self):
        long_name = "MAJABBBBBBBBBBBBBBUUUUUUUUUUUUUUUUUUUBASJSLKDSMSBSBD"
        target = rf"C:\Users\Jane\{long_name}"
        with tempfile.TemporaryDirectory() as raw:
            profile = Path(raw) / "Jane"
            desktop = profile / "Desktop"
            moved = profile / "OneDrive" / "Desktop"
            desktop.mkdir(parents=True)
            moved.mkdir(parents=True)
            folder = profile / long_name
            folder.mkdir()
            self.assertTrue(_place_shortcut(folder, target))
            for place in (desktop, moved):
                link = place / f"{long_name}.lnk"
                self.assertTrue(link.is_file(), str(link))
                self.assertIn(target.encode("utf-16le"), link.read_bytes())
            self.assertFalse(_place_shortcut(folder, r"C:\Windows\System32"))
            self.assertEqual(list(desktop.glob("System32.lnk")), [])

    def test_a_missing_desktop_is_created_for_the_shortcut(self):
        with tempfile.TemporaryDirectory() as raw:
            profile = Path(raw) / "Jane"
            profile.mkdir()
            folder = profile / "Jane Doe"
            folder.mkdir()
            self.assertTrue(_place_shortcut(folder, r"C:\Users\Jane\Jane Doe"))
            link = profile / "Desktop" / "Jane Doe.lnk"
            self.assertTrue(link.is_file())
            self.assertIn(r"C:\Users\Jane\Jane Doe".encode("utf-16le"), link.read_bytes())

    def test_a_new_folder_is_opened_so_a_copier_can_save_scans(self):
        import subprocess
        from unittest.mock import patch
        finished = subprocess.CompletedProcess([], 0, "", "")
        with patch("subprocess.run", return_value=finished) as run:
            from trakori.scanplace import _grant_folder
            _grant_folder(r"D:\Users\Jane\Jane Doe")
        args = run.call_args.args[0]
        self.assertTrue(args[0].lower().endswith("icacls.exe"))
        self.assertIn(r"D:\Users\Jane\Jane Doe", args)
        self.assertIn("*S-1-1-0:(OI)(CI)M", args)
        self.assertNotIn("secret", " ".join(args))

    def test_a_created_drive_folder_is_removed_from_that_pc(self):
        import subprocess
        from unittest.mock import patch
        from trakori.scans import place_desktop_folder, remove_desktop_folder
        finished = subprocess.CompletedProcess([], 0, "REMOVED\n", "")
        with patch("trakori.scans.simulate", return_value=False), \
                patch("trakori.scans.is_windows", return_value=True), \
                patch("trakori.scans._office_powershell", return_value=finished) as run:
            text = remove_desktop_folder("FRONT-DESK", r"OFFICE\jdoe", "Jane Doe")
        script = run.call_args.args[0]
        self.assertIn("'FRONT-DESK'", script)
        self.assertIn("'jdoe'", script)
        self.assertIn("'Jane Doe'", script)
        self.assertIn("TraKoRi scans", script)
        self.assertIn("Win32_Share", script)
        self.assertIn("removed from FRONT-DESK", text)
        self.assertNotIn("secret", script)
        self.assertEqual(remove_desktop_folder("FRONT-DESK", "jdoe", r"Users\Jane\Scans"), "")
        with patch("trakori.scans.simulate", return_value=False), \
                patch("trakori.scans.is_windows", return_value=True), \
                patch("trakori.computers._run_as_signed_in", return_value=subprocess.CompletedProcess([], 0, "", "")) as run:
            place_desktop_folder("FRONT-DESK", r"OFFICE\jdoe", "Jane Doe", "D")
        created = run.call_args[0][0][-1]
        self.assertIn("'TraKoRi scans'", created)
        self.assertIn("'D'", created)
        self.assertIn("icacls.exe", created)
        self.assertIn("*S-1-1-0:(OI)(CI)M", created)
        self.assertIn("SetShareInfo", created)
        self.assertIn("$opened.ReturnValue", created)
        self.assertIn("Get-SmbShareAccess", created)


if __name__ == "__main__":
    unittest.main()
