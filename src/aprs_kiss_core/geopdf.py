"""Maps in PDF files with position data (GeoPDF): US Topo and Forest Service sheets, maps made for Avenza, …

Such a map is converted once, when it is imported: its page is drawn in the map's own projection (Web Mercator), cut
into tiles and kept as an MBTiles file (tilemaps), which the app then shows like any other. So nothing slow or fragile
runs while the map is used, and a phone needs memory for one piece of the sheet at a time.

Where the page lies is written in one of two ways:

- ISO 32000 (Adobe, Esri, GDAL): the page's /VP viewports with a /Measure of subtype /GEO: pairs of points, /GPTS in
  degrees and /LPTS in the viewport, and the projection (/GCS) in which the page is straight;
- OGC / TerraGo (older USGS sheets and its scanned historical ones): /LGIDict with a matrix (/CTM) or points
  (/Registration) from the page to the coordinates of /Projection, and the map's edge (/Neatline).

A page may have several maps (the sheet and small overviews): the one that takes the most paper is used, of the first
page that has any. What lies outside its edge stays transparent, so sheets join up.
"""

from __future__ import annotations

import contextlib
import errno
import io
import logging
import math
import os
import re
import sqlite3
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from . import pdfdraw, pdfread, projections
from .pdfdraw import Matrix, invert, multiply
from .projections import Crs, ProjectionError

_LOGGER = logging.getLogger(__name__)

Point = tuple[float, float]


class GeoPdfError(Exception):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code  # "nogeo", "projection", "password", "nodraw", "read", "cancelled"


MAX_FILE = 1 << 30  # bytes
MAX_SHEET = 20_000.0  # points each way: 7 metres of paper
PX = 256
BLOCK = 8  # tiles each way drawn as one picture (16 MB)
DPI = 270  # the sheet is drawn at about this many dots per inch: fine print stays readable
TOP_ZOOM = 18
MAX_TILES = 4000  # of the most detailed zoom; a larger sheet gets a zoom less
STRAIGHT = 0.5  # pixels: how far a piece drawn with one matrix may be off
MAX_MISFIT = 0.004  # of the map's size: how far its own points may be off


@dataclass
class Sheet:
    """A map on a page and where it lies."""

    page: int
    crs: Crs
    to_crs: Matrix  # the page's coordinates (points) to the projection's
    edge: list[Point]  # around the map, in the page's coordinates
    title: str = ""
    box: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)  # the page: what of it is shown,
    turn: int = 0  # its /Rotate in quarters
    unit: float = 1.0  # and its /UserUnit

    def place(self, x: float, y: float) -> Point:
        """(latitude, longitude) of a point of the page."""
        return self.crs.inverse(*_apply(self.to_crs, x, y))


def _apply(m: Matrix, x: float, y: float) -> Point:
    return m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]


def _numbers(pdf: pdfread.Pdf, value: Any) -> list[float]:
    """The numbers of an array (TerraGo writes them as strings)."""
    out = []
    for item in pdf.get(value) or ():
        item = pdf.get(item)
        if isinstance(item, bytes):
            item = item.decode("latin-1")
        number = float(item)
        if not math.isfinite(number) or abs(number) > 1e12:
            raise ValueError("a number out of range")
        out.append(number)
    return out


def _text(pdf: pdfread.Pdf, value: Any) -> str:
    value = pdf.get(value)
    if isinstance(value, bytes):
        if value[:2] in (b"\xfe\xff", b"\xff\xfe"):
            return value.decode("utf-16", "replace")
        return value.decode("latin-1")
    return "" if value is None else str(value)


def _area(points: list[Point]) -> float:
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(points, points[1:] + points[:1]))) / 2


