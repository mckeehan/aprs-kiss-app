"""Settings › SmartBeaconing: the values of each travel type, checked as they are typed, and the user's own types."""

import json
import types
import unittest
from unittest import mock

from aprs_kiss_core import units
from aprs_kiss_core.config import Config
from aprs_kiss_core.tracker import PROFILES, load_types

try:
    import flet as ft

    from aprs_kiss_app.i18n import Translator
    from aprs_kiss_app.travel_ui import TravelSection
    from aprs_kiss_app.views.settings import SettingsView, _compact
except ImportError:  # the CI's core-only install has no Flet
    ft = Translator = TravelSection = SettingsView = _compact = None


def section(stored: str = "", language: str = "en"):
    app = types.SimpleNamespace(t=Translator(language), engine=types.SimpleNamespace(config=Config(tracker_types=stored)),
                                update_shown=lambda: None)
    told = []
    s = TravelSection(app, _compact, lambda: told.append("changed"), lambda *a: told.append(a))
    return s, told


def put(s, key: str, **values: str) -> dict:
    row = next(r for r in s.rows if r["key"] == key)
    for name, text in values.items():
        box = row["name"] if name == "name" else row["fields"][name]
        box.value = text
        box.on_change(None)
    return row


class Miles:
    def __enter__(self):
        self.patch = mock.patch.object(units, "current", units.Units(distance="mi"))
        self.patch.__enter__()

    def __exit__(self, *a):
        self.patch.__exit__(*a)


@unittest.skipIf(ft is None, "flet is not installed")
class ValuesTest(unittest.TestCase):
    def test_untouched_stores_nothing(self):
        for language in ("en", "cs"):
            s, _ = section(language=language)
            self.assertEqual(s.value(), "")
            self.assertIsNone(s.problem())
        with Miles():
            s, _ = section()
            self.assertEqual(s.rows[2]["fields"]["slow_speed"].value, "5")  # 8 km/h
            put(s, "car", slow_speed="6")
            put(s, "car", slow_speed="5")  # typed back: 8 km/h again, not 8.047
            self.assertEqual(s.value(), "")

    def test_typed_in_the_users_units(self):
        s, _ = section()
        put(s, "car", fast_speed="100,5")
        self.assertEqual(load_types(s.value())["car"].fast_speed, 100.5)
        with Miles():
            s, _ = section()
            put(s, "car", fast_speed="60", slow_speed="0.6")
            car = load_types(s.value())["car"]
            self.assertAlmostEqual(car.fast_speed, 96.561, 3)
            self.assertEqual(car.slow_speed, 1)  # the limit, as it is shown
            again, _ = section(s.value())
            self.assertEqual(again.rows[2]["fields"]["fast_speed"].value, "60")
            self.assertEqual(again.value(), s.value())

    def test_what_is_wrong_is_said_at_its_field(self):
        for field, text, says in (("fast_rate", "10", "from 60 to 7200"), ("fast_rate", "", "from 60 to 7200"),
                                  ("fast_speed", "5", "above the slow speed"), ("turn_time", "x", "from 15 to 600"),
                                  ("fast_rate", "200", "cannot be longer")):
            with self.subTest(field=field, text=text):
                s, _ = section()
                row = put(s, "car", **{field: text})
                self.assertIn(says, row["fields"][field].error)
                self.assertTrue(s.problem(show=False).startswith("By car – "))
                self.assertFalse(row["tile"].expanded)
                self.assertIn(says, s.problem())
                self.assertTrue(row["tile"].expanded)  # Save opens the block it is in
                self.assertEqual(s.value(), "")  # never stored
                put(s, "car", **{field: str(getattr(PROFILES["car"], field))})
                self.assertIsNone(row["fields"][field].error)

    def test_back_to_the_defaults(self):
        s, _ = section('{"walk": {"fast_rate": 200}}')
        walk, bike = s.rows[0], s.rows[1]
        self.assertTrue(walk["reset"].visible)
        self.assertFalse(bike["reset"].visible)
        walk["reset"].on_click(None)
        self.assertEqual(s.value(), "")
        self.assertFalse(walk["reset"].visible)


@unittest.skipIf(ft is None, "flet is not installed")
class OwnTypesTest(unittest.TestCase):
    def copy(self, s, i: int) -> dict:
        s._copy(s.rows[i])
        return s.rows[-1]

    def test_copy_rename_remove(self):
        s, told = section()
        put(s, "car", fast_rate="90")
        own = self.copy(s, 2)
        self.assertEqual((own["key"], own["name"].value, own["fields"]["fast_rate"].value), ("own1", "By car 2", "90"))
        put(s, "own1", name="Motorcycle", turn_min="20")
        stored = load_types(s.value())["own1"]
        self.assertEqual((stored.name, stored.base, stored.fast_rate, stored.turn_min), ("Motorcycle", "car", 90, 20))
        self.assertEqual([(o.key, o.text) for o in s.choices()][-1], ("own1", "Motorcycle"))
        second = self.copy(s, 3)
        self.assertEqual((second["key"], second["base"], second["name"].value), ("own2", "car", "Motorcycle 2"))
        s._remove(own)
        self.assertIn(("own1", "Motorcycle", "car"), told)
        self.assertEqual(list(json.loads(s.value())), ["car", "own2"])

    def test_a_removed_ones_id_is_not_used_again_before_save(self):
        s, _ = section('{"own1": {"name": "Boat", "base": "walk"}}')
        s._remove(s.rows[-1])
        self.assertEqual(self.copy(s, 0)["key"], "own2")

    def test_a_name_of_its_own(self):
        s, _ = section()
        self.copy(s, 0)
        for name in ("", "  ", "by CAR"):
            with self.subTest(name=name):
                put(s, "own1", name=name)
                self.assertIn("name of its own", s.problem())
        put(s, "own1", name="Hiking")
        self.assertIsNone(s.problem())

    def test_profiles_go_back_to_the_type_it_came_from(self):
        row = lambda value, name: {"trk_move": ft.Dropdown(value=value), "title": ft.Text(name)}  # noqa: E731
        toasts = []
        view = types.SimpleNamespace(prof_rows=[row("own1", "Ride"), row("walk", "Home")], t=Translator("en"),
                                     app=types.SimpleNamespace(toast=lambda text, **_k: toasts.append(text)))
        SettingsView._travel_removed(view, "own1", "Motorcycle", "bike")
        self.assertEqual([r["trk_move"].value for r in view.prof_rows], ["bike", "walk"])
        self.assertEqual(toasts, ["“Motorcycle” removed. Now set to “By bike”: Ride"])
        SettingsView._travel_removed(view, "own2", "Boat", "walk")  # nobody used it: nothing to say
        self.assertEqual(len(toasts), 1)


if __name__ == "__main__":
    unittest.main()
