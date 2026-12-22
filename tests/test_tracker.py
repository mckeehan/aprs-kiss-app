import unittest

import json
from dataclasses import replace

from aprs_kiss_core.config import Config
from aprs_kiss_core.tracker import LIMITS, PROFILES, Tracker, course_speed, dump_types, load_types, problem


class FixedTest(unittest.TestCase):
    def test_first_at_once_then_every_n_minutes(self):
        t = Tracker(mode="fixed", fixed_minutes=2)
        self.assertEqual(t.why(0, 0, None), "start")
        t.sent(0, None, (50, 14))
        self.assertIsNone(t.why(119, 50, 90))
        self.assertEqual(t.why(120, 50, 90), "time")


class SmartTest(unittest.TestCase):
    def setUp(self):
        self.t = Tracker(mode="smart", profile="car", still_minutes=60)
        self.t.sent(0, 90, (50.0, 14.0))

    def test_standing_still_once_an_hour(self):
        self.assertEqual(self.t.rate(0), 3600)
        self.assertIsNone(self.t.why(3599, 0, None, (50.0, 14.0)))
        self.assertEqual(self.t.why(3600, 0, None, (50.0, 14.0)), "time")

    def test_faster_means_more_often(self):
        p = PROFILES["car"]
        self.assertEqual(self.t.rate(120), p.fast_rate)
        self.assertEqual(self.t.rate(p.fast_speed), p.fast_rate)
        self.assertEqual(self.t.rate(45), p.fast_rate * p.fast_speed / 45)
        self.assertEqual(self.t.rate(10), p.slow_rate)
        self.assertLess(self.t.rate(80), self.t.rate(30))

    def test_corner_pegging(self):
        p = PROFILES["car"]
        # 50 km/h: threshold 10 + 80/50 = 11.6 degrees
        self.assertIsNone(self.t.why(p.turn_time - 1, 50, 180))  # too soon after the last one
        self.assertEqual(self.t.why(p.turn_time, 50, 180), "turn")
        self.assertIsNone(self.t.why(p.turn_time, 50, 95))  # a small bend
        self.assertEqual(self.t.why(p.turn_time, 50, 350), "turn")  # across north: 100 degrees

    def test_moved_without_speed(self):
        p = PROFILES["car"]
        self.assertEqual(self.t.why(p.slow_rate, None, None, (50.02, 14.0)), "moved")
        self.assertIsNone(self.t.why(p.slow_rate, None, None, (50.001, 14.0)))


def own(**values) -> str:
    return json.dumps({"own1": {"name": "Motorcycle", "base": "car", **values}})