def _fit(pairs: list[tuple[Point, Point]]) -> tuple[Matrix, float]:
    """The matrix that takes the first points to the second ones best, and the largest distance left."""
    n = len(pairs)
    mx, my = sum(p[0] for p, _ in pairs) / n, sum(p[1] for p, _ in pairs) / n
    tx, ty = sum(q[0] for _, q in pairs) / n, sum(q[1] for _, q in pairs) / n
    xx = xy = yy = ax = ay = bx = by = 0.0
    for (x, y), (u, v) in pairs:
        x, y, u, v = x - mx, y - my, u - tx, v - ty
        xx, xy, yy = xx + x * x, xy + x * y, yy + y * y
        ax, ay, bx, by = ax + x * u, ay + y * u, bx + x * v, by + y * v
    det = xx * yy - xy * xy
    if det > 1e-9 * max(xx, yy, 1e-30) ** 2:
        a, c = (ax * yy - ay * xy) / det, (ay * xx - ax * xy) / det
        b, d = (bx * yy - by * xy) / det, (by * xx - bx * xy) / det
    elif xx + yy > 0:  # points on one line, or only two: turned and scaled, not skewed
        a = d = (ax + by) / (xx + yy)
        b = (bx - ay) / (xx + yy)
        c = -b
    else:
        raise ValueError("points in one place")
    m = (a, b, c, d, tx - a * mx - c * my, ty - b * mx - d * my)
    return m, max(math.dist(_apply(m, *p), q) for p, q in pairs)


# ─── the position data ───────────────────────────────────────────────────────


def _page_box(pdf: pdfread.Pdf, page: dict) -> tuple[float, float, float, float]:
    def box(key: str) -> tuple[float, float, float, float] | None:
        values = _numbers(pdf, page.get(key))
        if len(values) != 4:
            return None
        left, right = sorted(values[::2])
        bottom, top = sorted(values[1::2])
        return left, bottom, right, top

    media = box("MediaBox") or (0.0, 0.0, 612.0, 792.0)
    crop = box("CropBox") or media
    out = (max(media[0], crop[0]), max(media[1], crop[1]), min(media[2], crop[2]), min(media[3], crop[3]))
    if out[0] >= out[2] or out[1] >= out[3]:
        out = media
    if not (1 <= out[2] - out[0] <= MAX_SHEET and 1 <= out[3] - out[1] <= MAX_SHEET):
        raise ValueError("size of the page")
    return out


def _clipped(points: list[Point], box: tuple[float, float, float, float]) -> list[Point]:
    """The part of a polygon inside a box (Sutherland and Hodgman)."""
    for axis, limit, sign in ((0, box[0], 1), (1, box[1], 1), (0, box[2], -1), (1, box[3], -1)):
        out: list[Point] = []
        for a, b in zip(points[-1:] + points[:-1], points):
            inside_a, inside_b = (a[axis] - limit) * sign >= 0, (b[axis] - limit) * sign >= 0
            if inside_a != inside_b:
                k = (limit - a[axis]) / (b[axis] - a[axis])
                out.append((a[0] + k * (b[0] - a[0]), a[1] + k * (b[1] - a[1])))
            if inside_b:
                out.append(b)
        points = out
    return points


def _gcs(pdf: pdfread.Pdf, gcs: Any) -> Crs:
    gcs = pdf.get(gcs)
    if not isinstance(gcs, dict):
        return Crs(name="degrees")  # none given: WGS84
    wkt, epsg = _text(pdf, gcs.get("WKT")), pdf.get(gcs.get("EPSG"))
    if wkt:
        try:
            return projections.from_wkt(wkt)
        except ProjectionError:
            if not isinstance(epsg, int):
                raise
    if isinstance(epsg, int):
        return projections.from_epsg(epsg)
    return Crs(name="degrees")


