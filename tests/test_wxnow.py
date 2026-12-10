"""Our weather station from a WXNOW.TXT file, sent as a weather object."""

import os
import tempfile
import time
import unittest

from aprs_kiss_core import objects, wxnow
from aprs_kiss_core.parser import parse

NOON = 1795867200  # 2026-11-28 12:00 UTC
FILE = "Nov 28 2026 12:00\n272/010g015t045r001p030P020h86b10132\n"


class WxnowTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "wxnow.txt")

    def write(self, text: str, age: float = 0) -> None:
        with open(self.path, "w", encoding="ascii") as fh:
            fh.write(text)
        then = time.time() - age
        os.utime(self.path, (then, then))

    def test_the_weather_line(self):
        self.assertEqual(wxnow.data(FILE), "272/010g015t045r001p030P020h86b10132")
        self.assertEqual(wxnow.data("Nov 28\r\n.../...g...t-05h50\r\n"), ".../...g...t-05h50")  # dots: not measured
        self.assertIsNone(wxnow.data("Nov 28 2026\nhello\n"))
        self.assertIsNone(wxnow.data(""))

    def test_read_fresh_old_missing(self):
        self.write(FILE)
        self.assertEqual(wxnow.read(self.path), "272/010g015t045r001p030P020h86b10132")
        self.write(FILE, age=31 * 60)
        with self.assertRaisesRegex(ValueError, "not updated for 31 min"):
            wxnow.read(self.path)
        with self.assertRaisesRegex(ValueError, "not readable"):
            wxnow.read(os.path.join(self.dir.name, "none.txt"))
        self.write("Nov 28 2026\nnothing\n")
        with self.assertRaisesRegex(ValueError, "No APRS weather line"):
            wxnow.read(self.path)

    def test_weather_object_reads_back(self):
        store = objects.Objects()
        entry = store.put("OK1SIM-WX", 49.7686, 13.4123, "/r", "Plzen", now=NOON, wx_file=self.path)
        self.assertEqual((entry["symbol"], entry["wx_file"]), ("/_", self.path))
        info = objects.entry_info(entry, now=NOON, wx="272/010g015t045r001p030P020h86b10132")
        self.assertEqual(info, ";OK1SIM-WX*281200z4946.12N/01324.74E_272/010g015t045r001p030P020h86b10132Plzen")
        p = parse("OK1SIM>APZHAK:" + info)
        self.assertEqual(p["object_name"].strip(), "OK1SIM-WX")
        self.assertEqual(p["weather"]["wind_direction"], 272)  # the wind, not the object's course
        self.assertAlmostEqual(p["weather"]["wind_speed"], 4.47, places=2)  # 10 mph in m/s
        self.assertNotIn("course", p)
        self.assertAlmostEqual(p["weather"]["temperature"], 7.2, places=1)
        self.assertEqual(p["weather"]["humidity"], 86)
        self.assertAlmostEqual(p["weather"]["pressure"], 1013.2, places=1)
        killed = objects.entry_info({**entry, "killed": True}, now=NOON)  # killed: no weather needed
        self.assertTrue(killed.startswith(";OK1SIM-WX_"))


class EngineWxTest(unittest.IsolatedAsyncioTestCase):
    async def test_sent_with_the_file_and_held_back_when_stale(self):
        from unittest import mock

        from aprs_kiss_core.engine import Engine

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = os.path.join(folder.name, "wxnow.txt")
        with open(path, "w", encoding="ascii") as fh:
            fh.write(FILE)
        engine = Engine.__new__(Engine)  # only what _send_object needs
        sent = []

        async def send_info(info, **_kw):
            sent.append(info)
        engine.station = mock.Mock(tx_enabled=True, send_info=send_info)
        engine._note_object = lambda *_a: None
        entry = objects.Objects().put("OK1SIM-WX", 49.75, 13.37, wx_file=path)
        await Engine._send_object(engine, entry)
        self.assertIn("E_272/010g015t045", sent[-1])
        self.assertEqual(entry["wx_last"], "272/010g015t045r001p030P020h86b10132")
        old = time.time() - 3600
        os.utime(path, (old, old))
        with self.assertRaises(ConnectionError):  # object_tick tries again in a minute
            await Engine._send_object(engine, entry)
        self.assertIn("not updated", entry["wx_error"])
        self.assertEqual(len(sent), 1)


if __name__ == "__main__":
    unittest.main()
