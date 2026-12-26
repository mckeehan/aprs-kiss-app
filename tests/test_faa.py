"""US aircraft by ICAO address: the N-number worked out, the make/model table built and read."""

import importlib.util
import pathlib
import sys
import tempfile
import unittest

from aprs_kiss_core import adsb, faa

TOOLS = pathlib.Path(__file__).resolve().parents[1] / "tools" / "build_faa_aircraft.py"


def _builder():
    spec = importlib.util.spec_from_file_location("build_faa_aircraft", TOOLS)
    module = importlib.util.module_from_spec(spec)
    sys.modules["build_faa_aircraft"] = module
    spec.loader.exec_module(module)
    return module


class NNumberTest(unittest.TestCase):
    def test_the_us_block(self):
        self.assertEqual(faa.n_number("a00001"), "N1")
        self.assertEqual(faa.n_number("a0025a"), "N10")  # (two digits and more: no ham callsign looks like these)
        self.assertEqual(faa.n_number("A0025B"), "N10A")
        self.assertEqual(faa.n_number("a0025c"), "N10AA")
        self.assertEqual(faa.n_number("a00273"), "N10AZ")  # Z: there is no I or O
        self.assertEqual(faa.n_number("a00274"), "N10B")
        self.assertEqual(faa.n_number("adf7c7"), "N99999")
        for outside in ("a00000", "adf7c8", "4b1234", "", "zz", None):
            self.assertEqual(faa.n_number(outside), "")

    def test_every_address_its_own_number(self):
        seen = {faa.n_number(f"{faa.FIRST + i:06x}") for i in range(0, faa.COUNT, 97)}
        self.assertEqual(len(seen), len(range(0, faa.COUNT, 97)))
        for n in seen:
            self.assertRegex(n, r"^N[1-9][0-9]{0,4}[A-HJ-NP-Z]{0,2}$")
            self.assertLessEqual(len(n), 6)


class TableTest(unittest.TestCase):
    def test_build_and_read(self):
        build = _builder()
        with tempfile.TemporaryDirectory() as tmp:
            folder = pathlib.Path(tmp)
            (folder / "ACFTREF.txt").write_text(
                "﻿CODE,MFR,MODEL,TYPE-ACFT,\n"
                "1111111,TESTCOPTER CO                 ,TC-1                ,6,\n"
                "2222222,TESTPLANE INC                 ,TP-2                ,4,\n", encoding="utf-8")
            (folder / "MASTER.txt").write_text(
                "﻿N-NUMBER,MFR MDL CODE,NAME,TYPE AIRCRAFT,MODE S CODE HEX,KIT MFR, KIT MODEL,\n"
                "10A  ,1111111,AN OWNER NOT KEPT ,6,A0025B    ,,,\n"
                "10AA ,2222222,ANOTHER OWNER     ,4,A0025C    ,,,\n"
                "10AZ ,9999999,A BUILDER         ,4,A00273    ,KITCO,KIT-3,\n"
                "77   ,2222222,NOT IN THE BLOCK  ,4,4B1234    ,,,\n", encoding="utf-8")
            data, info = build.build(folder)
            self.assertEqual(info["aircraft"], 3)
            self.assertNotIn(b"OWNER", __import__("gzip").decompress(data))  # nothing about the owners
            path = folder / "faa_aircraft.bin.gz"
            path.write_bytes(data)
            table = faa._Table()
            table.load(path)
        old, faa.TABLE = faa.TABLE, table
        try:
            self.assertEqual(faa.lookup("a0025b"), ("TESTCOPTER", "TC-1", "6"))  # " CO" trimmed
            self.assertEqual(faa.lookup("a0025c"), ("TESTPLANE", "TP-2", "4"))
            self.assertEqual(faa.lookup("a00273"), ("KITCO", "KIT-3", "4"))  # an amateur-built: its kit
            self.assertIsNone(faa.lookup("a00274"))  # not registered
            self.assertIsNone(faa.lookup("4b1234"))
            # the original dump1090 sends only the address: the registration, model and picture come from here
            found = adsb.parse([{"hex": "a0025b", "flight": "", "lat": 50.1, "lon": 14.3, "altitude": 900,
                                 "track": 90, "speed": 80}], 1_000_000.0)
            self.assertEqual((found[0]["reg"], found[0]["model"]), ("N10A", "TESTCOPTER TC-1"))
            self.assertEqual(adsb.kind(found[0]), "helicopter")
            self.assertEqual(adsb.name(found[0]), "N10A")
        finally:
            faa.TABLE = old

    def test_no_table_no_harm(self):
        table = faa._Table()
        table.load(pathlib.Path("/nonexistent/faa_aircraft.bin.gz"))
        old, faa.TABLE = faa.TABLE, table
        try:
            self.assertIsNone(faa.lookup("a0025b"))
            self.assertEqual(adsb.parse([{"hex": "a0025b", "lat": 50.1, "lon": 14.3}], 1.0)[0]["reg"], "N10A")
        finally:
            faa.TABLE = old

    def test_the_bundled_table_reads(self):
        table = faa._Table()
        table.load()
        self.assertTrue(table.index, "faa_aircraft.bin.gz missing or unreadable")
        self.assertGreater(len(table.models), 1000)


if __name__ == "__main__":
    unittest.main()
