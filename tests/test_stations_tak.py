"""The station list shows the TAK users heard (network, radio) next to the APRS stations."""

import pathlib
import sys
import time
import types
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

try:
    from aprs_kiss_app import i18n  # noqa: E402
    from aprs_kiss_app.views import stations  # noqa: E402
    from aprs_kiss_app.views.tak import tak_color  # noqa: E402
except ImportError:
    raise unittest.SkipTest("flet is not installed")
from aprs_kiss_core.config import Config  # noqa: E402


def tak_user(uid, call, lat=50.0, lon=14.5, received=None, stale=None, **more):
    now = time.time()
    return {"uid": uid, "callsign": call, "type": "a-f-G-U-C", "team": "", "role": "", "lat": lat, "lon": lon,
            "hae": None, "speed": 0.0, "course": 0.0, "battery": 0, "received": received or now,
            "stale": stale if stale is not None else now + 600, "via": "net 192.0.2.7", "net": True, **more}


def fake_app(heard=None, tak=None, here=(50.0, 14.4)):
    config = Config().validate()
    config.show_internet, config.map_max_age_min, config.stations_sort = True, 0, "time"
    engine = types.SimpleNamespace(config=config, tak_stations=tak or {}, my_position=lambda: here, tactical_names={},
                                   station=types.SimpleNamespace(heard=heard or {}))
    return types.SimpleNamespace(t=i18n.Translator("en"), engine=engine, fit_width=None, tracked=lambda: set())


class TakUsersTest(unittest.TestCase):
    def test_rows_from_tak_stations(self):
        now = time.time()
        app = fake_app(tak={"A": tak_user("A", "ALPHA", received=now - 30),
                            "B": tak_user("B", "BRAVO", stale=now - 2 * 3600)})  # stale two hours: gone
        rows = stations.tak_users(app.engine, now)
        self.assertEqual([r["call"] for r in rows], ["ALPHA"])
        self.assertEqual((rows[0]["latitude"], rows[0]["longitude"], rows[0]["last_heard"]), (50.0, 14.5, now - 30))

    def test_description(self):
        st = tak_user("A", "ALPHA", team="Cyan", role="Team Member", speed=5.0, battery=81)
        text = stations.describe_tak(fake_app(), st)
        self.assertEqual(text, "TAK · 7.1 km E · network · Cyan · Team Member · 18 km/h · 81 %")
        radio = stations.describe_tak(fake_app(here=None), {**st, "net": False, "battery": 0, "speed": 0.0})
        self.assertEqual(radio, "TAK · radio · Cyan · Team Member")  # no position of ours, battery not sent

    def test_colour_by_team_then_affiliation(self):
        self.assertEqual(tak_color({"team": "Cyan", "type": "a-h-G"}), "#00ACC1")
        self.assertEqual(tak_color({"team": "", "type": "a-h-G"}), "#E53935")


class StationListTest(unittest.TestCase):
    def view(self, **kw):
        app = fake_app(**kw)
        view = stations.StationsView(app)
        view.control  # built (the list is lazy)
        return view

    def test_tak_users_listed_with_aprs_stations(self):
        now = time.time()
        heard = {"N0CALL-9": {"call": "N0CALL-9", "count": 1, "last_heard": now - 120, "last_rf": now - 120,
                              "latitude": 50.0, "longitude": 14.3}}
        view = self.view(heard=heard, tak={"A": tak_user("A", "ALPHA", received=now - 10)})
        view.refresh()
        titles = [tile.title.value for tile in view.list.controls]
        self.assertEqual(titles, ["ALPHA", "N0CALL-9"])  # newest first
        self.assertEqual(view.count.value, "2")
        self.assertIn("network", view.list.controls[0].subtitle.value)

    def test_search_and_only_tak(self):
        view = self.view(tak={"A": tak_user("A", "ALPHA"), "B": tak_user("B", "BRAVO")})
        view.refresh()
        self.assertEqual(len(view.list.controls), 2)  # nothing heard on APRS: still listed
        view.search_row.visible, view.filter.value = True, "bra"
        view.force()
        self.assertEqual([tile.title.value for tile in view.list.controls], ["BRAVO"])
        self.assertEqual(view.count.value, "1 of 2")


if __name__ == "__main__":
    unittest.main()