def _from_viewport(pdf: pdfread.Pdf, viewport: dict, number: int, box: tuple) -> Sheet | None:
    measure = pdf.get(viewport.get("Measure"))
    if not isinstance(measure, dict) or pdf.get(measure.get("Subtype")) != "GEO" or "GPTS" not in measure:
        return None
    x1, y1, x2, y2 = _numbers(pdf, viewport.get("BBox")) or box
    places, points = _numbers(pdf, measure["GPTS"]), _numbers(pdf, measure.get("LPTS")) or [0, 0, 0, 1, 1, 1, 1, 0]
    if len(places) < 6 or len(places) > 20_000:
        raise ValueError("too few or too many points")

    def on_page(u: float, v: float) -> Point:  # from the first corner of /BBox to the other, whichever they are
        return x1 + u * (x2 - x1), y1 + v * (y2 - y1)

    crs = _gcs(pdf, measure.get("GCS"))
    pairs = []
    for (lat, lon), (u, v) in zip(zip(places[::2], places[1::2]), zip(points[::2], points[1::2])):
        if not (-90 <= lat <= 90 and -360 <= lon <= 360):
            raise ValueError("a place out of range")
        pairs.append((on_page(u, v), crs.project(lat, lon)))
    if len(pairs) < 3:
        raise ValueError("too few points")
    to_crs, misfit = _fit(pairs)
    size = max(math.dist(a[1], b[1]) for a in pairs for b in pairs[:4])
    if misfit > MAX_MISFIT * size and crs.projection is None:
        # degrees only, while the page is in a projection nobody names: most often Mercator
        crs = Crs(crs.datum, projections.mercator(crs.datum.ellipsoid), name="Mercator")
        pairs = [(p, crs.project(lat, lon)) for (p, _), lat, lon in zip(pairs, places[::2], places[1::2])]
        to_crs, misfit = _fit(pairs)
        size = max(math.dist(a[1], b[1]) for a in pairs for b in pairs[:4])
    if misfit > MAX_MISFIT * size:
        raise ProjectionError(f"the points do not fit {crs.name or 'the projection'}")
    bounds = _numbers(pdf, measure.get("Bounds")) or [0, 0, 0, 1, 1, 1, 1, 0]
    edge = [on_page(u, v) for u, v in zip(bounds[::2], bounds[1::2])]
    frame = (min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))
    return Sheet(number, crs, to_crs, _clipped(edge, frame), _text(pdf, viewport.get("Name")))


_TERRAGO_LIKE_WGS84 = ("WGE", "WGS", "WGS84", "NAR", "NAD83", "EUT", "GDA")
_TERRAGO_UNITS = {"M": 1.0, "FT": projections.US_FOOT, "FT_US": projections.US_FOOT, "USFT": projections.US_FOOT,
                  "IFT": 0.3048, "KM": 1000.0}


def _terrago_crs(pdf: pdfread.Pdf, given: Any) -> Crs:
    given = pdf.get(given)
    if not isinstance(given, dict):
        raise ProjectionError("none given")
    wkt = _text(pdf, given.get("WKT"))
    if wkt:
        return projections.from_wkt(wkt)
    code = _text(pdf, given.get("Datum")).upper()
    if code.startswith(_TERRAGO_LIKE_WGS84):
        datum = projections.Datum()
    elif code.startswith(("NAS", "NAD27")):
        datum = projections.NAD27
    else:
        raise ProjectionError(f"datum {code or '?'}")

    def value(key: str, default: float = 0.0) -> float:
        text = _text(pdf, given.get(key))
        return float(text) if text else default

    kind, unit = _text(pdf, given.get("ProjectionType")).upper(), _text(pdf, given.get("Units")).upper()
    if kind == "GEOGRAPHIC":
        return Crs(datum, name="degrees")
    if kind == "UT":
        crs = projections.utm(int(value("Zone")), _text(pdf, given.get("Hemisphere")).upper().startswith("S"), datum)
    else:
        ell, lat0, k0 = datum.ellipsoid, value("OriginLatitude"), value("ScaleFactor", 1.0)
        lat1 = value("StandardParallelOne", lat0)
        lat2 = value("StandardParallelTwo", lat1)
        make = {"TC": lambda: projections.transverse_mercator(ell, lat0, k0),
                "LE": lambda: projections.lambert_conic(ell, lat0, lat1, lat2, k0),
                "AC": lambda: projections.albers(ell, lat0, lat1, lat2),
                "MC": lambda: projections.mercator(ell, lat0, k0),
                "PH": lambda: projections.polyconic(ell, lat0)}.get(kind)
        if make is None:
            raise ProjectionError(f"projection {kind or '?'}")
        crs = Crs(datum, make(), value("CentralMeridian"), lat0 or 40.0, value("FalseEasting"),
                  value("FalseNorthing"), name=kind)
    if unit not in _TERRAGO_UNITS:
        raise ProjectionError(f"unit {unit or '?'}")
    crs.unit = _TERRAGO_UNITS[unit]
    return crs


