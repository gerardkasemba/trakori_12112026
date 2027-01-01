"""Fast unit tests with no network or CUPS needed:  python3 tests/test_units.py"""
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from printhub import drivers, ipp, snmp, testpage  # noqa: E402
from printhub.cups import device_uri, friendly_error, parse_models, queue_name_for, search_models  # noqa: E402
from printhub.discovery import Device  # noqa: E402
from printhub.hub import model_key, reason_text, suggest_name  # noqa: E402
from printhub.netinfo import hosts_for_subnets  # noqa: E402
from printhub.web import windows_setup_script  # noqa: E402


class IPPTests(unittest.TestCase):
    def test_request_roundtrip(self):
        req = ipp.build_request(ipp.OP_GET_PRINTER_ATTRIBUTES, "ipp://10.0.0.5/ipp/print",
                                [(ipp.VT_KEYWORD, "requested-attributes", ["printer-uuid", "marker-levels"])],
                                request_id=7)
        self.assertEqual(req[:8], struct.pack(">BBHI", 2, 0, 0x000B, 7))
        resp = ipp.parse_response(req)  # same wire format; parse it back
        op = resp.group("operation")
        self.assertEqual(op["printer-uri"], "ipp://10.0.0.5/ipp/print")
        self.assertEqual(op["requested-attributes"], ["printer-uuid", "marker-levels"])

    def test_response_types_and_collections(self):
        body = bytearray(struct.pack(">BBHI", 2, 0, 0, 1)) + bytes([ipp.TAG_PRINTER])
        body += ipp.encode_attr(ipp.VT_ENUM, "printer-state", 4)
        body += ipp.encode_attr(ipp.VT_INTEGER, "marker-levels", [10, -1])
        body += ipp.encode_attr(ipp.VT_BOOLEAN, "color-supported", True)
        body += ipp.encode_attr(ipp.VT_URI, "printer-uuid", "urn:uuid:ABC-123")
        # media-col-default = { media-size-name: "na_letter" }
        body += ipp.encode_attr(ipp.VT_BEG_COLLECTION, "media-col-default", b"")
        body += ipp.encode_attr(ipp.VT_MEMBER_NAME, "", "media-size-name")
        body += ipp.encode_attr(ipp.VT_KEYWORD, "", "na_letter")
        body += ipp.encode_attr(ipp.VT_END_COLLECTION, "", b"")
        body += bytes([ipp.TAG_END])
        a = ipp.parse_response(bytes(body)).group("printer")
        self.assertEqual(a["printer-state"], 4)
        self.assertEqual(a["marker-levels"], [10, -1])
        self.assertIs(a["color-supported"], True)
        self.assertEqual(a["media-col-default"], {"media-size-name": "na_letter"})
        from trakori.ipp_gateway import Gateway
        gateway = Gateway(Path("."), lambda share: None)
        described = ipp.parse_response(gateway._attributes(3, {
            "shared_name": "Front", "brand": "Ricoh", "model": "IM C7010",
        })).group("printer")
        self.assertEqual(described["printer-is-accepting-jobs"], False)
        self.assertEqual(ipp.uuid_of(a), "abc-123")
        self.assertEqual(ipp.state_summary(a)["state"], "processing")
        self.assertEqual(ipp.page_count({"printer-impressions-completed": 1200}), 1200)
        self.assertIsNone(ipp.page_count({"printer-impressions-completed": -1}))

    def test_driverless_and_supplies(self):
        self.assertTrue(ipp.is_driverless({"ipp-versions-supported": ["2.0"],
                                           "document-format-supported": ["image/pwg-raster"]}))
        self.assertFalse(ipp.is_driverless({"ipp-versions-supported": ["1.1"],
                                            "document-format-supported": ["application/postscript"]}))
        s = ipp.supplies({"marker-names": ["Black", "Cyan"], "marker-levels": [50, -2]})
        self.assertEqual([x["level"] for x in s], [50, None])

    def test_truncated_response_raises(self):
        with self.assertRaises(ipp.IPPError):
            ipp.parse_response(struct.pack(">BBHI", 2, 0, 0, 1) + bytes([ipp.TAG_PRINTER, 0x21, 0, 5]))


class SNMPTests(unittest.TestCase):
    def test_oid_roundtrip(self):
        for oid in ["1.3.6.1.2.1.1.1.0", "1.3.6.1.2.1.43.5.1.1.17.1", "1.3.6.1.4.1.1347.43.5.1.1.28.1"]:
            enc = snmp._oid(oid)
            self.assertEqual(snmp._decode_oid(enc[2:]), oid)

    def test_parse_get_response(self):
        vb = snmp._tlv(0x30, snmp._oid(snmp.OIDS["serial"]) + snmp._tlv(0x04, b"VXL1234567\x00"))
        pdu = snmp._tlv(0xA2, snmp._int(5) + snmp._int(0) + snmp._int(0) + snmp._tlv(0x30, vb))
        msg = snmp._tlv(0x30, snmp._int(1) + snmp._tlv(0x04, b"public") + pdu)
        self.assertEqual(snmp.parse_response(msg)[snmp.OIDS["serial"]], "VXL1234567")


