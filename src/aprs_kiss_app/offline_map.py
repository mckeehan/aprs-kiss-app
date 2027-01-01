"""The offline base map: country borders, coastlines and bigger cities from Natural Earth (public domain).

Bundled with the app (offline/world.json, built by tools/build_offline_map.py), so the map works
with no internet at all, for APRS as well as TAK. Cities appear by size as you zoom in.
"""

from __future__ import annotations

import functools
import json
import logging
import math
import pathlib
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

import flet as ft
import flet_map as fm

from aprs_kiss_core import aprsdos, navitdraw, radar, tilemaps, units

_LOGGER = logging.getLogger(__name__)

DATA = pathlib.Path(__file__).with_name("offline") / "world.json"
ATTRIBUTION = "Natural Earth, GeoNames"
BORDER = "#7B5EA7"
COAST = "#4A7FB0"
WATER_HINT = "#DCE9F5"
# The map is light in the dark mode too, like the OSM and imported tiles: land, names and dots in fixed colours
# (with night maps, Settings › Offline maps, in those of NIGHT below)
LAND = "#F2EFE9"  # OpenStreetMap's land colour, also under tiles still loading
CITY_COLOR = "#2B2B2B"
TOWN_COLOR = "#555555"


@functools.lru_cache(maxsize=1)
def data() -> dict:
    try:
        return json.loads(DATA.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"borders": [], "coast": [], "cities": [], "towns": [], "peaks": [], "motorways": [], "roads": []}


MIN_ZOOM = 3  # further out the world repeats side by side
TIERS = (  # (up to zoom, which cities)
    (4.0, lambda pop, capital: capital and pop >= 2_000_000),
    (6.0, lambda pop, capital: capital or pop >= 1_000_000),
    (7.5, lambda pop, capital: capital or pop >= 300_000),
    (99, lambda pop, capital: True),
)


def tier(zoom: float) -> int:
    """Which cities to show: more of them, smaller ones, as you zoom in."""
    return next(i for i, (limit, _) in enumerate(TIERS) if zoom < limit)


MIN_HALF = 3.0  # degrees of latitude: at least ~330 km around the middle of the map is kept
PLACE_SCREENS = 500  # pixels each way for the names
SCREENS = 900  # pixels each way from the middle: a screen and a half, so a short pan needs nothing new


@dataclass(frozen=True)
class Region:
    """The part of the world sent to the screen: a box around the middle of the map, and how finely."""

    south: float
    north: float
    west: float
    east: float
    step: float  # points closer than this (degrees) are left out: under ~2.5 pixels at this zoom
    zoom_key: int

    @classmethod
    def around(cls, lat: float, lon: float, zoom: float, screens: float = SCREENS,
               min_half: float = MIN_HALF) -> Region:
        per_pixel = 360 / (256 * 2 ** zoom)
        half = max(min_half, per_pixel * screens)
        half_lon = min(180.0, half / max(math.cos(math.radians(min(abs(lat), 80))), 0.2))
        if half >= 60:  # most of the world in view: all of it, no box to leave
            return cls(-90, 90, -180, 180, per_pixel * 2.5, round(zoom))
        return cls(max(-90.0, lat - half), min(90.0, lat + half), max(-180.0, lon - half_lon),
                   min(180.0, lon + half_lon), per_pixel * 2.5, round(zoom))

    def contains(self, lat: float, lon: float) -> bool:
        return self.south <= lat <= self.north and self.west <= lon <= self.east

    def covers(self, lat: float, lon: float, zoom: float) -> bool:
        """Still good for this view: the same zoom, and the middle not near the edge of the box."""
        if round(zoom) != self.zoom_key:
            return False
        if self.west <= -180 and self.east >= 180 and self.south <= -90 and self.north >= 90:
            return True
        quarter_lat, quarter_lon = (self.north - self.south) / 4, (self.east - self.west) / 4
        return (self.south + quarter_lat <= lat <= self.north - quarter_lat
                and self.west + quarter_lon <= lon <= self.east - quarter_lon)


