"""Settings › SmartBeaconing: the values of each travel type, checked as they are typed, and the user's own types."""

import json
import types
import unittest
from dataclasses import replace
from unittest import mock

from aprs_kiss_core import units
from aprs_kiss_core.config import Config
from aprs_kiss_core.tracker import PROFILES, load_types

try:
    import flet as ft

    from aprs_kiss_app.i18n import TEXTS as Translations
    from aprs_kiss_app.i18n import Translator
    from aprs_kiss_app.travel_ui import TravelSection
    from aprs_kiss_app.views.settings import SettingsView, _compact
except ImportError:  # the CI's core-only install has no Flet
    ft = Translations = Translator = TravelSection = SettingsView = _compact = None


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


def own(**values) -> str:
    return json.dumps({"own1": {"name": "Motorcycle", "base": "car", **values}})


def words(control) -> str:
    out = [str(getattr(control, "value", "") or "")] if isinstance(control, ft.Text) else []
    for name in ("content", "controls"):
        child = getattr(control, name, None)
        out += [words(c) for c in (child if isinstance(child, list) else [child]) if isinstance(c, ft.Control)]
    return " ".join(out)


@unittest.skipIf(ft is None, "flet is not installed")
class ValuesTest(unittest.TestCase):
    def test_the_ones_of_the_app_are_only_shown(self):
        s, _ = section()
        self.assertEqual([r["key"] for r in s.rows], ["walk", "bike", "car"])
        for row in s.rows:
            self.assertEqual(row["fields"], {})
            self.assertNotIn("name", row)
        car = words(s.rows[2]["tile"].controls[0])
        for text in ("cannot be changed", "Slow speed: 8 km/h", "Interval at the fast speed: 60 s", "Smallest turn: 10°"):
            self.assertIn(text, car)
        self.assertEqual(s.value(), "")
        self.assertIsNone(s.problem())

    def test_untouched_stays_as_stored(self):
        stored = Config(tracker_types=own()).validate().tracker_types
        for language in ("en", "cs"):
            self.assertEqual(section(stored, language)[0].value(), stored)
        with Miles():
            s, _ = section(stored)
            self.assertEqual(s.rows[3]["fields"]["slow_speed"].value, "5")  # 8 km/h
            put(s, "own1", slow_speed="6")
            put(s, "own1", slow_speed="5")  # typed back: 8 km/h again, not 8.047
            self.assertEqual(s.value(), stored)

    def test_typed_in_the_users_units(self):
        s, _ = section(own())
        put(s, "own1", fast_speed="100,5")
        self.assertEqual(load_types(s.value())["own1"].fast_speed, 100.5)
        with Miles():
            s, _ = section(own())
            put(s, "own1", fast_speed="60", slow_speed="0.6")
            p = load_types(s.value())["own1"]
            self.assertAlmostEqual(p.fast_speed, 96.561, 3)
            self.assertEqual(p.slow_speed, 1)  # the limit, as it is shown
            again, _ = section(s.value())
            self.assertEqual(again.rows[3]["fields"]["fast_speed"].value, "60")
            self.assertEqual(again.value(), s.value())

    def test_what_is_wrong_is_said_at_its_field(self):
        for field, text, says in (("fast_rate", "10", "from 60 to 7200"), ("fast_rate", "", "from 60 to 7200"),
                                  ("fast_speed", "5", "above the slow speed"), ("turn_time", "x", "from 15 to 600"),
                                  ("fast_rate", "200", "cannot be longer")):
            with self.subTest(field=field, text=text):
                s, _ = section(own())
                before = s.value()
                row = put(s, "own1", **{field: text})
                self.assertIn(says, row["fields"][field].error)
                self.assertTrue(s.problem(show=False).startswith("Motorcycle – "))
                self.assertFalse(row["tile"].expanded)
                self.assertIn(says, s.problem())
                self.assertTrue(row["tile"].expanded)  # Save opens the block it is in
                self.assertEqual(s.value(), before)  # never stored
                put(s, "own1", **{field: str(getattr(PROFILES["car"], field))})
                self.assertIsNone(row["fields"][field].error)


@unittest.skipIf(ft is None, "flet is not installed")
class OwnTypesTest(unittest.TestCase):
    def copy(self, s, i: int) -> dict:
        s._copy(s.rows[i])
        return s.rows[-1]

    def test_copy_rename_remove(self):
        s, told = section()
        first = self.copy(s, 1)
        self.assertEqual((first["key"], first["name"].value, first["fields"]["fast_speed"].value),
                         ("own1", "By bike 2", "40"))
        put(s, "own1", name="Motorcycle", turn_min="20")
        stored = load_types(s.value())["own1"]
        self.assertEqual((stored.name, stored.base, stored.fast_speed, stored.turn_min), ("Motorcycle", "bike", 40, 20))
        self.assertEqual([(o.key, o.text) for o in s.choices()][-1], ("own1", "Motorcycle"))
        second = self.copy(s, 3)
        self.assertEqual((second["key"], second["name"].value, second["fields"]["turn_min"].value),
                         ("own2", "Motorcycle 2", "20"))
        s._remove(first)
        self.assertIn(("own1", "Motorcycle", "bike"), told)
        self.assertEqual({k: p.base for k, p in load_types(s.value()).items() if k not in PROFILES}, {"own2": "bike"})

    def test_a_new_one_can_be_saved_at_once(self):
        for language in Translations:
            with self.subTest(language=language):
                s, told = section(language=language)
                s.new_btn.on_click(None)
                s.new_btn.on_click(None)
                self.assertIsNone(s.problem())
                types = load_types(s.value())
                name = Translator(language)("sb_new")
                self.assertEqual(types["own1"], replace(PROFILES["car"], name=name, base="car"))
                self.assertEqual(types["own2"].name, f"{name} 2")
                self.assertTrue(s.rows[-1]["tile"].expanded)
                s._remove(s.rows[-1])
                self.assertIn(("own2", f"{name} 2", "car"), told)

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
