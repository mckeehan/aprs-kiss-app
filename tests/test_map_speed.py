"""The map on a phone after a night: a refresh sends what changed and does not go through every marker and every point
of every trail (that froze a phone for many seconds), aircraft fly on in place, the map's tools start below the bar."""

import importlib.util
import math
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from aprs_kiss_core import adsb
from aprs_kiss_core.config import Config

HAS_FLET = importlib.util.find_spec("flet") is not None and importlib.util.find_spec("flet_map") is not None
if HAS_FLET:
    import flet as ft
    import flet_map as fm
    import msgpack
    from flet.controls.object_patch import DiffBuilder, ObjectPatch
    from flet.messaging.protocol import configure_encode_object_for_msgpack

    from aprs_kiss_app.views.map import MapView, straightened


def aircraft(hexid="a1", lat=50.0, lon=14.0, speed=450, **more):
    now = time.time()
    return {"hex": hexid, "flight": "TST1", "reg": "", "type": "", "model": "", "category": "", "lat": lat, "lon": lon,
            "alt": 36000, "ground": False, "speed": speed, "track": 90.0, "rate": 0, "squawk": "", "emergency": "",
            "time": now, "trail": [(now - 10 * k, lat, lon - k * .01, 36000, False) for k in range(20, -1, -1)], **more}


@unittest.skipUnless(HAS_FLET, "flet not installed")
class Straightened(unittest.TestCase):
    def test_a_straight_line_keeps_its_ends(self):
        self.assertEqual(straightened([(50.0, 14 + k * .01) for k in range(60)], .001), [(50.0, 14.0), (50.0, 14.59)])

    def test_a_turn_stays(self):
        way = [(50.0, 14 + k * .01) for k in range(10)] + [(50 + k * .01, 14.09) for k in range(1, 10)]
        self.assertEqual(straightened(way, .001), [(50.0, 14.0), (50.0, 14.09), (50.09, 14.09)])

    def test_out_and_back_keeps_the_far_end(self):
        way = [(50.0, 14 + k * .01) for k in range(10)] + [(50.0, 14 + k * .01) for k in range(8, -1, -1)]
        self.assertEqual(straightened(way, .001), [(50.0, 14.0), (50.0, 14.09), (50.0, 14.0)])

    def test_never_further_off_than_asked(self):
        way = [(50 + .02 * math.sin(k / 7), 14 + k * .003) for k in range(200)]
        kept = straightened(way, .002)
        self.assertLess(len(kept), 60)
        k = 1 / math.cos(math.radians(50))
        for p in way:
            off = min(self._off(p, a, b, k) for a, b in zip(kept, kept[1:]))
            self.assertLess(off, .0045)  # both passes together

    @staticmethod
    def _off(p, a, b, k):
        dx, dy, px, py = b[1] - a[1], (b[0] - a[0]) * k, p[1] - a[1], (p[0] - a[0]) * k
        u = min(1, max(0, (px * dx + py * dy) / (dx * dx + dy * dy)))
        return math.hypot(px - u * dx, py - u * dy)

    def test_short_ones_as_they_are(self):
        for way in ([], [(1, 2)], [(1, 2), (1, 2)]):
            self.assertEqual(straightened(way, 1), way)


