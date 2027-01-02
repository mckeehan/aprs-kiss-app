"""Map projections, as far as maps in PDF files need them (geopdf): latitude and longitude (WGS84) to the sheet's own
coordinates and back.

Formulas: J. P. Snyder, Map Projections – A Working Manual (USGS Professional Paper 1395); the transverse Mercator
after Krüger's series. NAD83 and the other datums within a metre or two of WGS84 are taken as WGS84.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass, field

US_FOOT = 1200 / 3937


class ProjectionError(ValueError):
    """A projection or datum that is not here; says which."""


@dataclass(frozen=True)
class Ellipsoid:
    a: float
    rf: float  # inverse flattening

    @property
    def f(self) -> float:
        return 1 / self.rf if self.rf else 0.0

    @property
    def e2(self) -> float:
        return self.f * (2 - self.f)

    @property
    def e(self) -> float:
        return math.sqrt(self.e2)


WGS84 = Ellipsoid(6378137.0, 298.257223563)
CLARKE_1866 = Ellipsoid(6378206.4, 294.978698214)


@dataclass(frozen=True)
class Datum:
    ellipsoid: Ellipsoid = WGS84
    # to WGS84: metres, arc seconds, parts per million (position vector, as in WKT's TOWGS84)
    shift: tuple[float, ...] = ()
    regional: bool = False  # NAD27: the shift depends on the place

    def _shift_at(self, lat: float, lon: float) -> tuple[float, ...]:
        if not self.regional:
            return self.shift
        # NAD27, mean values of NGA TR8350.2 (good to about 10 m; finer ones need grids)
        if lat > 51 and lon < -129:
            return -5, 135, 172  # Alaska
        if lat > 49:
            return -10, 158, 187  # Canada
        if lat < 25:
            return -3, 142, 183  # the Caribbean
        return (-9, 161, 179) if lon > -91 else (-8, 159, 175)  # the US east and west of the Mississippi

    def _moved(self, lat: float, lon: float, source: Ellipsoid, target: Ellipsoid, sign: int) -> tuple[float, float]:
        shift = self._shift_at(lat, lon)
        if not any(shift) and source == target:
            return lat, lon
        dx, dy, dz, rx, ry, rz, ppm = (*(sign * v for v in shift), *[0.0] * (7 - len(shift)))
        phi, lam = math.radians(lat), math.radians(lon)
        n = source.a / math.sqrt(1 - source.e2 * math.sin(phi) ** 2)
        x, y = n * math.cos(phi) * math.cos(lam), n * math.cos(phi) * math.sin(lam)
        z = n * (1 - source.e2) * math.sin(phi)
        rx, ry, rz = (math.radians(v / 3600) for v in (rx, ry, rz))
        k = 1 + ppm * 1e-6
        x, y, z = dx + k * (x - rz * y + ry * z), dy + k * (rz * x + y - rx * z), dz + k * (-ry * x + rx * y + z)
        p = math.hypot(x, y)
        phi = math.atan2(z, p * (1 - target.e2))
        for _ in range(6):
            n = target.a / math.sqrt(1 - target.e2 * math.sin(phi) ** 2)
            phi = math.atan2(z + target.e2 * n * math.sin(phi), p)
        return math.degrees(phi), math.degrees(math.atan2(y, x))

    def to_wgs84(self, lat: float, lon: float) -> tuple[float, float]:
        return self._moved(lat, lon, self.ellipsoid, WGS84, 1)

    def from_wgs84(self, lat: float, lon: float) -> tuple[float, float]:
        return self._moved(lat, lon, WGS84, self.ellipsoid, -1)


NAD27 = Datum(CLARKE_1866, regional=True)

# (latitude, longitude in radians, longitude counted from the central meridian) -> (x, y) in metres
Forward = Callable[[float, float], tuple[float, float]]


@dataclass
class Crs:
    """A sheet's coordinates: a projection (none: degrees), its datum and unit."""

    datum: Datum = field(default_factory=Datum)
    projection: Forward | None = None
    lon0: float = 0.0
    lat0: float = 0.0  # roughly the middle, where looking for a place starts
    false_east: float = 0.0  # in metres
    false_north: float = 0.0
    unit: float = 1.0  # metres
    name: str = ""

    def forward(self, lat: float, lon: float) -> tuple[float, float]:
        lat, lon = self.datum.from_wgs84(lat, lon)
        return self.project(lat, lon)

    def project(self, lat: float, lon: float) -> tuple[float, float]:
        """From degrees in the sheet's own datum."""
        if self.projection is None:
            return lon, lat
        dlon = (lon - self.lon0 + 180) % 360 - 180
        x, y = self.projection(math.radians(lat), math.radians(dlon))
        return (x + self.false_east) / self.unit, (y + self.false_north) / self.unit

    def inverse(self, x: float, y: float) -> tuple[float, float]:
        """(latitude, longitude) in WGS84, found by Newton's method: one way for every projection."""
        if self.projection is None:
            return self.datum.to_wgs84(y, x)
        lat, lon, h = self.lat0, self.lon0, 1e-5
        for _ in range(60):
            px, py = self.project(lat, lon)
            ex, ey = (x - px) * self.unit, (y - py) * self.unit
            if abs(ex) + abs(ey) < 1e-4:
                return self.datum.to_wgs84(lat, lon)
            ax, ay = self.project(lat + h, lon)
            ox, oy = self.project(lat, lon + h)
            a, b = (ax - px) * self.unit / h, (ox - px) * self.unit / h
            c, d = (ay - py) * self.unit / h, (oy - py) * self.unit / h
            det = a * d - b * c
            if not det or not math.isfinite(det):
                break
            # steps of at most 20 degrees: far from the answer the slope says little
            dlat = max(-20.0, min(20.0, (d * ex - b * ey) / det))
            dlon = max(-20.0, min(20.0, (a * ey - c * ex) / det))
            lat = max(-89.9, min(89.9, lat + dlat))
            lon += dlon
        raise ProjectionError("a place outside the projection")