class HubLogicTests(unittest.TestCase):
    def test_queue_names(self):
        self.assertEqual(queue_name_for("Main Copier", set()), "Main_Copier")
        self.assertEqual(queue_name_for("Main Copier", {"main_copier"}), "Main_Copier_2")
        self.assertEqual(queue_name_for("Café / #2", set()), "Caf_2")
        self.assertEqual(queue_name_for("   ", set()), "Printer")

    def test_device_identity_priority(self):
        d = Device(host="10.0.0.9", uuid="aaa", serial="S1", mac="m1")
        self.assertTrue(d.matches("AAA", None, None))
        self.assertFalse(d.matches("bbb", "S1", "m1"))   # uuid disagrees: different device
        self.assertTrue(Device(host="x", serial="S1").matches(None, "s1", None))
        self.assertFalse(Device(host="x").matches(None, None, None))

    def test_uris(self):
        self.assertEqual(device_uri("ipp", "10.0.0.5", 631, "ipp/print"), "ipp://10.0.0.5/ipp/print")
        self.assertEqual(device_uri("ipps", "10.0.0.5", 443, "ipp/print"), "ipps://10.0.0.5:443/ipp/print")
        self.assertEqual(device_uri("socket", "10.0.0.5", 9100), "socket://10.0.0.5:9100")

    def test_messages(self):
        self.assertEqual(reason_text("media-jam-error"), "Paper jam")
        self.assertEqual(reason_text("toner-low-warning"), "Toner low")
        self.assertEqual(reason_text("some-vendor-thing"), "Some vendor thing")
        self.assertIn("Generic PostScript", friendly_error("lpadmin: Unable to create PPD: x", "everywhere"))
        self.assertEqual(suggest_name("KYOCERA TASKalfa 3554ci"), "Kyocera Printer")

    def test_windows_script(self):
        bat = windows_setup_script(
            [{"name": 'Main "Copier"', "queue": "Main_Copier"},
             {"name": "Warehouse", "queue": "Warehouse", "client_mode": "full", "listen_port": 9101,
              "windows_driver": "Kyocera KX"}],
            "printhub.local")
        self.assertIn("Add-Printer -IppURL", bat)
        self.assertIn("$Hub = 'printhub.local'", bat)
        self.assertIn('http://${Hub}:631/printers/$Queue', bat)
        self.assertIn("TrakoRi-Printers.json", bat)
        self.assertIn("schtasks.exe", bat)
        self.assertIn("Microsoft IPP Class Driver", bat)
        self.assertIn("Already added:", bat)
        self.assertNotIn("Add-Simple 'Main", bat)
        self.assertNotIn("PrintUIEntry", bat)
        self.assertIn("# TrakoRi-Script-Begin", bat)
        self.assertIn("$PackageName = ''", bat)
        self.assertIn("ProgramData", bat)
        self.assertIn("Add-PrinterDriver", bat)
        self.assertIn("TrakoRi-DriverPackage", bat)
        self.assertIn("X-TrakoRi-Token", bat)
        self.assertIn("pnputil.exe", bat)
        self.assertTrue(bat.endswith("\r\n"))
        packaged = windows_setup_script(
            [{"name": "Warehouse", "queue": "Warehouse", "client_mode": "full", "listen_port": 9101,
              "windows_driver": "Kyocera KX"}],
            "printhub.local", "KXDRIVER.exe")
        self.assertIn("$PackageName = 'KXDRIVER.exe'", packaged)
        self.assertIn("/computers/TrakoRi-WindowsDriver", packaged)

    def test_windows_add_device_name(self):
        from printhub.announce import ipp_service
        info = ipp_service("Main Office", "Main_Office", "192.168.1.20", "trakori")
        self.assertEqual(info.name, "Main Office._ipp._tcp.local.")
        self.assertEqual(info.port, 631)
        props = {k.decode(): v.decode() for k, v in info.properties.items()}
        self.assertEqual(props["rp"], "printers/Main_Office")
        self.assertEqual(props["ty"], "Main Office")
        self.assertIn("application/pdf", props["pdl"])

    def test_subnets_and_model_key(self):
        self.assertEqual(hosts_for_subnets(""), [])
        self.assertEqual(len(hosts_for_subnets("10.1.1.0/30")), 2)
        with self.assertRaises(ValueError):
            hosts_for_subnets("10.0.0.0/8")
        with self.assertRaises(ValueError):
            hosts_for_subnets("not-a-network")
        self.assertEqual(model_key("KYOCERA TASKalfa 3554ci"), "kyocera 3554ci")

    def test_testpage_is_pdf(self):
        pdf = testpage.build("Main (Copier)", "Kyocera", "ipp://x", "printhub", "Driverless")
        self.assertTrue(pdf.startswith(b"%PDF-1.4") and pdf.rstrip().endswith(b"%%EOF"))
        self.assertIn(b"Main \\(Copier\\)", pdf)


PPD = (b'*PPD-Adobe: "4.3"\r\n*Manufacturer: "Kyocera"\r\n*ModelName: "Kyocera TASKalfa MZ5001ci"\r\n'
       b'*NickName: "Kyocera TASKalfa MZ5001ci (KPDL)"\r\n'
       b'*cupsFilter: "application/vnd.cups-postscript 0 kyofilter_pre_H"\r\n')


def _tar(files: dict, mode: str = "w:gz") -> bytes:
    import io, tarfile
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode=mode) as tf:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def _ar(files: dict) -> bytes:
    out = b"!<arch>\n"
    for name, data in files.items():
        out += f"{name + '/':<16}{0:<12}{0:<6}{0:<6}{'100644':<8}{len(data):<10}`\n".encode() + data
        if len(data) % 2:
            out += b"\n"
    return out


class DriverTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        drivers.cleanup(self.tmp)

    def test_parse_ppd_and_missing_filter(self):
        info = drivers.parse_ppd(PPD)
        self.assertEqual(info.nickname, "Kyocera TASKalfa MZ5001ci (KPDL)")
        self.assertEqual(info.manufacturer, "Kyocera")
        self.assertEqual(info.missing_filters, ["kyofilter_pre_H"])
        self.assertEqual(drivers.parse_ppd(PPD.replace(b"kyofilter_pre_H", b"-")).missing_filters, [])

    def test_nested_zip_tar_deb_gz(self):
        import gzip, io, zipfile
        data_tar = _tar({"./usr/share/ppd/kyocera/mz.ppd.gz": gzip.compress(PPD),
                         "./usr/share/ppd/kyocera/other.ppd": PPD.replace(b"MZ5001ci", b"MZ4001ci")}, "w:xz")
        deb = _ar({"debian-binary": b"2.0\n", "control.tar.xz": _tar({}, "w:xz"), "data.tar.xz": data_tar})
        tgz = _tar({"Debian/arm64/kyodialog.deb": deb, "README": b"x"})
        zbuf = io.BytesIO()
        with zipfile.ZipFile(zbuf, "w") as z:
            z.writestr("LinuxPackages.tar.gz", tgz)
            z.writestr("setup.exe", b"MZ\x90\x00")  # Windows junk is ignored
        src = self.tmp / "Kyocera.zip"
        src.write_bytes(zbuf.getvalue())
        found = drivers.extract_ppds(src, self.tmp / "out")
        self.assertEqual(sorted(f.display for f in found),
                         ["Kyocera TASKalfa MZ4001ci (KPDL)", "Kyocera TASKalfa MZ5001ci (KPDL)"])
        self.assertTrue(all(Path(f.path).parent == self.tmp / "out" for f in found))

    def test_path_traversal_is_ignored(self):
        import io, zipfile
        zbuf = io.BytesIO()
        with zipfile.ZipFile(zbuf, "w") as z:
            z.writestr("../../etc/evil.ppd", PPD)
            z.writestr("/abs/evil.ppd", PPD)
        src = self.tmp / "evil.zip"
        src.write_bytes(zbuf.getvalue())
        self.assertEqual(drivers.extract_ppds(src, self.tmp / "out"), [])
        self.assertFalse((self.tmp.parent / "etc" / "evil.ppd").exists())

    def test_windows_packages_keep_their_file_types(self):
        import io, zipfile
        from printhub import winpackages
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("Driver/CNP60MA.INF", b"[Version]\n")
            z.writestr("Driver/CNP60MA.CAT", b"cat")
            z.writestr("Driver/CNP6UI.DLL", b"MZ")
        src = self.tmp / "canon.zip"
        src.write_bytes(buf.getvalue())
        info = winpackages.inspect_file(src)
        self.assertEqual(info["id"], "canon-ufr")
        self.assertEqual(info["files"], ["CNP60MA.INF", "CNP60MA.CAT", "CNP6UI.DLL"])
        self.assertIn("job accounting", info["features"])
        kx = io.BytesIO()
        with zipfile.ZipFile(kx, "w") as z:
            z.writestr("KXDRIVER/OEMSETUP.INF", b"[Version]\n")
            z.writestr("KXDRIVER/kxdriver.dll", b"MZ\x90\x00")
        src = self.tmp / "KXDRIVER.zip"
        src.write_bytes(kx.getvalue())
        self.assertEqual(winpackages.inspect_file(src)["brand"], "Kyocera")

    def test_duplicates_collapse(self):
        src = self.tmp / "two.tar.gz"
        src.write_bytes(_tar({"a/x.ppd": PPD, "b/y.ppd": PPD}))
        self.assertEqual(len(drivers.extract_ppds(src, self.tmp / "out")), 1)

    def test_best_match_needs_model_number(self):
        lib = [{"id": 1, "name": "Kyocera TASKalfa MZ5001ci (KPDL)"}, {"id": 2, "name": "Kyocera TASKalfa MZ4001ci"}]
        self.assertEqual(drivers.best_match("Kyocera TASKalfa MZ4001ci", lib)["id"], 2)
        self.assertIsNone(drivers.best_match("Kyocera Printer", lib))  # brand alone is only a guess

    def test_models_dedupe_and_search(self):
        out = ("openprinting-ppds:0/ppd/openprinting/Ricoh/de/R.ppd Ricoh IM C4500 PS\n"
               "openprinting-ppds:0/ppd/openprinting/Ricoh/en/R.ppd Ricoh IM C4500 PS\n"
               "openprinting-ppds:0/ppd/openprinting/Ricoh/PDF/R.ppd Ricoh IM C4500 PDF\n"
               "everywhere IPP Everywhere\n")
        models = parse_models(out)
        self.assertEqual(len(models), 2)
        self.assertIn("/en/", next(m for m in models if m["name"].endswith("PS"))["ref"])
        self.assertEqual(search_models(models, "c4500")[0]["name"], "Ricoh IM C4500 PS")  # PS first
        self.assertEqual(device_uri("lpd", "10.0.0.5", 515, lpd_queue="print"), "lpd://10.0.0.5/print")


class HubBehaviorTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        from printhub.config import Config
        from printhub.hub import Hub
        self.tmp = Path(tempfile.mkdtemp())
        self.hub = Hub(Config(data_dir=self.tmp, simulate=True, no_sweep=True, tls=False, extra_targets=[]))

    def tearDown(self):
        self.hub.ingress.stop()
        self.hub.db.close()
        drivers.cleanup(self.tmp)

    def _queue(self, name, queue, host="10.0.0.9", **fields):
        self.hub.cups.create_queue(queue, name, "", f"socket://{host}:9100", "generic-ps", None)
        base = dict(name=name, queue=queue, host=host, port=9100, protocol="socket", online=1, status_json="{}")
        base.update(fields)
        return self.hub.db.add_printer(**base)

    def test_windows_package_is_used_for_that_brand(self):
        import io
        import re
        import zipfile
        from werkzeug.security import generate_password_hash
        from printhub.web import create_app
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as archive:
            archive.writestr("x2UNIVX.inf", b"[Version]\n")
            archive.writestr("x2UNIVX.cat", b"cat")
            archive.writestr("x2UI.dll", b"MZ")
        ids = self.hub.import_driver_file("XeroxGlobal.zip", buf.getvalue())
        saved = self.hub.db.driver(ids[0])
        self.assertEqual(saved["kind"], "windows")
        self.assertIn("booklet fold", saved["detail"]["features"])
        _conn, drv, meta = self.hub.for_computers({
            "raw_ports": [9100], "make_model": "Xerox AltaLink C8155", "ipp_port": 631,
        })
        self.assertEqual(drv["driver"], "windows")
        self.assertIn("Xerox Global Print Driver", drv["driver_name"])
        self.assertEqual(meta["windows_driver"], drv["driver_name"])
        _conn, other, _meta = self.hub.for_computers({
            "raw_ports": [], "make_model": "HP LaserJet", "ipp_port": 631, "driverless": True, "protocol": "ipp",
        })
        self.assertEqual(other["driver"], "everywhere")
        self.hub.db.set_setting("password_hash", generate_password_hash("test-pass-123"))
        self.hub.db.set_setting("recovery_hash", generate_password_hash("recovery-code"))
        client = create_app(self.hub).test_client()
        with client.session_transaction() as sess:
            sess["auth"] = True
        html = client.get("/drivers").get_data(as_text=True)
        self.assertIn("Canon UFR II / PCL6 Driver Package", html)
        self.assertIn("mxdwdrv.dll", html)
        self.assertIn("r4600.inf", html)
        self.assertIn("KOBJ...INF", html)
        self.assertRegex(html, re.escape("x2UNIVX.inf"))
        self.assertIn("Xerox Global Print Driver", html)

    def test_new_printer_is_ready_for_computers(self):
        conn, drv, meta = self.hub.for_computers({"raw_ports": [9100], "make_model": "Kyocera", "ipp_port": 631})
        self.assertEqual(conn["protocol"], "socket")
        self.assertEqual(conn["port"], 9100)
        self.assertEqual(drv["driver"], "generic-ps")
        self.assertEqual(meta["client_mode"], "simple")
        self.assertIsNone(meta["listen_port"])
        conn, drv, meta = self.hub.for_computers({
            "raw_ports": [], "make_model": "HP Laser", "ipp_port": 631, "driverless": True, "protocol": "ipp",
        })
        self.assertEqual(conn["protocol"], "ipp")
        self.assertEqual(drv["driver"], "everywhere")
        self.assertEqual(meta["client_mode"], "simple")
        conn, drv, meta = self.hub.for_computers({"raw_ports": [515], "make_model": "Canon"})
        self.assertEqual(conn["protocol"], "lpd")
        self.assertEqual(drv["driver"], "generic-ps")
        self.assertEqual(meta["client_mode"], "simple")

    def test_settings_page_offers_updates(self):
        import io
        import re
        from werkzeug.security import generate_password_hash
        from printhub.web import create_app
        self.hub.db.set_setting("password_hash", generate_password_hash("test-pass-123"))
        self.hub.db.set_setting("recovery_hash", generate_password_hash("recovery-code"))
        client = create_app(self.hub).test_client()
        with client.session_transaction() as sess:
            sess["auth"] = True
        html = client.get("/settings").get_data(as_text=True)
        self.assertIn("Software updates", html)
        self.assertIn("Pi updates", html)
        self.assertIn("Check for TrakoRi updates", html)
        token = re.search(r'name="csrf" value="([^"]+)"', html).group(1)
        checked = client.post("/settings", data={"csrf": token, "form": "update_check"}, follow_redirects=True)
        self.assertIn("Add an update address", checked.get_data(as_text=True))
        pi = client.post("/settings", data={"csrf": token, "form": "system_check"}, follow_redirects=True)
        self.assertIn("Pi updates run on the hub", pi.get_data(as_text=True))
        blob = _tar_gz({"install.sh": b"#!/bin/bash\n"})
        uploaded = client.post("/settings", data={
            "csrf": token, "form": "update_upload",
            "package": (io.BytesIO(blob), "TrakoRi.tar.gz"),
        }, content_type="multipart/form-data", follow_redirects=True)
        self.assertIn("The update is saved", uploaded.get_data(as_text=True))
        self.assertTrue((self.tmp / "updates" / "software.request").is_file())
        self.assertTrue((self.tmp / "updates" / "package.tar.gz").is_file())

    def test_first_computer_saves_the_driver_for_the_rest(self):
        import io
        import json
        import re
        import zipfile
        from werkzeug.security import generate_password_hash
        from printhub.web import create_app
        from printhub.windriver import inspect_driver_zip
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as archive:
            archive.writestr("manifest.json", json.dumps({"name": "Kyocera KX", "inf": "kyocera.inf"}))
            archive.writestr("kyocera.inf", "[Version]\n")
        blob = buf.getvalue()
        self.assertEqual(inspect_driver_zip(blob)["name"], "Kyocera KX")
        slipped = io.BytesIO()
        with zipfile.ZipFile(slipped, "w") as archive:
            archive.writestr("../manifest.json", "{}")
        with self.assertRaises(ValueError):
            inspect_driver_zip(slipped.getvalue())
        self.hub.db.set_setting("password_hash", generate_password_hash("test-pass-123"))
        self.hub.db.set_setting("recovery_hash", generate_password_hash("recovery-code"))
        app = create_app(self.hub)
        anon = app.test_client()
        self.assertEqual(anon.post("/computers/TrakoRi-DriverPackage", data=blob).status_code, 403)
        self._queue("Main", "Main_Copier", client_mode="full", listen_port=9101)
        dealer = app.test_client()
        with dealer.session_transaction() as sess:
            sess["auth"] = True
        bat = dealer.get("/computers/TrakoRi-Setup.bat").get_data(as_text=True)
        token = re.search(r"\$DriverToken = '([^']*)'", bat).group(1)
        self.assertTrue(token)
        page = dealer.get("/computers").get_data(as_text=True)
        self.assertIn("Windows", page)
        self.assertIn("Add device", page)
        self.assertIn("AirPrint", page)
        uploaded = anon.post("/computers/TrakoRi-DriverPackage", data=blob, headers={
            "Content-Type": "application/octet-stream", "X-TrakoRi-Token": token})
        self.assertEqual(uploaded.status_code, 200, uploaded.get_data(as_text=True))
        listing = anon.get("/computers/TrakoRi-Printers.json").get_json()
        self.assertTrue(listing["driverPackage"])
        self.assertEqual(listing["driverName"], "Kyocera KX")
        saved = anon.get("/computers/TrakoRi-DriverPackage")
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(inspect_driver_zip(saved.data)["inf"], "kyocera.inf")

    def test_sign_in_stays_and_sign_out_is_in_the_nav(self):
        from datetime import datetime, timezone
        from email.utils import parsedate_to_datetime
        from werkzeug.security import generate_password_hash
        from printhub.web import create_app
        self.hub.db.set_setting("password_hash", generate_password_hash("test-pass-123"))
        self.hub.db.set_setting("recovery_hash", generate_password_hash("recovery-code"))
        client = create_app(self.hub).test_client()
        signed_in = client.post("/login", data={"password": "test-pass-123"})
        cookie = signed_in.headers.get("Set-Cookie", "")
        self.assertIn("Expires=", cookie)
        self.assertNotIn("Secure", cookie)
        expires = parsedate_to_datetime(cookie.split("Expires=", 1)[1].split(";", 1)[0])
        self.assertGreater((expires - datetime.now(timezone.utc)).days, 20)
        page = client.get("/").get_data(as_text=True)
        self.assertIn("Sign out", page)
        self.assertIn('class="signout"', page)
        self.assertIn("/computers", page)
        again = client.get("/settings")
        self.assertEqual(again.status_code, 200)
        self.assertIn("Sign out", again.get_data(as_text=True))

    def test_recovery_password_resets_a_forgotten_technician_password(self):
        import re
        from printhub.web import create_app
        client = create_app(self.hub).test_client()
        shown = client.post("/welcome", data={"password": "first-pass", "confirm": "first-pass"},
                            follow_redirects=True)
        html = shown.get_data(as_text=True)
        self.assertIn("Write down this recovery password", html)
        code = re.search(r"[A-Z2-9]{4}(?:-[A-Z2-9]{4}){3}", html).group(0)
        self.assertTrue(self.hub.db.get_setting("recovery_hash"))
        client.post("/logout", data={"csrf": re.search(r'name="csrf" value="([^"]+)"', html).group(1)})
        wrong = client.post("/login/recover", data={
            "recovery": "AAAA-AAAA-AAAA-AAAA", "password": "second-pass", "confirm": "second-pass",
        }, follow_redirects=True)
        self.assertIn("That recovery password", wrong.get_data(as_text=True))
        reset = client.post("/login/recover", data={
            "recovery": code, "password": "second-pass", "confirm": "second-pass",
        }, follow_redirects=True)
        self.assertIn("Sign out", reset.get_data(as_text=True))
        other = create_app(self.hub).test_client()
        old = other.post("/login", data={"password": "first-pass"}, follow_redirects=True)
        self.assertIn("That password", old.get_data(as_text=True))
        new = other.post("/login", data={"password": "second-pass"}, follow_redirects=True)
        self.assertIn("Sign out", new.get_data(as_text=True))

    def test_hub_without_a_recovery_password_asks_for_one(self):
        import re
        from werkzeug.security import generate_password_hash
        from printhub.web import create_app
        self.hub.db.set_setting("password_hash", generate_password_hash("test-pass-123"))
        client = create_app(self.hub).test_client()
        with client.session_transaction() as sess:
            sess["auth"] = True
        page = client.get("/", follow_redirects=True)
        html = page.get_data(as_text=True)
        self.assertIn("no recovery password", html)
        created = client.post("/welcome/recovery", data={
            "csrf": re.search(r'name="csrf" value="([^"]+)"', html).group(1),
        }, follow_redirects=True)
        shown = created.get_data(as_text=True)
        self.assertIn("Write down this recovery password", shown)
        self.assertRegex(shown, r"[A-Z2-9]{4}(?:-[A-Z2-9]{4}){3}")

    def test_queue_stays_enabled_while_the_copier_is_off(self):
        from printhub import discovery
        pid = self._queue("Main", "Main_Copier")
        self.hub.cups.state["queues"]["Main_Copier"]["enabled"] = False
        original = discovery.probe_known
        discovery.probe_known = lambda *a, **k: None
        try:
            self.hub.check(pid, allow_relocate=False)
        finally:
            discovery.probe_known = original
        self.assertTrue(self.hub.cups.state["queues"]["Main_Copier"]["enabled"])

    def test_disk_hold_and_release(self):
        from printhub import netinfo
        self._queue("Main", "Main_Copier")
        original = netinfo.health
        try:
            netinfo.health = lambda: {"disk_free_pct": 5}
            self.hub.guard_disk()
            self.assertFalse(self.hub.cups.state["queues"]["Main_Copier"]["accepting"])
            self.assertEqual(self.hub.db.get_setting("disk_hold"), "1")
            netinfo.health = lambda: {"disk_free_pct": 40}
            self.hub.guard_disk()
            self.assertTrue(self.hub.cups.state["queues"]["Main_Copier"]["accepting"])
            self.assertEqual(self.hub.db.get_setting("disk_hold"), "0")
        finally:
            netinfo.health = original

    def test_full_features_and_model_note(self):
        with self.assertRaises(ValueError):
            self.hub.client_settings("full", {"protocol": "ipp", "port": 631, "lpd_queue": None},
                                     self.hub.passthrough_driver(), make_model="Kyocera TASKalfa 3554ci")
        _conn, drv, meta = self.hub.client_settings(
            "full", {"protocol": "socket", "port": 9100, "lpd_queue": None}, {"driver": "everywhere"},
            make_model="Kyocera TASKalfa 3554ci", note="Stapling needs the Windows driver")
        self.assertEqual(drv["driver"], "raw")
        self.assertEqual(meta["listen_port"], 9101)
        self.hub.remember_model(meta)
        self.assertIn("Stapling", self.hub.db.model_note("kyocera 3554ci")["note"])

    def test_backup_roundtrip(self):
        self._queue("Main", "Main_Copier", make_model="Kyocera X")
        payload = self.hub.export_backup()
        self.hub.db.x("DELETE FROM printers")
        self.hub.cups.delete_queue("Main_Copier")
        self.assertEqual(self.hub.restore_backup(payload), 1)
        self.assertEqual(self.hub.db.printers()[0]["queue"], "Main_Copier")
        self.assertIn("Main_Copier", self.hub.cups.queues())

    def test_second_address_search_waits(self):
        from printhub import discovery
        self._queue("Main", "Main_Copier", uuid="abc-1", online=0)
        calls = []
        original = discovery.discover
        discovery.discover = lambda **_k: calls.append(1) or []
        try:
            self.assertEqual(self.hub.relocate_missing(), [])
            self.assertEqual(self.hub.relocate_missing(), [])
            self.hub.relocate_missing(force=True)
        finally:
            discovery.discover = original
        self.assertEqual(calls, [1, 1])