@unittest.skipUnless(HAS_FLET, "flet not installed")
class AircraftFlyOn(unittest.TestCase):
    def setUp(self):
        self.store = adsb.Aircraft()
        v = self.v = MapView.__new__(MapView)
        engine = SimpleNamespace(config=Config(adsb_source="adsb_fi"), adsb=self.store, adsb_want=mock.Mock(),
                                 station=SimpleNamespace(heard={}))
        v.app = SimpleNamespace(engine=engine, current_key="map", screen_hidden=lambda: False, mobile=True,
                                update_shown=mock.Mock(), holders=["the map"], current=0)
        v._view_at, v._zoom, v.text_scale = (50.0, 14.0, 9), 9, 1.0
        v._area = SimpleNamespace(contains=lambda *_a: True)
        v._map_rotation = lambda: 0.0
        v.aircraft_layer, v.aircraft_lines = fm.MarkerLayer(markers=[]), fm.PolylineLayer(polylines=[])
        v._ac_key, v._ac_cache, v._ac_lines, v._ac_moved, v._ac_next, v._ac_error_told = None, {}, {}, False, 0.0, ""

    def show(self, **ac):
        self.store.aircraft = {"a1": aircraft(**ac)}
        self.assertTrue(self.v._show_aircraft())
        return self.v.aircraft_layer.markers[0]

    def test_the_same_marker_moves(self):
        first = self.show()
        self.assertEqual(self.v.parts(), ["the map"])
        second = self.show(lon=14.1)
        self.assertIs(first, second)
        self.assertEqual(second.coordinates.longitude, 14.1)
        self.assertEqual(self.v.parts(), ["the map", self.v.aircraft_layer])  # changed in place: sent by itself…
        self.assertEqual(self.v.parts(), ["the map"])  # …once

    def test_another_speed_in_the_same_marker(self):
        first = self.show()
        second = self.show(speed=455)
        self.assertIs(first, second)
        said, line = second.data
        self.assertIn("455", line.value)
        self.assertIn("455", said.label)

    def test_another_look_is_another_marker(self):
        first = self.show()
        self.assertIsNot(first, self.show(track=180.0))
        self.assertIsNot(self.v.aircraft_layer.markers[0], self.show(track=180.0, squawk="7700"))

    def test_a_straight_trail_is_two_points(self):
        self.show()
        self.assertEqual([len(x.coordinates) for x in self.v.aircraft_lines.polylines], [2])

    def test_hidden_by_the_filter_nothing_stays(self):
        conf = self.v.app.engine.config
        self.show()
        conf.map_adsb = False
        self.assertTrue(self.v._show_aircraft())
        self.assertEqual((self.v.aircraft_layer.markers, self.v.aircraft_lines.polylines), ([], []))
        self.assertFalse(self.v._show_aircraft())  # nothing more to send
        conf.map_adsb, conf.hidden_sources, conf.show_internet = True, "rf,igate,tak_net,tak_rf", False
        self.assertTrue(self.v._show_aircraft())  # the other sources are not theirs
        self.assertEqual(len(self.v.aircraft_layer.markers), 1)

    def test_also_heard_over_aprs(self):
        """Shown as its station while one of the station's sources is shown, else as an aircraft."""
        conf, now = self.v.app.engine.config, time.time()
        self.v.app.engine.station.heard["TST1"] = {
            "call": "TST1", "latitude": 50.0, "longitude": 14.0, "last_heard": now, "last_rf": now, "last_is": now}
        self.store.aircraft = {"a1": aircraft()}

        def drawn():
            self.v._show_aircraft()
            return len(self.v.aircraft_layer.markers)
        self.assertEqual(drawn(), 0)
        conf.hidden_sources = "rf"
        self.assertEqual(drawn(), 0)  # still on APRS-IS
        conf.show_internet = False
        self.assertEqual(drawn(), 1)
        conf.map_adsb = False
        self.assertEqual(drawn(), 0)

    def test_the_map_menu_and_the_filter_are_one_choice(self):
        v, conf = self.v, self.v.app.engine.config
        v.adsb_item, v.adsb_trails_item = SimpleNamespace(visible=True), SimpleNamespace(visible=True)
        v.adsb_check = SimpleNamespace(value=True)
        v.app.save_config_soon, v.app.has_view, v.app.view = mock.Mock(), lambda key: key == "map", lambda _key: v
        v.force = mock.Mock(side_effect=v._show_aircraft)
        self.show()
        with mock.patch.object(MapView, "built", True):
            v._toggle_adsb(None)
        v.force.assert_called_once()
        self.assertFalse(conf.map_adsb or v.adsb_check.value or v.adsb_trails_item.visible)
        self.assertEqual(v.aircraft_layer.markers, [])
        conf.map_adsb = True  # ticked in the filter
        v._show_aircraft()
        self.assertTrue(v.adsb_check.value and v.adsb_trails_item.visible)

    def test_a_slow_phone_draws_them_less_often(self):
        clock = [100.0]

        def slow():
            clock[0] += 2.0
            return True
        with mock.patch("aprs_kiss_app.views.map.time.monotonic", lambda: clock[0]), \
                mock.patch.object(self.v, "_show_aircraft", side_effect=slow) as show:
            self.v._draw_aircraft()
            clock[0] += 5
            self.v._draw_aircraft()  # waits
            self.assertEqual(show.call_count, 1)
            clock[0] += 14
            self.v._draw_aircraft()
            self.assertEqual(show.call_count, 2)