class TravelTypesTest(unittest.TestCase):
    """The user's own travel types (Config.tracker_types) beside the three that come with the app."""

    def test_none_is_nothing_stored(self):
        for text in ("", "{}", "junk", "[1]", '{"car": 5}', '{"boat": {"fast_rate": 90}}'):
            with self.subTest(text=text):
                self.assertEqual(load_types(text), PROFILES)
                self.assertEqual(dump_types(load_types(text)), "")

    def test_the_ones_of_the_app_are_within_the_limits(self):
        for key, p in PROFILES.items():
            self.assertIsNone(problem(p), key)

    def test_what_is_wrong(self):
        car = PROFILES["car"]
        self.assertEqual(problem(replace(car, fast_rate=59)), ("fast_rate", "range"))
        self.assertEqual(problem(replace(car, turn_time=14)), ("turn_time", "range"))
        self.assertEqual(problem(replace(car, turn_min=9)), ("turn_min", "range"))
        self.assertEqual(problem(replace(car, slow_speed=90)), ("fast_speed", "speeds"))
        self.assertEqual(problem(replace(car, fast_rate=181)), ("fast_rate", "rates"))
        self.assertIsNone(problem(replace(car, fast_rate=180)))

    def test_no_stored_values_can_flood_the_channel(self):
        """A file edited by hand, or from another version."""
        for values in ({k: 0 for k in LIMITS}, {k: -5 for k in LIMITS}, {k: 10 ** 400 for k in LIMITS},
                       {k: float("nan") for k in LIMITS}, {k: "1" for k in LIMITS}, {k: True for k in LIMITS},
                       {"slow_speed": 100, "fast_speed": 50}, {"slow_rate": 60, "fast_rate": 600}):
            with self.subTest(values=str(values)[:60]):
                types = load_types(own(**values))
                self.assertIsNone(problem(types["own1"]))
                t = Tracker(mode="smart", profile="own1", types=types)
                self.assertGreaterEqual(min(t.rate(speed) for speed in range(0, 1100)), 60)
                t.sent(0, 0, None)
                self.assertIsNone(t.why(14, 50, 180))

    def test_the_tracker_uses_them(self):
        t = Tracker(mode="smart", profile="own1", types=load_types(own(slow_speed=20, fast_rate=120, turn_min=60)))
        self.assertEqual(t.rate(100), 120)
        self.assertEqual(t.rate(15), 3600)  # slower than the slow speed: standing
        t.sent(0, 90, None)
        self.assertIsNone(t.why(60, 50, 140))
        self.assertEqual(t.why(60, 50, 160), "turn")

    def test_config_keeps_them_and_an_old_one_loads_unchanged(self):
        self.assertEqual(Config.from_dict({"callsign": "N0CALL", "tracker_profile": "bike"}).validate().tracker_types, "")
        conf = Config.from_dict({"tracker_types": own(fast_rate=100)}).validate()
        self.assertEqual(Config.from_dict(conf.to_dict()).validate(), conf)
        self.assertEqual(load_types(conf.tracker_types)["own1"].fast_rate, 100)

    def test_a_changed_one_of_the_app_becomes_an_own_type(self):
        """Test builds let walk, bike and car themselves be changed."""
        stored = json.dumps({"car": {"fast_rate": 90}, "walk": {"fast_rate": 120}, "bike": {"slow_speed": "x"},
                             "own1": {"name": "By car 2", "base": "car"}})
        profiles = json.dumps([{"name": "Ride", "ssid": 9, "symbol": "/>", "tracker_profile": "car"},
                               {"name": "Walk", "ssid": 7, "symbol": "/[", "tracker_profile": "walk"},
                               {"name": "Truck", "ssid": 14, "symbol": "/k", "tracker_profile": "own1"}])
        conf = Config.from_dict({"callsign": "N0CALL", "tracker_types": stored, "profiles": profiles,
                                 "tracker_profile": "car"})  # not validated: as the app reads its file
        types = load_types(conf.tracker_types)
        self.assertEqual({k: types[k] for k in PROFILES}, PROFILES)
        self.assertEqual(types["own2"], replace(PROFILES["car"], fast_rate=90, name="By car 3", base="car"))
        self.assertEqual(list(types), ["walk", "bike", "car", "own1", "own2"])  # walk and bike: nothing changed
        self.assertEqual(conf.tracker_profile, "own2")
        self.assertEqual([p["tracker_profile"] for p in json.loads(conf.profiles)], ["own2", "walk", "own1"])
        self.assertEqual(Config.from_dict(conf.to_dict()), conf)
        self.assertEqual(replace(conf).validate().tracker_types, conf.tracker_types)
        # without station profiles: the plain setting
        conf = Config.from_dict({"tracker_types": stored, "tracker_profile": "car"}).validate()
        self.assertEqual(conf.tracker_profile, "own2")