def clip(lines: list, region: Region) -> list[list]:
    """The pieces of the lines inside the region, thinned out to what the zoom can show."""
    out = []
    step = region.step
    for line in lines:
        piece: list = []
        prev = None
        for point in line:
            lat, lon = point
            if region.contains(lat, lon):
                if not piece and prev is not None:
                    piece.append(prev)  # from just outside, so the line reaches the edge
                if not piece or abs(lat - piece[-1][0]) + abs(lon - piece[-1][1]) >= step:
                    piece.append(point)
            elif piece:
                piece.append(point)
                _keep(out, piece, step)
                piece = []
            prev = point
        if piece:
            if piece[-1] is not line[-1]:
                piece.append(line[-1])
            _keep(out, piece, step)
    return out


def _keep(out: list, piece: list, step: float) -> None:
    """A piece worth drawing: not a speck (an islet smaller than a few pixels at this zoom)."""
    if len(piece) < 2:
        return
    lats, lons = [p[0] for p in piece], [p[1] for p in piece]
    if max(lats) - min(lats) + max(lons) - min(lons) >= step * 2:
        out.append(piece)


def _polylines(lines: list, color: str, width: float) -> list[fm.PolylineMarker]:
    return [fm.PolylineMarker(coordinates=[fm.MapLatitudeLongitude(lat, lon) for lat, lon in line], color=color,
                              stroke_width=width)
            for line in lines]


def city_markers(level: int, region: Region | None = None, color: str = CITY_COLOR) -> list[fm.Marker]:
    out = []
    keep = TIERS[level][1]
    for name, lat, lon, pop, capital in data()["cities"]:
        if not keep(pop, bool(capital)) or (region and not region.contains(lat, lon)):
            continue
        out.append(fm.Marker(
            coordinates=fm.MapLatitudeLongitude(lat, lon), width=140, height=30,
            content=ft.Column([
                ft.Container(width=7 if capital else 5, height=7 if capital else 5, border_radius=4,
                             bgcolor=color),
                ft.Text(name, size=11 if capital else 10, weight=ft.FontWeight.BOLD if capital else None,
                        color=color, no_wrap=True),
            ], spacing=0, tight=True, horizontal_alignment=ft.CrossAxisAlignment.CENTER),
        ))
    return out


TOWN_TIERS = ((8.5, None), (9.5, 20000), (10.5, 10000), (11.5, 5000), (12.5, 2000), (99, 0))  # (up to zoom, smallest)
PEAK_TIERS = ((7.0, None), (8.5, 1), (10.0, 5), (11.0, 15), (99, 99))  # (up to zoom, each country's N highest)
ROAD_TIERS = ((5.0, False, False), (7.5, True, False), (99, True, True))  # (up to zoom, motorways, main roads)
MOTORWAY = "#E57373"
MAIN_ROAD = "#FFB74D"
PEAK_COLOR = "#8D6E63"


@dataclass(frozen=True)
class Look:
    """The bundled map's colours."""

    land: str = LAND
    coast: str = COAST
    border: str = BORDER
    motorway: str = MOTORWAY
    main_road: str = MAIN_ROAD
    city: str = CITY_COLOR
    town: str = TOWN_COLOR
    peak: str = PEAK_COLOR


DAY = Look()
# beside and under the street maps the app draws at night (navitdraw.NIGHT_…): the same ground and roads
NIGHT = Look(land=navitdraw.NIGHT_GROUND, coast="#3A6E96", border="#8A72A3", motorway=navitdraw.NIGHT_LINES[-1],
             main_road=navitdraw.NIGHT_LINES[-4], city=navitdraw.NIGHT_TEXT, town="#98A0A8", peak="#A98B7F")


def _limit(tiers, zoom):
    return next(value for upto, value in tiers if zoom < upto)


def town_markers(zoom: float, region: Region | None = None, color: str = TOWN_COLOR) -> list[fm.Marker]:
    """Smaller towns (GeoNames, Europe): the bigger ones first as you zoom in, all of 5000+ people close up."""
    least = _limit(TOWN_TIERS, zoom)
    if least is None:
        return []
    return [fm.Marker(
        coordinates=fm.MapLatitudeLongitude(lat, lon), width=120, height=26,
        content=ft.Column([
            ft.Container(width=4, height=4, border_radius=2, bgcolor=color),
            ft.Text(name, size=9, color=color, no_wrap=True),
        ], spacing=0, tight=True, horizontal_alignment=ft.CrossAxisAlignment.CENTER),
    ) for name, lat, lon, pop in data().get("towns", [])
        if pop >= least and (region is None or region.contains(lat, lon))]