def _from_lgi(pdf: pdfread.Pdf, lgi: dict, number: int, box: tuple) -> Sheet | None:
    if "Projection" not in lgi:
        return None
    crs = _terrago_crs(pdf, lgi["Projection"])
    matrix = _numbers(pdf, lgi.get("CTM"))
    if len(matrix) == 6:
        to_crs: Matrix = tuple(matrix)  # type: ignore[assignment]
    else:
        rows = [_numbers(pdf, row) for row in pdf.get(lgi.get("Registration")) or ()]
        pairs = [((r[0], r[1]), (r[2], r[3])) for r in rows if len(r) >= 4]
        if len(pairs) < 2:
            return None
        to_crs, misfit = _fit(pairs)
        if misfit > MAX_MISFIT * max(math.dist(a[1], b[1]) for a in pairs for b in pairs[:4]):
            raise ProjectionError("the points do not fit the projection")
    line = _numbers(pdf, lgi.get("Neatline"))
    edge = list(zip(line[::2], line[1::2])) if len(line) >= 4 else []
    if len(edge) == 2:  # two corners
        (x1, y1), (x2, y2) = edge
        edge = [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
    if not edge:
        edge = [(box[0], box[1]), (box[2], box[1]), (box[2], box[3]), (box[0], box[3])]
    return Sheet(number, crs, to_crs, edge, _text(pdf, lgi.get("Description")))


QUAD = 0.125  # degrees: the 7.5' sheets of the US
_QUADRANGLE = re.compile(r"quadrangle|adjoining sheet", re.IGNORECASE)
QUAD_MARGIN = 0.25  # of a quadrangle: a frame larger than it by no more than this is the sheet with its margins


def _without_margins(sheet: Sheet) -> Sheet:
    """US Topo and FSTopo put the map's frame outside the map, US Topo around (nearly) the whole paper: title, legend
    and all. These sheets are 7.5-minute quadrangles, so the map is the one in the middle of the frame."""
    places = [sheet.place(*p) for p in sheet.edge]
    south, north = min(p[0] for p in places), max(p[0] for p in places)
    west, east = min(p[1] for p in places), max(p[1] for p in places)
    if not (17 < south and north < 72 and -180 <= west and east < -65):  # the United States
        return sheet
    lat, lon = (math.floor((a + b) / 2 / QUAD) * QUAD for a, b in ((south, north), (west, east)))
    over = (lat - south, north - lat - QUAD, lon - west, east - lon - QUAD)
    if not all(0 < v < QUAD * QUAD_MARGIN for v in over):
        return sheet
    back, steps, edge = invert(sheet.to_crs), 8, []
    corners = [(lat, lon), (lat, lon + QUAD), (lat + QUAD, lon + QUAD), (lat + QUAD, lon)]
    for a, b in zip(corners, corners[1:] + corners[:1]):  # its sides are not quite straight on the paper
        for i in range(steps):
            k = i / steps
            edge.append(_apply(back, *sheet.crs.forward(a[0] + k * (b[0] - a[0]), a[1] + k * (b[1] - a[1]))))
    return replace(sheet, edge=edge)


def find_sheet(pdf: pdfread.Pdf) -> Sheet:
    """The map to convert. GeoPdfError: there is none, or it cannot be placed."""
    problem: GeoPdfError | None = None
    for number, page in enumerate(pdf.pages()):
        found, names = [], []
        for key, read in (("VP", _from_viewport), ("LGIDict", _from_lgi)):
            given = pdf.get(page.get(key))
            for item in given[:100] if isinstance(given, list) else [given]:
                item = pdf.get(item)
                if not isinstance(item, dict):
                    continue
                names.append(_text(pdf, item.get("Name")) + _text(pdf, item.get("Description")))
                try:
                    box = _page_box(pdf, page)
                    sheet = read(pdf, item, number, box)
                    if sheet is None:
                        continue
                    sheet.edge = _clipped(sheet.edge, box)
                    if len(sheet.edge) < 3 or len(sheet.edge) > 20_000 or _area(sheet.edge) < 1:
                        raise ValueError("no area")
                    invert(sheet.to_crs)
                    sheet.box, sheet.turn = box, int(pdf.get(page.get("Rotate")) or 0) // 90 % 4
                    sheet.unit = float(pdf.get(page.get("UserUnit")) or 1)
                    found.append((_area(sheet.edge), sheet))
                except ProjectionError as err:
                    problem = GeoPdfError("projection", str(err))
                except (ValueError, TypeError, IndexError, KeyError, ZeroDivisionError, OverflowError) as err:
                    problem = problem or GeoPdfError("read", f"position data: {err}")
        if found:
            largest = max(found, key=lambda f: f[0])[1]
            if _QUADRANGLE.search(" ".join(names)):  # what the sheet calls its maps, the small overviews too
                with contextlib.suppress(ProjectionError, ValueError, ZeroDivisionError, OverflowError):
                    return _without_margins(largest)
            return largest
    raise problem or GeoPdfError("nogeo")


def _title(pdf: pdfread.Pdf, path: Path) -> str:
    with contextlib.suppress(pdfread.PdfError):
        info = pdf.get(pdf.trailer.get("Info"))
        title = " ".join(_text(pdf, info.get("Title")).split()) if isinstance(info, dict) else ""
        if len(title) > 3 and title.isprintable() and not re.search(r"\.\w{3,4}$|^untitled", title, re.IGNORECASE):
            return title[:120]
    return path.stem


# ─── drawing it as tiles ─────────────────────────────────────────────────────


def _to_pixels(lat: float, lon: float, zoom: int) -> Point:
    size = PX << zoom
    lat = math.radians(max(-85.05, min(85.05, lat)))
    return (lon + 180) / 360 * size, (1 - math.asinh(math.tan(lat)) / math.pi) / 2 * size


def _to_place(x: float, y: float, zoom: int) -> Point:
    size = PX << zoom
    return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / size)))), x / size * 360 - 180