class OwnTravelTypesTest(unittest.TestCase):
    OWN = json.dumps({"own1": {"name": "Motorcycle", "base": "bike", "slow_speed": 10, "fast_speed": 110}})

    def test_name_values_and_base(self):
        p = load_types(self.OWN)["own1"]
        self.assertEqual((p.name, p.base, p.slow_speed, p.fast_speed), ("Motorcycle", "bike", 10, 110))
        self.assertEqual(p.turn_min, PROFILES["bike"].turn_min)
        self.assertEqual(load_types(dump_types(load_types(self.OWN))), load_types(self.OWN))

    def test_junk(self):
        types = load_types('{"own1": {}, "own2": {"name": 5, "base": ["car"]}, "own0": {}, "ownx": {}, "own3": 1}')
        self.assertEqual(list(types), ["walk", "bike", "car", "own1", "own2"])
        self.assertEqual((types["own2"].name, types["own2"].base), ("own2", "car"))

    def test_a_station_profile_with_one(self):
        profiles = json.dumps([{"name": "Ride", "ssid": 9, "symbol": "/<", "tracker_profile": "own1"}])
        conf = Config.from_dict({"callsign": "N0CALL", "tracker_types": self.OWN, "profiles": profiles}).validate()
        self.assertEqual(conf.tracker_profile, "own1")
        self.assertEqual(json.loads(conf.profiles)[0]["tracker_profile"], "own1")
        # the type is not there (removed, or a version that does not know it): by car, and nothing fails
        gone = Config.from_dict({**conf.to_dict(), "tracker_types": ""}).validate()
        self.assertEqual(gone.tracker_profile, "car")
        self.assertEqual(json.loads(gone.profiles)[0]["tracker_profile"], "car")
        self.assertEqual(Tracker(mode="smart", profile="own1").rate(120), PROFILES["car"].fast_rate)


class CourseSpeedTest(unittest.TestCase):
    def test_extension(self):
        self.assertEqual(course_speed(88.4, 66.7), "088/036")
        self.assertEqual(course_speed(0, 50), "360/027")  # north is 360, 000 means unknown
        self.assertEqual(course_speed(90, 0.5), "")
        self.assertEqual(course_speed(None, 50), "")


if __name__ == "__main__":
    unittest.main()


