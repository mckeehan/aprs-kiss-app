"""Maps in PDF files: where a page lies (both ways of writing it), the projections, and the map drawn as tiles. The
PDFs are made here."""

import contextlib
import io
import math
import sqlite3
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

from aprs_kiss_core import geopdf, pdfdraw, pdfread, projections, tilemaps
from aprs_kiss_core.geopdf import GeoPdfError
from aprs_kiss_core.projections import NAD27, ProjectionError

try:
    from PIL import Image
except ImportError:  # the core's CI has no Pillow
    Image = None
CAN_DRAW = Image is not None
if CAN_DRAW and sys.platform != "darwin":
    try:
        pdfdraw._pdfium()
    except pdfdraw.DrawError:
        CAN_DRAW = False

UTM13 = ('PROJCS["NAD 1983 UTM Zone 13N",GEOGCS["GCS_North_American_1983",DATUM["D_North_American_1983",'
         'SPHEROID["GRS_1980",6378137.0,298.257222101]],PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]],'
         'PROJECTION["Transverse_Mercator"],PARAMETER["False_Easting",500000.0],PARAMETER["False_Northing",0.0],'
         'PARAMETER["Central_Meridian",-105.0],PARAMETER["Scale_Factor",0.9996],PARAMETER["Latitude_Of_Origin",0.0],'
         'UNIT["Meter",1.0]]')
# the sheet of these tests: 400 × 500 points, its map 300 × 400 at (50, 60), 10 m to a point
WIDTH, HEIGHT, MAP = 400, 500, (50, 60, 350, 460)
EAST, NORTH, SCALE = 470_000.0, 4_420_000.0, 10.0
# a white page, grey margins, the map yellow with a red square whose corner is at (100, 110)
DRAWING = (b".5 g 0 0 400 500 re f 1 1 0 rg 50 60 300 400 re f 1 0 0 rg 100 110 60 60 re f ")


