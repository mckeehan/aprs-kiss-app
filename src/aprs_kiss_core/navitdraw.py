"""Street maps drawn from Navit's map files: the style (one table), one tile's picture, and the tiles as one more
imported map (tilemaps.TileSource). Pillow draws; it is loaded only when such a map is opened.

One picture is drawn at a time, never in the event loop: the tile server's threads take turns.
"""

from __future__ import annotations

import collections
import functools
import io
import math
import sys
import threading
import time
from pathlib import Path

from . import navitmap as nm
from . import tilemaps
from .navitmap import WORLD
from .tilemaps import MapError, TileSource

PX = 512  # a tile's picture: two pixels for each of the map's, sharp on phones
MIN_ZOOM, MAX_ZOOM = 6, 17
FONT = Path(tilemaps.__file__).with_name("fonts") / "DejaVuSans.ttf"
SWITCH = 0.0  # seconds between offers of the interpreter to other threads while drawing (0: as Python has it, 5 ms)
REST = 0.0  # seconds of rest after every REST_EVERY lines drawn: the event loop gets its turn for certain
REST_EVERY = 200
CREDIT = "© OpenStreetMap contributors"

# ─── the style ───────────────────────────────────────────────────────────────
#        Navit's kinds                                            day        night      from zoom
AREAS = [
    ((0xC0000004,),                                               "#e6e2dc", "#1b1f26", 6),   # built-up
    ((0xC0000046, 0xC0000007, 0xC0000011),                        "#ece2dd", "#20232a", 11),  # shops, industry, campus
    ((0xC0000002,),                                               "#c8dfb4", "#18241b", 8),   # wood
    ((0xC000000A, 0xC0000010, 0xC0000005),                        "#cdebb0", "#1b2a1d", 10),  # park, golf, cemetery
    ((0xC0000006,),                                               "#e9e9e9", "#1f2229", 15),  # car park
    ((0xC0000003, 0xC0000065, 0xC0000052),                        "#aad3df", "#16303f", 6),   # water
    ((0xC000001C,),                                               "#d5cbc2", "#282c34", 15),  # building
]
#        Navit's kinds, the lesser drawn first                     day        night      width  from zoom  road
LINES = [
    ((0x80000049,),                                               "#aad3df", "#16303f", 1.0, 14, False),  # stream
    ((0x80000005, 0x80000048),                                    "#aad3df", "#16303f", 1.6, 11, False),  # canal
    ((0x80000047,),                                               "#aad3df", "#16303f", 3.0, 8, False),   # river
    ((0x80000074,),                                               "#c0a8cf", "#4a3d57", 0.8, 9, False),   # county
    ((0x80000003,),                                               "#9e7bb5", "#6a5480", 1.6, 6, False),   # state
    ((0x8000002F,),                                               "#e0a090", "#4b3a35", 0.8, 16, False),  # footpath
    ((0x80000004,),                                               "#888888", "#454a52", 1.1, 10, False),  # railway
    ((0x80000028, 0x80000017),                                    "#ffffff", "#343a44", 1.3, 15, True),   # service
    ((0x80000007, 0x80000041),                                    "#ffffff", "#3b424d", 2.0, 13, True),   # residential
    ((0x80000008, 0x8000000D),                                    "#ffffff", "#434b57", 2.4, 11, True),   # local
    ((0x80000009, 0x8000000E),                                    "#f2ee9e", "#5c5840", 3.0, 10, True),   # tertiary
    ((0x8000000A, 0x8000000F),                                    "#fcd6a4", "#75603a", 3.4, 8, True),    # secondary
    ((0x8000000B, 0x80000010),                                    "#f9b29c", "#8a5a34", 3.8, 7, True),    # primary
    ((0x80000013,),                                               "#e892a2", "#a3603a", 2.5, 11, True),   # ramp
    ((0x8000000C, 0x80000012, 0x80000011),                        "#e892a2", "#a3603a", 4.6, 6, True),    # motorway
]
#          day        night
GROUND = ("#f2efe9", "#12151a")
EDGE = ("#b9b3aa", "#0b0d10")  # beside the roads
TEXT = ("#333333", "#c3c9d1")
HALO = ("#ffffff", "#12151a")  # around the letters
STREET_NAMES = 14  # from this zoom
#        zoom: the smallest towns named, by the number in Navit's kind 0x00010001 (nobody) … 0x00010017 (ten million)
TOWNS = {6: 18, 7: 17, 8: 15, 9: 14, 10: 12, 11: 11, 12: 9, 13: 1}
DETAIL = {13: 11, 12: 9, 11: 8}  # zoom: how much of the file is read (nm.NavitFile.items' order)

