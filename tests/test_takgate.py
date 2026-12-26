"""TAK on the network: APRS stations out as CoT, TAK users in (takgate)."""

import asyncio
import math
import pathlib
import socket
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from aprs_kiss_core import tak, takgate  # noqa: E402

NOW = 1_764_700_000.0


def entry(**more):
    return {"call": "OK1SIM-9", "latitude": 49.74750, "longitude": 13.37760, "symbol": ">", "symbol_table": "/",
            "comment": "mobile & <test>", "speed": 36.0, "course": 90, "altitude": 350.0,
            "last_heard": NOW - 10, "last_rf": NOW - 10, **more}


class EventTest(unittest.TestCase):
    def test_types(self):
        self.assertEqual(takgate.cot_type(">", "/"), "a-n-G-E-V-C")
        self.assertEqual(takgate.cot_type("^", "/"), "a-n-A-C-F")
        self.assertEqual(takgate.cot_type("#", "\\"), "a-n-G-U-U-S-R")
        self.assertEqual(takgate.cot_type("?", "/"), "a-n-G")

    def test_station_round_trip(self):
        data = takgate.station_event(entry(), NOW)
        ev = takgate.parse(data)
        self.assertEqual(ev.uid, "APRS-OK1SIM-9")
        self.assertEqual(ev.type, "a-n-G-E-V-C")
        self.assertEqual(ev.callsign, "OK1SIM-9")
        self.assertAlmostEqual(ev.lat, 49.7475, places=5)
        self.assertAlmostEqual(ev.speed, 10.0, places=2)  # 36 km/h in m/s
        self.assertIn("(APRS RF)", ev.extra["remarks"])
        self.assertIn("<test>", ev.extra["remarks"])
        self.assertAlmostEqual(ev.stale_ms / 1000, NOW - 10 + takgate.STALE_SECONDS, delta=1)

    def test_no_position(self):
        self.assertIsNone(takgate.station_event(entry(latitude=None), NOW))

    def test_reads_version_1_and_atak_xml(self):
        ev = takgate.parse(tak.pli("ANDROID-1", "N0CALL", 50.0, 14.0, team="Blue").encode())
        self.assertEqual((ev.callsign, ev.team), ("N0CALL", "Blue"))
        xml = (b'<event version="2.0" uid="S-1-5-21" type="a-f-G-U-C" how="h-e" time="2026-12-02T10:00:00Z" '
               b'start="2026-12-02T10:00:00Z" stale="2026-12-02T10:06:00Z"><point lat="50.1" lon="14.4" hae="250" '
               b'ce="9999999" le="9999999"/><detail><contact callsign="WINTAK1" endpoint="*:-1:stcp"/>'
               b'<__group name="Cyan" role="Team Member"/><status battery="88"/></detail></event>')
        ev = takgate.parse(xml)
        self.assertEqual((ev.callsign, ev.team, ev.battery), ("WINTAK1", "Cyan", 88))
        self.assertEqual(ev.stale_ms - ev.start_ms, 6 * 60 * 1000)
        with self.assertRaises(ValueError):
            takgate.parse(b'<!DOCTYPE x [<!ENTITY a "b">]><event/>')

    def test_targets(self):
        self.assertEqual(takgate.targets("", mobile=True), [("127.0.0.1", 4242)])
        self.assertEqual(takgate.targets("", mobile=False), [("239.2.3.1", 6969)])
        self.assertEqual(takgate.targets("192.168.0.5:4242, 239.2.3.1"), [("192.168.0.5", 4242), ("239.2.3.1", 6969)])
        self.assertEqual(takgate.targets(":4242 127.0.0.1:0 127.0.0.1:70000 127.0.0.1:-1", mobile=False),
                         [("239.2.3.1", 6969)])

    def test_tactical_callsign(self):
        ev = takgate.parse(takgate.station_event(entry(call="N1CALL-9"), NOW, name="MEDIC1"))
        self.assertEqual((ev.callsign, ev.uid), ("MEDIC1", "APRS-N1CALL-9"))  # the same marker, a new label
        self.assertTrue(ev.extra["remarks"].startswith("N1CALL-9 mobile"))
        plain = takgate.parse(takgate.station_event(entry(call="N1CALL-9"), NOW))
        self.assertFalse(plain.extra["remarks"].startswith("N1CALL-9"))

    def test_non_finite_and_invalid_values(self):
        for bad in (
            entry(latitude=float("nan")),
            entry(longitude=float("inf")),
            entry(latitude=95.0),
            entry(longitude=-181.0),
            entry(latitude=True),
        ):
            self.assertIsNone(takgate.station_event(bad, NOW))
        data = takgate.station_event(entry(altitude=float("nan"), speed=float("inf"), course=float("nan")), NOW)
        self.assertIsNotNone(data)
        self.assertNotIn(b"nan", data.lower())
        self.assertNotIn(b"inf", data.lower())
        xml = (b'<event version="2.0" uid="U1" type="a-f-G" how="h-e" time="2026-12-02T10:00:00Z" '
               b'start="2026-12-02T10:00:00Z" stale="2026-12-02T10:06:00Z"><point lat="50.1" lon="14.4" '
               b'hae="nan"/><detail><track speed="inf" course="nan"/><status battery="inf"/></detail></event>')
        ev = takgate.parse_xml(xml)
        self.assertEqual(ev.hae, tak.UNKNOWN)
        self.assertEqual((ev.speed, ev.course, ev.battery), (0.0, 0.0, 0))


