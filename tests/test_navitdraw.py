"""Street maps drawn from Navit's map files: single pixels and names on a small map made here, and the tiles as an
imported map."""

import contextlib
import io
import math
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

try:
    from PIL import Image
except ImportError:  # the core's CI has no Pillow
    raise unittest.SkipTest("Pillow is not installed")

from aprs_kiss_core import navitdraw, navitmap, tilemaps
from aprs_kiss_core.navitdraw import PX, NavitTiles, draw
from aprs_kiss_core.navitmap import A_STREET, A_TOWN, WORLD, NavitFile
from tests.test_navitmap import item, make_navit, name, submap

LAKE, WOOD, HOUSE = 0xC0000003, 0xC0000002, 0xC000001C
STREET, MOTORWAY = 0x80000007, 0x8000000C
VILLAGE, CITY = 0x00010008, 0x00010011
Z = 14
SIDE = 2 * WORLD / (1 << Z)
TX, TY = 8200, 8100  # the tile the map lies in; even numbers: the first of a picture
WEST, NORTH = -WORLD + TX * SIDE, WORLD - TY * SIDE


def at(px: float, py: float) -> tuple[int, int]:
    """Metres for a pixel of the picture that starts with the tile."""
    return round(WEST + px * SIDE / PX), round(NORTH - py * SIDE / PX)


def square(left: float, top: float, right: float, bottom: float) -> list:
    return [at(left, top), at(right, top), at(right, bottom), at(left, bottom), at(left, top)]


def line(kind: int, *points: tuple, street: str = "") -> bytes:
    return item(kind, [at(*p) for p in points], name(A_STREET, street) if street else b"")


def town(kind: int, x: float, y: float, text: str) -> bytes:
    return item(kind, [at(x, y)], name(A_TOWN, text))


def rgb(colour: str) -> tuple[int, ...]:
    return tuple(int(colour[i:i + 2], 16) for i in (1, 3, 5))


def colour(rows: list, kind: int) -> tuple[int, ...]:
    return rgb(next(row[1] for row in rows if kind in row[0]))


class MapTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def map(self, *items: bytes, file: str = "town.bin") -> Path:
        (x0, y1), (x1, y0) = at(0, 0), at(2 * PX, 2 * PX)
        make_navit(self.folder / file, [b"".join(items), submap(0, (x0, y0, x1, y1))])
        return self.folder / file


