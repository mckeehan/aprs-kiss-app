"""Settings › Station: a profile's block has where its position comes from first, then how it goes out with the
tracker off and with it on."""

import types
import unittest

from aprs_kiss_core import profiles
from aprs_kiss_core.config import Config

try:
    import flet as ft

    from aprs_kiss_app.i18n import Translator
    from aprs_kiss_app.views.settings import SettingsView
except ImportError:  # the CI's core-only install has no Flet
    ft = Translator = SettingsView = None

HOME = {"name": "Home", "ssid": 0, "symbol": "/-", "send": "beacon", "beacon_minutes": 60, "gps_source": "manual",
        "latitude": 49.75, "longitude": 13.38}
MOBILE = {"name": "Mobile", "ssid": 9, "symbol": "/>", "send": "off", "tracker_start": True, "tracker_mode": "smart",
          "gps_source": "gps"}


@unittest.skipIf(SettingsView is None, "flet is not installed")
class ProfileBlockTest(unittest.TestCase):
    def form(self, conf: Config) -> "SettingsView":
        view = SettingsView.__new__(SettingsView)
        view.app = types.SimpleNamespace(update_shown=lambda: None, compact=False, mobile=True, t=Translator("en"),
                                         engine=types.SimpleNamespace(config=conf))
        view.prof_rows, view.prof_active = [], conf.profile
        view.travel = types.SimpleNamespace(choices=lambda: [ft.DropdownOption(key="car", text="By car")])
        view._prof_base = profiles.split_call(conf.callsign)[0]
        view._show_float_save = lambda **_kw: None
        view.call = types.SimpleNamespace(value=conf.callsign)
        for p in profiles.load(conf):
            view._prof_row(p)
        view._prof_refresh(update=False)
        return view

    def two(self) -> "SettingsView":
        return self.form(Config(callsign="OK1ABC", gps_type="phone", profiles=profiles.dump([HOME, MOBILE])).validate())

    def shown(self, row: dict) -> set[str]:
        tracker = {"trk_mode", "trk_min", "trk_move"} if row["trk"].visible else set()
        return {k for k in {"where", "gps_note", "send", "beacon_min", "trk_start", "trk_none"} | tracker
                if row[k].visible}

    def test_a_fixed_position_has_no_tracker(self):
        self.assertEqual(self.shown(self.two().prof_rows[0]), {"where", "send", "beacon_min", "trk_none"})

    def test_the_gps_has_both(self):
        view = self.two()
        row = view.prof_rows[1]
        self.assertEqual(self.shown(row), {"gps_note", "send", "trk_mode", "trk_move", "trk_start"})
        row["send"].value, row["trk_mode"].value = "beacon", "fixed"
        view._prof_send_changed(row)
        self.assertEqual(self.shown(row), {"gps_note", "send", "beacon_min", "trk_mode", "trk_min", "trk_start"})
        item = view._prof_item(row, "OK1ABC")
        self.assertEqual((item["send"], item["tracker_mode"], item["tracker_start"]), ("beacon", "fixed", True))

    def test_where_from_comes_first(self):
        view = self.two()
        found = []

        def walk(control):
            found.append(control)
            for child in [*(getattr(control, "controls", None) or []), getattr(control, "content", None)]:
                if isinstance(child, ft.Control):
                    walk(child)
        row = view.prof_rows[1]
        walk(row["tile"])
        order = [next(i for i, c in enumerate(found) if c is row[k])
                 for k in ("comment", "source", "send", "trk_mode", "trk_start", "format")]
        self.assertEqual(order, sorted(order))

    def test_one_profile(self):
        """Nothing to switch from; and its beacon is shown as it is set (the next Save would switch it off)."""
        view = self.form(Config(callsign="OK1ABC", gps_source="phone", beacon_minutes=30).validate())
        row = view.prof_rows[0]
        self.assertFalse(row["trk_start"].visible)
        self.assertEqual((row["send"].value, row["beacon_min"].value), ("beacon", "30"))


if __name__ == "__main__":
    unittest.main()