class Placing:
    """A sheet on the world's pixels at one zoom."""

    def __init__(self, sheet: Sheet, zoom: int) -> None:
        self.sheet, self.zoom = sheet, zoom
        self.back = invert(sheet.to_crs)
        places = []
        edge = sheet.edge
        for (x1, y1), (x2, y2) in zip(edge, edge[1:] + edge[:1]):
            steps = max(1, min(64, math.ceil(math.hypot(x2 - x1, y2 - y1) / 40)))  # straight on paper, not here
            places += [sheet.place(x1 + (x2 - x1) * i / steps, y1 + (y2 - y1) * i / steps) for i in range(steps)]
        middle = places[0][1]  # a sheet across the 180th meridian stays in one piece
        self.places = [(lat, lon + 360 * round((middle - lon) / 360)) for lat, lon in places]
        self.outline = [_to_pixels(lat, lon, zoom) for lat, lon in self.places]
        xs, ys = [p[0] for p in self.outline], [p[1] for p in self.outline]
        self.box = (math.floor(min(xs)), math.floor(min(ys)), math.ceil(max(xs)), math.ceil(max(ys)))

    def on_page(self, x: float, y: float) -> Point:
        return _apply(self.back, *self.sheet.crs.forward(*_to_place(x, y, self.zoom)))

    def parts(self, left: int, top: int, right: int, bottom: int) -> Iterator[tuple[tuple, Matrix]]:
        """The rectangle in pieces small enough that one matrix places each within STRAIGHT pixels."""
        a, b, c = self.on_page(left, top), self.on_page(right, top), self.on_page(left, bottom)
        w, h = right - left, bottom - top
        m: Matrix = ((b[0] - a[0]) / w, (b[1] - a[1]) / w, (c[0] - a[0]) / h, (c[1] - a[1]) / h, a[0], a[1])
        pixel = math.hypot(m[0], m[1]) or 1e-9
        off = max(math.dist(self.on_page(left + u * w, top + v * h), _apply(m, u * w, v * h))
                  for u, v in ((1, 1), (.5, .5), (.5, 0), (0, .5)))
        if off > STRAIGHT * pixel and max(w, h) > 32:
            if w >= h:
                half = left + w // 2
                yield from self.parts(left, top, half, bottom)
                yield from self.parts(half, top, right, bottom)
            else:
                half = top + h // 2
                yield from self.parts(left, top, right, half)
                yield from self.parts(left, half, right, bottom)
            return
        yield (left, top, right, bottom), multiply(invert(m), (1, 0, 0, 1, left, top))


