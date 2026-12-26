"""The weather alert areas: built from shapefiles (tools/build_nws_areas.py), read back, how far one is."""

import asyncio
import calendar
import gzip
import json
import os
import pathlib
import struct
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

import build_nws_areas as tool  # noqa: E402
from aprs_kiss_core import nwsareas  # noqa: E402
from aprs_kiss_core.config import Config  # noqa: E402
from aprs_kiss_core.engine import Engine  # noqa: E402
from aprs_kiss_core.nwsareas import Areas, decode  # noqa: E402
from aprs_kiss_core.parser import parse  # noqa: E402


def write_shapefile(path: pathlib.Path, rows: list[dict], polygons: list[list[list[tuple]]]) -> None:
    """A minimal .shp + .dbf: polygons of rings of (lon, lat), text fields."""
    records = b""
    for n, rings in enumerate(polygons, 1):
        points = [p for ring in rings for p in ring]
        starts, at = [], 0
        for ring in rings:
            starts.append(at)
            at += len(ring)
        body = struct.pack("<i4d2i", 5, 0, 0, 0, 0, len(rings), len(points))
        body += struct.pack(f"<{len(starts)}i", *starts) + b"".join(struct.pack("<2d", *p) for p in points)
        records += struct.pack(">2i", n, len(body) // 2) + body
    path.with_suffix(".shp").write_bytes(b"\0" * 24 + struct.pack(">i", (100 + len(records)) // 2) + b"\0" * 72
                                         + records)
    names = list(rows[0])
    widths = [max(len(r[k]) for r in rows) + 1 for k in names]
    header = struct.pack("<4xIHH20x", len(rows), 32 + 32 * len(names) + 1, 1 + sum(widths))
    for name, width in zip(names, widths):
        header += name.encode().ljust(11, b"\0") + b"C" + b"\0" * 4 + bytes([width]) + b"\0" * 15
    data = header + b"\r" + b"".join(b" " + b"".join(r[k].encode().ljust(w) for k, w in zip(names, widths))
                                     for r in rows)
    path.with_suffix(".dbf").write_bytes(data)


SQUARE = [(-87.0, 34.0), (-87.0, 34.3), (-86.6, 34.3), (-86.6, 34.0), (-87.0, 34.0)]  # clockwise (lon, lat)
HOLE = [(-86.9, 34.1), (-86.7, 34.1), (-86.7, 34.2), (-86.9, 34.2), (-86.9, 34.1)]


class BuildTest(unittest.TestCase):
    def test_counties_and_zones_from_shapefiles(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = pathlib.Path(folder)
            write_shapefile(folder / "c_01ja26", [{"STATE": "AL", "COUNTYNAME": "Cullman", "FIPS": "01043",
                                                   "LAT": "34.13", "LON": "-86.87"}], [[SQUARE, HOLE]])
            write_shapefile(folder / "z_01ja26", [{"STATE": "AL", "ZONE": "019", "NAME": "Calhoun",
                                                   "LAT": "33.77", "LON": "-85.83"},
                                                  {"STATE": "", "ZONE": "x", "NAME": "broken", "LAT": "0",
                                                   "LON": "0"}], [[SQUARE], [SQUARE]])
            built = tool.build(folder)
        self.assertEqual(built["source"], "c_01ja26 z_01ja26")
        self.assertEqual(sorted(built["areas"]), ["ALC043", "ALZ019"])
        name, lat, lon, rings = built["areas"]["ALC043"]
        self.assertEqual((name, lat, lon, len(rings)), ("Cullman", 34.13, -86.87, 1))  # the hole left out
        self.assertEqual(sorted(decode(rings[0], built["scale"])),
                         sorted([(34.0, -87.0), (34.3, -87.0), (34.3, -86.6), (34.0, -86.6)]))

    def test_simplified_and_tiny_islets_dropped(self):
        wiggly = [(-87.0 + i / 1000, 34.0 + (i % 2) / 100000) for i in range(400)]
        ring = [(-87.0, 34.0), *[(lon, lat + 0.3) for lon, lat in wiggly], (-86.6, 34.0), (-87.0, 34.0)]
        self.assertLess(len(tool.encode(ring, tool.TOLERANCE)), 20)
        self.assertIsNone(tool.encode([(-87.0, 34.0), (-87.0, 34.0001), (-86.9999, 34.0), (-87.0, 34.0)],
                                      tool.TOLERANCE))


class AreasTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.path = pathlib.Path(self.folder.name) / "areas.json"
        ring = tool.encode(SQUARE, tool.TOLERANCE)
        self.path.write_text(json.dumps({"source": "test", "scale": 1000,
                                         "areas": {"ALC043": ["Cullman", 34.13, -86.87, [ring]]}}))

    def tearDown(self):
        self.folder.cleanup()

    def test_lookup_and_distance(self):
        areas = Areas(self.path)
        self.assertEqual((len(areas), areas.source, areas.name("ALC043")), (1, "test", "Cullman"))
        self.assertIn("ALC043", areas)
        self.assertEqual(areas.center("ALC043"), (34.13, -86.87))
        self.assertEqual(areas.km_to(["ALC043"], 34.15, -86.8), 0.0)  # inside
        self.assertAlmostEqual(areas.km_to(["ALC095", "ALC043"], 34.4, -86.8), 11.1, delta=0.2)
        self.assertIsNone(areas.km_to(["ALC095"], 34.4, -86.8))

    def test_no_file_is_no_areas(self):
        for path in (None, pathlib.Path(self.folder.name) / "missing.json"):
            areas = Areas(path)
            self.assertEqual((len(areas), areas.rings("ALC043"), areas.km_to(["ALC043"], 34, -86)), (0, [], None))
        self.path.write_text("not json")
        self.assertEqual(len(Areas(self.path)), 0)


def areas_file(path: pathlib.Path, gz: bool = True) -> dict:
    data = {"source": "test", "scale": 1000, "areas": {"ALC043": ["Cullman", 34.13, -86.87,
                                                                  [tool.encode(SQUARE, tool.TOLERANCE)]]}}
    body = json.dumps(data).encode()
    path.write_bytes(gzip.compress(body) if gz else body)
    return data


class FetchTest(unittest.TestCase):
    def test_download_checked_then_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            good, bad = tmp / "good.json.gz", tmp / "bad.json.gz"
            areas_file(good)
            bad.write_bytes(gzip.compress(b'{"something": "else"}'))
            folder = tmp / "app"
            none = tmp / "none.json.gz"  # no copy with the app
            self.assertTrue(nwsareas.due(folder, bundled=none))
            nwsareas.fetch(folder, url=good.as_uri())
            self.assertFalse(nwsareas.due(folder, bundled=none))
            self.assertTrue(nwsareas.due(folder, now=os.path.getmtime(folder / nwsareas.CACHE_NAME) + 31 * 86400,
                                         bundled=none))
            with self.assertRaises(ValueError):
                nwsareas.fetch(folder, url=bad.as_uri())
            self.assertEqual(Areas(folder / nwsareas.CACHE_NAME).name("ALC043"), "Cullman")  # the old copy kept

    def test_reload_and_plain_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "areas.json"
            areas = Areas(path)
            self.assertFalse(areas.loaded)
            self.assertEqual(len(areas), 0)
            areas_file(path, gz=False)
            self.assertEqual(len(areas), 0)  # read once…
            areas.reload()
            self.assertEqual(len(areas), 1)  # …until told
            self.assertTrue(areas.loaded)


class EngineTest(unittest.IsolatedAsyncioTestCase):
    NOW = calendar.timegm((2026, 12, 6, 18, 0, 0))

    def setUp(self):
        self.real_bundled = nwsareas.BUNDLED
        nwsareas.BUNDLED = pathlib.Path(tempfile.gettempdir()) / "no-such-dir" / "nws_areas.json.gz"  # none

    def tearDown(self):
        nwsareas.BUNDLED = self.real_bundled

    async def test_the_apps_own_copy_until_one_is_downloaded(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            nwsareas.BUNDLED = tmp / "bundled.json.gz"
            areas_file(nwsareas.BUNDLED)
            folder = tmp / "app"
            folder.mkdir()
            engine = self.engine(folder, (34.4, -86.8))
            fetched = []
            real, nwsareas.fetch = nwsareas.fetch, lambda folder, agent: fetched.append(folder)
            try:
                self.alert(engine)
                await asyncio.sleep(0.1)
            finally:
                nwsareas.fetch = real
            self.assertEqual(engine.nws_areas.name("ALC043"), "Cullman")  # the app's own copy
            self.assertEqual(fetched, [])  # fresh: nothing downloaded
            old = os.path.getmtime(nwsareas.BUNDLED) - 31 * 86400
            os.utime(nwsareas.BUNDLED, (old, old))
            self.assertTrue(nwsareas.due(folder))  # a month old: a fresh one wanted
            areas_file(folder / nwsareas.CACHE_NAME)
            self.assertFalse(nwsareas.due(folder))  # the downloaded one is in use now

    def test_the_real_bundled_copy(self):
        areas = Areas(None, self.real_bundled)
        self.assertGreater(len(areas), 7000)
        self.assertEqual(areas.name("ALC043"), "Cullman")

    def engine(self, folder, here):
        config = Config(callsign="N0CALL", latitude=here[0], longitude=here[1], bulletin_km=50)
        engine = Engine(config, folder)
        engine.my_position = lambda: here
        return engine

    def alert(self, engine):
        engine._bulletin_in({**parse("HUNTOR>APRS::NWS-WARN :061930z,TORNADO,ALC043"), "received_at": self.NOW},
                            "internet")

    async def test_alert_judged_by_its_areas(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = pathlib.Path(tmp)
            areas_file(folder / nwsareas.CACHE_NAME)
            near = self.engine(folder, (34.4, -86.8))  # 11 km north of the area
            far = self.engine(folder, (36.16, -86.78))  # Nashville
            for engine in (near, far):
                self.alert(engine)
                await asyncio.sleep(0.1)  # the areas read in the background
                self.assertTrue(engine.nws_areas.loaded)
            self.assertEqual([round(e["km"]) for e in near.bulletins_shown()], [11])
            self.assertEqual(far.bulletins_shown(), [])  # beyond 50 km

    async def test_an_older_distance_is_the_nearest_choice(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = pathlib.Path(tmp)
            areas_file(folder / nwsareas.CACHE_NAME)
            engine = self.engine(folder, (35.4, -86.8))  # 122 km north of the area
            self.alert(engine)
            await asyncio.sleep(0.1)
            self.assertEqual(engine.bulletins_shown(), [])
            engine.config.bulletin_km = 150  # saved by an older version: now 100 km, as the title says
            self.assertEqual(engine.bulletins_shown(), [])
            engine.config.bulletin_km = 0
            self.assertEqual([round(e["km"]) for e in engine.bulletins_shown()], [122])

    async def test_alert_of_areas_not_known_kept_within_distance(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = pathlib.Path(tmp)
            areas_file(folder / nwsareas.CACHE_NAME)
            engine = self.engine(folder, (34.4, -86.8))
            for line, via in (("CLEMWS>APRS::NWS-WARN :070500z,Special Marine Warning,LEZ144{F20AA", "internet"),
                              ("CLEMWS>APRS::NWS-WARN :070500z,Special Marine Warning,LEZ145{F30AA", "radio")):
                engine._bulletin_in({**parse(line), "received_at": self.NOW}, via)
            await asyncio.sleep(0.1)
            shown = engine.bulletins_shown()  # a marine zone (no outline): only the one heard by radio
            self.assertEqual([e["alert"]["areas"] for e in shown], [["LEZ145"]])
            engine.config.bulletin_km = 0  # no distance limit: both
            self.assertEqual(len(engine.bulletins_shown()), 2)

    async def test_alerts_on_map(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = pathlib.Path(tmp)
            areas_file(folder / nwsareas.CACHE_NAME)
            engine = self.engine(folder, (34.4, -86.8))
            self.assertEqual(engine.alerts_on_map(self.NOW), [])  # the areas not read yet
            for line in ("HUNTOR>APRS::NWS-WARN :061930z,TORNADO,ALC043",
                         "HUNTOR>APRS::NWS-TEST :061930z,TEST,ALC043",  # a test: not drawn
                         "HUNTOR>APRS::NWS-ADVIS:061930z,WIND,ALC095",  # an area we have no outline of
                         "BMXSVR>APRS::NWS-WATCH:061800z,FLOOD,ALC043"):  # ended at 18:00
                engine._bulletin_in({**parse(line), "received_at": self.NOW - 60}, "internet")
            await asyncio.sleep(0.1)
            drawn = engine.alerts_on_map(self.NOW)
            self.assertEqual([(e["from"], e["alert"]["kind"]) for e in drawn], [("HUNTOR", "TORNADO")])
            engine._bulletin_in({**parse("HUNTOR>APRS::NWS-CANCL:061930z,TORNADO,ALC043"), "received_at": self.NOW},
                                "internet")
            self.assertEqual(engine.alerts_on_map(self.NOW), [])  # cancelled

    async def test_alerts_switched_off(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = pathlib.Path(tmp)
            areas_file(folder / nwsareas.CACHE_NAME)
            engine = self.engine(folder, (36.16, -86.78))  # Nashville: the alert's area is far
            engine.config.nws_alerts = False
            self.alert(engine)
            await asyncio.sleep(0.1)
            self.assertFalse(engine.nws_areas.loaded)  # nothing read (nor downloaded)
            entry = engine.board.heard[0]
            self.assertNotIn("alert", entry)  # an ordinary bulletin…
            self.assertEqual(len(engine.bulletins_shown()), 1)  # …shown as one (its sender's place unknown)
            self.assertEqual(engine.alerts_on_map(self.NOW), [])

    async def test_clear_alerts_keeps_other_bulletins_and_cancels(self):
        with tempfile.TemporaryDirectory() as tmp:
            engine = self.engine(pathlib.Path(tmp), (34.4, -86.8))
            for line in ("HUNTOR>APRS::NWS-WARN :061930z,TORNADO,ALC043{H00AA",
                         "HUNTOR>APRS::NWS-CANCL:061930z,TORNADO,ALC095{H00AB",
                         "N1CALL>APRS::BLN1     :Net tonight 8 pm"):
                engine._bulletin_in({**parse(line), "received_at": self.NOW}, "radio")
            self.assertEqual(engine.weather_alerts(), 2)
            self.assertEqual(engine.clear_alerts(), 2)
            self.assertEqual([e["addressee"] for e in engine.board.heard], ["BLN1"])
            self.assertEqual(len(engine.board.cancels), 1)  # a late copy of a cancelled one stays off
            self.assertEqual(engine.clear_alerts(), 0)

    def test_fill_setting_kept_in_range(self):
        self.assertEqual((Config().alert_opacity, Config().nws_alerts), (15, True))
        self.assertEqual(Config(alert_opacity=90).validate().alert_opacity, 60)
        self.assertEqual(Config(alert_opacity=-5).validate().alert_opacity, 0)
        self.assertEqual(Config(alert_opacity=0).validate().alert_opacity, 0)

    async def test_no_areas_yet_shown_and_downloaded_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            engine = self.engine(pathlib.Path(tmp), (36.16, -86.78))
            fetched = []

            def fake_fetch(folder, agent):
                fetched.append(folder)
                raise OSError("no internet")

            real, nwsareas.fetch = nwsareas.fetch, fake_fetch
            try:
                self.alert(engine)
                self.alert(engine)
                await asyncio.sleep(0.1)
            finally:
                nwsareas.fetch = real
            self.assertEqual(len(fetched), 1)  # failed: not again within the hour
            self.assertEqual(len(engine.bulletins_shown()), 1)  # no areas, sender unknown: shown


if __name__ == "__main__":
    unittest.main()
