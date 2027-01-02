"""The station filter shared by the map and the station list: its menu and what the list shows with it."""

import pathlib
import sys
import time
import types
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

try:
    from aprs_kiss_app import i18n  # noqa: E402
    from aprs_kiss_app.views import stationfilter, stations  # noqa: E402
except ImportError:
    raise unittest.SkipTest("flet is not installed")
from aprs_kiss_core.config import Config  # noqa: E402


def fake_app(heard=None, tak=None):
    config = Config().validate()
    config.map_max_age_min, config.stations_sort = 0, "call"
    engine = types.SimpleNamespace(config=config, tak_stations=tak or {}, my_position=lambda: (50.0, 14.4), tactical_names={},
                                   station=types.SimpleNamespace(heard=heard or {}),
                                   set_is_radius=lambda km: setattr(config, "aprsis_radius_km", km))
    app = types.SimpleNamespace(t=i18n.Translator("en"), engine=engine, fit_width=None, tracked=lambda: set(),
                                saved=0, views={})
    app.save_config_soon = lambda: setattr(app, "saved", app.saved + 1)
    app.has_view = lambda key: key in app.views
    app.view = lambda key: app.views[key]
    app.update_shown = lambda: None
    app.set_show_internet = lambda value: setattr(config, "show_internet", value)
    return app


def aprs(call, now, **kw):
    return {"call": call, "count": 1, "first_heard": now - 3600, "last_heard": now - 60, "latitude": 50.0,
            "longitude": 14.45, **kw}


def tak_user(uid, call, now, net=True):
    return {"uid": uid, "callsign": call, "type": "a-f-G-U-C", "team": "", "role": "", "lat": 50.0, "lon": 14.5,
            "hae": None, "speed": 0.0, "course": 0.0, "battery": 0, "received": now - 30, "stale": now + 600,
            "via": "net 192.0.2.7" if net else "N0CALL-7", **({"net": True} if net else {})}


class MenuTest(unittest.TestCase):
    def test_boxes_change_the_shared_config(self):
        app = fake_app()
        menu = stationfilter.FilterMenu(app)
        self.assertTrue(all(box.value for box in menu.source_boxes.values()))
        self.assertEqual(menu.button.tooltip, "Filter stations")
        menu._toggle_source("igate")
        menu._toggle_source("is")
        menu._toggle_type("weather")
        conf = app.engine.config
        self.assertEqual((conf.hidden_sources, conf.show_internet, conf.hidden_types), ("igate", False, "weather"))
        menu.show()
        self.assertFalse(menu.source_boxes["igate"].value or menu.source_boxes["is"].value)
        self.assertEqual(menu.button.tooltip, "Hidden: Radio · iGate, APRS-IS, weather")
        self.assertEqual(app.saved, 3)

    def test_none_then_one_is_only_that(self):
        app = fake_app()
        menu = stationfilter.FilterMenu(app)
        menu._no_types()
        menu._toggle_type("repeater")
        self.assertEqual(app.engine.config.hidden_types, "road,weather,digi,moving,other")
        menu._show_all()
        conf = app.engine.config
        self.assertEqual((conf.hidden_types, conf.hidden_sources, conf.show_internet, conf.map_objects),
                         ("", "", True, True))

    def test_aircraft_are_a_source(self):
        app = fake_app()
        conf = app.engine.config
        conf.adsb_source = "adsb_fi"
        menu = stationfilter.FilterMenu(app)
        self.assertTrue(menu.source_boxes["adsb"].value)
        menu._toggle_source("adsb")
        menu.show()
        self.assertEqual((conf.map_adsb, conf.hidden_sources, conf.show_internet), (False, "", True))  # only them
        self.assertFalse(menu.source_boxes["adsb"].value)
        self.assertEqual(menu.button.tooltip, "Hidden: Aircraft (ADS-B)")
        menu._toggle_source("rf")
        self.assertFalse(conf.map_adsb)  # another source leaves them as they are
        menu._all_sources()
        self.assertTrue(conf.map_adsb)
        menu._no_sources()
        self.assertFalse(conf.map_adsb)
        menu._toggle_source("adsb")  # None, then one: only the aircraft
        self.assertEqual((conf.map_adsb, conf.hidden_sources, conf.show_internet),
                         (True, "rf,igate,tak_net,tak_rf", False))
        menu._no_sources()
        menu._show_all()
        self.assertTrue(conf.map_adsb)

    def test_no_aircraft_source_chosen_hides_nothing(self):
        app = fake_app()
        app.engine.config.map_adsb = False
        menu = stationfilter.FilterMenu(app)
        self.assertFalse(menu.source_boxes["adsb"].value)
        self.assertEqual(menu.button.tooltip, "Filter stations")

    def test_a_change_shows_on_both_screens(self):
        app = fake_app()
        forced = []
        app.views = {"map": types.SimpleNamespace(built=True, force=lambda: forced.append("map")),
                     "stations": types.SimpleNamespace(built=False, force=lambda: forced.append("stations"))}
        stationfilter.FilterMenu(app)._toggle_objects()
        self.assertEqual(forced, ["map"])  # the list is not built yet: built with the filter when first shown
        self.assertFalse(app.engine.config.map_objects)