KYOCERA = """*PPD-Adobe: "4.3"
*Manufacturer: "Kyocera"
*ColorDevice: True
*NickName: "Kyocera TASKalfa 3551ci (KPDL)"
*OpenUI *PageSize/Page Size: PickOne
*DefaultPageSize: Letter
*PageSize Letter/Letter: ""
*PageSize A4/A4: ""
*PageSize Custom/8 x 13: ""
*CloseUI: *PageSize
*OpenUI *Duplex/Two-Sided: PickOne
*DefaultDuplex: None
*Duplex None/Off: ""
*Duplex DuplexNoTumble/Long Edge: ""
*Duplex DuplexTumble/Short Edge: ""
*CloseUI: *Duplex
*OpenUI *ColorModel/Color: PickOne
*DefaultColorModel: RGB
*ColorModel RGB/Color: ""
*ColorModel Gray/Black: ""
*CloseUI: *ColorModel
*OpenUI *KCStaple/Staple: PickOne
*DefaultKCStaple: None
*KCStaple None/None: ""
*KCStaple Left1/1 Staple Left: "<</Staple 1>>setpagedevice"
*KCStaple Top2/2 Staples Top: "<</Staple 2>>setpagedevice"
*CloseUI: *KCStaple
*OpenUI *KCPunch/Hole Punch: PickOne
*DefaultKCPunch: None
*KCPunch None/None: ""
*KCPunch 2Hole/2 Hole Left: "@PJL SET PUNCH=LEFT2"
*CloseUI: *KCPunch
*JCLOpenUI *KCPaperSource/Paper Source: PickOne
*DefaultKCPaperSource: Auto
*KCPaperSource Auto/Automatic: "@PJL SET PAPERSOURCE=AUTO"
*KCPaperSource PF1/Cassette 1: "@PJL SET PAPERSOURCE=TRAY1"
*JCLCloseUI: *KCPaperSource
*OpenUI *KCFold/Fold: PickOne
*DefaultKCFold: None
*KCFold None/None: ""
*KCFold Half/Half Fold: ""
*CloseUI: *KCFold
*OpenUI *KMAccount/Account ID: PickOne
*DefaultKMAccount: None
*KMAccount None/None: ""
*KMAccount On/On: ""
*CloseUI: *KMAccount
"""


