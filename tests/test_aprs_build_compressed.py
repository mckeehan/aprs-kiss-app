"""Compressed positions (APRS 1.01 ch. 9), read back by aprslib."""

import unittest

import aprslib

from aprs_kiss_core import aprs


def parse(info: str) -> dict:
    return aprslib.parse("OK1SIM>APRS:" + info)


class CompressedTest(unittest.TestCase):
    def test_position_course_speed(self):
        info = aprs.compressed(49.7712, 13.2311, "/>", "test", course=88, speed_kmh=36)
        self.assertEqual(len(info), 1 + 13 + 4)
        p = parse(info)
        self.assertEqual((p["format"], p["symbol_table"], p["symbol"], p["comment"]), ("compressed", "/", ">", "test"))
        self.assertAlmostEqual(p["latitude"], 49.7712, places=4)
        self.assertAlmostEqual(p["longitude"], 13.2311, places=4)
        self.assertEqual(p["course"], 88)
        self.assertAlmostEqual(p["speed"], 36, delta=2)

    def test_without_motion_and_corners(self):
        for lat, lon in ((90, 180), (-90, -180), (-33.9, -70.66), (0, 0)):
            p = parse(aprs.compressed(lat, lon, "\\-"))
            self.assertAlmostEqual(p["latitude"], lat, places=4)
            self.assertAlmostEqual(p["longitude"], lon, places=4)
            self.assertNotIn("course", p)

    def test_altitude_in_the_comment_and_overlay(self):
        info = aprs.compressed(49.77, 13.23, "5k", "/A=001234 hi")
        self.assertEqual(info[1], "f")  # overlay digit 5 goes as "f"
        p = parse(info)
        self.assertAlmostEqual(p["altitude"], 376.1, places=0)
        self.assertEqual(p["comment"], "hi")

    def test_no_messaging_and_range(self):
        self.assertTrue(aprs.compressed(1, 2, messaging=False).startswith("!"))
        with self.assertRaises(ValueError):
            aprs.compressed(91, 0)
        with self.assertRaises(ValueError):
            aprs.compressed(0, 0, "/")


if __name__ == "__main__":
    unittest.main()