# ─── the projections ─────────────────────────────────────────────────────────


def _meridian(ell: Ellipsoid) -> Callable[[float], float]:
    """The distance along the meridian from the equator."""
    e2 = ell.e2
    c0 = 1 - e2 / 4 - 3 * e2 ** 2 / 64 - 5 * e2 ** 3 / 256
    c2 = 3 * e2 / 8 + 3 * e2 ** 2 / 32 + 45 * e2 ** 3 / 1024
    c4 = 15 * e2 ** 2 / 256 + 45 * e2 ** 3 / 1024
    c6 = 35 * e2 ** 3 / 3072
    return lambda phi: ell.a * (c0 * phi - c2 * math.sin(2 * phi) + c4 * math.sin(4 * phi) - c6 * math.sin(6 * phi))


def transverse_mercator(ell: Ellipsoid, lat0: float, k0: float) -> Forward:
    n = ell.f / (2 - ell.f)
    radius = ell.a / (1 + n) * (1 + n ** 2 / 4 + n ** 4 / 64)
    alpha = (n / 2 - 2 * n ** 2 / 3 + 5 * n ** 3 / 16 + 41 * n ** 4 / 180,
             13 * n ** 2 / 48 - 3 * n ** 3 / 5 + 557 * n ** 4 / 1440,
             61 * n ** 3 / 240 - 103 * n ** 4 / 140, 49561 * n ** 4 / 161280)
    e = ell.e

    def raw(phi: float, lam: float) -> tuple[float, float]:
        s = math.sin(phi)
        t = math.sinh(math.atanh(s) - e * math.atanh(e * s))
        xi, eta = math.atan2(t, math.cos(lam)), math.asinh(math.sin(lam) / math.hypot(t, math.cos(lam)))
        x = eta + sum(a * math.cos(2 * j * xi) * math.sinh(2 * j * eta) for j, a in enumerate(alpha, 1))
        y = xi + sum(a * math.sin(2 * j * xi) * math.cosh(2 * j * eta) for j, a in enumerate(alpha, 1))
        return k0 * radius * x, k0 * radius * y

    origin = raw(math.radians(lat0), 0.0)[1] if lat0 else 0.0

    def forward(phi: float, lam: float) -> tuple[float, float]:
        x, y = raw(phi, max(-1.4, min(1.4, lam)))
        return x, y - origin
    return forward


def _t(phi: float, e: float) -> float:
    return math.tan(math.pi / 4 - phi / 2) / ((1 - e * math.sin(phi)) / (1 + e * math.sin(phi))) ** (e / 2)


def _m(phi: float, e2: float) -> float:
    return math.cos(phi) / math.sqrt(1 - e2 * math.sin(phi) ** 2)


def lambert_conic(ell: Ellipsoid, lat0: float, lat1: float, lat2: float, k0: float = 1.0) -> Forward:
    """Conformal; with one standard parallel lat1 = lat2 and its scale k0."""
    e, e2 = ell.e, ell.e2
    p0, p1, p2 = (math.radians(v) for v in (lat0, lat1, lat2))
    m1, t1 = _m(p1, e2), _t(p1, e)
    n = (math.sin(p1) if abs(p1 - p2) < 1e-10
         else (math.log(m1) - math.log(_m(p2, e2))) / (math.log(t1) - math.log(_t(p2, e))))
    if abs(n) < 1e-9:
        raise ProjectionError("Lambert conic with opposite parallels")
    scale = k0 * ell.a * m1 / (n * t1 ** n)
    rho0 = scale * _t(p0, e) ** n

    def forward(phi: float, lam: float) -> tuple[float, float]:
        rho = scale * _t(phi, e) ** n
        return rho * math.sin(n * lam), rho0 - rho * math.cos(n * lam)
    return forward