class WindowsFeatureTests(unittest.TestCase):
    def test_vendor_options_become_windows_features(self):
        from printhub.features import inspect_ppd
        view = inspect_ppd(KYOCERA)
        shown = " ".join(view.shown)
        self.assertIn("Color and black and white", shown)
        self.assertIn("One-sided", shown)
        self.assertIn("Paper: Letter and A4", shown)
        self.assertIn("Trays: Automatic and Cassette 1", shown)
        self.assertIn("Staple: top left and two on the top", shown)
        self.assertIn("Hole punch: two holes on the left", shown)
        self.assertNotIn("Half", shown)
        self.assertTrue(any("KCStaple" in line and "1 Staple Left" in line for line in view.filled))
        self.assertTrue(any("KCPaperSource" in line for line in view.filled))
        self.assertTrue(any("Half Fold" in line for line in view.passed))
        self.assertTrue(any("Account ID" in line for line in view.withheld))
        self.assertIn('*cupsFinishingTemplate staple-top-left', view.ppd)
        self.assertIn('*cupsFinishingTemplate staple-dual-top', view.ppd)
        self.assertIn('*cupsFinishingTemplate punch-dual-left', view.ppd)
        self.assertIn('*JCLOpenUI *InputSlot/Paper tray: PickOne', view.ppd)
        self.assertIn('*InputSlot Tray1/Cassette 1: "@PJL SET PAPERSOURCE=TRAY1"', view.ppd)
        self.assertNotIn("*OpenUI *ColorModel/Color: PickOne\n*OrderDependency", view.ppd)
        again = inspect_ppd(view.ppd)
        self.assertEqual(again.shown, view.shown)
        self.assertEqual(again.ppd.count("TrakoRi-Windows-Begin"), 1)

    def test_existing_tray_is_left_alone(self):
        from printhub.features import inspect_ppd
        text = KYOCERA + '*OpenUI *InputSlot/Media Source: PickOne\n*InputSlot Tray1/Tray 1: ""\n*CloseUI: *InputSlot\n'
        view = inspect_ppd(text)
        self.assertIn("Trays: Tray 1", " ".join(view.shown))
        self.assertNotIn("*InputSlot Tray1/Cassette 1", view.ppd or "")

    def test_full_mode_uses_the_manufacturer_dialog(self):
        from printhub.features import report_for_printer
        row = report_for_printer({"name": "Back Room", "client_mode": "full", "driver": "raw",
                                  "make_model": "Kyocera TASKalfa 3551ci"})
        self.assertIn("manufacturer", row["note"])
        self.assertEqual(row["shown"], [])


def _tar_gz(members: dict[str, bytes]) -> bytes:
    import io
    import tarfile
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as archive:
        for name, payload in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(payload)
            archive.addfile(info, io.BytesIO(payload))
    return buf.getvalue()


