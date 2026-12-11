"""The last-heard box (Settings › App): the way a packet came, and which packets the engine tells it about."""

import pathlib
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from aprs_kiss_core import lastheard  # noqa: E402
from aprs_kiss_core.config import Config  # noqa: E402
from aprs_kiss_core.engine import Engine  # noqa: E402
from aprs_kiss_core.parser import parse  # noqa: E402

MYCALL = "OK1SIM-7"


class RouteTest(unittest.TestCase):
    def test_digipeaters_that_relayed_it(self):
        self.assertEqual(lastheard.route(["N1CALL-1", "N2CALL-1*"]), (["N1CALL-1", "N2CALL-1"], ""))
        self.assertEqual(lastheard.route(["N1CALL-1*", "WIDE2-1"]), (["N1CALL-1"], ""))  # the rest not used yet
        self.assertEqual(lastheard.route(["N1CALL-1", "WIDE1*", "N2CALL-1", "WIDE2*"]), (["N1CALL-1", "N2CALL-1"], ""))

    def test_direct(self):
        self.assertEqual(lastheard.route(["WIDE1-1", "WIDE2-1"]), ([], ""))  # asked for, nobody relayed it
        self.assertEqual(lastheard.route([]), ([], ""))
        self.assertEqual(lastheard.route(None), ([], ""))
        self.assertEqual(lastheard.route(["WIDE2*"]), ([], ""))  # a digipeater that does not put its callsign in

    def test_over_the_internet(self):
        self.assertEqual(lastheard.route(["N2CALL-1*", "WIDE2-1", "qAR", "N1CALL-10"]), (["N2CALL-1"], "N1CALL-10"))
        self.assertEqual(lastheard.route(["WIDE1-1", "qAo", "N1CALL-10"]), ([], "N1CALL-10"))
        self.assertEqual(lastheard.route(["TCPIP*", "qAC", "T2USA"]), ([], ""))  # sent straight to the internet
        self.assertEqual(lastheard.route(["qAS", "N0CALL-WX"]), ([], ""))

    def test_which_packets_count(self):
        self.assertFalse(lastheard.counts("off", "rf"))
        self.assertTrue(lastheard.counts("rf", "rf"))
        self.assertFalse(lastheard.counts("rf", "is"))
        self.assertTrue(lastheard.counts("all", "is"))


class EngineTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.engine = Engine(Config(callsign=MYCALL, latitude=36.16, longitude=-86.78).validate(), pathlib.Path(tmp.name))
        self.events: list[dict] = []
        self.engine.add_listener(lambda kind, data: kind == "heard" and self.events.append(data))

    def hear(self, line: str, via: str = "rf") -> None:
        packet = parse(line)
        packet["raw"] = line
        packet["path"] = line.partition(":")[0].split(",")[1:]
        self.engine.station._remember_station(packet, time.time(), via=via)

    def test_off_by_default(self):
        self.assertEqual(Config().validate().last_heard_box, "off")
        self.hear("N0CALL-9>APK004,N1CALL-1,N2CALL-1*:=3609.60N/08646.80W>In Service")
        self.assertEqual(self.events, [])

    def test_by_radio(self):
        self.engine.config.last_heard_box = "rf"
        self.hear("N0CALL-9>APK004,N1CALL-1,N2CALL-1*:=3609.60N/08646.80W>146.520MHz Now Monitoring!")
        self.assertEqual(len(self.events), 1)
        self.assertEqual(self.events[0]["call"], "N0CALL-9")
        self.assertEqual(self.events[0]["digis"], ["N1CALL-1", "N2CALL-1"])
        self.hear("N2CALL>APRS,TCPIP*,qAC,T2USA:=3600.00N/08600.00W-internet", via="is")
        self.assertEqual(len(self.events), 1)  # only by radio

    def test_radio_and_internet(self):
        self.engine.config.last_heard_box = "all"
        self.hear("N2CALL>APRS,WIDE1-1,qAR,N1CALL-10:=3600.00N/08600.00W-gated", via="is")
        self.assertEqual(self.events[-1]["igate"], "N1CALL-10")
        self.assertEqual(self.events[-1]["via"], "is")
        self.hear("N2CALL>APRS,WIDE1-1:;LEADER   *111111z3600.00N/08600.00W- an object")
        self.assertEqual(self.events[-1]["call"], "LEADER")

    def test_not_our_own(self):
        self.engine.config.last_heard_box = "all"
        self.hear(f"{MYCALL}>APRS,WIDE1-1:=3600.00N/08600.00W-me")
        self.hear(f"{MYCALL}>APRS,WIDE1-1:;EVENT    *111111z3600.00N/08600.00W-our object")
        self.assertEqual(self.events, [])

    def test_only_stations_with_a_position(self):
        self.engine.config.last_heard_box = "all"
        self.hear("ANSRVR>APRS,TCPIP*,qAC,T2USA::OK1SIM-7 :N:HOTG Thank you{AB", via="is")  # a service
        self.hear("N0STAT>APRS,WIDE1-1:>Just a status")  # a status, no position ever
        self.assertEqual(self.events, [])
        self.hear("N0STAT>APRS,WIDE1-1:=3600.00N/08600.00W-now with a position")
        self.hear("N0STAT>APRS,WIDE1-1:>Back at the shack")  # a status from a station placed before
        self.assertEqual([e["call"] for e in self.events], ["N0STAT", "N0STAT"])

    def test_setting_kept_valid(self):
        self.assertEqual(Config(last_heard_box="sometimes").validate().last_heard_box, "off")
        self.assertEqual(Config(last_heard_box="all").validate().last_heard_box, "all")


if __name__ == "__main__":
    unittest.main()