def peak_markers(zoom: float, region: Region | None = None, color: str = PEAK_COLOR) -> list[fm.Marker]:
    """Each country's highest peaks: the very highest first, the others as you zoom in."""
    ranks = _limit(PEAK_TIERS, zoom)
    if ranks is None:
        return []
    return [fm.Marker(
        coordinates=fm.MapLatitudeLongitude(lat, lon), width=130, height=30,
        content=ft.Column([
            ft.Text("▲", size=10, color=color),
            ft.Text(f"{name} {metres} m", size=9, color=color, weight=ft.FontWeight.BOLD, no_wrap=True),
        ], spacing=0, tight=True, horizontal_alignment=ft.CrossAxisAlignment.CENTER),
    ) for name, lat, lon, metres, rank in data().get("peaks", [])
        if rank < ranks and (region is None or region.contains(lat, lon))]


class OfflineLayers:
    """The offline map around the middle of the screen, not the whole world.

    Only the borders, coasts and cities in a box around what is on screen go to the map, thinned
    out to what the zoom can show; when the map is moved far enough or zoomed, the box is refilled.
    """

    def __init__(self, lat: float, lon: float, zoom: float, look: Look = DAY) -> None:
        self.look = look
        self.coast = fm.PolylineLayer(polylines=[])
        self.roads = fm.PolylineLayer(polylines=[])  # under the borders: motorways, closer up main roads too
        self.borders = fm.PolylineLayer(polylines=[])
        self.cities = fm.MarkerLayer(markers=[], rotate=True)  # names stay upright on a turned map
        self.region: Region | None = None
        self.places: Region | None = None  # the names (cities, towns, peaks) cover a smaller box
        self.moved(lat, lon, zoom)

    @property
    def layers(self) -> list:
        return [self.coast, self.roads, self.borders, self.cities]

    def set_look(self, look: Look, lat: float, lon: float, zoom: float) -> None:
        """Day or night: everything sent again, in the other colours."""
        if look != self.look:
            self.look, self.region, self.places = look, None, None
            self.moved(lat, lon, zoom)

    def moved(self, lat: float, lon: float, zoom: float) -> bool:
        """The map moved: refill the layers when the box no longer covers it; True when they changed."""
        changed = False
        look = self.look
        if not (self.region and self.region.covers(lat, lon, zoom)):
            d = data()
            self.region = region = Region.around(lat, lon, zoom)
            self.coast.polylines = _polylines(clip(d["coast"], region), look.coast, 1.0)
            self.borders.polylines = _polylines(clip(d["borders"], region), look.border, 1.4)
            _, motorways, main = next(t for t in ROAD_TIERS if zoom < t[0])
            self.roads.polylines = (
                (_polylines(clip(d.get("roads", []), region), look.main_road, 1.2) if main else [])
                + (_polylines(clip(d.get("motorways", []), region), look.motorway, 2.0) if motorways else []))
            changed = True
        if not (self.places and self.places.covers(lat, lon, zoom)):
            # names only around what is on screen (about a screen and a half each way): close up there
            # are thousands of towns within the lines' box, too many labels for a phone
            self.places = places = Region.around(lat, lon, zoom, screens=PLACE_SCREENS, min_half=0.2)
            self.cities.markers = (peak_markers(zoom, places, look.peak) + town_markers(zoom, places, look.town)
                                   + city_markers(tier(zoom), places, look.city))  # the big cities drawn on top
            changed = True
        return changed


# ─── maps the user imported (MBTiles, PMTiles, …), shown over the bundled map when offline ───

_server: tilemaps.TileServer | None = None
_serving = threading.Lock()  # the maps opened (settings) and the server started again, one at a time
_custom: list[tuple[str, tilemaps.TileSource]] = []
_dos: list[aprsdos.DosMap] = []  # APRSdos vector maps (*.MAP): drawn as lines and labels, not served as tiles


_failed: dict[str, tilemaps.MapError] = {}  # the imported maps that could not be opened, by path

_hidden: set[str] = set()  # imported maps switched off in Settings › Offline maps: open, but not drawn

_auto_order = [True]  # the most detailed imported map on top (Settings › Offline maps), else the list's order