TOWN_KINDS = range(0x00010000, 0x00010018)
_AREA = {kind: (i, *row[1:]) for i, row in enumerate(AREAS) for kind in row[0]}
_LINE = {kind: (i, *row[1:]) for i, row in enumerate(LINES) for kind in row[0]}

# A picture has one byte for each pixel: the number of its colour in this list. The same by day and by night, only the
# colours differ. That is a third of the work of full colours, in drawing and even more in packing the PNG.
_SHADES = 12  # from the halo's colour to the letters'
_GROUND, _EDGE, _AREA0 = 0, 1, 2
_LINE0 = _AREA0 + len(AREAS)
_TEXT0 = _LINE0 + len(LINES)


def _palette(c: int) -> list[int]:
    def rgb(colour: str) -> list[int]:
        return [int(colour[i:i + 2], 16) for i in (1, 3, 5)]
    out = [rgb(x) for x in (GROUND[c], EDGE[c], *(row[1 + c] for row in AREAS), *(row[1 + c] for row in LINES))]
    halo, text = rgb(HALO[c]), rgb(TEXT[c])
    out += [[round(h + (t - h) * i / (_SHADES - 1)) for h, t in zip(halo, text)] for i in range(_SHADES)]
    return [v for colour in out for v in colour]


_PALETTES = _palette(0), _palette(1)
_LETTERS = [_TEXT0 + round(v * (_SHADES - 1) / 255) for v in range(256)]  # how much of a pixel a letter covers: colour
_AROUND = [255 if v > 9 else 0 for v in range(256)]  # a letter's pixel within two pixels, after a blur of 5 × 5


def _shown(zoom: int) -> frozenset[int]:
    least = TOWNS.get(zoom, 0 if zoom > 13 else 18)
    return frozenset([k for k, row in _AREA.items() if row[3] <= zoom] + [k for k, row in _LINE.items() if row[4] <= zoom]
                     + [k for k in TOWN_KINDS if k - TOWN_KINDS[0] >= least])


_SHOWN = {zoom: _shown(zoom) for zoom in range(MIN_ZOOM, MAX_ZOOM + 1)}
_fonts: dict[int, object] = {}


def _font(size: int):
    from PIL import ImageFont  # noqa: PLC0415
    if size not in _fonts:
        _fonts[size] = ImageFont.truetype(str(FONT), size, layout_engine=ImageFont.Layout.BASIC)
    return _fonts[size]


@functools.lru_cache(maxsize=800)
def _box(name: str, size: int) -> tuple[int, int, int, int]:
    """A name's edges, from its middle."""
    left, top, right, bottom = _font(size).getbbox(name, anchor="mm")
    return math.floor(left), math.floor(top), math.ceil(right), math.ceil(bottom)


@functools.lru_cache(maxsize=400)
def _sprite(name: str, size: int):
    """A name's picture with its halo, and where it covers the map: drawn once, for all tiles and zooms. 3 pixels
    larger than its box on each side."""
    from PIL import Image, ImageDraw, ImageFilter  # noqa: PLC0415
    left, top, right, bottom = _box(name, size)
    letters = Image.new("L", (right - left + 6, bottom - top + 6))
    ImageDraw.Draw(letters).text((3 - left, 3 - top), name, font=_font(size), fill=255, anchor="mm")
    return letters.point(_LETTERS), letters.filter(ImageFilter.BoxBlur(2)).point(_AROUND)