def make_pdf(objects: list[bytes], tail: bytes = b"") -> bytes:
    """Object 1 is the catalog."""
    out, places = bytearray(b"%PDF-1.6\n"), []
    for i, body in enumerate(objects, 1):
        places.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    table = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % at for at in places)
    return bytes(out + b"trailer<</Size %d/Root 1 0 R%s>>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, tail, table))


def packed_pdf(objects: list[bytes]) -> bytes:
    """The same objects in a packed stream, with a table that is a stream too (PDF 1.5). Streams stay outside."""
    out, places = bytearray(b"%PDF-1.6\n"), {}
    inside = [(n, body) for n, body in enumerate(objects, 1) if b"stream" not in body]
    for n, body in enumerate(objects, 1):
        if b"stream" in body:
            places[n] = len(out)
            out += b"%d 0 obj\n" % n + body + b"\nendobj\n"
    heads, bodies = b"", b""
    for n, body in inside:
        heads += b"%d %d " % (n, len(bodies))
        bodies += body + b"\n"
    data = zlib.compress(heads + bodies)
    pack, table = len(objects) + 1, len(objects) + 2
    places[pack] = len(out)
    out += b"%d 0 obj\n<</Type/ObjStm/N %d/First %d/Filter/FlateDecode/Length %d>>stream\n" % (
        pack, len(inside), len(heads), len(data)) + data + b"\nendstream\nendobj\n"
    places[table] = len(out)
    order = {n: i for i, (n, _) in enumerate(inside)}
    rows, last = b"", bytes(6)
    for n in range(table + 1):
        row = (b"\2" + pack.to_bytes(4, "big") + bytes([order[n]]) if n in order
               else b"\1" + places[n].to_bytes(4, "big") + b"\0" if n in places else bytes(6))
        rows += b"\2" + bytes((a - b) & 255 for a, b in zip(row, last))  # PNG predictor "up"
        last = row
    data = zlib.compress(rows)
    return bytes(out + b"%d 0 obj\n<</Type/XRef/Size %d/W[1 4 1]/Root 1 0 R/Filter/FlateDecode/DecodeParms"
                 b"<</Predictor 12/Columns 6>>/Length %d>>stream\n" % (table, table + 1, len(data)) + data
                 + b"\nendstream\nendobj\nstartxref\n%d\n%%%%EOF\n" % places[table])


def place(x: float, y: float) -> tuple[float, float]:
    """Where a point of the page lies, worked out apart from the code under test."""
    return projections.utm(13).inverse(EAST + SCALE * (x - 50), NORTH + SCALE * (y - 60))


def viewport(box=MAP, wkt: str = UTM13, gcs: bytes | None = None, flip: bool = False, name: bytes = b"Layers") -> bytes:
    x1, y1, x2, y2 = box
    corners = [(x1, y1), (x1, y2), (x2, y2), (x2, y1)]
    gpts = b" ".join(b"%.9f %.9f" % place(*c) for c in corners)
    lpts = b"0 1 0 0 1 0 1 1" if flip else b"0 0 0 1 1 1 1 0"
    if flip:  # as Esri writes it: from the top
        y1, y2 = y2, y1
    gcs = gcs if gcs is not None else b"/GCS<</Type/PROJCS/WKT(" + wkt.encode() + b")>>"
    return (b"<</Type/Viewport/Name(%s)/BBox[%d %d %d %d]/Measure<</Type/Measure/Subtype/GEO/Bounds[%s]/GPTS[%s]"
            b"/LPTS[%s]%s>>>>" % (name, x1, y1, x2, y2, lpts, gpts, lpts, gcs))


def terrago(projection: bytes | None = None, matrix: bool = True, neatline: bytes | None = None) -> bytes:
    projection = projection or (b"<</Type/Projection/ProjectionType(UT)/Zone 13/Hemisphere(N)/Datum(NAR-A)/Units(M)>>")
    where = (b"/CTM[(%f)(0)(0)(%f)(%f)(%f)]" % (SCALE, SCALE, EAST - 50 * SCALE, NORTH - 60 * SCALE) if matrix else
             b"/Registration[[(50)(60)(%f)(%f)][(350)(460)(%f)(%f)]]" % (EAST, NORTH, EAST + 3000, NORTH + 4000))
    line = neatline if neatline is not None else b"/Neatline[(50)(60)(50)(460)(350)(460)(350)(60)]"
    return b"<</Type/LGIDict/Version(2.3)/Description(Map Layers)/Projection " + projection + where + line + b">>"


def sheet_objects(geo: bytes, page: bytes = b"", drawing: bytes = DRAWING) -> list[bytes]:
    return [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1/MediaBox[0 0 400 500]>>",
            b"<</Type/Page/Parent 2 0 R/Contents 4 0 R/Resources<<>>" + page + geo + b">>",
            b"<</Length %d>>stream\n" % len(drawing) + drawing + b"\nendstream"]


class Folder(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def file(self, data: bytes, name: str = "map.pdf") -> Path:
        path = self.folder / name
        path.write_bytes(data)
        return path

    def sheet(self, data: bytes) -> geopdf.Sheet:
        with pdfread.Pdf(self.file(data)) as pdf:
            return geopdf.find_sheet(pdf)

    def assertPlaced(self, sheet: geopdf.Sheet, metres: float = 0.05):
        for point in ((50, 60), (350, 460), (200, 300)):
            lat, lon = sheet.place(*point)
            want = place(*point)
            off = math.hypot((lat - want[0]) * 111_000, (lon - want[1]) * 85_000)
            self.assertLess(off, metres, point)

    def assertFails(self, code: str, data: bytes):
        with self.assertRaises(GeoPdfError) as err:
            geopdf.convert(self.file(data), self.folder / "out.mbtiles")
        self.assertEqual(err.exception.code, code, err.exception)
        self.assertEqual([p.name for p in self.folder.iterdir()], ["map.pdf"])  # nothing left behind


class ProjectionsTest(unittest.TestCase):
    """Against values from PROJ 9."""

    def check(self, crs, lat, lon, x, y, within=0.01):
        px, py = crs.project(lat, lon)
        self.assertAlmostEqual(px, x, delta=within)
        self.assertAlmostEqual(py, y, delta=within)
        back = crs.inverse(*crs.forward(lat, lon))
        self.assertAlmostEqual(back[0], lat, places=7)
        self.assertAlmostEqual(back[1], lon, places=7)

    def test_known_values(self):
        for values in KNOWN:
            with self.subTest(values[0]):
                text, *rest = values
                self.check(projections.from_epsg(text) if isinstance(text, int) else projections.from_wkt(text), *rest)

    def test_nad27(self):
        lat, lon = NAD27.to_wgs84(40.0, -105.375)
        self.assertAlmostEqual(lat, 39.9999737, places=6)
        self.assertAlmostEqual(lon, -105.3755840, places=6)
        back = NAD27.from_wgs84(lat, lon)
        self.assertAlmostEqual(back[0], 40.0, places=8)
        self.assertAlmostEqual(back[1], -105.375, places=8)

    def test_refused(self):
        for text in (UTM13.replace("D_North_American_1983", "D_S_JTSK"), UTM13.replace("Transverse_Mercator", "Krovak"),
                     UTM13.replace('"Greenwich",0.0', '"Paris",2.337'), "", "PROJCS[", 'PROJCS["x"]',
                     'LOCAL_CS["x"]', UTM13.replace("0.9996", "zero")):
            with self.subTest(text[:60]), self.assertRaises(ProjectionError):
                projections.from_wkt(text)
        for code in (5514, 32661, 0):
            with self.assertRaises(ProjectionError):
                projections.from_epsg(code)


def conic(kind: str, datum: str = "D_North_American_1983", extra: str = "", unit: str = '"Meter",1.0') -> str:
    return (f'PROJCS["x",GEOGCS["g",DATUM["{datum}",SPHEROID["GRS_1980",6378137.0,298.257222101]],'
            f'PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]],PROJECTION["{kind}"],{extra}UNIT[{unit}]]')


LCC = ('PARAMETER["False_Easting",2000000.0],PARAMETER["False_Northing",500000.0],'
       'PARAMETER["Central_Meridian",-120.0],PARAMETER["Standard_Parallel_1",37.5],'
       'PARAMETER["Standard_Parallel_2",39.0],PARAMETER["Latitude_Of_Origin",37.0],')
AEA = ('PARAMETER["Central_Meridian",-96.0],PARAMETER["Standard_Parallel_1",29.5],'
       'PARAMETER["Standard_Parallel_2",45.5],PARAMETER["Latitude_Of_Origin",23.0],')
MERC = ('PARAMETER["Central_Meridian",-100.0],PARAMETER["Standard_Parallel_1",41.0],')
POLY = ('PARAMETER["Central_Meridian",-105.0],PARAMETER["Latitude_Of_Origin",30.0],')
TM = ('PARAMETER["False_Easting",2624666.6666667],PARAMETER["Central_Meridian",-117.0],'
       'PARAMETER["Scale_Factor",0.9996],PARAMETER["Latitude_Of_Origin",41.0],')
FOOT = '"Foot_US",0.3048006096012192'
KNOWN = [
    (32613, 39.9, -105.3, 474354.753, 4416701.359),
    (32733, -33.9, 18.4, 814420.331, 6243724.840),
    (3857, 50, 14.4, 1603000.667, 6446275.841),
    (conic("Lambert_Conformal_Conic",extra=LCC), 38.5, -121.5, 1869166.515, 667544.798),
    (conic("Albers",extra=AEA), 40, -105, -760465.745, 1923013.980),
    (conic("Mercator",extra=MERC), 40, -105, -420675.926, 3656912.943),
    (conic("Polyconic",extra=POLY), 40, -105.3, -25618.109, 1109458.743),
    (conic("Transverse_Mercator",extra=TM,unit=FOOT), 43, -116.5, 2758374.446, 728932.306),
]


class PdfReadTest(Folder):
    def test_values(self):
        data = (b"<</A#20b(a\\(b\\)\\101\\n(c))/H<4A4b5>/N[1 -2.5 +3 .5 null true]/R 12 0 R/D<</X/Y>> % comment\n/Z 1>>")
        self.assertEqual(pdfread._Parser(data).value(), {
            "A b": b"a(b)A\n(c)", "H": b"JKP", "N": [1, -2.5, 3, .5, None, True], "R": pdfread.Ref(12, 0),
            "D": {"X": "Y"}, "Z": 1})

    def test_written_and_read(self):
        value = {"A b": [pdfread.Name("x/y"), b"\0(", 1.5, -3, None, True, pdfread.Ref(4, 0)], "D": {"k": []}}
        self.assertEqual(pdfread._Parser(pdfread.written(value)).value(), value)

    def test_damaged_table(self):
        """The objects are found without the table."""
        data = make_pdf(sheet_objects(b"/VP[" + viewport() + b"]"))
        for broken in (data.replace(b"startxref", b"startxxxx"), data.replace(b"\nxref\n", b"\nxrex\n"),
                       data[:data.index(b"trailer")], b"junk\n" + data):
            self.assertPlaced(self.sheet(broken))

    def test_not_a_pdf(self):
        for data in (b"", b"%PDF-1.4", b"hello", b"%PDF-1.6\n" + b"<<" * 5000, b"%PDF-1.6\n1 0 obj" + b"[" * 5000,
                     b"%PDF-1.5\n1 0 obj<</Type/Catalog/Pages 1 0 R>>endobj\ntrailer<</Root 1 0 R>>"):
            with self.subTest(data[:30]), self.assertRaises((pdfread.PdfError, GeoPdfError)):
                self.sheet(data)

    def test_too_large(self):
        """A little file that unpacks into a lot."""
        bomb = zlib.compress(bytes(4_000_000))
        objects = [*sheet_objects(b""), b"<</Filter/FlateDecode/Length %d>>stream\n" % len(bomb) + bomb + b"\nendstream"]
        with (pdfread.Pdf(self.file(make_pdf(objects))) as pdf, mock.patch.object(pdfread, "MAX_UNPACKED", 1_000_000),
              self.assertRaises(pdfread.PdfError)):
            pdf.unpacked(pdf.get(pdfread.Ref(5, 0)))

    def test_every_byte_damaged(self):
        """Whatever is wrong in a file, it is a PdfError or a GeoPdfError, nothing else."""
        data = packed_pdf(sheet_objects(b"/VP[" + viewport() + b"]"))
        plain = make_pdf(sheet_objects(b"/LGIDict " + terrago()))
        for source in (data, plain):
            for at in range(9, len(source), 7):
                for new in (b"\0", b"<", b"9"):
                    with contextlib.suppress(pdfread.PdfError, GeoPdfError, ProjectionError):
                        self.sheet(source[:at] + new + source[at + 1:])


class PlacingTest(Folder):
    def test_iso(self):
        for flip in (False, True):
            for make in (make_pdf, packed_pdf):
                with self.subTest(flip=flip, make=make.__name__):
                    sheet = self.sheet(make(sheet_objects(b"/VP[" + viewport(flip=flip) + b"]")))
                    self.assertPlaced(sheet)
                    self.assertEqual(sorted((round(x), round(y)) for x, y in sheet.edge),
                                     [(50, 60), (50, 460), (350, 60), (350, 460)])

    def test_epsg_and_none(self):
        self.assertPlaced(self.sheet(make_pdf(sheet_objects(b"/VP[" + viewport(gcs=b"/GCS<</EPSG 26913>>") + b"]"))))
        # only degrees: good enough for a small map
        self.assertPlaced(self.sheet(make_pdf(sheet_objects(b"/VP[" + viewport(gcs=b"") + b"]"))), metres=25)

    def test_terrago(self):
        for geo in (terrago(), terrago(matrix=False), b"[" + terrago() + b"]"):
            sheet = self.sheet(make_pdf(sheet_objects(b"/LGIDict " + geo)))
            self.assertPlaced(sheet)
            self.assertEqual(len(sheet.edge), 4)

    def test_no_neatline(self):
        sheet = self.sheet(make_pdf(sheet_objects(b"/LGIDict " + terrago(neatline=b""))))
        self.assertEqual(sorted(sheet.edge), [(0, 0), (0, 500), (400, 0), (400, 500)])  # the whole page

    def test_largest_map(self):
        """The small overview beside the map is not the map."""
        small = viewport(box=(360, 10, 390, 40), name=b"Overview")
        for order in (small + viewport(), viewport() + small):
            sheet = self.sheet(make_pdf(sheet_objects(b"/VP[" + order + b"]")))
            self.assertEqual(sheet.title, "Layers")

    def test_first_page_with_a_map(self):
        objects = sheet_objects(b"/VP[" + viewport() + b"]")
        objects[1] = b"<</Type/Pages/Kids[5 0 R 3 0 R]/Count 2/MediaBox[0 0 400 500]>>"
        self.assertEqual(self.sheet(make_pdf([*objects, b"<</Type/Page/Parent 2 0 R>>"])).page, 1)

    def test_quadrangle(self):
        """US Topo: the frame takes in the margins; the map is the 7.5-minute quadrangle inside."""
        crs = projections.utm(13)
        corners = [crs.forward(lat, lon) for lat in (39.86, 40.015) for lon in (-105.395, -105.23)]
        west, east = min(c[0] for c in corners), max(c[0] for c in corners)
        south, north = min(c[1] for c in corners), max(c[1] for c in corners)
        gpts = b" ".join(b"%.7f %.7f" % crs.inverse(x, y)
                         for x, y in ((west, south), (west, north), (east, north), (east, south)))
        frame = (b"<</Name(Map Layers)/BBox[0 0 400 500]/Measure<</Subtype/GEO/GPTS[" + gpts + b"]/GCS<</WKT("
                 + UTM13.encode() + b")>>>>>>")
        other = b"<</Name(Quadrangle Location)>>"
        sheet = self.sheet(make_pdf(sheet_objects(b"/VP[" + frame + other + b"]")))
        places = [sheet.place(*p) for p in sheet.edge]
        for values, want in (([p[0] for p in places], (39.875, 40.0)), ([p[1] for p in places], (-105.375, -105.25))):
            self.assertAlmostEqual(min(values), want[0], places=5)
            self.assertAlmostEqual(max(values), want[1], places=5)
        # the same frame on a map that is no quadrangle stays whole
        self.assertEqual(len(self.sheet(make_pdf(sheet_objects(b"/VP[" + frame + b"]"))).edge), 4)

    def test_refused(self):
        self.assertFails("nogeo", make_pdf(sheet_objects(b"")))
        self.assertFails("projection", make_pdf(sheet_objects(b"/VP[" + viewport(
            wkt=UTM13.replace("D_North_American_1983", "D_OSGB_1936")) + b"]")))
        self.assertFails("projection", make_pdf(sheet_objects(b"/LGIDict " + terrago(
            b"<</ProjectionType(XX)/Datum(WGE)/Units(M)>>"))))
        self.assertFails("password", make_pdf(sheet_objects(b"/VP[" + viewport() + b"]"),
                                              b"/Encrypt<</Filter/Standard/V 1/R 2/P -4>>"))
        self.assertFails("read", make_pdf(sheet_objects(b"/VP[" + viewport(box=(50, 60, 50, 460)) + b"]")))
        self.assertFails("read", b"%PDF-1.6\nnothing in it")

    def test_wrong_points(self):
        """Points that do not fit the projection would put the map somewhere else."""
        geo = viewport().replace(b"/LPTS[0 0 0 1 1 1 1 0]", b"/LPTS[0 0 0 1 1 0.5 1 0]")
        self.assertFails("projection", make_pdf(sheet_objects(b"/VP[" + geo + b"]")))


@unittest.skipUnless(CAN_DRAW, "nothing to draw PDFs with here")
class ConvertTest(Folder):
    def convert(self, data: bytes) -> tilemaps.TileSource:
        target = self.folder / "out.mbtiles"
        geopdf.convert(self.file(data), target)
        source = tilemaps.open_source(target)
        self.addCleanup(source.close)
        return source

    def color(self, source: tilemaps.TileSource, x: float, y: float, zoom: int | None = None) -> tuple:
        """The map's colour at the place of a point of the page; (): nothing there."""
        zoom = source.max_zoom if zoom is None else zoom
        px, py = geopdf._to_pixels(*place(x, y), zoom)
        data = source.tile(zoom, int(px) // 256, int(py) // 256)
        if data is None:
            return ()
        with Image.open(io.BytesIO(data)) as tile:
            rgba = tile.convert("RGBA").getpixel((int(px) % 256, int(py) % 256))
        return tuple(round(v / 255) for v in rgba[:3]) if rgba[3] else ()

    def assertDrawn(self, source: tilemaps.TileSource):
        red, yellow = (1, 0, 0), (1, 1, 0)
        for point, color in (((102, 112), red), ((158, 168), red), ((98, 112), yellow), ((102, 108), yellow),
                             ((162, 168), yellow), ((158, 172), yellow), ((52, 62), yellow), ((348, 458), yellow),
                             ((48, 62), ()), ((52, 58), ()), ((352, 458), ()), ((348, 462), ())):
            self.assertEqual(self.color(source, *point), color, point)

    def test_both_encodings(self):
        for geo in (b"/VP[" + viewport() + b"]", b"/LGIDict " + terrago()):
            with self.subTest(geo[:10]):
                source = self.convert(make_pdf(sheet_objects(geo)))
                self.assertDrawn(source)
                west, south, east, north = source.bounds
                self.assertAlmostEqual(south, min(place(50, 60)[0], place(350, 60)[0]), places=5)
                self.assertAlmostEqual(north, max(place(50, 460)[0], place(350, 460)[0]), places=5)
                self.assertLess(west, east)
                for zoom in range(source.min_zoom + 2, source.max_zoom):
                    self.assertEqual(self.color(source, 130, 140, zoom), (1, 0, 0), zoom)
                self.assertEqual(self.color(source, 200, 300, source.min_zoom), (1, 1, 0))

    def test_turned_and_cropped(self):
        """/Rotate, /CropBox and /UserUnit change how the page is shown, not where the map lies."""
        for page in (b"/Rotate 90", b"/Rotate 180", b"/Rotate -90", b"/CropBox[20 30 380 480]",
                     b"/Rotate 90/CropBox[20 30 390 470]", b"/UserUnit 2"):
            with self.subTest(page):
                self.assertDrawn(self.convert(make_pdf(sheet_objects(b"/VP[" + viewport() + b"]", page))))

    def test_hidden_layers(self):
        """What the map has switched off stays off: a layer, a combination of layers, a picture."""
        drawing = (DRAWING + b"/OC /A BDC 0 0 1 rg 200 200 20 20 re f EMC /OC /B BDC 0 0 1 rg 240 200 20 20 re f EMC "
                   b"/OC /C BDC 0 0 1 rg 200 260 20 20 re f EMC q 20 0 0 20 280 200 cm /X Do Q ")
        objects = sheet_objects(b"/VP[" + viewport() + b"]", drawing=drawing)
        objects[0] = b"<</Type/Catalog/Pages 2 0 R/OCProperties<</OCGs[5 0 R 6 0 R]/D<</OFF[5 0 R]>>>>>>"
        objects[2] = objects[2].replace(b"/Resources<<>>", b"/Resources<</XObject<</X 8 0 R>>/Properties"
                                                           b"<</A 5 0 R/B 7 0 R/C 6 0 R>>>>")
        form = b"0 0 1 rg 0 0 1 1 re f"
        objects += [b"<</Type/OCG/Name(photo)>>", b"<</Type/OCG/Name(roads)>>",
                    b"<</Type/OCMD/OCGs[6 0 R 5 0 R]/P/AllOn>>",
                    b"<</Type/XObject/Subtype/Form/BBox[0 0 1 1]/OC 5 0 R/Length %d>>stream\n" % len(form) + form
                    + b"\nendstream"]
        for make in (make_pdf, packed_pdf):
            with self.subTest(make.__name__):
                source = self.convert(make(objects))
                for point in ((210, 210), (250, 210), (290, 210)):
                    self.assertEqual(self.color(source, *point), (1, 1, 0), point)
                self.assertEqual(self.color(source, 210, 270), (0, 0, 1))  # the one that is on

    def test_stopped(self):
        seen = []

        def progress(done: float) -> bool:
            seen.append(done)
            return len(seen) < 2
        with self.assertRaises(GeoPdfError) as err:
            geopdf.convert(self.file(make_pdf(sheet_objects(b"/LGIDict " + terrago()))), self.folder / "o.mbtiles",
                           progress)
        self.assertEqual(err.exception.code, "cancelled")
        self.assertEqual([p.name for p in self.folder.iterdir()], ["map.pdf"])

    def test_progress(self):
        seen = []
        geopdf.convert(self.file(make_pdf(sheet_objects(b"/LGIDict " + terrago()))), self.folder / "o.mbtiles",
                       lambda done: seen.append(done) is None)
        self.assertEqual(seen, sorted(seen))
        self.assertEqual(seen[0], 0)
        self.assertLessEqual(seen[-1], 1)

    def test_import_and_remove(self):
        maps = self.folder / "maps"
        data = make_pdf(sheet_objects(b"/VP[" + viewport() + b"]"), b"/Info<</Title(Trail map of N0CALL)>>")
        source = self.file(data)
        maps.mkdir()
        (maps / "old.mbtiles.part").write_bytes(b"x")  # from an app closed half way
        found, = tilemaps.import_file(source, maps, keep_in_place=True)
        self.assertEqual([p.name for p in maps.iterdir()], ["map.mbtiles"])
        self.assertTrue(source.exists())
        opened = tilemaps.open_source(found)
        self.assertEqual(opened.title(), "Trail map of N0CALL")
        self.assertFalse(opened.drawn)
        opened.close()
        again, = tilemaps.import_file(source, maps, keep_in_place=False)  # a phone: the picker's copy goes
        self.assertFalse(source.exists())
        self.assertNotEqual(again, found)
        for path in (found, again):
            tilemaps.remove_map(path, maps)
        self.assertEqual(list(maps.iterdir()), [])

    def test_full_disk(self):
        with (mock.patch.object(geopdf, "_draw", side_effect=sqlite3.OperationalError("database or disk is full")),
              self.assertRaises(OSError)):
            geopdf.convert(self.file(make_pdf(sheet_objects(b"/LGIDict " + terrago()))), self.folder / "o.mbtiles")


class ImportErrorsTest(Folder):
    def test_codes(self):
        """What the settings show (map_err_…)."""
        with self.assertRaises(tilemaps.MapError) as err:
            tilemaps.import_file(self.file(make_pdf(sheet_objects(b""))), self.folder / "maps", keep_in_place=False)
        self.assertEqual(err.exception.code, "nogeo")
        self.assertTrue((self.folder / "map.pdf").exists())

    def test_nothing_to_draw_with(self):
        with (mock.patch.object(pdfdraw, "open_page", side_effect=pdfdraw.DrawError("nodraw")),
              mock.patch.dict(sys.modules, {} if Image else {"PIL": mock.MagicMock()}),
              self.assertRaises(GeoPdfError) as err):
            geopdf.convert(self.file(make_pdf(sheet_objects(b"/LGIDict " + terrago()))), self.folder / "o.mbtiles")
        self.assertEqual(err.exception.code, "nodraw")


if __name__ == "__main__":
    unittest.main()