class GatewayTest(unittest.IsolatedAsyncioTestCase):
    async def test_sends_changed_stations_and_hears_users(self):
        rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        rx.bind(("127.0.0.1", 0))
        rx.settimeout(2)
        self.addCleanup(rx.close)
        now = time.time()
        stations = [entry(last_heard=now, last_rf=now - 600), entry(call="OK1SIM-7", last_heard=now - 7200)]
        heard = []
        gw = takgate.TakGateway([rx.getsockname()], False, lambda: stations, lambda ev, who: heard.append(ev))
        await gw.start()
        self.addAsyncCleanup(gw.stop)
        self.assertEqual(gw.flush(now), 1)  # the one heard two hours ago is not sent
        ev = takgate.parse(rx.recv(8192))
        self.assertEqual(ev.uid, "APRS-OK1SIM-9")
        self.assertIn("APRS-IS", ev.extra["remarks"])  # last heard over the internet
        self.assertEqual(gw.flush(now + 2), 0)  # nothing new
        gw.rf_only = True
        self.assertEqual(gw.flush(now + takgate.RESEND_SECONDS + 5), 1)  # all again; by its time on the radio
        gw._heard(tak.pli("ANDROID-1", "N0CALL", 50.0, 14.0).encode(), ("192.168.0.9", 6969))
        gw._heard(takgate.station_event(entry(), NOW), ("192.168.0.9", 6969))  # an APRS station: skipped
        self.assertEqual([e.callsign for e in heard], ["N0CALL"])

    async def test_tactical_names_and_renamed(self):
        rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        rx.bind(("127.0.0.1", 0))
        rx.settimeout(2)
        self.addCleanup(rx.close)
        now = time.time()
        names = {}
        gw = takgate.TakGateway([rx.getsockname()], False, lambda: [entry(call="N1CALL-9", last_heard=now)],
                                lambda ev, who: None, names=lambda: names)
        await gw.start()
        self.addAsyncCleanup(gw.stop)
        self.assertEqual(gw.flush(now), 1)
        self.assertEqual(takgate.parse(rx.recv(8192)).callsign, "N1CALL-9")
        names["N1CALL-9"] = "SAG1"
        self.assertEqual(gw.flush(now + 2), 0)  # not heard again: it waits for the resend…
        gw.renamed(["N1CALL-9"])
        self.assertEqual(gw.flush(now + 3), 1)  # …unless its name changed
        self.assertEqual(takgate.parse(rx.recv(8192)).callsign, "SAG1")

    async def test_listen_only_no_task_and_socket_closed_on_bind_error(self):
        gw = takgate.TakGateway([], False, lambda: [], lambda ev, who: None, send=False)
        await gw.start()
        self.assertIsNone(gw._task)
        await gw.stop()
        sock = mock.Mock()
        sock.bind.side_effect = OSError("in use")
        with mock.patch("aprs_kiss_core.takgate.socket.socket", return_value=sock):
            with self.assertRaises(OSError):
                gw._multicast_socket()
        sock.close.assert_called_once()

    async def test_notify_wakes_loop_without_waiting_resend_interval(self):
        rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        rx.bind(("127.0.0.1", 0))
        rx.settimeout(1)
        self.addCleanup(rx.close)
        now = time.time()
        stations = []
        gw = takgate.TakGateway([rx.getsockname()], False, lambda: stations, lambda ev, who: None)
        with mock.patch.object(takgate, "RESEND_SECONDS", 60.0), mock.patch.object(takgate, "BATCH_SECONDS", 0.01):
            await gw.start()
            self.addAsyncCleanup(gw.stop)
            await asyncio.sleep(0.02)
            stations.append(entry(last_heard=now, last_rf=now))
            gw.notify()
            await asyncio.sleep(0.05)
            ev = takgate.parse(rx.recv(8192))
            self.assertEqual(ev.uid, "APRS-OK1SIM-9")


if __name__ == "__main__":
    unittest.main()
