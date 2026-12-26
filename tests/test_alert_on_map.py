"""A weather alert tapped on the Weather alerts screen: shown on the map, all of it in view."""

import calendar
import importlib.util
import pathlib
import tempfile
import types
import unittest
from unittest import mock

from aprs_kiss_core import bulletins as bln
from aprs_kiss_core.config import Config
from aprs_kiss_core.engine import Engine
from aprs_kiss_core.parser import parse

FLET = importlib.util.find_spec("flet") is not None
NOW = calendar.timegm((2026, 12, 6, 18, 0, 0))
AREAS = {"ALC043": ("Cullman", [[(34.0, -87.0), (34.3, -87.0), (34.3, -86.6), (34.0, -86.6)]]),
         "ALC095": ("Marshall", [[(34.2, -86.5), (34.6, -86.5), (34.6, -86.1), (34.2, -86.1)]]),
         "AKZ187": ("Aleutians", [[(52.0, 178.0), (53.0, 178.0), (53.0, 179.9)],
                                  [(52.0, -179.9), (53.0, -178.0), (52.0, -178.0)]])}


class FakeAreas:
    loaded = True

    def rings(self, code):
        return AREAS[code][1] if code in AREAS else []

    def name(self, code):
        return AREAS[code][0] if code in AREAS else ""

    def km_to(self, codes, lat, lon):
        return 10.0 if any(c in AREAS for c in codes) else None

    def __contains__(self, code):
        return code in AREAS

    def __len__(self):
        return len(AREAS)


@unittest.skipUnless(FLET, "flet is not installed")
class AlertOnMapTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.engine = Engine(Config(callsign="N0CALL", latitude=34.4, longitude=-86.8, bulletin_km=50),
                             pathlib.Path(tmp.name))
        self.engine.nws_areas = FakeAreas()
        self.engine._want_nws_areas = lambda: None
        patcher = mock.patch("time.time", return_value=NOW + 5)
        patcher.start()
        self.addCleanup(patcher.stop)
        texts = lambda key, **kw: key  # noqa: E731
        texts.age = lambda _s: ""
        self.app = types.SimpleNamespace(engine=self.engine, t=texts, compact=False,
                                         current_key="wxalerts", update_shown=mock.Mock(), select=mock.Mock())
        self.map = self.map_view()
        self.app.view = lambda key: self.map

    def map_view(self):
        import flet as ft

        from aprs_kiss_app.views.map import MapView

        view = MapView.__new__(MapView)
        view.app = self.app
        view._wx_shapes, view._wx_alerts, view._wx_key, view._alert_shown = [], [], None, None
        for name in ("wx_fill", "wx_lines", "path_line", "path_pins", "path_box"):
            setattr(view, name, types.SimpleNamespace())
        view.alert_text, view.alert_icon, view.alert_box = ft.Text(), ft.Icon(ft.Icons.INFO), ft.Container(visible=False)
        view._map_size = (800, 600)
        view.centre = mock.AsyncMock()
        return view

    def hear(self, *lines):
        for line in lines:
            self.engine._bulletin_in({**parse(line), "received_at": NOW}, "internet")
        return {e["alert"]["kind"]: e for e in self.engine.board.heard if e.get("alert")}

    def widths(self):
        return [line.stroke_width for line in self.map.wx_lines.polylines]

    async def show(self, e):
        await self.map.show_alert(e["from"], bln.key_of(e))

    async def test_all_its_areas_in_view_and_outlined(self):
        heard = self.hear("HUNTOR>APRS::NWS-WARN :061930z,TORNADO,ALC043,ALC095",
                          "HUNTOR>APRS::NWS-WATCH:061930z,FLOOD,ALC043")
        await self.show(heard["TORNADO"])
        lat, lon, zoom = self.map.centre.await_args.args
        self.assertTrue(34.0 < lat < 34.6 and -87.0 < lon < -86.1, (lat, lon))
        self.assertGreater(zoom, 7)
        self.assertEqual(self.widths(), [2, 5, 5])  # the watch as before, the warning over it
        self.assertTrue(self.map.alert_box.visible)
        self.assertIn("Cullman, Marshall", self.map.alert_text.value)
        self.map._alert_close()
        self.assertFalse(self.map.alert_box.visible)
        self.assertEqual(set(self.widths()), {2})

    async def test_shown_with_the_areas_off_in_the_menu_or_beyond_the_distance(self):
        e = self.hear("HUNTOR>APRS::NWS-WARN :061930z,TORNADO,ALC043")["TORNADO"]
        self.engine.config.map_wx_shapes = False
        await self.show(e)
        self.assertEqual(self.widths(), [5])
        self.map._alert_close()
        self.assertEqual(self.widths(), [])
        self.engine.config.map_wx_shapes = True
        self.engine.nws_areas.km_to = lambda *_a: 900.0
        await self.show(e)
        self.assertEqual(self.widths(), [5])

    async def test_goes_when_cancelled_or_ended(self):
        e = self.hear("HUNTOR>APRS::NWS-WARN :061930z,TORNADO,ALC043")["TORNADO"]
        await self.show(e)
        self.assertEqual(self.map._alerts_to_draw(NOW + 2 * 3600), [])  # ended at 19:30
        self.assertFalse(self.map.alert_box.visible)
        await self.show(e)
        self.hear("HUNTOR>APRS::NWS-CANCL:061930z,TORNADO,ALC043")
        self.map.centre.reset_mock()
        await self.show(e)  # tapped just as it went: nothing to show, no error
        self.map.centre.assert_not_awaited()
        self.assertFalse(self.map.alert_box.visible)

    async def test_either_side_of_the_date_line(self):
        await self.show(self.hear("AFGWSW>APRS::NWS-WARN :061930z,WIND,AKZ187")["WIND"])
        _lat, lon, zoom = self.map.centre.await_args.args
        self.assertTrue(-180 <= lon <= 180 and abs(lon) > 179, lon)
        self.assertGreater(zoom, 5)  # not the whole world

    async def test_the_card(self):
        import flet as ft

        from aprs_kiss_app.views import bulletins

        view = bulletins.WeatherAlertsView.__new__(bulletins.WeatherAlertsView)
        view.app, view._fresh = self.app, set()
        with mock.patch.object(bulletins, "message_text", lambda _app, text, **kw: ft.Text(text, **kw)):
            heard = self.hear("HUNTOR>APRS::NWS-WARN :061930z,TORNADO,ALC043",
                              "HUNTOR>APRS::NWS-ADVIS:061930z,WIND,ALC999",  # no outline of it
                              "HUNTOR>APRS::NWS-TEST :061930z,TEST,ALC043")
            cards = {kind: view._card(e, NOW) for kind, e in heard.items()}
        self.assertIsNone(cards["WIND"].on_click)
        self.assertIsNone(cards["TEST"].on_click)
        self.assertIsNotNone(cards["TORNADO"].content.controls[1].on_tap)  # a tap on its text counts too
        self.assertIsNone(cards["TEST"].content.controls[1].on_tap)
        await cards["TORNADO"].on_click(None)
        self.app.select.assert_called_once_with("map")
        self.assertEqual(self.widths(), [5])


if __name__ == "__main__":
    unittest.main()