def set_custom_maps(paths: list[str], auto_order: bool = True, hidden: Iterable[str] = ()
                    ) -> list[tuple[str, tilemaps.MapError]]:
    """Open the imported maps (slow for big folders: call from a thread); the ones that failed. The hidden ones are
    opened too: Settings says what they are, and showing one again takes no time."""
    global _server
    _auto_order[0] = auto_order
    set_hidden(hidden)
    tiles = [p for p in paths if not aprsdos.is_dos_map(p)]
    dos_paths = [p for p in paths if aprsdos.is_dos_map(p)]
    with _serving:
        dos = tilemaps.open_all(dos_paths, _load_dos)
        failed = [(p, r) for p, r in zip(dos_paths, dos, strict=True) if isinstance(r, tilemaps.MapError)]
        _dos[:] = [m for m in dos if not isinstance(m, tilemaps.MapError)]
        if _server is None and tiles:
            _server = tilemaps.TileServer()
        opened, tile_failed = _server.set_maps(tiles) if _server else ([], [])
        _custom[:] = opened
        failed += tile_failed
        _failed.clear()
        _failed.update({str(Path(p)): err for p, err in failed})
    for path, err in failed:
        _LOGGER.warning("Offline map %s cannot be used: %s", path, err)
    return failed


def _load_dos(path: str) -> aprsdos.DosMap:
    try:
        return aprsdos.load(path)
    except aprsdos.DosMapError as err:
        cause = err.__cause__
        raise (tilemaps.read_error(cause) if isinstance(cause, OSError)
               else tilemaps.MapError("read", str(err))) from err


def failed_maps() -> dict[str, tilemaps.MapError]:
    """The imported maps that could not be opened and why, by path."""
    return dict(_failed)


def revive_custom_maps() -> bool:
    """Back from the background: the tile server started again if the phone closed its ports meanwhile (waits for
    connections: call from a thread). True: it was, and the maps have to be drawn anew."""
    with _serving:
        opened = _server.revive() if _server else None
        if opened is None:
            return False
        _custom[:] = opened
    _LOGGER.info("Offline maps: the tile server had stopped answering, started again")
    return True


def set_hidden(paths: Iterable[str]) -> None:
    """These of the opened maps are not used for anything on the map."""
    global _hidden
    _hidden = {str(Path(p)) for p in paths}


def opened_maps() -> dict[str, tilemaps.TileSource | aprsdos.DosMap]:
    """Every imported map that could be opened, by its path, the hidden ones too."""
    return {str(m.path): m for m in [*(source for _, source in _custom), *_dos]}


def dos_maps() -> list[aprsdos.DosMap]:
    """The APRSdos maps to draw."""
    return [m for m in _dos if str(m.path) not in _hidden]


class DosLayers:
    """The APRSdos maps: their lines in APRSdos colours (EGA; darker ones on a light map), their labels from the
    zoom their range asks for. retro: as APRSdos drew them, on black. night: in the same colours, on the dark map."""

    def __init__(self, maps: list[aprsdos.DosMap], retro: bool, night: bool = False) -> None:
        palette = aprsdos.EGA if retro or night else aprsdos.ON_LIGHT
        self.lines = fm.PolylineLayer(polylines=[
            fm.PolylineMarker(coordinates=[fm.MapLatitudeLongitude(lat, lon) for lat, lon in f.points],
                              color=palette[f.color], stroke_width=aprsdos.WIDTH.get(f.color, 1.0))
            for m in maps for f in m.features])
        self.labels = fm.MarkerLayer(markers=[], rotate=True)
        self._all = [(aprsdos.min_zoom(lb.range_mi), lb) for m in maps for lb in m.labels]
        self._palette, self._retro, self._step = palette, retro, None

    @property
    def layers(self) -> list:
        return [self.lines, self.labels]

    def zoomed(self, zoom: float) -> bool:
        step = int(zoom * 2)
        if step == self._step:
            return False
        self._step = step
        self.labels.markers = [self._label(lb) for z, lb in self._all if z <= zoom]
        return True

    def _label(self, lb: aprsdos.Label) -> fm.Marker:
        # APRSdos printed labels to the left of their point
        colour = self._palette[lb.color if lb.symbol else 15]
        return fm.Marker(
            coordinates=fm.MapLatitudeLongitude(lb.lat, lb.lon), width=110, height=16,
            alignment=ft.Alignment.CENTER_LEFT,
            content=ft.Text(("• " if lb.symbol else "") + lb.text, size=11, weight=ft.FontWeight.BOLD, no_wrap=True,
                            color=colour, font_family="monospace" if self._retro else None))