def albers(ell: Ellipsoid, lat0: float, lat1: float, lat2: float) -> Forward:
    e, e2 = ell.e, ell.e2

    def q(phi: float) -> float:
        s = math.sin(phi)
        return ((1 - e2) * (s / (1 - e2 * s * s) + math.atanh(e * s) / e)) if e else 2 * s

    p0, p1, p2 = (math.radians(v) for v in (lat0, lat1, lat2))
    m1 = _m(p1, e2)
    n = math.sin(p1) if abs(p1 - p2) < 1e-10 else (m1 ** 2 - _m(p2, e2) ** 2) / (q(p2) - q(p1))
    if abs(n) < 1e-9:
        raise ProjectionError("Albers with opposite parallels")
    c = m1 ** 2 + n * q(p1)
    rho0 = ell.a * math.sqrt(max(0.0, c - n * q(p0))) / n

    def forward(phi: float, lam: float) -> tuple[float, float]:
        rho = ell.a * math.sqrt(max(0.0, c - n * q(phi))) / n
        return rho * math.sin(n * lam), rho0 - rho * math.cos(n * lam)
    return forward


def mercator(ell: Ellipsoid, lat1: float = 0.0, k0: float = 1.0) -> Forward:
    scale, e = ell.a * k0 * _m(math.radians(lat1), ell.e2), ell.e
    return lambda phi, lam: (scale * lam, -scale * math.log(_t(phi, e)))


def polyconic(ell: Ellipsoid, lat0: float) -> Forward:
    """American polyconic: the older USGS sheets."""
    meridian = _meridian(ell)
    origin = meridian(math.radians(lat0))

    def forward(phi: float, lam: float) -> tuple[float, float]:
        if abs(phi) < 1e-10:
            return ell.a * lam, -origin
        cot, angle = math.cos(phi) / math.sin(phi), lam * math.sin(phi)
        n = ell.a / math.sqrt(1 - ell.e2 * math.sin(phi) ** 2)
        return n * cot * math.sin(angle), meridian(phi) - origin + n * cot * (1 - math.cos(angle))
    return forward


SPHERE = Ellipsoid(6378137.0, 0.0)


def web_mercator() -> Crs:
    return Crs(projection=mercator(SPHERE), name="Web Mercator")


def utm(zone: int, south: bool = False, datum: Datum | None = None) -> Crs:
    if not 1 <= zone <= 60:
        raise ProjectionError(f"UTM zone {zone}")
    datum = datum or Datum()
    return Crs(datum, transverse_mercator(datum.ellipsoid, 0.0, 0.9996), zone * 6 - 183.0, -40.0 if south else 40.0,
               500_000.0, 10_000_000.0 if south else 0.0, name=f"UTM {zone}{'S' if south else 'N'}")


def from_epsg(code: int) -> Crs:
    if code in (4326, 4269, 4258, 4979):
        return Crs(name="degrees")
    if code == 4267:
        return Crs(NAD27, name="degrees, NAD27")
    if code in (3857, 900913, 3785, 102100):
        return web_mercator()
    for first, last, base, south, datum in ((32601, 32660, 32600, False, None), (32701, 32760, 32700, True, None),
                                            (26901, 26923, 26900, False, None), (25828, 25838, 25800, False, None),
                                            (26701, 26722, 26700, False, NAD27)):
        if first <= code <= last:
            return utm(code - base, south, datum)
    raise ProjectionError(f"EPSG:{code}")


# ─── from a WKT text ─────────────────────────────────────────────────────────


def _wkt_tree(text: str) -> list:
    """KEYWORD["name",1,OTHER[…]] as ["KEYWORD", "name", 1.0, ["OTHER", …]]"""
    tokens = re.findall(r'"(?:[^"]|"")*"|[A-Za-z_][\w]*|[-+]?[\d.]+(?:[eE][-+]?\d+)?|[\[\](),]', text[:20_000])
    stack: list[list] = [[]]
    for i, token in enumerate(tokens):
        if token in "[(":
            continue
        if token in "])":
            if len(stack) > 1:
                stack.pop()
        elif token == ",":
            continue
        elif i + 1 < len(tokens) and tokens[i + 1] in "[(":
            node = [token.upper()]
            stack[-1].append(node)
            stack.append(node)
        elif token[0] == '"':
            stack[-1].append(token[1:-1])
        else:
            try:
                stack[-1].append(float(token))
            except ValueError:
                stack[-1].append(token)
    found = [n for n in stack[0] if isinstance(n, list)]
    if not found:
        raise ProjectionError("no projection in the text")
    return found[0]


