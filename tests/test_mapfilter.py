import unittest

from aprs_kiss_core import mapfilter
from aprs_kiss_core.config import Config
from aprs_kiss_core.mapfilter import is_moving, is_road, is_weather, shown, source_shown, sources_of, type_of
from aprs_kiss_core.station import _track

NOW = 1_000_000.0


def station(**kw):
    e = {"call": "OK1ABC", "count": 1, "first_heard": NOW - 3600, "last_heard": NOW - 60}
    e.update(kw)
    return e


class KindsTest(unittest.TestCase):
    def test_weather(self):
        self.assertTrue(is_weather(station(symbol_table="/", symbol="_")))
        self.assertTrue(is_weather(station(symbol_table="\\", symbol="_")))
        self.assertTrue(is_weather(station(symbol_table="/", symbol="-", weather={"temperature": 3})))
        self.assertFalse(is_weather(station(symbol_table="/", symbol=">")))

    def test_road(self):
        self.assertTrue(is_road(station(symbol_table="\\", symbol="'")))  # crash site
        self.assertTrue(is_road(station(symbol_table="\\", symbol="j")))  # work zone
        self.assertTrue(is_road(station(symbol_table="A", symbol="!")))  # overlaid emergency
        self.assertFalse(is_road(station(symbol_table="/", symbol="'")))  # small aircraft
        self.assertFalse(is_road(station(symbol_table="/", symbol="j")))  # jeep

    def test_moving_by_track(self):
        e = station()
        _track(e, NOW - 1200, 50.0, 14.0)
        _track(e, NOW - 300, 50.0, 14.0)  # still there 5 min ago…
        _track(e, NOW - 60, 50.01, 14.0)  # …and now a km further
        self.assertTrue(is_moving(e, NOW))
        self.assertFalse(is_moving(e, NOW + 1200))  # and then it stayed

    def test_standing_station_is_not_moving(self):
        e = station()
        _track(e, NOW - 3000, 50.0, 14.0)
        _track(e, NOW - 60, 50.0, 14.0)
        self.assertFalse(is_moving(e, NOW))

    def test_speed_reported_lately(self):
        self.assertTrue(is_moving(station(speed=50.0), NOW))
        self.assertFalse(is_moving(station(speed=50.0, last_heard=NOW - 1800), NOW))

    def test_new_station_shown_until_known(self):
        self.assertTrue(is_moving(station(first_heard=NOW - 120), NOW))
        self.assertFalse(is_moving(station(first_heard=NOW - 1200), NOW))


class ShownTest(unittest.TestCase):
    def test_nothing_hidden_shows_all_and_types_hide(self):
        house = station(symbol_table="/", symbol="-")
        wx = station(symbol_table="/", symbol="_")
        crash = station(symbol_table="\\", symbol="'")
        self.assertEqual([shown(x, set(), NOW) for x in (house, wx, crash)], [True, True, True])
        self.assertEqual([shown(x, {"weather"}, NOW) for x in (house, wx, crash)], [True, False, True])
        self.assertEqual([shown(x, {"weather", "road"}, NOW) for x in (house, wx, crash)], [True, False, False])

    def test_objects_shown_or_hidden(self):
        house = station(symbol_table="/", symbol="-")
        event = station(symbol_table="/", symbol="E", object_of="OK1ABC")
        repeater_obj = station(symbol_table="/", symbol="r", object_of="OK1ABC", comment="145.600MHz T088 -060")
        self.assertEqual([shown(x, set(), NOW) for x in (house, event)], [True, True])
        self.assertEqual([shown(x, set(), NOW, objects=False) for x in (house, event)], [True, False])
        self.assertFalse(shown(repeater_obj, set(), NOW, objects=False))  # hidden whatever its type
        self.assertEqual(mapfilter.join(mapfilter.parse("object,weather")), "weather")  # 1.12.2's kind: dropped

    def test_config_keeps_only_known_names(self):
        self.assertEqual(mapfilter.join(mapfilter.parse("road, weather,bogus")), "weather,road")
        conf = Config(callsign="OK1ABC", hidden_types="other,xyz,weather", hidden_sources="is,igate,tak_net")
        conf.validate()
        self.assertEqual((conf.hidden_types, conf.hidden_sources), ("weather,other", "igate,tak_net"))