def custom_maps() -> list[tuple[str, tilemaps.TileSource]]:
    """The imported tile maps to draw (url, map), in the order they are drawn when that is not automatic."""
    return [(url, source) for url, source in _custom if str(source.path) not in _hidden]


def zoom_limits(lat: float, lon: float, offline: bool, imported: bool, online: str, usual: float
                ) -> tuple[float, float]:
    """The zooms at which the map in use shows something at this place, for a zoom the app picks by itself (by
    speed). Offline without an imported map here: no closer than the usual one, the bundled map has no more."""
    if not offline:
        return MIN_ZOOM, 17 if online == "otm" else 19
    if imported and dos_maps():
        return MIN_ZOOM, 19  # lines, sharp at any zoom
    here = [s for _, s in custom_maps() if s.bounds is None
            or (s.bounds[0] <= lon <= s.bounds[2] and s.bounds[1] <= lat <= s.bounds[3])] if imported else []
    if not here:
        return MIN_ZOOM, usual
    top = max(usual, *(s.max_zoom for s in here))
    return min(top, max(MIN_ZOOM, min(s.min_zoom for s in here))), top


TILE_ERRORS_LOGGED = 20  # for each map: enough to see why, without filling the log


def _tile_error_logger(name: str) -> Callable[[ft.Event], None]:
    """Says in the log which tiles could not be loaded, also the second time. A tile the map file does not have
    (404) is no error: maps have holes and ragged edges."""
    count = 0

    def failed(e: ft.Event) -> None:
        nonlocal count
        ft.context.disable_auto_update()  # nothing to redraw, and there can be many of these (404s) at once
        error = str(e.data)
        if "statusCode: 404" in error:
            return
        count += 1
        if count <= TILE_ERRORS_LOGGED:
            _LOGGER.warning("Offline map %s: a tile did not load: %s", name, error)

    return failed


def _custom_layer(url: str, source: tilemaps.TileSource) -> fm.TileLayer:
    bounds = None
    if source.bounds:
        w, s, e, n = source.bounds
        bounds = fm.MapLatitudeLongitudeBounds(fm.MapLatitudeLongitude(n, w), fm.MapLatitudeLongitude(s, e))
    # past its most detailed zoom the map's own tiles are enlarged; where it has none the bundled map shows
    # fallback_url: the same tile once more. The map library never repeats a request whose connection failed, and
    # may take over the blank picture of one it cancelled while the map moved: the tile stayed empty from then on.
    # With a fallback it asks again after a failure and does not share pictures between requests.
    ports = [str(port) for port in _server.ports] if _server else []  # {s} in the address: each tile has its port
    return fm.TileLayer(url_template=url, fallback_url=f"{url}?again", subdomains=ports,
                        on_image_error=_tile_error_logger(source.path.name), user_agent_package_name="aprs_kiss_app",
                        tile_bounds=bounds, min_native_zoom=source.min_zoom, max_native_zoom=source.max_zoom,
                        max_zoom=20, min_zoom=max(0, source.min_zoom - 1), keep_buffer=1, pan_buffer=0)


RADAR_OPACITY = 0.35  # the map still shows through the rain (config.radar_opacity, the map menu's slider)


def radar_layer(frame: radar.Frame, opacity: float = RADAR_OPACITY) -> fm.TileLayer:
    """One radar picture as a see-through layer. A new layer for each picture: its own address, so the map
    loads it and does not keep the tiles of the one before."""
    bounds = None
    if frame.bounds:
        w, s, e, n = frame.bounds
        bounds = fm.MapLatitudeLongitudeBounds(fm.MapLatitudeLongitude(n, w), fm.MapLatitudeLongitude(s, e))
    return fm.TileLayer(url_template=frame.url, user_agent_package_name=USER_AGENT, opacity=opacity,
                        tile_bounds=bounds, max_native_zoom=frame.max_native_zoom, max_zoom=20,
                        keep_buffer=1, pan_buffer=0)


TILES = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
# OpenTopoMap: contour lines and hill shading on OpenStreetMap data, to zoom 17 (its servers have no more)
TOPO_TILES = "https://tile.opentopomap.org/{z}/{x}/{y}.png"
TOPO_CREDIT = "© OpenStreetMap, SRTM · © OpenTopoMap (CC-BY-SA)"
# OpenStreetMap's tile usage policy asks for an identifying User-Agent.
USER_AGENT = "io.github.michalsiman.aprs_kiss_app"
OSM_CREDIT = "© OpenStreetMap"


