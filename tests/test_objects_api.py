"""The objects' REST API over real HTTP: the key, making, changing, switching, deleting, errors."""

import asyncio
import json
import pathlib
import tempfile
import unittest

from aprs_kiss_core.config import Config
from aprs_kiss_core.engine import Engine
from aprs_kiss_core.objects_api import ObjectsApi, parse_time

KEY = "secret-key"


class ApiTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.engine = Engine(Config(callsign="OK1SIM-7", latitude=49.7, longitude=13.4).validate(),
                             pathlib.Path(tmp.name))
        self.sent = []

        async def keep(raw):
            self.sent.append(raw)
        self.engine.station._send_frame = keep
        self.engine.station.tx_enabled = True
        from unittest import mock
        for name, value in (("MIN_TX_GAP", 0), ("MAX_TX_PER_10_MIN", 100)):
            patch = mock.patch(f"aprs_kiss_core.station.{name}", value)
            patch.start()
            self.addCleanup(patch.stop)
        self.api = ObjectsApi(self.engine, KEY, port=0)
        await self.api.start()
        self.addAsyncCleanup(self.api.stop)

    async def call(self, method, path, body=None, key=KEY):
        r, w = await asyncio.open_connection("127.0.0.1", self.api.port)
        data = b"" if body is None else json.dumps(body).encode()
        head = [f"{method} /api/v1{path} HTTP/1.1", "Host: x", f"Content-Length: {len(data)}"]
        if key:
            head.append(f"Authorization: Bearer {key}")
        w.write(("\r\n".join(head) + "\r\n\r\n").encode() + data)
        await w.drain()
        raw = await r.read()
        w.close()
        head, _, body = raw.partition(b"\r\n\r\n")
        status = int(head.split(b" ")[1])
        return status, json.loads(body) if body else None

    def last_info(self):
        from aprs_kiss_core.ax25 import Frame
        return Frame.decode(self.sent[-1]).info.decode()

    async def test_key_needed(self):
        status, body = await self.call("GET", "/objects", key="wrong")
        self.assertEqual(status, 401)
        status, spec = await self.call("GET", "/openapi.json", key=None)  # the description is open
        self.assertEqual((status, spec["openapi"]), (200, "3.1.0"))

    async def test_status_counters(self):
        stats = self.engine.station.stats
        stats.update(received=7, duplicates=3, decode_errors=1, digipeated_own=2, sent=4)
        self.engine.digipeated = 5
        self.engine.igate_stats["rf_to_is"] = 6
        status, body = await self.call("GET", "/status")
        self.assertEqual(status, 200)
        self.assertFalse(body["tnc_connected"])
        self.assertFalse(body["aprsis_connected"])
        self.assertIsNone(body["tnc_connected_for"])
        self.assertIsNone(body["tnc_last_frame"])
        import time
        self.engine.connection.last_frame_at = time.time() - 30
        _, body2 = await self.call("GET", "/status")
        self.assertAlmostEqual(body2["tnc_last_frame"], 30, delta=2)
        self.assertGreaterEqual(body["uptime"], 0)
        c = body["counters"]
        self.assertEqual((c["heard"], c["decoded"], c["duplicates"], c["decode_errors"], c["own_repeated"]),
                         (13, 7, 3, 1, 2))
        self.assertEqual((c["digipeated"], c["sent"], c["rf_to_is"], c["is_to_rf"], c["stations"]), (5, 4, 6, 0, 0))

    async def test_emergencies(self):
        import time
        entry = {"call": "N0CALL-9", "mic_e": "000", "last_heard": time.time(), "latitude": 49.6, "longitude": 13.1}
        self.engine.emergencies.heard(entry, time.time() - 60)
        _, body = await self.call("GET", "/status")
        self.assertEqual(len(body["emergencies"]), 1)
        e = body["emergencies"][0]
        self.assertEqual((e["call"], e["acknowledged"], e["latitude"]), ("N0CALL-9", False, 49.6))
        self.assertAlmostEqual(e["since"], 60, delta=2)
        status, body = await self.call("POST", "/emergencies/ack", {"call": "N0CALL-9"})
        self.assertEqual((status, body), (200, {"acknowledged": 1}))
        _, body = await self.call("GET", "/status")
        self.assertTrue(body["emergencies"][0]["acknowledged"])
        status, _ = await self.call("GET", "/emergencies/ack")
        self.assertEqual(status, 405)

    async def test_life_of_an_object(self):
        status, body = await self.call("PUT", "/objects/OK0XYZ", {
            "lat": 49.75, "lon": 13.37, "comment": "Plzen", "frequency_mhz": 145.6, "tone_hz": 88.5,
            "offset_khz": -600, "via": "radio"})
        self.assertEqual(status, 201)
        self.assertEqual(body["state"], "on")
        self.assertTrue(self.last_info().startswith(";OK0XYZ   *"))
        self.assertIn("145.600MHz T088 -060 Plzen", self.last_info())
        status, body = await self.call("PATCH", "/objects/OK0XYZ", {"comment": "Krkavec"})
        self.assertEqual((status, body["comment"], body["frequency_mhz"]), (200, "Krkavec", 145.6))
        status, body = await self.call("PATCH", "/objects/OK0XYZ", {"enabled": False})
        self.assertEqual((body["enabled"], body["state"]), (False, "off"))
        self.assertTrue(self.last_info().startswith(";OK0XYZ   _"))
        status, body = await self.call("GET", "/objects")
        self.assertEqual([o["name"] for o in body], ["OK0XYZ"])
        status, _ = await self.call("DELETE", "/objects/OK0XYZ")
        self.assertEqual(status, 204)
        status, _ = await self.call("GET", "/objects/OK0XYZ")
        self.assertEqual(status, 404)

    async def test_dates_and_rename(self):
        status, body = await self.call("PUT", "/objects/FIELD%20DAY", {
            "lat": 49.7, "lon": 13.4, "symbol": "/E", "via": "radio", "start": "2099-05-10", "until": "2099-05-12"})
        self.assertEqual((status, body["state"]), (201, "waiting"))
        self.assertEqual(self.sent, [])  # nothing on the air before its start
        self.assertTrue(body["start"].startswith("2099-05-10T00:00:00"))
        self.assertTrue(body["until"].startswith("2099-05-13T00:00:00"))  # to the end of the 12th
        status, body = await self.call("PATCH", "/objects/FIELD%20DAY", {"name": "FD2099"})
        self.assertEqual((status, body["name"]), (200, "FD2099"))
        status, body = await self.call("GET", "/objects")
        self.assertEqual([o["name"] for o in body], ["FD2099"])

    async def test_errors(self):
        status, body = await self.call("PUT", "/objects/X", {"lat": 49.7})
        self.assertEqual(status, 400)
        status, body = await self.call("PUT", "/objects/X", {"lat": 49.7, "lon": 13.4, "colour": "red"})
        self.assertIn("colour", body["error"])
        status, body = await self.call("PUT", "/objects/X", {"lat": 49.7, "lon": 13.4, "every_minutes": 5})
        self.assertEqual(status, 400)  # 5 minutes only over the internet
        status, _ = await self.call("PATCH", "/objects/NONE", {"comment": "x"})
        self.assertEqual(status, 404)
        self.engine.station.tx_enabled = False
        status, body = await self.call("PUT", "/objects/X", {"lat": 49.7, "lon": 13.4, "via": "radio"})
        self.assertEqual(status, 503)
        self.assertEqual(self.engine.objects.items, [])

    def test_times(self):
        import datetime as dt
        self.assertEqual(parse_time("2027-05-10T18:00:00Z"),
                         dt.datetime(2027, 5, 10, 18, tzinfo=dt.timezone.utc).timestamp())
        self.assertIsNone(parse_time(None))
        self.assertEqual(parse_time(1800000000), 1800000000.0)
        from aprs_kiss_core.objects_api import ApiError
        with self.assertRaises(ApiError):
            parse_time(float("nan"))
        with self.assertRaises(ApiError):
            parse_time("9999-12-31", end=True)

    async def test_bad_content_length_and_non_finite_json(self):
        for hdr in ("abc", "-5"):
            r, w = await asyncio.open_connection("127.0.0.1", self.api.port)
            w.write(f"PUT /api/v1/objects/X HTTP/1.1\r\nHost: x\r\nContent-Length: {hdr}\r\n"
                    f"Authorization: Bearer {KEY}\r\n\r\n".encode())
            await w.drain()
            raw = await r.read()
            w.close()
            self.assertEqual(int(raw.split(b" ")[1]), 400)
        status, _ = await self.call("PUT", "/objects/X", {"lat": float("nan"), "lon": 13.4})
        self.assertEqual(status, 400)
        status, _ = await self.call("PUT", "/objects/X", {"lat": 49.7, "lon": 13.4, "frequency_mhz": float("inf")})
        self.assertEqual(status, 400)

    async def test_stations_network_and_packets(self):
        import time
        now = time.time()
        heard = self.engine.station.heard
        heard["N1CALL"] = {"call": "N1CALL", "path": ["WIDE1-1"], "last_rf": now - 5, "last_heard": now - 5,
                           "count": 3, "symbol_table": "/", "symbol": ">", "comment": "car"}
        heard["N2CALL"] = {"call": "N2CALL", "path": ["DIGI2*", "DIGI1*"], "last_rf": now - 9, "last_heard": now - 9,
                           "count": 1}
        heard["N3CALL"] = {"call": "N3CALL", "path": ["TCPIP*", "qAC", "T2TEST"], "last_is": now - 9,
                           "last_heard": now - 9, "count": 1}
        status, body = await self.call("GET", "/stations")
        self.assertEqual(status, 200)
        rows = {r["call"]: r for r in body}
        self.assertEqual((rows["N1CALL"]["category"], rows["N1CALL"]["symbol"], rows["N1CALL"]["packets"]),
                         ("direct", "/>", 3))
        self.assertEqual((rows["N2CALL"]["category"], rows["N2CALL"]["reply_path"]), ("digi", "DIGI1,DIGI2"))
        self.assertEqual(rows["N3CALL"]["category"], "internet")
        status, body = await self.call("GET", "/network?seconds=600")
        self.assertEqual((body["total"], body["rf_only"], body["digipeaters"][0]["stations"]), (3, 2, 1))
        status, _ = await self.call("GET", "/network?seconds=abc")
        self.assertEqual(status, 400)

        self.engine.packet_log.add(b"\x01\x02")
        self.engine.packet_log.add(b"\x03", out=True)
        status, body = await self.call("GET", "/packets")
        self.assertEqual((body["next"], [p["seq"] for p in body["packets"]]), (2, [1, 2]))
        self.assertEqual((body["packets"][1]["out"], body["packets"][1]["hex"]), (True, "03"))
        status, body = await self.call("GET", "/packets?after=2&wait=0.3")  # nothing new: waits, then empty
        self.assertEqual((status, body["packets"], body["next"]), (200, [], 2))

    async def test_send(self):
        status, body = await self.call("POST", "/send", {"to": "N1CALL", "text": "?APRSP"})
        self.assertEqual(status, 403)  # not allowed in Settings
        self.engine.config.api_send = True
        status, body = await self.call("POST", "/send", {"to": "n1call", "text": "?APRSP", "via": "radio",
                                                        "path": "DIGI1,DIGI2", "ack": False})
        self.assertEqual((status, body["to"], body["path"]), (200, "N1CALL", "DIGI1,DIGI2"))
        from aprs_kiss_core.ax25 import Frame
        frame = Frame.decode(self.sent[-1])
        self.assertEqual([str(d) for d in frame.path], ["DIGI1", "DIGI2"])
        self.assertEqual(frame.info.decode(), ":N1CALL   :?APRSP")
        for bad in ({"to": "N1CALL"}, {"to": "N1CALL", "text": "x", "via": "air"},
                    {"to": "N1CALL", "text": "x", "path": "A,B", "via": "internet"},
                    {"to": "N1CALL", "text": "x", "path": ["D"] * 9}, {"to": "N1CALL", "text": "x", "extra": 1}):
            status, _ = await self.call("POST", "/send", bad)
            self.assertEqual(status, 400, bad)
        status, _ = await self.call("GET", "/send")
        self.assertEqual(status, 405)
        from unittest import mock
        with mock.patch("aprs_kiss_core.objects_api.SEND_LIMIT", (1, 600.0)):
            status, _ = await self.call("POST", "/send", {"to": "N1CALL", "text": "hi", "via": "radio", "ack": False})
            self.assertEqual(status, 429)


if __name__ == "__main__":
    unittest.main()