def zooms(sheet: Sheet) -> tuple[int, int]:
    """The zooms to make: from the whole sheet in about one tile to its fine print."""
    at0 = Placing(sheet, 0)
    size = max(max(p[0] for p in at0.outline) - min(p[0] for p in at0.outline),
               max(p[1] for p in at0.outline) - min(p[1] for p in at0.outline))
    area = _area(at0.outline)
    if not (0 < size <= PX and area > 0):
        raise GeoPdfError("read", "no size on the map")
    pixels_per_point = math.sqrt(area / _area(sheet.edge))  # at zoom 0
    top = round(math.log2(DPI / 72 / pixels_per_point))
    top = max(0, min(TOP_ZOOM, top))
    while top > 0 and area * 4 ** top / PX ** 2 > MAX_TILES:
        top -= 1
    return max(0, min(top, math.floor(math.log2(PX / size)))), top


def _encoded(image, opaque: bool) -> bytes:
    """A photo or a scan is smaller as JPEG, a drawn map as PNG; what has transparent parts is always PNG."""
    out = io.BytesIO()
    if opaque:
        image = image.convert("RGB")
        image.save(out, "JPEG", quality=85, subsampling=0)
        if len(out.getvalue()) < 12_000:
            return out.getvalue()
        small = io.BytesIO()
        colors = image.getcolors(256)
        if colors:
            image.quantize(len(colors)).save(small, "PNG")
            if len(small.getvalue()) < len(out.getvalue()):
                return small.getvalue()
        return out.getvalue()
    image.quantize(256, 2).save(out, "PNG")  # 2: fast octree, the one that keeps transparency
    return out.getvalue()


Progress = Callable[[float], bool]  # how far (0 to 1); False: stop


def convert(source: str | Path, target: Path, progress: Progress | None = None) -> None:
    """The map of a PDF file as an MBTiles file (slow: call from a thread). Nothing is left behind when it fails or
    is stopped (progress returns False: GeoPdfError "cancelled")."""
    source = Path(source)
    part = target.with_name(target.name + ".part")
    try:
        if source.stat().st_size > MAX_FILE:
            raise GeoPdfError("read", "the file is too large")
        with pdfread.Pdf(source) as pdf:
            sheet = find_sheet(pdf)
            title = _title(pdf, source)
            hidden = pdfdraw.hidden_layers(pdf, sheet.page) if pdfdraw.NEEDS_LAYERS else b""
        _LOGGER.info("GeoPDF %s: page %d, %s", source.name, sheet.page + 1, sheet.crs.name)
        part.unlink(missing_ok=True)
        if hidden:
            part_pdf = target.with_name(target.name + ".pdf.part")
            try:
                pdfdraw.with_update(source, part_pdf, hidden)
                _draw(part_pdf, sheet, title, part, progress)
            finally:
                part_pdf.unlink(missing_ok=True)
        else:
            _draw(source, sheet, title, part, progress)
        part.replace(target)
    except pdfread.PdfError as err:
        raise GeoPdfError(err.code, str(err)) from err
    except pdfdraw.DrawError as err:
        raise GeoPdfError(err.code, str(err)) from err
    except ProjectionError as err:
        raise GeoPdfError("projection", str(err)) from err
    except (ValueError, TypeError, IndexError, KeyError, AttributeError, ArithmeticError, RecursionError, MemoryError,
            sqlite3.Error) as err:
        if "disk is full" in str(err):
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC)) from err
        raise GeoPdfError("read", f"{type(err).__name__}: {err}") from err
    finally:
        part.unlink(missing_ok=True)