def gestures() -> fm.InteractionConfiguration:
    """Two fingers either zoom or turn the map, not both at once, and turning needs a clear twist
    (60° instead of 20°): zooming and panning no longer turn the map by accident.

    Keyboard: only the arrow keys pan. flet_map also turns the map with Q/E, zooms with R/F and pans with
    WASD, ignoring ⌘ and Ctrl, and keeps those keys: on a Mac ⌘Q turned the map instead of quitting the app
    (and ⌘W, ⌘A, ⌘S… never reached the menu)."""
    return fm.InteractionConfiguration(
        enable_multi_finger_gesture_race=True, rotation_threshold=60,
        keyboard_configuration=fm.KeyboardConfiguration(
            enable_qe_rotating=False, enable_rf_zooming=False, enable_wasd_panning=False))


class BaseMap:
    """What lies under the markers: OpenStreetMap tiles or the offline map, and a small credit line.

    Switching between the two only shows and hides layers. The offline map (tens of thousands of
    points) goes to the screen once, the first time it is wanted, and not again on every switch,
    which made switching slow, above all on phones.
    """

    def __init__(self, markers: fm.MarkerLayer, center: tuple[float, float], zoom: float,
                 tile_opacity: float = 1.0, trails: fm.PolylineLayer | None = None, overlays: tuple = (),
                 under: tuple = ()) -> None:
        self.markers, self.center, self.zoom, self.trails = markers, center, zoom, trails
        self.overlays = list(overlays)  # drawn over the stations (the distance measurement)
        self.under = list(under)  # drawn under the stations and their trails (imported routes, the way to go)
        self.tiles = fm.TileLayer(url_template=TILES, user_agent_package_name=USER_AGENT, max_zoom=19,
                                  opacity=tile_opacity)
        self.offline: OfflineLayers | None = None
        self._custom: dict[str, fm.TileLayer] = {}
        self.dos: DosLayers | None = None
        self._dos_key: tuple | None = None
        self.retro = False  # the APRSdos look is on: a black map with nothing but the APRSdos maps
        self.night = False  # what is shown now is in dark colours (layers)
        # weather radar over the online map (the map view sets it): the layer and "Radar: IEM NEXRAD 14:35"
        self.radar: fm.TileLayer | None = None
        self.radar_credit = ""
        self.credit_text = ft.Text(size=8, color=ft.Colors.ON_SURFACE_VARIANT)
        # Small and see-through, in the corner: the credit OpenStreetMap asks for, without covering the map.
        self.credit = ft.Container(self.credit_text, right=0, bottom=0, padding=ft.Padding.symmetric(horizontal=3),
                                   bgcolor=ft.Colors.with_opacity(0.55, ft.Colors.SURFACE),
                                   border_radius=ft.BorderRadius.only(top_left=4))

    def layers(self, offline: bool, imported: bool = False, online: str = "osm", retro: bool = False,
               night: bool = False) -> list:
        """online: "osm" OpenStreetMap, "otm" OpenTopoMap (when not offline). retro: the APRSdos look (black, only
        the APRSdos maps) when they are shown. night: the maps the app draws itself in dark colours; the online map and
        imported pictures stay as they are."""
        self.night = night and offline
        topo = online == "otm"
        self.tiles.url_template = TOPO_TILES if topo else TILES
        self.tiles.max_zoom = 17 if topo else 19
        if offline and self.offline is None:
            self.offline = OfflineLayers(*self.center, self.zoom, NIGHT if night else DAY)
        elif offline:
            self.offline.set_look(NIGHT if night else DAY, *self.center, self.zoom)
        self.tiles.visible = not offline
        custom = custom_maps() if offline and imported else []
        custom = [custom[i] for i in tilemaps.draw_order([s for _, s in custom], _auto_order[0])]  # bottom first
        if night:
            custom = [(tilemaps.TileServer.night_url(url) if source.drawn else url, source) for url, source in custom]
        self._custom = {url: self._custom.get(url) or _custom_layer(url, source) for url, source in custom}
        extra = (self.offline.layers if self.offline else []) + list(self._custom.values())
        for layer in extra:
            layer.visible = offline
        dos = dos_maps() if offline and imported else []
        self.retro = bool(dos) and retro
        key = (tuple(id(m) for m in dos), self.retro, self.night)
        if key != self._dos_key:
            self._dos_key = key
            self.dos = DosLayers(dos, self.retro, self.night) if dos else None
            if self.dos:
                self.dos.zoomed(self.zoom)
        if self.retro:  # nothing of the bundled map under them: APRSdos drew on black
            for layer in extra:
                layer.visible = False
        dos_layers = self.dos.layers if self.dos else []
        credits = list(dict.fromkeys(source.attribution or source.name for _, source in custom))  # once each
        if dos:
            credits.append("APRSdos")
        self.credit_text.value = ((" · ".join([*credits, *([] if self.retro else [ATTRIBUTION])]) + " (offline)")
                                  if offline else TOPO_CREDIT if topo else OSM_CREDIT)
        radar_layers = [self.radar] if self.radar and not offline else []  # live data: online only
        if radar_layers and self.radar_credit:
            self.credit_text.value += " · " + self.radar_credit
        return [self.tiles, *extra, *dos_layers, *radar_layers, *self.under, *([self.trails] if self.trails else []),
                self.markers, *self.overlays]

    @property
    def land(self) -> str:
        """The map's ground, for what is shown now (layers); the APRSdos look: black like the DOS screen."""
        return "#000000" if self.retro else NIGHT.land if self.night else LAND

    def moved(self, lat: float, lon: float, zoom: float, offline: bool) -> bool:
        """Remember where the map is; True when the offline layers were refilled and need an update."""
        self.center, self.zoom = (lat, lon), zoom
        labels = bool(self.dos and offline and self.dos.zoomed(zoom))
        return bool(self.offline and offline and self.offline.moved(lat, lon, zoom)) or labels


