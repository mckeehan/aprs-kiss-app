"""A station in Mic-E EMERGENCY (a red bar until acknowledged, the API) and highlighted callsigns gone silent."""

import pathlib
import tempfile
import time
import unittest

from aprs_kiss_core import aprs, watch
from aprs_kiss_core.config import Config
from aprs_kiss_core.engine import Engine
from aprs_kiss_core.parser import parse


def mic_e_packet(call: str, status: str, lat=49.62, lon=13.17) -> dict:
    dest, info = aprs.mic_e(lat, lon, status=status, course=90, speed_kmh=40)
    raw = f"{call}>{dest},WIDE1-1:{info}"
    return {"raw": raw, "path": ["WIDE1-1"], **parse(raw)}


class EmergenciesTest(unittest.TestCase):
    def entry(self, now, status="000", position=True):
        e = {"call": "N0CALL-9", "last_heard": now, "latitude": 49.6, "longitude": 13.1}
        if status:
            e["mic_e"] = status
        if position:
            e["track"] = [[now, 49.6, 13.1]]
        return e

    def test_begins_once_acknowledged_ends(self):
        em = watch.Emergencies()
        self.assertEqual(em.heard(self.entry(100), 100), "new")
        self.assertEqual(em.heard(self.entry(130), 130), "")  # still on: nothing new
        self.assertEqual([i["call"] for i in em.waiting()], ["N0CALL-9"])
        self.assertEqual(em.acknowledge("n0call-9"), 1)
        self.assertEqual(em.waiting(), [])
        self.assertEqual(len(em.all()), 1)  # acknowledged, still in EMERGENCY
        # a status (no position in the packet) does not end it; a position of another kind does
        self.assertEqual(em.heard(self.entry(160, status=None, position=False) | {"track": [[100, 49.6, 13.1]]}, 160),
                         "")
        self.assertEqual(em.heard(self.entry(200, status=None), 200), "ended")
        self.assertEqual(em.all(), [])
        self.assertEqual(em.heard(self.entry(300), 300), "new")  # a new one is told again

    def test_objects_left_out(self):
        em = watch.Emergencies()
        self.assertEqual(em.heard(self.entry(100) | {"object_of": "N1CALL"}, 100), "")


class SilentTest(unittest.TestCase):
    def test_silent_once_then_back(self):
        w = watch.Watch()
        e = {"call": "N0CALL-7", "last_heard": 1000.0}
        self.assertEqual(w.check_silent([e], 1000 + 14 * 60, 15), [])
        out = w.check_silent([e], 1000 + 16 * 60, 15)
        self.assertEqual(out, [{"call": "N0CALL-7", "kind": "silent", "minutes": 16}])
        self.assertEqual(w.check_silent([e], 1000 + 30 * 60, 15), [])  # told once
        self.assertEqual(w.heard_again("n0call-7", 1000 + 40 * 60), {"kind": "back", "minutes": 40})
        self.assertIsNone(w.heard_again("N0CALL-7", 1000 + 41 * 60))

    def test_off_and_objects(self):
        w = watch.Watch()
        self.assertEqual(w.check_silent([{"call": "N0CALL-7", "last_heard": 1.0}], 99999, 0), [])
        self.assertEqual(w.check_silent([{"call": "OBJ", "last_heard": 1.0, "object_of": "N0CALL"}], 99999, 10), [])

    def test_config_values(self):
        self.assertEqual(Config(watch_silent_min=17).validate().watch_silent_min, 0)
        self.assertEqual(Config(watch_silent_min=30).validate().watch_silent_min, 30)


class EngineTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.engine = Engine(Config(callsign="OK1SIM-7", latitude=49.7, longitude=13.4,
                                    tracked_callsigns="N0CALL", watch_silent_min=10).validate(), pathlib.Path(tmp.name))
        self.events = []
        self.engine.add_listener(lambda kind, data: self.events.append((kind, dict(data))))

    def kinds(self):
        return [k for k, _ in self.events]

    async def test_mic_e_emergency_heard(self):
        st = self.engine.station
        st._remember_station(mic_e_packet("N1CALL-9", "emergency"), time.time())
        self.assertIn("emergency", self.kinds())
        self.assertEqual(self.engine.emergencies.waiting()[0]["call"], "N1CALL-9")
        self.assertEqual(self.engine.acknowledge_emergency("N1CALL-9"), 1)
        self.assertIn("emergency_ack", self.kinds())
        st._remember_station(mic_e_packet("N1CALL-9", "en_route"), time.time() + 1)
        self.assertIn("emergency_end", self.kinds())

    async def test_own_emergency_and_switch_off(self):
        self.engine.station._remember_station(mic_e_packet("OK1SIM-7", "emergency"), time.time())
        self.engine.config.sos_alerts = False
        self.engine.station._remember_station(mic_e_packet("N1CALL-9", "emergency"), time.time())
        self.assertNotIn("emergency", self.kinds())

    async def test_tracked_goes_silent(self):
        now = time.time()
        self.engine.station._remember_station(mic_e_packet("N0CALL-7", "en_route"), now)
        self.engine.check_silent(now + 11 * 60)
        alerts = [d for k, d in self.events if k == "station_alert"]
        self.assertEqual([(a["call"], a["kind"]) for a in alerts], [("N0CALL-7", "silent")])
        self.engine.station._remember_station(mic_e_packet("N0CALL-7", "en_route"), now + 12 * 60)
        alerts = [d for k, d in self.events if k == "station_alert"]
        self.assertEqual(alerts[-1]["kind"], "back")