class UpdateTests(unittest.TestCase):
    def test_version_order(self):
        import json
        from printhub.updates import is_newer, parse_manifest, parse_version
        self.assertEqual(parse_version("v0.2.0"), (0, 2, 0))
        self.assertTrue(is_newer("0.2.1", "0.2.0"))
        self.assertTrue(is_newer("0.10.0", "0.9.0"))
        self.assertFalse(is_newer("0.2.0", "0.2.0"))
        self.assertFalse(is_newer("0.1.9", "0.2.0"))
        sha = "ab" * 32
        with self.assertRaises(ValueError):
            parse_manifest(json.dumps({"version": "0.3.0", "url": "http://example.com/a.tar.gz", "sha256": sha}).encode())
        manifest = parse_manifest(json.dumps({
            "version": "0.3.0", "url": "https://example.com/a.tar.gz", "sha256": sha, "notes": "Connector",
        }).encode())
        self.assertEqual(manifest["notes"], "Connector")

    def test_package_must_be_the_installer(self):
        from printhub.updates import package_has_installer
        self.assertTrue(package_has_installer(_tar_gz({"install.sh": b"#!/bin/bash\n"})))
        self.assertTrue(package_has_installer(_tar_gz({"trakori/install.sh": b"#!/bin/bash\n"})))
        with self.assertRaises(ValueError):
            package_has_installer(_tar_gz({"../install.sh": b"#!/bin/bash\n"}))
        with self.assertRaises(ValueError):
            package_has_installer(_tar_gz({"readme.txt": b"hello"}))


class MonitorReadingTests(unittest.TestCase):
    def test_meters_alerts_paper_and_forecast(self):
        from trakori.monitor import (
            alerts_from, build, codes_from, forecast, meters_from, paper_from, security_lines, uptime_from,
        )
        raw = {
            "life.1": 12000,
            "error_state": bytes([0x04]),
            "alert_text.1": "SC542",
            "alert_sev.1": 3,
            "in_name.1": "Tray 2",
            "in_level.1": 0,
            "in_max.1": 500,
            "in_name.2": "Tray 1",
            "in_level.2": -3,
            "sys_descr": "Kyocera TASKalfa 2.1.8",
            "uptime": 36 * 60 * 60 * 100,
        }
        self.assertEqual(meters_from(raw)[0], {"label": "Total", "pages": 12000})
        self.assertIn("Paper jam", [row["text"] for row in alerts_from(raw)])
        self.assertEqual(codes_from(raw), ["SC542"])
        paper = paper_from(raw)
        self.assertEqual(paper[0]["label"], "Empty")
        self.assertEqual(paper[1]["label"], "Some paper")
        view = build(raw, {"ticks": 90 * 60 * 60 * 100, "restarts": 0, "history": []}, 1_700_000_000)
        self.assertTrue(view["restarted"])
        self.assertEqual(view["restarts"], 1)
        self.assertEqual(view["firmware"], "2.1.8")
        later = forecast(
            [{"ts": 1_700_000_000 - 2 * 86400, "toner": {"black_toner": 40}}],
            {"black_toner": 20},
            1_700_000_000,
        )
        self.assertEqual(later[0]["days"], "about 2 days")
        self.assertIn("SNMP still answers to public.", security_lines("public", False, {}, "", True))
        self.assertNotIn("SNMP still answers to public.", security_lines("public", False, {}, "", False))
        self.assertIn("Telnet is open.", security_lines("office", False, {"telnet": True, "https": True}, "ok"))
        dropped = uptime_from(100, 5000, 2)
        self.assertTrue(dropped["restarted"])

    def test_sensor_status_splits_working_and_not_working(self):
        from trakori.monitor import sensors_from
        rows = { (row["kind"], row["name"]): row for row in sensors_from({
            "cover_name.1": "Front door",
            "cover_status.1": 4,
            "cover_name.2": "Right door",
            "cover_status.2": 3,
            "in_name.1": "Tray 2",
            "in_status.1": 0,
            "in_name.2": "Tray 1",
            "in_status.2": 19,
            "out_name.1": "Finisher",
            "out_status.1": 8,
            "marker_status.1": 4,
            "path_name.1": "Duplex path",
            "path_status.1": 32,
        }) }
        self.assertEqual(rows[("Cover", "Front door")]["group"], "ok")
        self.assertEqual(rows[("Cover", "Front door")]["detail"], "Closed")
        self.assertEqual(rows[("Cover", "Right door")]["group"], "bad")
        self.assertEqual(rows[("Tray", "Tray 2")]["detail"], "Idle")
        self.assertEqual(rows[("Tray", "Tray 1")]["group"], "bad")
        self.assertIn("Broken", rows[("Tray", "Tray 1")]["detail"])
        self.assertEqual(rows[("Output", "Finisher")]["group"], "attention")
        self.assertEqual(rows[("Print engine", "Print engine")]["detail"], "Printing")
        self.assertEqual(rows[("Paper path", "Duplex path")]["group"], "bad")
        self.assertEqual(sensors_from({"in_name.1": "Tray 1"}), [])

    def test_a_second_counter_is_not_called_color(self):
        from trakori.monitor import meters_from, split_pages
        rows = meters_from({"life.1": 10, "life.2": 4})
        self.assertEqual([row["label"] for row in rows], ["Total", "Counter 2"])
        self.assertEqual(split_pages(rows), (None, None))

    def test_named_colorant_splits_black_and_color(self):
        from trakori.monitor import meters_from, split_pages
        rows = meters_from({"life.1": 1000, "colorant.1": "black", "life.2": 250, "colorant.2": "color"})
        self.assertEqual([row["label"] for row in rows], ["Black", "Color"])
        self.assertEqual(split_pages([{"label": "Total", "pages": 1000}, *rows]), (1000, 250))

    def test_one_counter_is_the_total_even_when_a_toner_color_is_named(self):
        from trakori.monitor import meters_from, paper_from, supply_rows_from
        rows = meters_from({"life.1": 103, "colorant.1": "cyan"})
        self.assertEqual(rows, [{"label": "Total", "pages": 103}])
        paper = paper_from({"in_desc.1": "MP Tray", "in_level.1": 0, "in_max.1": 150})
        self.assertEqual(paper[0]["name"], "MP Tray")
        self.assertEqual(paper[0]["label"], "Empty")
        toner = supply_rows_from({
            "supply_name.1": "TK-8467C", "supply_level.1": 19600, "supply_max.1": 20000,
            "supply_name.2": "Waste Toner Box", "supply_level.2": -3, "supply_max.2": -2,
        })
        self.assertEqual(toner[0]["label"], "Cyan")
        self.assertEqual(toner[0]["percent"], 98)
        self.assertEqual(toner[1]["note"], "Some left")
        self.assertIsNone(toner[1]["percent"])