def _rest(i: int) -> None:
    if REST and i % REST_EVERY == REST_EVERY - 1:
        time.sleep(REST)


def draw(file: nm.NavitFile, zoom: int, x: int, y: int, n: int = 1, night: bool = False, margin: int = 0):
    """The picture of n × n tiles from x, y; None where the map has nothing. Also the names put on it, as
    (text, left, top, right, bottom). margin (pixels): names are placed for that much more around it, by a rule that
    comes out the same in the next picture, and may be cut by the edge – else one that would be cut is left out."""
    from PIL import Image, ImageDraw  # noqa: PLC0415
    side = 2 * WORLD / (1 << zoom)
    west, north = -WORLD + x * side, WORLD - y * side
    size, k = PX * n, PX / side
    more = margin / k
    items = file.items((west - more, north - n * side - more, west + n * side + more, north + more),
                       18 if zoom >= 14 else DETAIL.get(zoom, max(1, zoom - 3)), _SHOWN[zoom])
    if not items:
        return None, []
    image = Image.new("L", (size, size), _GROUND)
    pen = ImageDraw.Draw(image)
    scale = PX / 256 * max(.4, min(1.6, (zoom - 6) / 8)) * .75

    def place(item) -> list[float]:
        """x, y, x, y … in the picture."""
        if item[nm.NCOORDS] == 4:
            a, b, a2, b2 = nm.points(item)
            return [(a - west) * k, (north - b) * k, (a2 - west) * k, (north - b2) * k]
        out = list(_thinned(nm.points(item), k))
        out[0::2] = [(a - west) * k for a in out[0::2]]
        out[1::2] = [(north - b) * k for b in out[1::2]]
        return out

    areas, lines, towns = [], [], []
    for item in items:
        kind = item[0]
        if kind in _AREA:
            areas.append((_AREA[kind], item))
        elif kind in _LINE:
            lines.append((_LINE[kind], item))
        else:
            towns.append(item)
    # the large ones first, so a pond in a wood shows; buildings over everything
    areas.sort(key=lambda a: (a[0][0] == len(AREAS) - 1, (a[1][1] - a[1][3]) * (a[1][4] - a[1][2])))
    for row, item in areas:
        if (item[3] - item[1]) * k > 1 and item[nm.NCOORDS] > 4:
            pen.polygon(place(item), fill=_AREA0 + row[0])
    lines.sort(key=lambda a: a[0][0])
    drawn = _joined(lines, west, north, k)
    if zoom >= 13:
        for i, (row, p, _pieces) in enumerate(drawn):
            _rest(i)
            if row[5]:
                width = max(1, round((row[3] + 1.2) * scale))
                pen.line(p, fill=_EDGE, width=width)
    for i, (row, p, _pieces) in enumerate(drawn):
        _rest(i)
        width = max(1, round(row[3] * scale))
        pen.line(p, fill=_LINE0 + row[0], width=width, joint="curve" if width > 6 and len(p) > 4 else None)
    names = _names(image, towns, drawn if zoom >= STREET_NAMES else [], place, size, margin, k)
    image.putpalette(_PALETTES[night])
    return image, names