class TypeTest(unittest.TestCase):
    def test_one_type_each_in_order(self):
        self.assertEqual(type_of(station(symbol_table="\\", symbol="'"), NOW), "road")
        self.assertEqual(type_of(station(symbol_table="/", symbol="_", speed=40.0), NOW), "weather")  # not moving
        self.assertEqual(type_of(station(symbol_table="/", symbol="r"), NOW), "repeater")
        self.assertEqual(type_of(station(symbol_table="/", symbol="#"), NOW), "digi")
        self.assertEqual(type_of(station(symbol_table="I", symbol="&"), NOW), "digi")  # an iGate (overlay I)
        self.assertEqual(type_of(station(symbol_table="/", symbol=">", speed=50.0), NOW), "moving")
        self.assertEqual(type_of(station(symbol_table="/", symbol="-"), NOW), "other")
        self.assertEqual(type_of(station(symbol_table="/", symbol="-", first_heard=NOW - 60), NOW), "other")  # new
        self.assertIsNone(type_of({"call": "ALPHA", "tak": {"net": True}}, NOW))  # a TAK user: no type

    def test_weather_warning_areas_are_warnings(self):
        """The NWS servers' multiline objects: a storm reporting its motion (\\T, 67 km/h) and a tornado are
        warnings, not moving stations; hiding moving stations keeps them."""
        area = {"style": "d", "closed": True, "points": [[35.0, -82.0], [35.1, -82.0], [35.1, -82.1], [35.0, -82.0]]}
        storm = station(call="GSPSVRu6A", object_of="GSPSVR", symbol_table="\\", symbol="T", speed=66.7, course=78,
                        shape=area, track=[[NOW - 300, 35.0, -82.0], [NOW - 60, 35.05, -81.9]])
        self.assertEqual(type_of(storm, NOW), "road")
        self.assertEqual(type_of(station(symbol_table="\\", symbol="t", shape=area), NOW), "road")
        self.assertTrue(shown(storm, {"moving"}, NOW))
        self.assertFalse(shown(storm, {"road"}, NOW))
        self.assertEqual(type_of({k: v for k, v in storm.items() if k != "shape"}, NOW), "moving")  # no area

    def test_tak_users_not_hidden_by_type(self):
        self.assertTrue(shown({"call": "ALPHA", "tak": {"net": True}}, set(mapfilter.TYPES), NOW))


class SourceTest(unittest.TestCase):
    def test_sources(self):
        self.assertEqual(sources_of(station(last_rf=NOW)), {"rf"})
        self.assertEqual(sources_of(station(last_rf=NOW, gated_by="OK1IGT")), {"igate"})
        self.assertEqual(sources_of(station(last_is=NOW)), {"is"})
        self.assertEqual(sources_of(station(last_rf=NOW, last_is=NOW)), {"rf", "is"})
        self.assertEqual(sources_of({"tak": {"net": True}}), {"tak_net"})
        self.assertEqual(sources_of({"tak": {"via": "N0CALL-7"}}), {"tak_rf"})

    def test_shown_while_any_source_is(self):
        both = station(last_rf=NOW, last_is=NOW)
        self.assertTrue(source_shown(both, {"rf"}))  # still on APRS-IS
        self.assertFalse(source_shown(both, {"rf"}, internet=False))
        self.assertFalse(source_shown(station(last_is=NOW), set(), internet=False))
        self.assertTrue(source_shown(station(last_rf=NOW, gated_by="OK1IGT"), {"rf"}))
        self.assertFalse(source_shown({"tak": {"net": True}}, {"tak_net"}))


class AircraftSourceTest(unittest.TestCase):
    def test_hidden_by_its_own_setting(self):
        self.assertIn("adsb", mapfilter.SOURCES)
        self.assertNotIn("adsb", mapfilter.HIDEABLE_SOURCES)  # Config.map_adsb, like "is" Config.show_internet

    def test_saved_settings_keep_the_aircraft_as_they_were(self):
        for saved, shown_then in (({}, True), ({"hidden_sources": "rf,igate,tak_net,tak_rf"}, True),
                                  ({"map_adsb": False}, False), ({"map_adsb": True, "hidden_sources": "rf"}, True)):
            conf = Config.from_dict(saved).validate()
            self.assertEqual(conf.map_adsb, shown_then, saved)
            self.assertEqual(conf.hidden_sources, saved.get("hidden_sources", ""))

    def test_stations_an_aircraft_is_left_to(self):
        rf, net, both = station(last_rf=NOW), station(last_is=NOW), station(last_rf=NOW - 9000, last_is=NOW)
        heard = [rf, net, both]
        self.assertIs(mapfilter.heard_shown(heard, set()), heard)  # nothing hidden: nothing to go through
        self.assertEqual(list(mapfilter.heard_shown(heard, {"rf"})), [net, both])
        by_radio = list(mapfilter.heard_shown(heard, set(), internet=False))
        self.assertEqual([e["last_heard"] for e in by_radio], [NOW, NOW - 9000])  # as old as by radio
        self.assertEqual(both["last_heard"], NOW - 60)  # the station itself is not changed


class OldFilterTest(unittest.TestCase):
    def test_show_only_becomes_hide_the_rest(self):
        conf = Config.from_dict({"map_filters": "weather,repeater"}).validate()
        self.assertEqual(conf.hidden_types, "road,digi,moving,other")
        self.assertEqual(conf.map_filters, "")
        self.assertEqual(Config.from_dict({"map_filters": "weather", "hidden_types": ""}).validate().hidden_types, "")
        self.assertEqual(Config.from_dict({}).validate().hidden_types, "")


if __name__ == "__main__":
    unittest.main()