def _child(node: list, key: str) -> list | None:
    return next((c for c in node[1:] if isinstance(c, list) and c[0] == key), None)


def _plain(text: object) -> str:
    return re.sub(r"[^a-z0-9]", "", str(text).lower())


_LIKE_WGS84 = re.compile(r"wgs(19)?84|worldgeodeticsystem1984|northamerican(datum)?(of)?1983|nad(19)?83|etrs(19)?89"
                         r"|europeanterrestrialreferencesystem(19)?89|gda(19)?94|gda2020|geocentricdatumofaustralia"
                         r"|nzgd2000|rgf(19)?93|reseaugeodesiquefrancais(19)?93|newzealandgeodeticdatum2000|sirgas|jgd20(00|11)|itrf")


def _datum(geogcs: list) -> Datum:
    node = _child(geogcs, "DATUM")
    if not node:
        raise ProjectionError("no datum")
    name, spheroid = _plain(node[1]), _child(node, "SPHEROID")
    meridian = _child(geogcs, "PRIMEM")
    if meridian and len(meridian) > 2 and abs(float(meridian[2])) > 1e-9:
        raise ProjectionError(f"prime meridian {meridian[1]}")
    if _LIKE_WGS84.search(name):
        return Datum()
    if re.search(r"northamerican(datum)?(of)?1927|nad(19)?27", name):
        return NAD27
    shift = _child(node, "TOWGS84")
    if shift and spheroid and len(shift) in (4, 8):
        return Datum(Ellipsoid(float(spheroid[2]), float(spheroid[3])), tuple(float(v) for v in shift[1:]))
    raise ProjectionError(f"datum {node[1]}")


def from_wkt(text: str) -> Crs:
    try:
        return _from_tree(_wkt_tree(text))
    except (IndexError, TypeError, ValueError, ZeroDivisionError, OverflowError) as err:
        if isinstance(err, ProjectionError):
            raise
        raise ProjectionError(f"the projection's text: {err}") from err


def _from_tree(tree: list) -> Crs:
    if tree[0] == "GEOGCS":
        return Crs(_datum(tree), name="degrees")
    geogcs = _child(tree, "GEOGCS")
    if tree[0] != "PROJCS" or not geogcs:
        raise ProjectionError(str(tree[0]))
    datum = _datum(geogcs)
    given = _child(tree, "PROJECTION")
    kind = _plain(given[1]) if given else ""
    values = {_plain(c[1]): float(c[2]) for c in tree if isinstance(c, list) and c[0] == "PARAMETER"}
    unit = _child(tree, "UNIT")
    metres = float(unit[2]) if unit else 1.0
    if not 1e-4 < metres < 1e5:
        raise ProjectionError("unit")

    def value(*names: str, default: float = 0.0) -> float:
        return next((values[n] for n in names if n in values), default)

    lat0 = value("latitudeoforigin", "latitudeofcenter", "latitudeofcentre")
    lon0 = value("centralmeridian", "longitudeofcenter", "longitudeofcentre", "longitudeoforigin")
    lat1, lat2 = value("standardparallel1", default=lat0), value("standardparallel2", default=math.nan)
    if math.isnan(lat2):
        lat2 = lat1
    k0 = value("scalefactor", default=1.0)
    ell, start = datum.ellipsoid, lat0
    if kind in ("transversemercator", "gausskruger"):
        forward, start = transverse_mercator(ell, lat0, k0), lat0 or (45.0 if value("falsenorthing") <= 0 else -30.0)
    elif kind.startswith("lambertconformalconic") and "belgium" not in kind:
        forward = lambert_conic(ell, lat0, lat1, lat2, k0)
    elif kind in ("albers", "albersconicequalarea"):
        forward = albers(ell, lat0, lat1, lat2)
    elif kind in ("mercatorauxiliarysphere", "popularvisualisationpseudomercator"):
        forward = mercator(SPHERE)
    elif kind in ("mercator", "mercator1sp", "mercator2sp"):
        sphere = "pseudo" in _plain(tree[1]) or "webmercator" in _plain(tree[1])
        forward = mercator(SPHERE if sphere else ell, value("standardparallel1"), k0)
    elif kind == "polyconic":
        forward = polyconic(ell, lat0)
    else:
        raise ProjectionError(str(given[1]) if given else "no projection")
    return Crs(datum, forward, lon0, start, value("falseeasting") * metres, value("falsenorthing") * metres, metres,
               str(tree[1]))
