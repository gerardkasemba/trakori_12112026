import struct
import unittest

from printhub.ipp import parse_response
from trakori.ipp_gateway import OP_GET_PRINTER_ATTRIBUTES, OP_PRINT_JOB, Gateway
from trakori.phoneprint import kind_of
from trakori.urf import pngs_from_urf


def _urf_white_page() -> bytes:
    header = bytearray(32)
    header[0] = 24
    header[1] = 1
    header[12:16] = struct.pack(">I", 2)
    header[16:20] = struct.pack(">I", 1)
    header[20:24] = struct.pack(">I", 72)
    # One line, one repeated white pixel twice.
    raster = bytes([0, 1, 255, 255, 255])
    return b"UNIRAST\x00" + struct.pack(">I", 1) + bytes(header) + raster


class PhonePrintTests(unittest.TestCase):
    def test_apple_raster_becomes_a_png(self):
        pages = pngs_from_urf(_urf_white_page())
        self.assertEqual(len(pages), 1)
        self.assertTrue(pages[0].startswith(b"\x89PNG"))
        self.assertEqual(kind_of(_urf_white_page()), "urf")

    def test_gateway_answers_a_printer_request(self):
        printer = {
            "shared_name": "Front", "brand": "Ricoh", "model": "IM C7010",
            "default_color_mode": "", "default_duplex": "", "finisher_capabilities": [],
        }
        gateway = Gateway(__import__("pathlib").Path("."), lambda share: printer)
        reply = gateway.reply(OP_GET_PRINTER_ATTRIBUTES, 7, printer, b"")
        parsed = parse_response(reply)
        self.assertEqual(parsed.status_code, 0)
        self.assertEqual(parsed.request_id, 7)
        described = parsed.group("printer")
        self.assertEqual(described["printer-name"], "Front")
        self.assertIn("image/urf", described["document-format-supported"])

    def test_gateway_accepts_a_pdf_job_in_a_test_run(self):
        from unittest.mock import patch
        printer = {
            "shared_name": "Front", "brand": "Ricoh", "model": "IM C7010",
            "default_color_mode": "", "default_duplex": "", "finisher_capabilities": [],
        }
        gateway = Gateway(__import__("pathlib").Path("."), lambda share: printer)
        body = b"\x03%PDF-1.4\n"
        with patch("trakori.phoneprint.simulate", return_value=True):
            reply = gateway.reply(OP_PRINT_JOB, 8, printer, body)
        parsed = parse_response(reply)
        self.assertEqual(parsed.status_code, 0)
        self.assertEqual(parsed.group("job")["job-state"], 5)


if __name__ == "__main__":
    unittest.main()