def _thinned(q: tuple[int, ...], k: float) -> tuple[int, ...]:
    """A long line or shore without the points that would not show, when they lie closer together than a pixel."""
    if len(q) < 32:
        return q
    xs, ys = q[0::2], q[1::2]
    pairs = range(0, len(xs) - 1, max(1, len(xs) // 64))
    apart = sum(abs(xs[i] - xs[i + 1]) + abs(ys[i] - ys[i + 1]) for i in pairs) / len(pairs) * k
    step = min(len(xs) // 8, int(.8 / apart)) if apart else len(xs) // 8
    if step < 2:
        return q
    out = [0] * (2 * len(xs[::step]))
    out[0::2], out[1::2] = xs[::step], ys[::step]
    return (*out, *q[-2:])


def _joined(lines, west: float, north: float, k: float) -> list[tuple]:
    """(row, [x, y, x, y …] in the picture, its pieces) for lines sorted by row. Navit cuts roads into short pieces, mostly one
    after the other in the file: put together again, which is a third of the lines to draw. Zoomed out most pieces are
    smaller than a pixel: points that close to the one before are left out."""
    out: list[tuple] = []
    last_row, end, p, pieces, near = None, None, [], [], 1 / k
    x = y = 0  # the last point kept, as in the file
    for i, (row, item) in enumerate(lines):
        _rest(i)
        count = item[nm.NCOORDS]
        if count < 4:
            continue
        q = nm.points(item)
        if row is not last_row or q[:2] != end:
            x, y = q[:2]
            p, pieces = [(x - west) * k, (north - y) * k], []
            out.append((row, p, pieces))
            last_row = row
        pieces.append(item)
        end = q[-2:]
        if count == 4:
            a, b = end
            if len(p) == 2 or not (-near < a - x < near and -near < b - y < near):
                p += (a - west) * k, (north - b) * k
                x, y = a, b
            continue
        if count > 16:
            q = _thinned(q, k)
        last = len(q) - 2
        for at in range(2, last + 2, 2):
            a, b = q[at], q[at + 1]
            if -near < a - x < near and -near < b - y < near and (at < last or len(p) > 2):
                continue
            p += (a - west) * k, (north - b) * k
            x, y = a, b
    return out


def _length(item) -> int:
    return item[3] - item[1] + item[4] - item[2]


def _names(image, towns, streets, place, size: int, margin: int, k: float) -> list[tuple]:
    wanted = []  # (rank, text, x, y, font size): the best first
    for item in towns:
        name = nm.text(item, nm.A_LABEL, nm.A_TOWN)
        if name:
            px, py = place(item)[:2]
            big = item[0] - TOWN_KINDS[0]
            wanted.append(((0, -big, name, item[1], item[2]), name, px, py, 26 if big >= 15 else 22))
    best: dict[tuple, tuple] = {}  # each street's name once in each square of the size of a tile: at its longest piece
    side = 2 * PX / k  # twice: the sum of two edges is twice the middle
    for row, _p, pieces in streets:
        if not row[5]:
            continue
        # one look for a name in each road, at its longest piece: looking at every piece takes as long as drawing them
        item = pieces[0] if len(pieces) == 1 else max(pieces, key=_length)
        name = nm.attribute(item, nm.A_STREET)
        if name:
            _kind, x0, y0, x1, y1 = item[:5]
            square = (name, (x0 + x1) // side, (y0 + y1) // side)
            rank = (-row[0], x0 - x1 + y0 - y1, x0, y0)
            if square not in best or rank < best[square][0]:
                best[square] = (rank, item)
    for rank, item in best.values():
        name = nm.text(item, nm.A_STREET)
        if name:
            p = place(item)
            m = len(p) // 4 * 2
            px, py = p[m:m + 2] if len(p) > 4 else ((p[0] + p[2]) / 2, (p[1] + p[3]) / 2)
            wanted.append(((1, *rank[:2], name, *rank[2:]), name, px, py, 19))
    used, out = [], []
    for _rank, name, px, py, points in sorted(wanted):
        px, py = round(px), round(py)
        if any(u[1] - 6 < px < u[3] + 6 and u[2] - 3 < py < u[4] + 3 for u in used):
            continue  # its middle is taken: no need to measure it
        left, top, right, bottom = _box(name, points)
        left, top, right, bottom = px + left, py + top, px + right, py + bottom
        if not margin and (left < 3 or top < 3 or right > size - 3 or bottom > size - 3):
            continue
        if any(left < u[3] + 6 and right > u[1] - 6 and top < u[4] + 3 and bottom > u[2] - 3 for u in used):
            continue
        used.append((name, left, top, right, bottom))
        if right > 0 and left < size and bottom > 0 and top < size:
            letters, around = _sprite(name, points)
            image.paste(letters, (left - 3, top - 3), around)
            out.append(used[-1])
    return out


def png(image) -> bytes:
    out = io.BytesIO()
    image.save(out, "PNG", compress_level=1)
    return out.getvalue()


# ─── the tiles, as one more imported map ─────────────────────────────────────


class NavitTiles(TileSource):
    """One picture at a time, whatever the number of requests, and the newest request first: after a fast pan the
    tiles on the screen now come before those it has left."""

    drawn = True
    night = False  # the colours of the maps opened from now on
    BLOCK = 2  # so many tiles each way in one picture, then cut up: names at the edges between them stay whole
    KEEP = 24 << 20  # bytes of finished tiles

    def __init__(self, path: Path) -> None:
        try:
            self.file = nm.NavitFile(path)
        except nm.NavitError as err:
            raise MapError("read", str(err)) from err
        super().__init__(path, name=Path(path).stem, min_zoom=MIN_ZOOM, max_zoom=MAX_ZOOM, bounds=self.file.bounds,
                         attribution=CREDIT)
        self._dark = self.night
        self._done: collections.OrderedDict[tuple, list] = collections.OrderedDict()
        self._bytes = 0
        self._guard = threading.Lock()
        self._waiting: list[tuple[tuple, threading.Event]] = []  # the newest last
        self._busy = self._closed = False

    def tile(self, z: int, x: int, y: int) -> bytes | None:
        if not MIN_ZOOM <= z <= MAX_ZOOM:
            return None
        n = self.BLOCK
        block, at = (z, x // n, y // n), (y % n) * n + x % n
        while True:
            with self._guard:
                if self._closed:
                    return None
                if block in self._done:
                    self._done.move_to_end(block)
                    return self._done[block][at]
                if not self._busy:
                    self._busy = True
                    break
                woken = threading.Event()
                self._waiting.append((block, woken))
            woken.wait()
        tiles = None
        try:
            tiles = self._draw(*block)
        except nm.NavitError as err:
            raise MapError("read", str(err)) from err
        finally:
            with self._guard:
                if tiles is not None:
                    self._done[block] = tiles
                    self._bytes += sum(len(t) for t in tiles if t)
                    while self._bytes > self.KEEP and len(self._done) > 1:
                        self._bytes -= sum(len(t) for t in self._done.popitem(last=False)[1] if t)
                self._busy = False
                # only those who wanted this picture and the newest of the others: a screenful of threads woken
                # each time would crowd out the event loop
                left = [w for w in self._waiting if w[0] != block]
                wake = [w for w in self._waiting if w[0] == block] + left[-1:]
                self._waiting = left[:-1]
                for _block, woken in wake:
                    woken.set()
        return tiles[at]

    def _draw(self, z: int, bx: int, by: int) -> list[bytes | None]:
        n = self.BLOCK
        usual = sys.getswitchinterval()
        if SWITCH:
            sys.setswitchinterval(SWITCH)
        try:
            return self._pictures(z, bx, by, n)
        finally:
            if SWITCH:
                sys.setswitchinterval(usual)

    def _pictures(self, z: int, bx: int, by: int, n: int) -> list[bytes | None]:
        image, _names_put = draw(self.file, z, bx * n, by * n, n, self._dark)
        if image is None:
            return [None] * (n * n)
        return [png(image.crop((i * PX, j * PX, (i + 1) * PX, (j + 1) * PX))) for j in range(n) for i in range(n)]

    def close(self) -> None:
        with self._guard:
            self._closed = True
            for _block, woken in self._waiting:
                woken.set()
            self._waiting.clear()
        self.file.close()  # waits for an entry being read; a drawing under way ends with an error (no tile), or its picture
