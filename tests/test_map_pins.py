"""The dots on the map: at the ends of a measured distance, and where a station's last packet passed."""

import ast
import pathlib
import types
import unittest
from unittest import mock

MAP = pathlib.Path(__file__).parents[1] / "src" / "aprs_kiss_app" / "views" / "map.py"

try:
    from aprs_kiss_app.views import map as map_view
except ImportError:  # the CI's core-only install has no Flet
    map_view = None


class NoMethodTwiceTest(unittest.TestCase):
    def test_in_the_map(self):
        """The second of two methods with one name silently replaces the first."""
        tree = ast.parse(MAP.read_text(encoding="utf-8"))
        view = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "MapView")
        names = [n.name for n in view.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                 and not any(isinstance(d, ast.Attribute) and d.attr in ("setter", "deleter")
                             for d in n.decorator_list)]
        self.assertEqual(sorted({n for n in names if names.count(n) > 1}), [])


@unittest.skipIf(map_view is None, "flet is not installed")
class MapPinsTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.view = v = map_view.MapView.__new__(map_view.MapView)
        v.app = types.SimpleNamespace(update_shown=mock.Mock(), t=lambda key, **kw: key)
        for name in ("measure_pins", "measure_line", "measure_text", "measure_box",
                     "path_pins", "path_line", "path_text", "path_box"):
            setattr(v, name, types.SimpleNamespace())
        v._alert_shown, v._map_size = None, (800, 600)
        v.centre = mock.AsyncMock()

    def pins(self, layer, color):
        for marker in layer.markers:
            self.assertEqual(marker.content.bgcolor, color)
        return [(m.coordinates.latitude, m.coordinates.longitude) for m in layer.markers]

    def measure(self, *points):
        self.view._measure = list(points)
        self.view._draw_measure()
        return self.pins(self.view.measure_pins, map_view.MEASURE_COLOR)

    def test_measuring_from_one_point(self):
        self.assertEqual(self.measure((49.7, 13.3)), [(49.7, 13.3)])
        self.assertEqual(self.view.measure_line.polylines, [])
        self.assertEqual(self.view.measure_text.value, "measure_hint")
        self.assertTrue(self.view.measure_box.visible)

    def test_measuring_between_two_points(self):
        self.assertEqual(self.measure((49.7, 13.3), (49.8, 13.5)), [(49.7, 13.3), (49.8, 13.5)])
        self.assertEqual(len(self.view.measure_line.polylines), 1)
        self.assertIn("km", self.view.measure_text.value)

    def test_measuring_cleared(self):
        self.measure((49.7, 13.3), (49.8, 13.5))
        self.view._measure_clear()
        self.assertEqual(self.view.measure_pins.markers, [])
        self.assertFalse(self.view.measure_box.visible)

    async def test_the_way_of_a_packet(self):
        def hop(call, kind, lat, lon):
            return {"call": call, "kind": kind, "lat": lat, "lon": lon}

        self.view.packet_route = lambda _call: [
            hop("N1CALL", "station", 49.7, 13.3), hop("N2CALL", "digi", 49.8, 13.5),
            hop("N3CALL", "digi", None, None), hop("N4CALL", "igate", 49.9, 13.7), hop("N0CALL", "me", 50.0, 13.9)]
        await self.view.show_path("N1CALL")
        self.assertEqual(self.pins(self.view.path_pins, map_view.PATH_COLOR), [(49.8, 13.5), (49.9, 13.7)])
        self.assertEqual(len(self.view.path_line.polylines[0].coordinates), 4)
        self.assertTrue(self.view.path_text.value.startswith("N1CALL → N2CALL → (N3CALL) → N4CALL → N0CALL"))
        self.assertTrue(self.view.path_box.visible)
        self.view.centre.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
