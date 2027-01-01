"""Settings › Appearance › Night maps: when they are on, which maps turn dark, and that nothing light is left over."""

import pathlib
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from aprs_kiss_core import navitdraw  # noqa: E402
from aprs_kiss_core.config import Config  # noqa: E402
from aprs_kiss_core.tilemaps import TileSource  # noqa: E402

try:
    import flet as ft
    import flet_map as fm

    from aprs_kiss_app import legend, offline_map
    from aprs_kiss_app.app import App
    from aprs_kiss_app.views.map import GRID_TEXT, NAV_COLOR, NIGHT_DISC, MapView
except ImportError:  # the CI's core-only install has no Flet
    ft = fm = legend = offline_map = App = MapView = None

STREETS, PICTURES = "http://127.0.0.1:{s}/m1x0/{z}/{x}/{y}", "http://127.0.0.1:{s}/m1x1/{z}/{x}/{y}"


class ConfigTest(unittest.TestCase):
    def test_off_unless_chosen(self):
        self.assertEqual(Config().map_night, "off")


@unittest.skipIf(App is None, "flet is not installed")
class ChoiceTest(unittest.TestCase):
    def app(self, choice: str, mode, brightness=None) -> App:
        app = App.__new__(App)
        app.engine = types.SimpleNamespace(config=Config(map_night=choice))
        app.page = types.SimpleNamespace(theme_mode=mode, platform_brightness=brightness)
        app._night_shown, app.redrawn = False, 0
        app.base_maps_changed = lambda: setattr(app, "redrawn", app.redrawn + 1)
        app.update_shown = lambda: None
        return app

    def test_when(self):
        light, dark, system = ft.ThemeMode.LIGHT, ft.ThemeMode.DARK, ft.ThemeMode.SYSTEM
        for choice, mode, brightness, night in (
                ("off", dark, ft.Brightness.DARK, False), ("always", light, ft.Brightness.LIGHT, True),
                ("theme", light, ft.Brightness.DARK, False), ("theme", dark, ft.Brightness.LIGHT, True),
                ("theme", system, ft.Brightness.DARK, True), ("theme", system, ft.Brightness.LIGHT, False),
                ("theme", system, None, False)):
            self.assertIs(self.app(choice, mode, brightness).night_map(), night, (choice, mode, brightness))

    def test_drawn_again_only_when_it_changes(self):
        app = self.app("theme", ft.ThemeMode.SYSTEM, ft.Brightness.LIGHT)
        app._brightness_changed(None)
        self.assertEqual(app.redrawn, 0)
        app.page.platform_brightness = ft.Brightness.DARK
        app._brightness_changed(None)
        app._brightness_changed(None)
        self.assertEqual(app.redrawn, 1)
        app.engine.config = Config(map_night="always")  # saved in Settings
        app._follow_night()
        self.assertEqual(app.redrawn, 1)  # dark already
        app.engine.config = Config(map_night="off")
        app._follow_night()
        self.assertEqual(app.redrawn, 2)

    def test_kept_with_save(self):
        """Picked in Settings: part of the form like the appearance, nothing changed until Save."""
        from aprs_kiss_app.views.settings import SettingsView  # noqa: PLC0415

        conf = Config(callsign="N0CALL")
        view = mock.MagicMock(prof_rows=[mock.MagicMock()], prof_active=0)
        view.engine.config = conf
        view.maps_night.value = "always"
        with mock.patch("aprs_kiss_app.views.settings.profiles"):  # not what is looked at here
            _call, data = SettingsView._form(view)
        self.assertEqual((data["map_night"], conf.map_night), ("always", "off"))

    def test_told_before_the_settings_are_there(self):
        app = self.app("always", ft.ThemeMode.SYSTEM)
        app.engine = None
        app._brightness_changed(None)
        self.assertEqual(app.redrawn, 0)