class EngineTrackerTest(unittest.IsolatedAsyncioTestCase):
    async def test_tracker_sends_gps_position_only_when_it_can(self):
        import pathlib
        import tempfile
        from unittest import mock

        from aprs_kiss_core.config import Config
        from aprs_kiss_core.engine import Engine

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        eng = Engine(Config(callsign="OK1SIM-7", gps_source="phone", tracker_minutes=2).validate(),
                     pathlib.Path(tmp.name))
        sent = []
        eng.station.send_position = mock.AsyncMock(side_effect=lambda *a, **k: sent.append(a))
        self.assertIsNone(await eng.tracker_tick(1000))  # off
        eng.set_tracking(True)
        self.assertIsNone(await eng.tracker_tick(1000))  # no GPS yet
        eng.gps.push(49.75, 13.38, speed_ms=15.0, course=88.0)
        self.assertIsNone(await eng.tracker_tick(1000))  # transmitting is off
        eng.station.tx_enabled = True
        self.assertEqual(await eng.tracker_tick(1000), "start")
        self.assertEqual(sent[-1][:2], (49.75, 13.38))
        self.assertTrue(sent[-1][2].startswith("088/029"))  # course and speed (54 km/h = 29 kn)
        self.assertIsNone(await eng.tracker_tick(1060))
        self.assertEqual(await eng.tracker_tick(1120), "time")
        eng.set_tracking(False)
        self.assertIsNone(await eng.tracker_tick(5000))
        self.assertEqual(len(sent), 2)

    async def test_first_beacon_waits_a_moment_for_a_good_phone_fix(self):
        import pathlib
        import tempfile
        from unittest import mock

        from aprs_kiss_core.config import Config
        from aprs_kiss_core.engine import Engine

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        eng = Engine(Config(callsign="OK1SIM-7", gps_source="phone", tracker_minutes=10).validate(),
                     pathlib.Path(tmp.name))
        sent = []
        eng.station.send_position = mock.AsyncMock(side_effect=lambda *a, **k: sent.append(a))
        eng.station.tx_enabled = True
        eng.set_tracking(True)
        eng.gps.push(49.75, 13.38, accuracy_m=150.0)  # a Wi-Fi fix while the GPS starts
        with mock.patch("aprs_kiss_core.gps.time.time", return_value=1000.0):
            self.assertIsNone(await eng.tracker_tick(1000))
            self.assertIsNone(await eng.tracker_tick(1020))
            eng.gps.push(49.7512, 13.3811, accuracy_m=8.0)  # the GPS
            self.assertEqual(await eng.tracker_tick(1022), "start")
        self.assertEqual(sent[-1][:2], (49.7512, 13.3811))

        eng.set_tracking(False)
        eng.set_tracking(True)
        eng.gps.push(49.75, 13.38, accuracy_m=150.0)  # no better fix comes: after the wait the rough one goes out
        with mock.patch("aprs_kiss_core.gps.time.time", return_value=2000.0):
            self.assertIsNone(await eng.tracker_tick(2000))
            self.assertIsNone(await eng.tracker_tick(2029))
            self.assertEqual(await eng.tracker_tick(2030), "start")
            self.assertIsNone(await eng.tracker_tick(2040))  # later beacons never wait
        self.assertEqual(len(sent), 2)

    async def test_the_wait_starts_once_the_beacon_could_go_out(self):
        import pathlib
        import tempfile
        from unittest import mock

        from aprs_kiss_core.config import Config
        from aprs_kiss_core.engine import Engine

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        eng = Engine(Config(callsign="OK1SIM-7", gps_source="phone").validate(), pathlib.Path(tmp.name))
        eng.station.send_position = mock.AsyncMock()
        eng.set_tracking(True)
        eng.gps.push(49.75, 13.38, accuracy_m=150.0)
        with mock.patch("aprs_kiss_core.gps.time.time", return_value=1000.0):
            self.assertIsNone(await eng.tracker_tick(1000))  # transmitting off: no wait counted
            self.assertFalse(eng.can_send_position())
            eng.station.tx_enabled = True
            self.assertTrue(eng.can_send_position())
            self.assertIsNone(await eng.tracker_tick(1100))  # just switched on: the GPS gets its moment
            self.assertEqual(await eng.tracker_tick(1130), "start")


    async def test_changed_values_apply_to_a_running_tracker(self):
        import pathlib
        import tempfile
        from unittest import mock

        from aprs_kiss_core.engine import Engine

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        conf = Config(callsign="N0CALL-7", gps_source="phone", tracker_mode="smart").validate()
        eng = Engine(conf, pathlib.Path(tmp.name))
        eng.station.send_position = mock.AsyncMock()
        eng.station.tx_enabled = True
        eng.set_tracking(True)
        eng.gps.push(10.0, 20.0, speed_ms=30.0, course=88.0)  # 108 km/h
        self.assertEqual(await eng.tracker_tick(1000), "start")
        eng.config = replace(conf, tracker_on=True, tracker_profile="own1",
                             tracker_types=own(fast_rate=120)).validate()
        self.assertIsNone(await eng.tracker_tick(1060))  # the default would send now
        self.assertEqual(await eng.tracker_tick(1120), "time")


class SendNowTest(unittest.IsolatedAsyncioTestCase):
    async def test_position_now_follows_the_aprsis_switch(self):
        import pathlib
        import tempfile
        from unittest import mock

        from aprs_kiss_core.config import Config
        from aprs_kiss_core.engine import Engine

        for on in (False, True):
            tmp = tempfile.TemporaryDirectory()
            self.addCleanup(tmp.cleanup)
            eng = Engine(Config(callsign="OK1SIM-7", latitude=49.7, longitude=13.4, beacon_is=on).validate(),
                         pathlib.Path(tmp.name))
            eng.station.send_position = mock.AsyncMock()
            await eng.send_position()
            self.assertEqual(eng.station.send_position.call_args.kwargs["to_is"], on)
