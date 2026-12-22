"""Which PC stays the office host when two TraKoRi installs are on one network."""
import os
import unittest

os.environ.setdefault("TRAKORI_SIMULATE", "1")
os.environ.setdefault("TRAKORI_NO_HEAL", "1")
os.environ.setdefault("TRAKORI_NO_IPP", "1")

from trakori.officepeer import Peer, held_message, host_id, host_since, remember_since, rival_name  # noqa: E402


class _Mem:
    def __init__(self):
        self.values: dict[str, str] = {}

    def setting(self, key, default=None):
        return self.values.get(key, default)

    def set_setting(self, key, value):
        self.values[key] = value


class OfficePeerTests(unittest.TestCase):
    def test_the_older_office_pc_keeps_the_host(self):
        peers = [Peer("FRONT-DESK", 1_000.0, "bbb", "192.168.1.20")]
        self.assertEqual(rival_name("NEW-PC", 5_000.0, "aaa", peers, now=9_000), "FRONT-DESK")
        self.assertEqual(rival_name("FRONT-DESK", 1_000.0, "aaa", peers, now=9_000), "")

    def test_a_pc_that_never_hosted_does_not_outrank_one_that_has(self):
        peers = [Peer("FRONT-DESK", 1_000.0, "bbb", "192.168.1.9")]
        self.assertEqual(rival_name("NEW-PC", 0, "ccc", peers, now=5_000), "FRONT-DESK")

    def test_starts_within_one_second_use_the_lower_name(self):
        peers = [Peer("ALPHA", 1_000.4, "bbb", "192.168.1.20")]
        self.assertEqual(rival_name("ZEBRA", 1_000.0, "aaa", peers, now=5_000), "ALPHA")
        self.assertEqual(rival_name("ALPHA", 1_000.0, "aaa", peers, now=5_000), "")

    def test_an_older_start_wins_even_when_the_name_sorts_later(self):
        peers = [Peer("ALPHA", 1_002.0, "bbb", "192.168.1.20")]
        self.assertEqual(rival_name("ZEBRA", 1_000.0, "aaa", peers, now=5_000), "")

    def test_the_same_name_uses_the_lower_id(self):
        peers = [Peer("OFFICE", 1_000.0, "bbb", "192.168.1.5")]
        self.assertEqual(rival_name("OFFICE", 1_000.0, "aaa", peers, now=5_000), "")
        self.assertEqual(rival_name("OFFICE", 1_000.0, "ccc", peers, now=5_000), "OFFICE")

    def test_this_pc_is_not_a_rival_of_itself(self):
        peers = [Peer("OFFICE", 1_000.0, "same", "192.168.1.5")]
        self.assertEqual(rival_name("OFFICE", 1_000.0, "same", peers, now=5_000), "")
        self.assertEqual(rival_name("OFFICE", 10.0, "same", [], now=20), "")

    def test_the_page_opens_before_the_office_check(self):
        import threading
        import time
        from unittest.mock import patch

        from trakori.engine import Engine

        started = threading.Event()
        release = threading.Event()

        class Presence:
            def look(self, _db):
                started.set()
                release.wait(2)
                return "OTHER-PC"

            def claim(self, _db):
                return ""

        engine = Engine.__new__(Engine)
        engine.db = _Mem()
        engine.db.log = lambda *_args, **_kwargs: None
        engine.presence = Presence()
        engine._heal_stop = threading.Event()
        engine._office_hold = False
        engine._office_up = False
        engine._office_other = ""
        with patch("trakori.config.simulate", return_value=False), \
                patch("trakori.config.is_windows", return_value=False):
            began = time.monotonic()
            engine.start()
            elapsed = time.monotonic() - began
        self.assertLess(elapsed, 0.4)
        self.assertTrue(engine._office_hold)
        self.assertTrue(started.wait(1))
        engine._heal_stop.set()
        release.set()

    def test_this_pc_keeps_the_office_when_its_own_name_is_still_announced(self):
        from trakori.officepeer import Presence
        presence = Presence()
        db = _Mem()
        presence._other = lambda _db: ""  # type: ignore[method-assign]
        presence._announce = lambda _db: False  # type: ignore[method-assign]
        self.assertEqual(presence.claim(db), "")
        self.assertGreater(remember_since(db), 0)

    def test_the_message_names_the_other_computer(self):
        self.assertIn("FRONT-DESK", held_message("FRONT-DESK"))
        self.assertIn("TraKoRi-Connect", held_message("FRONT-DESK"))
        self.assertIn("another computer", held_message("  "))

    def test_the_host_id_and_start_time_stay_put(self):
        db = _Mem()
        self.assertEqual(host_since(db), 0)
        first = host_id(db)
        self.assertEqual(host_id(db), first)
        started = remember_since(db)
        self.assertGreater(started, 0)
        self.assertEqual(remember_since(db), started)
        self.assertEqual(host_since(db), started)

    def test_a_bad_start_time_counts_as_never_hosted(self):
        db = _Mem()
        db.set_setting("office_host_since", "soon")
        self.assertEqual(host_since(db), 0)

    def test_the_announcement_name_is_a_valid_service(self):
        from zeroconf import ServiceInfo

        from trakori.officepeer import SERVICE, _instance
        name = _instance("Front Desk", "abcdef1234567890")
        info = ServiceInfo(
            SERVICE,
            name,
            addresses=[b"\xc0\xa8\x01\x14"],
            port=8080,
            properties={b"id": b"abcdef1234567890", b"name": b"Front Desk", b"since": b"1.000"},
            server="Front-Desk.local.",
            host_ttl=30,
        )
        self.assertTrue(name.endswith(SERVICE))
        self.assertEqual(info.properties[b"name"], b"Front Desk")


if __name__ == "__main__":
    unittest.main()