class PredictionTests(unittest.TestCase):
    def _ts(self, day):
        import time
        return time.mktime((day.year, day.month, day.day, 12, 0, 0, 0, 0, -1))

    def test_the_example_copier_uses_working_days_and_ranges(self):
        from datetime import date
        from trakori.predict import assess, is_working_day, shift_working_days
        today = date(2026, 12, 10)
        start = shift_working_days(today, 10)
        self.assertFalse(is_working_day(date(2026, 7, 3)))
        self.assertFalse(is_working_day(date(2026, 11, 26)))
        samples = [{
            "ts": self._ts(start),
            "toner": {"black_toner": 42, "fuser": 20, "_pages": 410000 - 6000},
        }]
        view = assess(
            samples,
            {"black_toner": 22, "fuser": 15},
            [{"label": "Total", "pages": 410000}],
            {"lifetime_pages": 500000, "monthly_pages": 8000, "fuser": 200000},
            "2022-12-10",
            "2027-06-01",
            self._ts(today),
        )
        toner = view["toner"][0]["text"]
        self.assertIn("22%", toner)
        self.assertIn("9–13 working days", toner)
        self.assertNotIn("Ship it soon", toner)
        self.assertNotIn("2026", toner)
        fuser = view["parts"][0]["text"]
        self.assertIn("30,000 pages left", fuser)
        self.assertIn("42–58 working days", fuser)
        self.assertNotIn("next visit", fuser)
        self.assertIn("82% of its rated life", view["life"]["text"])
        self.assertIn("4 years old", view["life"]["text"])
        self.assertIn("replacement conversation", view["life"]["text"])
        self.assertIn("overworking", view["size"]["text"])
        self.assertIn("lease ends", view["lease"]["text"].lower())
        short = assess(
            [{"ts": self._ts(today), "toner": {"black_toner": 22, "_pages": 1000}}],
            {"black_toner": 22},
            [{"label": "Total", "pages": 1000}],
            {},
            "",
            "",
            self._ts(today),
        )
        self.assertIn("two weeks", short["toner"][0]["text"])
        self.assertIn("No lease end date yet.", short["lease"]["text"])
        urgent = assess(
            [{"ts": self._ts(start), "toner": {"black_toner": 40, "_pages": 1000}}],
            {"black_toner": 10},
            [{"label": "Total", "pages": 1000}],
            {},
            "",
            "",
            self._ts(today),
        )
        self.assertIn("Ship it soon", urgent["toner"][0]["text"])


class AgentBackgroundTests(unittest.TestCase):
    def test_the_installed_agent_stays_in_the_tray(self):
        from trakori.__main__ import launch_kind
        self.assertEqual(launch_kind(["TraKoRiEngine.exe", "--service"], frozen=True), "service")
        self.assertEqual(launch_kind(["TraKoRiEngine.exe", "--tray"], frozen=True), "tray")
        self.assertEqual(launch_kind(["TraKoRiEngine.exe"], frozen=True), "open")
        self.assertEqual(launch_kind(["python", "-m", "trakori"], frozen=False), "server")
        self.assertEqual(launch_kind(["python", "-m", "trakori", "--window"], frozen=False), "window")

    def test_closing_the_agent_hides_it_and_a_click_opens_it(self):
        import tkinter as tk
        from trakori.window import _remove_tray, agent_window, claim_agent

        self.assertTrue(claim_agent("Local\\TraKoRiAgentUnit"))
        self.assertFalse(claim_agent("Local\\TraKoRiAgentUnit"))
        from trakori.window import _local_page, _status_line
        self.assertEqual(_local_page("http://192.168.1.20:8080"), "http://127.0.0.1:8080")
        self.assertEqual(
            _status_line({"stay_awake": True, "spooler_running": True, "monitored_printers_count": 2}),
            "Stays awake. The print spooler is running. 2 copiers.",
        )
        self.assertEqual(_status_line(None), "TraKoRi is not answering on this PC yet.")
        root = agent_window("http://192.168.1.20:8080", tray=True, start_hidden=True, run=False)
        try:
            self.assertIsInstance(root, tk.Tk)
            self.assertEqual(root.state(), "withdrawn")
            labels = [child.cget("text") for child in root.winfo_children() if isinstance(child, tk.Label)]
            values = []
            for child in root.winfo_children():
                if isinstance(child, tk.Label):
                    name = str(child.cget("textvariable") or "")
                    if name:
                        values.append(root.getvar(name))
            self.assertIn("http://127.0.0.1:8080", values)
            self.assertNotIn("http://192.168.1.20:8080", values)
            self.assertIn("Closing this window leaves TraKoRi in the hidden icons. It does not stop printing.", labels)
            buttons = [child.cget("text") for frame in root.winfo_children() if isinstance(frame, tk.Frame) for child in frame.winfo_children()]
            self.assertEqual(buttons, ["Open", "Refresh", "Close"])
            root.deiconify()
            root.update()
            import ctypes
            from ctypes import wintypes
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.GetParent.argtypes = [wintypes.HWND]
            user32.GetParent.restype = wintypes.HWND
            user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
            user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
            hwnd = user32.GetParent(wintypes.HWND(root.winfo_id())) or wintypes.HWND(root.winfo_id())
            style = user32.GetWindowLongPtrW(hwnd, -20)
            self.assertTrue(style & 0x80)
            self.assertFalse(style & 0x00040000)
            limit = root.winfo_width()
            self.assertGreaterEqual(limit, root.winfo_reqwidth())
            for child in root.winfo_children():
                if isinstance(child, (tk.Label, tk.Frame)):
                    self.assertLessEqual(child.winfo_reqwidth(), limit)
                    self.assertGreaterEqual(child.winfo_x(), 0)
            from unittest.mock import patch
            with patch("trakori.window.webbrowser.open") as opened, patch("trakori.window._read_status", return_value="Stays awake. The print spooler is running. 2 copiers."):
                for frame in root.winfo_children():
                    if isinstance(frame, tk.Frame):
                        for child in frame.winfo_children():
                            if isinstance(child, tk.Button) and child.cget("text") == "Refresh":
                                child.invoke()
                opened.assert_not_called()
                variables = []
                for child in root.winfo_children():
                    if isinstance(child, tk.Label):
                        name = str(child.cget("textvariable") or "")
                        if name:
                            variables.append(root.getvar(name))
                self.assertIn("Stays awake. The print spooler is running. 2 copiers.", variables)
                for frame in root.winfo_children():
                    if isinstance(frame, tk.Frame):
                        for child in frame.winfo_children():
                            if isinstance(child, tk.Button) and child.cget("text") == "Open":
                                child.invoke()
                opened.assert_called_once_with("http://127.0.0.1:8080")
            for frame in root.winfo_children():
                if isinstance(frame, tk.Frame):
                    for child in frame.winfo_children():
                        if isinstance(child, tk.Button) and child.cget("text") == "Close":
                            child.invoke()
            self.assertEqual(root.state(), "withdrawn")
            import ctypes
            from ctypes import wintypes
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.GetParent.argtypes = [wintypes.HWND]
            user32.GetParent.restype = wintypes.HWND
            user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
            user32.RegisterWindowMessageW.restype = wintypes.UINT
            user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
            child = wintypes.HWND(root.winfo_id())
            hwnd = user32.GetParent(child) or child
            message = user32.RegisterWindowMessageW("TraKoRi.ShowAgent")
            user32.SendMessageW(hwnd, message, 0, 0)
            root.update()
            self.assertEqual(root.state(), "normal")
            root.withdraw()
            root.update()
            self.assertEqual(root.state(), "withdrawn")
            user32.SendMessageW(hwnd, 0x8001, 0, 0x0400)
            root.update()
            self.assertEqual(root.state(), "normal")
        finally:
            _remove_tray()
            root.destroy()