class ScaleBar:
    """The map's scale: a short bar with its length ("500 m", "10 km") in the lower left corner.

    The map library has none, so it is drawn here from the zoom and the latitude (Web Mercator: a
    pixel is 156543 m × cos(latitude) / 2^zoom), and redrawn whenever the app learns where the map is.
    """

    MAX_PX = 90  # the bar is at most this long; its length is a round 1, 2 or 5 × 10^n

    def __init__(self) -> None:
        self.label = ft.Text(size=10, weight=ft.FontWeight.BOLD, color=ft.Colors.ON_SURFACE)
        self.bar = ft.Container(height=4, border=ft.Border.only(
            left=ft.BorderSide(1.5, ft.Colors.ON_SURFACE), right=ft.BorderSide(1.5, ft.Colors.ON_SURFACE),
            bottom=ft.BorderSide(1.5, ft.Colors.ON_SURFACE)))
        self.control = ft.Container(
            ft.Column([self.label, self.bar], spacing=1, tight=True,
                      horizontal_alignment=ft.CrossAxisAlignment.CENTER),
            left=8, bottom=6, padding=ft.Padding.symmetric(horizontal=4, vertical=1), border_radius=4,
            bgcolor=ft.Colors.with_opacity(0.6, ft.Colors.SURFACE),
        )

    @staticmethod
    def pick(metres_per_px: float, max_px: float) -> tuple[float, float]:
        """(metres, pixels): the longest round distance that fits in max_px."""
        if metres_per_px <= 0 or max_px <= 0:
            return 0.0, 0.0
        most = metres_per_px * max_px
        step = 10 ** math.floor(math.log10(most))
        if step > most:
            step /= 10  # float rounding near a power of 10 (e.g. math.log10(1 - 1e-16) == 0.0)
        metres = max((m for m in (step, 2 * step, 5 * step) if m <= most), default=step)
        return metres, metres / metres_per_px

    def show(self, lat: float, zoom: float) -> None:
        per_px = 156543.03392 * math.cos(math.radians(max(-85.0, min(85.0, lat)))) / 2 ** zoom
        if units.current.miles:  # "500 ft", "2 mi"
            mi_per_px = per_px / 1000 / units.KM_PER_MI
            if mi_per_px * self.MAX_PX >= 1:
                miles, px = self.pick(mi_per_px, self.MAX_PX)
                self.label.value = f"{miles:g} mi"
            else:
                feet, px = self.pick(per_px * units.FT_PER_M, self.MAX_PX)
                self.label.value = f"{feet:g} ft"
            self.bar.width = px
            return
        metres, px = self.pick(per_px, self.MAX_PX)
        self.bar.width = px
        self.label.value = f"{metres / 1000:g} km" if metres >= 1000 else f"{metres:g} m"