def _draw(source: Path, sheet: Sheet, title: str, target: Path, progress: Progress | None) -> None:
    from PIL import Image, ImageDraw  # noqa: PLC0415 - only needed here

    def report(done: float) -> None:
        if progress and not progress(done):
            raise GeoPdfError("cancelled")

    low, top = zooms(sheet)
    placing = Placing(sheet, top)
    left, upper, right, lower = placing.box
    step = BLOCK * PX
    blocks = [(bx, by) for by in range(upper // step, (lower - 1) // step + 1)
              for bx in range(left // step, (right - 1) // step + 1)]
    db = sqlite3.connect(target)
    page = None
    try:
        db.executescript("PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;"
                         "CREATE TABLE metadata (name TEXT, value TEXT);"
                         "CREATE TABLE tiles (zoom_level INTEGER, tile_column INTEGER, tile_row INTEGER,"
                         " tile_data BLOB, PRIMARY KEY (zoom_level, tile_column, tile_row)) WITHOUT ROWID;")
        lats, lons = [p[0] for p in placing.places], [p[1] for p in placing.places]
        west, east = min(lons), max(lons)
        bounds = (west, min(lats), east, max(lats)) if -180 <= west and east <= 180 else (-180, min(lats), 180, max(lats))
        db.executemany("INSERT INTO metadata VALUES (?, ?)", [
            ("name", title), ("format", "png"), ("bounds", ",".join(f"{v:.6f}" for v in bounds)),
            ("minzoom", str(low)), ("maxzoom", str(top)), ("type", "overlay")])

        def put(zoom: int, x: int, y: int, image) -> None:
            alpha = image.getchannel("A").getextrema()
            if alpha[1] == 0 or not 0 <= y < 1 << zoom:
                return
            x %= 1 << zoom
            db.execute("INSERT OR REPLACE INTO tiles VALUES (?, ?, ?, ?)",
                       (zoom, x, (1 << zoom) - 1 - y, _encoded(image, alpha[0] == 255)))

        report(0.0)
        for i, (bx, by) in enumerate(blocks):
            x0, y0 = bx * step, by * step
            mask = Image.new("L", (step, step), 0)
            ImageDraw.Draw(mask).polygon([(x - x0 - .5, y - y0 - .5) for x, y in placing.outline], fill=255)
            inside = mask.getbbox()
            if inside:
                if page is None:
                    page = pdfdraw.open_page(source, sheet.page, sheet.box, sheet.turn, sheet.unit)
                parts = [((a - x0, b - y0, c - x0, d - y0), multiply(m, (1, 0, 0, 1, -x0, -y0)))
                         for (a, b, c, d), m in placing.parts(x0 + inside[0], y0 + inside[1],
                                                              x0 + inside[2], y0 + inside[3])]
                pixels = page.draw(step, step, parts)
                image = Image.frombuffer("RGB", (step, step), pixels, "raw", page.raw, 0, 1).convert("RGBA")
                del pixels
                image.putalpha(mask)
                for ty in range(BLOCK):
                    for tx in range(BLOCK):
                        put(top, bx * BLOCK + tx, by * BLOCK + ty,
                            image.crop((tx * PX, ty * PX, (tx + 1) * PX, (ty + 1) * PX)))
            report((i + 1) / len(blocks) * 0.9)
        for zoom in range(top - 1, low - 1, -1):  # the others from the finished tiles: little memory, quick
            tiles = db.execute("SELECT DISTINCT tile_column / 2, tile_row / 2 FROM tiles WHERE zoom_level = ?",
                               (zoom + 1,)).fetchall()
            for n, (x, row) in enumerate(tiles):
                image = Image.new("RGBA", (2 * PX, 2 * PX))
                for cx, crow, data in db.execute(
                        "SELECT tile_column, tile_row, tile_data FROM tiles WHERE zoom_level = ?"
                        " AND tile_column IN (?, ?) AND tile_row IN (?, ?)",
                        (zoom + 1, 2 * x, 2 * x + 1, 2 * row, 2 * row + 1)):
                    with Image.open(io.BytesIO(data)) as quarter:  # rows count from the bottom
                        image.paste(quarter.convert("RGBA"), (cx % 2 * PX, (1 - crow % 2) * PX))
                put(zoom, x, (1 << zoom) - 1 - row, image.resize((PX, PX), Image.Resampling.BOX))
                if n % 32 == 0:
                    report(1 - 0.1 * 0.25 ** (top - 1 - zoom + n / len(tiles)))  # each has a quarter as many
        db.commit()
        if db.execute("SELECT COUNT(*) FROM tiles").fetchone()[0] == 0:
            raise GeoPdfError("read", "nothing to draw")
    finally:
        db.close()
        if page is not None:
            page.close()