class DrawTest(MapTest):
    def picture(self, *items: bytes, zoom: int = Z, n: int = 1):
        file = NavitFile(self.map(*items))
        self.addCleanup(file.close)
        shift = Z - zoom
        image, names = draw(file, zoom, TX >> shift, TY >> shift, n)
        return image.convert("RGB") if image else None, names

    def test_colours(self):
        image, _names = self.picture(item(WOOD, square(50, 50, 400, 400)), item(LAKE, square(100, 100, 200, 200)),
                                     line(MOTORWAY, (0, 450), (512, 450)))
        self.assertEqual(image.size, (PX, PX))
        self.assertEqual(image.getpixel((20, 20)), rgb(navitdraw.GROUND))
        self.assertEqual(image.getpixel((300, 300)), colour(navitdraw.AREAS, WOOD))
        self.assertEqual(image.getpixel((150, 150)), colour(navitdraw.AREAS, LAKE))
        self.assertEqual(image.getpixel((256, 450)), colour(navitdraw.LINES, MOTORWAY))

    def test_a_road_has_edges_close_up(self):
        for zoom, edges in ((14, True), (12, False)):
            image, _names = self.picture(line(MOTORWAY, (0, 200), (1024, 200)), zoom=zoom)
            colours = {c for _n, c in image.getcolors()}
            self.assertEqual(rgb(navitdraw.EDGE) in colours, edges, zoom)

    def test_the_smaller_area_is_on_top_whatever_the_order_in_the_file(self):
        wood, lake = item(WOOD, square(50, 50, 400, 400)), item(LAKE, square(100, 100, 200, 200))
        for items in ((wood, lake), (lake, wood)):
            image, _names = self.picture(*items)
            self.assertEqual(image.getpixel((150, 150)), colour(navitdraw.AREAS, LAKE))

    def test_the_larger_road_is_on_top(self):
        for items in ((MOTORWAY, STREET), (STREET, MOTORWAY)):
            ways = {MOTORWAY: ((0, 250), (512, 250)), STREET: ((250, 0), (250, 512))}
            image, _names = self.picture(*(line(kind, *ways[kind]) for kind in items))
            self.assertEqual(image.getpixel((250, 250)), colour(navitdraw.LINES, MOTORWAY))

    def test_small_things_only_close_up(self):
        house, street = item(HOUSE, square(100, 100, 200, 200)), line(STREET, (0, 300), (512, 300))
        self.assertIsNone(self.picture(house)[0])  # a map with only a house: nothing to see from here
        self.assertIsNone(self.picture(street, zoom=12)[0])
        self.assertIsNotNone(self.picture(street, zoom=13)[0])

    def test_a_road_in_pieces_is_whole(self):
        pieces = [line(MOTORWAY, (x, 200), (x + 40, 200)) for x in range(0, 480, 40)]
        image, _names = self.picture(*pieces)
        self.assertEqual({image.getpixel((x, 200)) for x in range(4, 470)}, {colour(navitdraw.LINES, MOTORWAY)})

    def test_a_long_shore_with_points_closer_than_a_pixel(self):
        top = [(100 + i * .05, 100) for i in range(6000)]
        image, _names = self.picture(item(LAKE, [at(*p) for p in [*top, (400, 300), (100, 300), (100, 100)]]))
        self.assertEqual(image.getpixel((250, 105)), colour(navitdraw.AREAS, LAKE))
        self.assertEqual(image.getpixel((250, 295)), colour(navitdraw.AREAS, LAKE))
        self.assertEqual(image.getpixel((390, 290)), colour(navitdraw.AREAS, LAKE))  # its corners are where they were
        self.assertEqual(image.getpixel((250, 90)), rgb(navitdraw.GROUND))

    def shore(self, points: int) -> list:
        """A lake whose shore waves in and out of the picture on every side."""
        wave = [2 * math.pi * i / points for i in range(points)]
        ring = [(256 + (300 + 250 * math.sin(40 * a)) * math.cos(a), 256 + (300 + 250 * math.sin(40 * a)) * math.sin(a))
                for a in wave]
        return [at(*p) for p in [*ring, ring[0]]]

    def test_a_long_shore_is_cut_to_the_picture(self):
        lake = item(LAKE, self.shore(20_000))
        with mock.patch.object(navitdraw, "LONG", 1 << 30):
            whole, _names = self.picture(lake)
        drawn = []
        real = navitdraw._outline
        with mock.patch.object(navitdraw, "_outline", side_effect=lambda *a: drawn.append(real(*a)) or drawn[-1]):
            image, _names = self.picture(lake)
        self.assertLess(len(drawn[0]) // 2, 12_000)
        unlike = sum(a != b for a, b in zip(image.tobytes(), whole.tobytes())) / 3
        self.assertLess(unlike, PX * PX / 500)

    def test_points_outside_make_no_difference(self):
        ring = [c for p in self.shore(20_000) for c in p]
        x0, y1 = at(0, 0)
        x1, y0 = at(PX, PX)
        kept = navitdraw._outline(tuple(ring), (x0, y0, x1, y1), 0)  # nothing is less than 0 apart: only the cutting
        points = set(zip(kept[0::2], kept[1::2]))
        self.assertLess(len(kept), len(ring) * .8)
        whole = list(zip(ring[0::2], ring[1::2]))
        for i, (x, y) in enumerate(whole):
            if x0 <= x <= x1 and y0 <= y <= y1:  # with those beside it: the way in and out of the picture is the same
                self.assertLessEqual({(x, y), *whole[max(0, i - 1):i + 2]}, points)
        self.assertEqual((kept[:2], kept[-2:]), (tuple(ring[:2]), tuple(ring[-2:])))
        near = (y1 - y0) / PX * 12
        fewer = navitdraw._outline(tuple(ring), (-1e9, -1e9, 1e9, 1e9), near)  # all in the box: those closer than that can go
        self.assertLess(len(fewer), len(ring) * .6)
        short = tuple(ring[:200])
        self.assertIs(navitdraw._outline(short, (x0, y0, x1, y1), 1e9), short)

    def test_it_looks_out_for_the_others_all_along(self):
        streets = [line(STREET, (10, 2 * n), (400, 2 * n)) for n in range(1, 201)]
        with mock.patch.object(navitdraw, "Manners") as manners:
            self.picture(*streets)
            few = manners.return_value.call_count
            self.picture(*streets, *[item(LAKE, [at(0, 0), at(99, 0), at(99, 99), at(0, 0)])] * 50)
        # the file's two entries, every 64th street while they are joined, each street's edge and the street
        self.assertEqual(few, 2 + 4 + 200 + 200)
        self.assertEqual(manners.return_value.call_count - few, few + 50)  # and each area

    def test_names(self):
        image, names = self.picture(town(CITY, 256, 100, "Příbram"),
                                    line(STREET, (50, 300), (450, 300), street="Žižkova"))
        self.assertEqual([n[0] for n in names], ["Příbram", "Žižkova"])
        _name, left, top, right, bottom = names[0]
        self.assertTrue(left < 256 < right and top < 100 < bottom)
        dark = [p for x in range(left, right) for y in range(top, bottom) if max(p := image.getpixel((x, y))) < 90]
        self.assertGreater(len(dark), 50)

    def test_no_name_is_cut_or_covers_another(self):
        towns = [town(VILLAGE, x, y, f"Village {x} {y}") for x in range(0, 513, 32) for y in range(0, 513, 16)]
        with mock.patch.object(navitdraw, "MOST_NAMES", 1000):
            _image, names = self.picture(*towns)
        self.assertGreater(len(names), 20)
        for i, (_name, left, top, right, bottom) in enumerate(names):
            self.assertTrue(left >= 0 and top >= 0 and right <= PX and bottom <= PX)
            for _other, left2, top2, right2, bottom2 in names[:i]:
                self.assertTrue(left >= right2 or right <= left2 or top >= bottom2 or bottom <= top2)

    def test_the_larger_town_and_road_come_first(self):
        towns = town(VILLAGE, 256, 100, "Village"), town(CITY, 250, 104, "City")
        roads = (line(STREET, (60, 300), (440, 300), street="Small Street"),
                 line(MOTORWAY, (60, 304), (440, 304), street="Motorway"))
        _image, names = self.picture(*towns, *roads)
        self.assertEqual([n[0] for n in names], ["City", "Motorway"])

    def test_not_more_names_than_can_be_read(self):
        streets = [line(STREET, (150, y), (350, y), street=f"Street {y}") for y in range(30, 500, 40)]
        _image, names = self.picture(*streets)
        self.assertEqual(len(names), navitdraw.MOST_NAMES)

    def test_a_street_in_pieces_is_named_once(self):
        pieces = [line(STREET, (x, 200), (x + 30, 200 + x % 7), street="Long Street") for x in range(120, 380, 40)]
        _image, names = self.picture(*pieces)
        self.assertEqual([n[0] for n in names], ["Long Street"])

    def test_names_the_font_cannot_write_are_left_out(self):
        words = {"Łódź": True, "Белград": True, "Αθήνα": True, "東京": False, "القاهرة": False, "ירושלים": False,
                 "दिल्ली": False}
        for word, shown in words.items():
            _image, names = self.picture(town(CITY, 256, 256, word))
            self.assertEqual([n[0] for n in names], [word] if shown else [], word)

    def test_nothing_here(self):
        file = NavitFile(self.map(item(LAKE, square(100, 100, 200, 200))))
        self.addCleanup(file.close)
        self.assertEqual(draw(file, Z, TX + 50, TY), (None, []))


class MannersTest(unittest.TestCase):
    """The clock and the sleep are made up: a nap takes as long as the others need to give the turn back."""

    def run_beside(self, waits: list[float], calls: int = 1, work: float = 0.0) -> list[float]:
        now, slept, waits = [100.0], [], iter(waits)

        def sleep(seconds):
            slept.append(seconds)
            now[0] += seconds + (next(waits, 0.0) if seconds == navitdraw.Manners.NAP else 0.0)
        clock = mock.Mock(perf_counter=lambda: now[0], sleep=sleep)
        with mock.patch.object(navitdraw, "time", clock), mock.patch.object(navitdraw.Manners, "OFF", False):
            between = navitdraw.Manners()
            for _ in range(calls):
                between()
                now[0] += work
        return slept

    def test_alone_it_only_looks(self):
        nap, rest = navitdraw.Manners.NAP, navitdraw.Manners.REST
        self.assertEqual(self.run_beside([]), [nap])
        self.assertEqual(self.run_beside([], calls=50, work=.0001), [nap, nap])  # not at every step
        self.assertEqual(self.run_beside([.005, .005]), [nap, rest, nap, rest, nap])  # until the others are done

    def test_it_goes_on_under_a_steady_load(self):
        slept = self.run_beside([.005] * 1000)
        self.assertEqual(slept.count(navitdraw.Manners.REST), navitdraw.Manners.RESTS)


class TilesTest(MapTest):
    def tiles(self, *items: bytes) -> NavitTiles:
        source = tilemaps.open_source(self.map(*items))
        self.addCleanup(source.close)
        return source

    def lake(self) -> NavitTiles:
        return self.tiles(item(LAKE, square(0, 0, 1024, 1024)))

    def test_an_imported_map(self):
        path = self.map(item(LAKE, square(0, 0, 1024, 1024)), file="Somewhere.bin")
        self.assertEqual(tilemaps.import_file(path, self.folder / "maps", keep_in_place=True), [path])
        moved, = tilemaps.import_file(path, self.folder / "maps", keep_in_place=False)
        source = tilemaps.open_source(moved)
        self.addCleanup(source.close)
        self.assertIsInstance(source, NavitTiles)
        self.assertEqual((source.title(), source.fmt), ("Somewhere", "png"))
        self.assertIn("OpenStreetMap", source.attribution)
        west, south, east, north = source.bounds
        self.assertTrue(-180 < west < east < 180 and -90 < south < north < 90)

    def test_the_tiles_are_pictures_and_missing_where_the_map_has_nothing(self):
        source = self.lake()
        for x in (TX, TX + 1):
            data = source.tile(Z, x, TY)
            self.assertEqual(tilemaps.sniff(data), "png")
            image = Image.open(io.BytesIO(data)).convert("RGB")
            self.assertEqual((image.size, image.getpixel((256, 256))), ((PX, PX), colour(navitdraw.AREAS, LAKE)))
        self.assertIsNone(source.tile(Z, TX + 50, TY))
        self.assertIsNone(source.tile(navitdraw.MIN_ZOOM - 1, 0, 0))
        self.assertIsNone(source.tile(navitdraw.MAX_ZOOM + 1, 0, 0))

    def test_at_night_the_same_picture_in_other_colours(self):
        source = self.tiles(item(WOOD, square(0, 0, 1024, 1024)), item(LAKE, square(100, 100, 200, 200)),
                            line(MOTORWAY, (0, 450), (512, 450)), town(CITY, 256, 300, "City"))
        with mock.patch.object(navitdraw, "draw", wraps=draw) as drawing:
            day, night = (Image.open(io.BytesIO(data)) for data in (source.tile(Z, TX, TY), source.night_tile(Z, TX, TY)))
            self.assertEqual(drawing.call_count, 1)
        self.assertEqual(day.tobytes(), night.tobytes())
        night = night.convert("RGB")
        for place, row, rows, colours in (((20, 20), WOOD, navitdraw.AREAS, navitdraw.NIGHT_AREAS),
                                          ((150, 150), LAKE, navitdraw.AREAS, navitdraw.NIGHT_AREAS),
                                          ((256, 450), MOTORWAY, navitdraw.LINES, navitdraw.NIGHT_LINES)):
            at_night = next(c for c, r in zip(colours, rows, strict=True) if row in r[0])
            self.assertEqual(night.getpixel(place), rgb(at_night))
        self.assertIn(rgb(navitdraw.NIGHT_TEXT), {c for _n, c in night.getcolors(9999)})
        self.assertIsNone(source.night_tile(Z, TX + 50, TY))
        with self.assertRaises(ValueError):
            navitdraw.at_night(b"\x89PNG\r\n\x1a\n" + b"another picture" * 20)

    def test_night_colours_are_dark_and_readable(self):
        def light(colour: str) -> float:
            parts = [c / 255 / 12.92 if c <= 10 else ((c / 255 + .055) / 1.055) ** 2.4 for c in rgb(colour)]
            return sum(w * c for w, c in zip((.2126, .7152, .0722), parts))

        def contrast(a: str, b: str) -> float:
            low, high = sorted((light(a), light(b)))
            return (high + .05) / (low + .05)
        self.assertGreater(contrast(navitdraw.NIGHT_TEXT, navitdraw.NIGHT_HALO), 7)
        for colour in (navitdraw.NIGHT_GROUND, *navitdraw.NIGHT_AREAS):
            self.assertLess(light(colour), .05, colour)
            self.assertGreater(contrast(navitdraw.NIGHT_TEXT, colour), 4.5, colour)
        roads = [n for row, n in zip(navitdraw.LINES, navitdraw.NIGHT_LINES, strict=True) if row[4]]
        seen = [contrast(n, navitdraw.NIGHT_GROUND) for n in roads]
        self.assertEqual(seen, sorted(seen))  # the larger the road, the brighter
        self.assertGreater(seen[1], 2)
        self.assertGreater(seen[-1], 4)

    def test_the_night_tiles_have_an_address_of_their_own(self):
        server = tilemaps.TileServer()
        self.addCleanup(server.close)
        [(url, source)], _failed = server.set_maps([str(self.map(item(LAKE, square(0, 0, 1024, 1024))))])
        for address, expected in ((url, source.tile(Z, TX, TY)), (server.night_url(url), source.night_tile(Z, TX, TY))):
            for again in ("", "?again"):
                with urllib.request.urlopen(address.format(s=server.ports[0], z=Z, x=TX, y=TY) + again, timeout=5) as r:
                    self.assertEqual(r.read(), expected)
        self.assertNotEqual(source.tile(Z, TX, TY), source.night_tile(Z, TX, TY))

    def test_a_name_across_the_edge_of_two_tiles_is_whole(self):
        source = self.tiles(town(CITY, PX, 256, "Between"))
        for x, column in ((TX, PX - 12), (TX + 1, 12)):
            image = Image.open(io.BytesIO(source.tile(Z, x, TY))).convert("RGB")
            near = image.crop((column - 12, 236, column + 12, 276))
            self.assertTrue(any(max(c) < 90 for _n, c in near.getcolors(9999)), x)

    def test_a_damaged_map_is_a_map_error(self):
        path = self.map(item(LAKE, square(0, 0, 1024, 1024)))
        with mock.patch.object(navitmap.NavitFile, "items", side_effect=navitmap.NavitError("damaged")):
            source = tilemaps.open_source(path)
            self.addCleanup(source.close)
            for _ in range(2):  # and the next one gets its turn
                with self.assertRaises(tilemaps.MapError):
                    source.tile(Z, TX, TY)
        self.assertIsNotNone(source.tile(Z, TX, TY))
        data = path.read_bytes()
        path.write_bytes(data[:40] + b"\xff" * 60 + data[100:])
        with self.assertRaises(tilemaps.MapError):
            tilemaps.open_source(path).tile(Z, TX, TY)

    def test_finished_tiles_are_kept_but_not_without_end(self):
        source = self.lake()
        with mock.patch.object(navitdraw, "draw", wraps=draw) as drawing:
            for x, y in ((0, 0), (1, 0), (0, 1), (1, 1), (0, 0)):
                source.tile(Z, TX + x, TY + y)
            self.assertEqual(drawing.call_count, 1)
            source.KEEP = 1
            source.tile(Z, TX + 2, TY)
            self.assertEqual(list(source._done), [(Z, TX // 2 + 1, TY // 2)])
            source.tile(15, 2 * TX, 2 * TY)
            self.assertEqual(list(source._done), [(15, TX, TY)])

    def threads(self, source: NavitTiles, tiles: list) -> tuple[list, list]:
        """The first tile's drawing goes on until the others have asked, one after the other: the blocks in the order
        they were drawn, and the results."""
        drawn, results, at_once, most = [], [None] * len(tiles), [0], [0]
        started, go_on = threading.Event(), threading.Event()
        real = source._draw

        def slow(*block):
            at_once[0] += 1
            most[0] = max(most[0], at_once[0])
            drawn.append(block)
            if len(drawn) == 1:
                started.set()
                self.assertTrue(go_on.wait(10))
            try:
                return real(*block)
            finally:
                at_once[0] -= 1

        def ask(i):
            with contextlib.suppress(tilemaps.MapError):  # closed under way
                results[i] = source.tile(*tiles[i])

        source._draw = slow
        running = []
        for i in range(len(tiles)):
            running.append(threading.Thread(target=ask, args=(i,), daemon=True))
            running[-1].start()
            if i == 0:
                self.assertTrue(started.wait(10))
            while i and len(source._waiting) < i:
                running[-1].join(.001)
        yield drawn, results
        go_on.set()
        for thread in running:
            thread.join(10)
            self.assertFalse(thread.is_alive())
        self.assertEqual(most[0], 1)

    def test_one_picture_at_a_time_and_the_newest_request_first(self):
        source = self.lake()
        for drawn, results in self.threads(source, [(Z, TX + i, TY) for i in (0, 10, 20, 30, 1)]):
            pass
        self.assertEqual([(b[1] - TX // 2) * 2 for b in drawn], [0, 30, 20, 10])  # 1 is in the first picture
        self.assertEqual([r is not None for r in results], [True, False, False, False, True])

    def test_closing_lets_go_of_those_who_wait(self):
        source = self.lake()
        for drawn, results in self.threads(source, [(Z, TX + i, TY) for i in (0, 10, 20)]):
            source.close()
        self.assertEqual(len(drawn), 1)
        self.assertEqual(results[1:], [None, None])
        self.assertIsNone(source.tile(Z, TX, TY))

    def test_under_the_picture_maps_in_the_automatic_order(self):
        source = self.lake()
        topo = tilemaps.TileSource(Path("topo.mbtiles"), max_zoom=14, bounds=(14, 49, 15, 50))
        world = tilemaps.TileSource(Path("world.mbtiles"), max_zoom=8)
        for maps in ([source, topo, world], [topo, world, source]):
            order = [maps[i] for i in tilemaps.draw_order(maps)]
            self.assertEqual([order.index(m) for m in (source, world, topo)], [0, 1, 2])
        self.assertEqual(tilemaps.draw_order([source, topo], auto=False), [1, 0])  # the user's order: as it is


if __name__ == "__main__":
    unittest.main()