class AgentIconTests(unittest.TestCase):
    def test_the_agent_window_uses_the_app_icon(self):
        import ctypes
        import tkinter as tk
        from ctypes import wintypes
        from trakori.window import _icon_file, _use_window_icon

        path = _icon_file()
        self.assertIsNotNone(path)
        self.assertEqual(path.name, "trakori.ico")
        root = tk.Tk()
        root.withdraw()
        try:
            _use_window_icon(root)
            root.update_idletasks()
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
            user32.GetParent.argtypes = [wintypes.HWND]
            user32.GetParent.restype = wintypes.HWND
            user32.GetClassLongPtrW.restype = ctypes.c_void_p
            user32.GetClassLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]

            class IconInfo(ctypes.Structure):
                _fields_ = [
                    ("fIcon", wintypes.BOOL), ("xHotspot", wintypes.DWORD), ("yHotspot", wintypes.DWORD),
                    ("hbmMask", wintypes.HBITMAP), ("hbmColor", wintypes.HBITMAP),
                ]

            class Header(ctypes.Structure):
                _fields_ = [
                    ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                    ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                    ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                    ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD),
                ]

            user32.GetIconInfo.argtypes = [wintypes.HICON, ctypes.POINTER(IconInfo)]
            user32.GetIconInfo.restype = wintypes.BOOL
            gdi32.GetObjectW.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p]
            gdi32.GetObjectW.restype = ctypes.c_int
            gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
            gdi32.GetDIBits.restype = ctypes.c_int
            gdi32.CreateCompatibleDC.restype = wintypes.HDC
            gdi32.DeleteDC.argtypes = [wintypes.HDC]
            gdi32.DeleteObject.argtypes = [wintypes.HANDLE]
            child = wintypes.HWND(root.winfo_id())
            hwnd = user32.GetParent(child) or child
            handle = user32.GetClassLongPtrW(hwnd, -14)
            self.assertTrue(handle)
            info = IconInfo()
            self.assertTrue(user32.GetIconInfo(handle, ctypes.byref(info)))
            header = Header()
            self.assertTrue(gdi32.GetObjectW(info.hbmColor, ctypes.sizeof(header), ctypes.byref(header)))
            width, height = abs(header.biWidth), abs(header.biHeight)
            bits = (ctypes.c_uint32 * (width * height))()
            header.biSize = ctypes.sizeof(header)
            header.biPlanes = 1
            header.biBitCount = 32
            header.biCompression = 0
            header.biHeight = height
            dc = gdi32.CreateCompatibleDC(None)
            self.assertTrue(gdi32.GetDIBits(dc, info.hbmColor, 0, height, bits, ctypes.byref(header), 0))
            gdi32.DeleteDC(dc)
            gdi32.DeleteObject(info.hbmMask)
            gdi32.DeleteObject(info.hbmColor)
            # Left edge, halfway down. The rounded corner is clear; the tile is green.
            pixel = bits[(height // 2) * width]
            self.assertEqual(f"#{(pixel >> 16) & 255:02X}{(pixel >> 8) & 255:02X}{pixel & 255:02X}", "#3D5A2C")
        finally:
            root.destroy()


class HostDownloadTests(unittest.TestCase):
    def test_the_office_download_shows_the_installer_only(self):
        import io
        import zipfile
        from hostsetup.pack import zip_bytes
        from hostsetup.pack import _host_pkg, application_archive
        pkg = _host_pkg(application_archive(), b"wheels", b"python-arm", b"python-intel")
        raw = zip_bytes(pkg)
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            names = archive.namelist()
            packed = archive.read("TraKoRi-Host.pkg")
        self.assertEqual(names, ["TraKoRi-Host.pkg", "TraKoRi-Host.sh"])
        self.assertFalse(any(name.endswith(".py") for name in names))
        self.assertTrue(packed.startswith(b"xar!"))
        self.assertIn(b'install-location="/Library/Application Support/TraKoRi"', packed)
        self.assertIn(b"Wheels.tgz", packed)
        self.assertIn(b"Python-arm64.tgz", packed)
        self.assertIn(b"Python-x86_64.tgz", packed)
        from trakori.macconnect import _cpio_odc
        blob = _cpio_odc([("./Wheels.tgz", b"x" * 300000, 0o100644)])
        self.assertEqual(blob[0:6], b"070707")
        self.assertEqual(blob.find(b"./Wheels.tgz"), 76)
        from hostsetup.pack import _postinstall
        script = _postinstall()
        self.assertIn("--no-index", script)
        self.assertIn("arm64", script)
        self.assertIn("x86_64", script)
        self.assertIn("hw.optional.arm64", script)
        self.assertIn("sysctl.proc_translated", script)
        self.assertIn('arch -"$NATIVE"', script)
        self.assertIn("Python-$NATIVE.tgz", script)
        self.assertIn("runtime/bin/python3", script)
        self.assertNotIn("Python 3.11, 3.12, 3.13, or 3.14 is required", script)
        self.assertIn("import cryptography, fastapi, zeroconf, tkinter", script)
        self.assertIn("/Applications/TraKoRi.app/Contents/MacOS/TraKoRi", script)
        self.assertIn("ditto", script)
        self.assertIn("TraKoRi-Host-install.log", script)
        self.assertNotIn("CFBundleIconFile", script)
        self.assertNotIn("needs an Apple Silicon Mac", script)
        self.assertNotIn("pip install --upgrade", script)
        self.assertNotIn("pip install -r", script)

    def test_mac_wheels_need_intel_and_apple_silicon_packages(self):
        import tempfile
        from hostsetup.pack import merge_intel_wheels, require_mac_wheels

        with tempfile.TemporaryDirectory() as raw:
            folder = Path(raw) / "wheels"
            intel = Path(raw) / "intel"
            folder.mkdir()
            intel.mkdir()
            for version in ("311", "312", "313", "314"):
                (folder / f"zeroconf-0.151.5-cp{version}-cp{version}-macosx_11_0_arm64.whl").write_bytes(b"arm")
                (intel / f"zeroconf-0.151.5-cp{version}-cp{version}-macosx_12_0_x86_64.whl").write_bytes(b"intel")
            (folder / "cryptography-51.0.1-cp311-abi3-macosx_11_0_arm64.whl").write_bytes(b"arm")
            (intel / "cryptography-51.0.1-cp311-abi3-macosx_12_0_x86_64.whl").write_bytes(b"intel")
            (folder / "fastapi-0.165.2-py3-none-any.whl").write_bytes(b"pure")
            with self.assertRaises(SystemExit):
                require_mac_wheels(folder, intel=True)
            merge_intel_wheels(folder, intel)
            require_mac_wheels(folder, intel=True)
            self.assertTrue((folder / "zeroconf-0.151.5-cp314-cp314-macosx_12_0_x86_64.whl").is_file())
            (intel / "cryptography-51.0.1-cp311-abi3-macosx_11_0_arm64.whl").write_bytes(b"wrong")
            with self.assertRaises(SystemExit):
                merge_intel_wheels(folder, intel)
            (folder / "zeroconf-0.151.5-cp314-cp314-macosx_15_0_x86_64.whl").write_bytes(b"too-new")
            with self.assertRaises(SystemExit):
                require_mac_wheels(folder, intel=True)

    def test_mac_signing_stays_off_windows_and_asks_for_a_mac(self):
        from hostsetup.sign_mac import macho
        self.assertFalse(macho(Path(__file__)))


if __name__ == "__main__":
    unittest.main(verbosity=1)