@unittest.skipIf(App is None, "flet is not installed")
class BaseMapTest(unittest.TestCase):
    def setUp(self):
        streets = TileSource(pathlib.Path("streets.bin"), name="Streets", max_zoom=17)
        streets.drawn = True
        pictures = TileSource(pathlib.Path("topo.mbtiles"), name="Topo", max_zoom=14)
        patch = mock.patch.object(offline_map, "_custom", [(STREETS, streets), (PICTURES, pictures)])
        patch.start()
        self.addCleanup(patch.stop)
        self.base = offline_map.BaseMap(fm.MarkerLayer(markers=[]), (49.7, 13.4), 9)

    def shown(self, **how) -> list[str]:
        layers = self.base.layers(**{"offline": True, "imported": True, **how})
        return [la.url_template for la in layers if isinstance(la, fm.TileLayer) and la.visible is not False]

    def colours(self) -> set[str]:
        """Every colour of the basic map now."""
        o = self.base.offline
        return ({line.color for layer in (o.coast, o.roads, o.borders) for line in layer.polylines}
                | {m.content.controls[1].color for m in o.cities.markers})

    def test_day_night_day(self):
        day = self.shown()
        self.assertEqual((set(day), self.base.land), ({STREETS, PICTURES}, offline_map.LAND))
        before = self.colours()
        night = self.shown(night=True)
        self.assertEqual(set(night), {STREETS.replace("/{z}/", "/night/{z}/"), PICTURES})  # a picture stays as it is
        self.assertEqual(self.base.land, navitdraw.NIGHT_GROUND)
        self.assertFalse(self.colours() & before)
        self.assertLessEqual(self.colours(), set(vars(offline_map.NIGHT).values()))
        self.base.moved(50.1, 20.0, 9, True)  # what comes in later too
        self.assertFalse(self.colours() & before)
        self.assertEqual(len(self.base._custom), 2)  # no layer of the day left
        self.assertEqual(self.shown(), day)
        self.assertLessEqual(self.colours(), set(vars(offline_map.DAY).values()))

    def test_nothing_sent_again_when_nothing_changed(self):
        self.shown(night=True)
        lines, tiles = self.base.offline.borders.polylines, dict(self.base._custom)
        self.shown(night=True)
        self.assertIs(self.base.offline.borders.polylines, lines)
        for url, layer in self.base._custom.items():
            self.assertIs(layer, tiles[url])

    def test_the_online_map_stays_light(self):
        self.assertEqual(self.shown(offline=False, night=True), [offline_map.TILES])
        self.assertEqual((self.base.night, self.base.land), (False, offline_map.LAND))


@unittest.skipIf(App is None, "flet is not installed")
class OverTheMapTest(unittest.TestCase):
    def test_tags(self):
        for via in ("rf", "both", "is", None):
            day, night = (legend.map_label("N0CALL", legend.COLOR_RF, via=via, sub="145.5 · 2 m", band="2 m", night=n)
                          for n in (False, True))
            self.assertNotEqual(day.bgcolor, night.bgcolor)
            self.assertNotEqual([t.color for t in day.content.controls], [t.color for t in night.content.controls])
        for via in legend.SOLID_TAGS:  # red and blue with white letters: on both
            self.assertEqual(*(legend.map_label("N0CALL", via=via, night=n).bgcolor for n in (False, True)))

    def test_lines_and_symbols(self):
        view = MapView.__new__(MapView)
        self.assertEqual((view._over(NAV_COLOR), view._over("#123456")), (NAV_COLOR, "#123456"))
        view.night = True
        self.assertNotIn(NAV_COLOR, (view._over(NAV_COLOR), view._over(GRID_TEXT)))
        self.assertEqual(view._over("#123456"), "#123456")
        for icon in ("🚗", ("aprs", "/", ">")):
            self.assertEqual(MapView._disc(icon, True).bgcolor, NIGHT_DISC)
        self.assertIsNone(MapView._disc(("aprs", "/", ">")).bgcolor)  # by day as it was


if __name__ == "__main__":
    unittest.main()