@unittest.skipUnless(HAS_FLET, "flet not installed")
class NotIntoTheLayers(unittest.TestCase):
    def test_flet_leaves_a_still_layers_markers_alone(self):
        """What the map relies on: replaced markers are sent, unchanged ones not even looked into."""
        def marker(n):
            return fm.Marker(coordinates=fm.MapLatitudeLongitude(50, n), content=ft.Text(str(n)))

        def patch(control):
            looked = []
            real = DiffBuilder._compare_dataclasses

            def spy(self, parent, path, src, dst, frozen):
                looked.append(dst)
                return real(self, parent, path, src, dst, frozen)
            with mock.patch.object(DiffBuilder, "_compare_dataclasses", spy):
                out, _added, _gone = ObjectPatch.from_diff(control, control, control_cls=ft.BaseControl)
            return out.to_message(), looked
        layer = fm.MarkerLayer(markers=[marker(1), marker(2)])
        layer._isolated = True
        box = ft.Container(ft.Stack([layer]))
        list(DiffBuilder(None, box, control_cls=ft.BaseControl)._configure_dataclass(box, None, False))
        msgpack.packb(box, default=configure_encode_object_for_msgpack(ft.BaseControl))  # sent
        patch(box)
        _msg, looked = patch(box)
        self.assertFalse([c for c in looked if isinstance(c, ft.Text)])
        layer.markers = [layer.markers[0], marker(3)]
        msg, _looked = patch(box)
        self.assertGreater(len(msg), 1)


@unittest.skipUnless(HAS_FLET, "flet not installed")
class BelowTheBar(unittest.TestCase):
    def test_a_map_built_after_the_bar_said_its_height(self):
        from aprs_kiss_app.app import App  # noqa: PLC0415

        app = App.__new__(App)
        self.assertGreater(app.top_height, 40)  # never under it, even before the screen has said
        early, late = SimpleNamespace(keep_alive=True, built=False), SimpleNamespace(keep_alive=True, built=True, set_top=mock.Mock())
        app.views, app.update_shown = [early, late], mock.Mock()
        app._top_sized(SimpleNamespace(height=61.0))
        self.assertEqual(app.top_height, 61.0)  # MapView.build starts with it
        late.set_top.assert_called_once_with(61.0)


class Circle(unittest.TestCase):
    def test_only_those_in_the_circle_stay(self):
        store = adsb.Aircraft()
        store.aircraft = {"near": aircraft("near", 50.1, 14.0), "far": aircraft("far", 52.0, 14.0)}
        store.keep_within(50.0, 14.0, 100)
        self.assertEqual(list(store.aircraft), ["near"])

    def test_the_middle_is_us_or_the_map(self):
        from aprs_kiss_core.engine import Engine  # noqa: PLC0415

        here = [(49.7, 13.4)]
        e = SimpleNamespace(config=Config(), adsb=adsb.Aircraft(), my_position=lambda: here[0])
        self.assertEqual(Engine.adsb_middle(e), (49.7, 13.4))
        e.adsb.want(41.0, 15.0)
        self.assertEqual(Engine.adsb_middle(e), (49.7, 13.4))  # wherever the map looks
        e.config.adsb_near_me = False
        self.assertEqual(Engine.adsb_middle(e), (41.0, 15.0))
        e.config.adsb_near_me, here[0] = True, None  # not known where we are
        self.assertEqual(Engine.adsb_middle(e), (41.0, 15.0))
        e.adsb.wanted_where = None
        self.assertEqual(Engine.adsb_middle(e), (0.0, 0.0))


if __name__ == "__main__":
    unittest.main()