class StationListTest(unittest.TestCase):
    def view(self, app):
        view = stations.StationsView(app)
        view.control  # built (the list is lazy)
        return view

    def setUp(self):
        now = self.now = time.time()
        heard = {"WX1": aprs("WX1", now, symbol_table="/", symbol="_", last_rf=now - 60),
                 "HOME1": aprs("HOME1", now, symbol_table="/", symbol="-", last_is=now - 60),
                 "DIGI1": aprs("DIGI1", now, symbol_table="/", symbol="#", last_rf=now - 60, gated_by="OK1IGT")}
        self.app = fake_app(heard=heard, tak={"A": tak_user("A", "ALPHA", now), "B": tak_user("B", "BRAVO", now, False)})

    def titles(self, view):
        return [tile.title.value for tile in view.list.controls]

    def test_everything_by_default(self):
        view = self.view(self.app)
        view.refresh()
        self.assertEqual(self.titles(view), ["ALPHA", "BRAVO", "DIGI1", "HOME1", "WX1"])

    def test_tactical_callsigns(self):
        """A tactical callsign: the list's title (the callsign beside it), sorted and found by it; the filter's
        "only tactical callsigns" leaves the rest out (TAK users too)."""
        self.app.engine.tactical_names = {"HOME1": "MEDIC1"}
        view = self.view(self.app)
        view.refresh()
        tile = next(t for t in view.list.controls if t.title.spans)
        self.assertEqual([sp.text.strip() for sp in tile.title.spans], ["MEDIC1", "HOME1"])
        self.app.engine.config.tactical_only = True
        view.force()
        self.assertEqual(len(view.list.controls), 1)
        self.assertIs(view.list.controls[0].title.spans[0].text.strip() == "MEDIC1", True)
        self.app.engine.config.tactical_only = False
        view.search_row.visible, view.filter.value = True, "medic"
        view.force()
        self.assertEqual(len(view.list.controls), 1)

    def test_sources_and_types_hidden(self):
        conf = self.app.engine.config
        conf.hidden_sources, conf.hidden_types = "tak_net,igate", "weather"
        view = self.view(self.app)
        view.refresh()
        self.assertEqual(self.titles(view), ["BRAVO", "HOME1"])
        self.assertEqual(view.count.value, "2 of 5")
        conf.hidden_sources, conf.hidden_types, conf.show_internet = "", "", False
        view.force()
        self.assertEqual(self.titles(view), ["ALPHA", "BRAVO", "DIGI1", "WX1"])  # internet stations hidden

    def test_empty_list_says_the_filter(self):
        conf = self.app.engine.config
        conf.hidden_sources, conf.show_internet = "rf,igate,tak_net,tak_rf", False
        view = self.view(self.app)
        view.refresh()
        self.assertEqual([c.value for c in view.list.controls], ["No station matches the filter."])

    def test_hidden_aircraft_are_not_why_the_list_is_empty(self):
        self.app.engine.tak_stations = {}
        heard = self.app.engine.station.heard
        for call in ("WX1", "DIGI1"):
            del heard[call]
        conf = self.app.engine.config
        conf.adsb_source, conf.map_adsb, conf.show_internet = "adsb_fi", False, False
        view = self.view(self.app)
        view.refresh()
        self.assertEqual([c.value for c in view.list.controls], [self.app.t("no_stations_internet", n=1)])


if __name__ == "__main__":
    unittest.main()
