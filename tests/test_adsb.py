"""ADS-B aircraft for the map (aprs_kiss_core.adsb): the receiver's and airplanes.live's JSON, the store with its
trails and ages, the APRS stations that are the same aircraft, and the engine asking only while the map wants."""

import asyncio
import base64
import http.server
import importlib.util
import json
import pathlib
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from aprs_kiss_core import adsb  # noqa: E402
from aprs_kiss_core.config import Config  # noqa: E402

NOW = 1_800_000_000.0

LOCAL = {  # readsb / dump1090-fa aircraft.json
    "now": NOW, "messages": 1234,
    "aircraft": [
        {"hex": "4b1234", "flight": "TST123  ", "r": "HB-ABC", "t": "A320", "lat": 50.1, "lon": 14.3,
         "alt_baro": 35000, "gs": 451.2, "track": 92.4, "baro_rate": -64, "squawk": "1000", "seen_pos": 1.2,
         "seen": 0.4, "category": "A3"},
        {"hex": "49c001", "lat": 50.0, "lon": 14.5, "alt_baro": "ground", "gs": 12, "seen_pos": 3},
        {"hex": "~2a0001", "flight": "TISB1", "lat": 50.2, "lon": 14.6, "alt_baro": 3000, "seen_pos": 0},
        {"hex": "49c002", "flight": "NOPOS", "alt_baro": 9000},  # Mode S only: no position
        {"hex": "49c003", "lat": 50.3, "lon": 14.1, "alt_baro": 9000, "seen_pos": 500},  # long gone
        {"hex": "49c004", "flight": "SOS77", "lat": 50.05, "lon": 14.2, "alt_baro": 4500, "squawk": "7700",
         "emergency": "general", "seen_pos": 2},
    ],
}

ONLINE = {  # airplanes.live /v2/point
    "ac": [{"hex": "4b5678", "flight": "TST456", "r": "N0CALL", "lat": 50.2, "lon": 14.4, "alt_baro": 12000,
            "gs": 250, "true_heading": 180, "geom_rate": 1500, "squawk": "7600", "seen_pos": 0.5}],
    "msg": "No error", "now": NOW * 1000, "total": 1, "ctime": NOW * 1000, "ptime": 2,
}


class ParseTest(unittest.TestCase):
    def test_receiver_file(self):
        found = {a["hex"]: a for a in adsb.parse(LOCAL, NOW)}
        self.assertEqual(set(found), {"4b1234", "49c001", "2a0001", "49c004"})  # no position or gone: left out
        a = found["4b1234"]
        self.assertEqual((a["flight"], a["reg"], a["type"], a["alt"], a["track"]), ("TST123", "HB-ABC", "A320", 35000, 92.4))
        self.assertAlmostEqual(a["time"], NOW - 1.2)
        self.assertTrue(found["49c001"]["ground"])
        self.assertIsNone(found["49c001"]["alt"])
        self.assertEqual(found["49c004"]["emergency"], "general")

    def test_airplanes_live_answer(self):
        (a,) = adsb.parse(ONLINE, NOW)
        self.assertEqual((a["hex"], a["reg"], a["track"], a["rate"]), ("4b5678", "N0CALL", 180, 1500))
        self.assertEqual(adsb.parse({"ac": [], "msg": "No error"}, NOW), [])

    def test_bad_answers(self):
        for bad in (None, "x", {"ac": "x"}, {"msg": "rate limited"}):
            with self.subTest(bad=bad), self.assertRaises(adsb.AdsbError):
                adsb.parse(bad, NOW)
        self.assertEqual(adsb.parse({"aircraft": [None, 3, {"hex": "x", "lat": 95, "lon": 0}]}, NOW), [])
        self.assertEqual(adsb.parse([None, 3], NOW), [])  # the original dump1090 with nothing in range: []

    def test_texts_and_colours(self):
        a = next(x for x in adsb.parse(LOCAL, NOW) if x["hex"] == "4b1234")
        ground = next(x for x in adsb.parse(LOCAL, NOW) if x["hex"] == "49c001")
        sos = next(x for x in adsb.parse(LOCAL, NOW) if x["hex"] == "49c004")
        self.assertEqual(adsb.name(a), "TST123")
        self.assertEqual(adsb.name(ground), "49C001")
        self.assertEqual(adsb.tag(a), "FL350 · 451 kt")
        self.assertEqual(adsb.tag(ground), "GND")
        self.assertEqual(adsb.altitude_text({"alt": 4480}), "4 500 ft")
        self.assertEqual(adsb.tag({"alt": 3000, "rate": 1200, "speed": 140}), "3 000 ft ↑ · 140 kt")
        self.assertEqual(adsb.emergency(sos), "emergency")
        self.assertEqual(adsb.emergency(a), "")
        self.assertEqual(adsb.emergency({"squawk": "1200", "emergency": "nordo"}), "nordo")
        self.assertEqual(adsb.color(sos), adsb.EMERGENCY_COLOR)
        self.assertEqual(adsb.color(ground), adsb.GROUND_COLOR)
        self.assertNotEqual(adsb.color({"alt": 1000}), adsb.color({"alt": 30000}))


class AddressTest(unittest.TestCase):
    def test_receiver_addresses(self):
        self.assertEqual(adsb.local_urls(""), [])
        self.assertEqual(adsb.local_urls("ftp://x/y"), [])
        self.assertEqual(adsb.local_urls("piaware.local")[0], "http://piaware.local/tar1090/data/aircraft.json")
        self.assertEqual(len(adsb.local_urls("192.0.2.5:8080")), len(adsb.LOCAL_PATHS))
        self.assertTrue(all(u.startswith("http://192.0.2.5:8080/") for u in adsb.local_urls("192.0.2.5:8080")))
        self.assertEqual(adsb.local_urls("http://h/x/aircraft.json"), ["http://h/x/aircraft.json"])
        self.assertEqual(adsb.local_urls("http://h:8504/data/"), ["http://h:8504/data/aircraft.json"])
        self.assertEqual(adsb.local_urls("https://h/tar1090/")[0], "https://h/tar1090/data/aircraft.json")

    def test_online_address_and_key(self):
        with mock.patch.object(adsb, "_get", return_value=ONLINE) as get:
            adsb.fetch_online(50.0, 14.0, 1000, "ua", "k3y")
        self.assertEqual(get.call_args[0], ("https://api.airplanes.live/v2/point/50.0000/14.0000/250", "ua", "k3y"))
        self.assertEqual(adsb.online_radius_nm(100), 54)
        with mock.patch.object(adsb, "_get") as get, self.assertRaises(adsb.AdsbError):
            adsb.fetch_online(50.0, 14.0, 100, "ua", "")  # no key: not asked at all
        get.assert_not_called()

    def test_adsbexchange_address_and_headers(self):
        with mock.patch.object(adsb, "_get", return_value={"ac": []}) as get:
            adsb.fetch_adsbx(50.0, 14.0, 100, "ua", "r4pid")
        url, ua = get.call_args[0]
        self.assertEqual(url, "https://adsbexchange-com1.p.rapidapi.com/v2/lat/50.0000/lon/14.0000/dist/54/")
        self.assertEqual(get.call_args[1]["headers"],
                         {"x-rapidapi-key": "r4pid", "x-rapidapi-host": "adsbexchange-com1.p.rapidapi.com"})
        with mock.patch.object(adsb, "_get") as get, self.assertRaises(adsb.AdsbError):
            adsb.fetch_adsbx(50.0, 14.0, 100, "ua", "")
        get.assert_not_called()
        # its answer: readsb's fields, the list called "aircraft" (its docs) or "ac" (as airplanes.live)
        self.assertEqual(len(adsb.parse({"aircraft": ONLINE["ac"], "msg": "No error"}, NOW)), 1)

    def test_sources_pace_and_links(self):
        self.assertEqual(adsb.interval("local"), adsb.LOCAL_SECONDS)
        self.assertEqual(adsb.interval("airplanes_live"), adsb.ONLINE_SECONDS)
        self.assertEqual(adsb.interval("adsbexchange"), adsb.ADSBX_SECONDS)
        self.assertEqual(adsb.track_url("adsbexchange", "abc123"), "https://globe.adsbexchange.com/?icao=abc123")
        self.assertEqual(adsb.track_url("local", "abc123"), "https://globe.airplanes.live/?icao=abc123")
        self.assertEqual(set(adsb.ONLINE), set(adsb.SITES))
        self.assertNotIn("opensky", adsb.SOURCES)  # its terms want a written licence for use in an app

    def test_told_to_wait(self):
        class Busy(_Receiver):
            def do_GET(self):  # noqa: N802
                self.send_response(429)
                self.send_header("X-Rate-Limit-Retry-After-Seconds", "120")
                self.end_headers()

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Busy)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with self.assertRaises(adsb.AdsbError) as err:
                adsb._get(f"http://127.0.0.1:{server.server_address[1]}/x", "ua", headers={"x-rapidapi-key": "k"})
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual(err.exception.retry_after, 120)
        self.assertIn("2 min", str(err.exception))

    def test_key_goes_in_the_header_and_never_into_an_error(self):
        seen = {}

        class Refuse(_Receiver):
            def do_GET(self):  # noqa: N802
                seen["key"], seen["path"] = self.headers.get("X-API-Key"), self.path
                self.send_error(403)

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Refuse)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with self.assertRaises(adsb.AdsbError) as err:
                adsb._get(f"http://127.0.0.1:{server.server_address[1]}/v2/point/1/2/3", "ua", "s3cret-key")
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual(seen, {"key": "s3cret-key", "path": "/v2/point/1/2/3"})
        self.assertEqual(str(err.exception), "API key refused")
        self.assertNotIn("s3cret", str(err.exception))


class _Receiver(http.server.BaseHTTPRequestHandler):
    payload: dict = LOCAL
    path_ok = "/skyaware/data/aircraft.json"

    def do_GET(self):  # noqa: N802
        if self.path != self.path_ok:
            self.send_error(404)
            return
        body = json.dumps(self.payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass


class ReceiverServer:
    def __enter__(self):
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Receiver)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return f"127.0.0.1:{self.server.server_address[1]}"

    def __exit__(self, *_exc):
        self.server.shutdown()
        self.server.server_close()


class FetchLocalTest(unittest.TestCase):
    def test_finds_the_receivers_file(self):
        with ReceiverServer() as host:
            payload, url = adsb.fetch_local(host, "ua")
            self.assertTrue(url.endswith("/skyaware/data/aircraft.json"))
            self.assertEqual(len(payload["aircraft"]), len(LOCAL["aircraft"]))
            again, url2 = adsb.fetch_local(host, "ua", known=url)  # the one that answered: asked first
            self.assertEqual(url2, url)
            with self.assertRaises(adsb.AdsbError):
                adsb.fetch_local(f"http://{host}/nothing/aircraft.json", "ua")
        with self.assertRaises(adsb.AdsbError):
            adsb.fetch_local("", "ua")


    def test_a_receiver_behind_a_password(self):
        seen = []

        class Locked(_Receiver):
            path_ok = "/adsb/data.json"
            payload = []

            def do_GET(self):  # noqa: N802
                seen.append(self.headers.get("Authorization"))
                if self.headers.get("Authorization") != "Basic " + base64.b64encode(b"n0call:s3cret").decode():
                    self.send_response(401)
                    self.send_header("WWW-Authenticate", 'Basic realm="adsb"')
                    self.end_headers()
                    return
                super().do_GET()

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Locked)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_address[1]}/adsb/data.json"
        try:
            # http://user:password@host/…: sent as a header, never part of the address that answered (it is shown)
            self.assertEqual(adsb.fetch_local(url.replace("//", "//n0call:s3cret@"), "ua"), ([], url))
            with self.assertRaises(adsb.AdsbError) as wrong:
                adsb.fetch_local(url.replace("//", "//n0call:nope@"), "ua")
            self.assertEqual(str(wrong.exception), adsb.LOGIN_REFUSED)
            self.assertNotIn("nope", str(wrong.exception))
            with self.assertRaises(adsb.AdsbError) as none:
                adsb.fetch_local(f"127.0.0.1:{server.server_address[1]}", "ua")  # no guessing past the 401
            self.assertEqual(str(none.exception), adsb.LOGIN_NEEDED)
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual(seen[-1], None)

    def test_no_password_along_a_redirect_to_another_host(self):
        seen = {}

        class Elsewhere(_Receiver):
            def do_GET(self):  # noqa: N802
                seen["auth"] = self.headers.get("Authorization")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b"[]")

        class Moved(_Receiver):
            def do_GET(self):  # noqa: N802
                self.send_response(302)
                self.send_header("Location", f"http://localhost:{other.server_address[1]}/data.json")
                self.end_headers()

        other = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Elsewhere)
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Moved)
        for s in (other, server):
            threading.Thread(target=s.serve_forever, daemon=True).start()
        try:
            adsb.fetch_local(f"http://u:p@127.0.0.1:{server.server_address[1]}/data.json", "ua")
        finally:
            for s in (other, server):
                s.shutdown()
                s.server_close()
        self.assertEqual(seen, {"auth": None})

    def test_login_from_the_address(self):
        def sent(address):
            return base64.b64decode(adsb.login(address)["Authorization"].removeprefix("Basic ")).decode()

        self.assertEqual(sent("https://n0call:p%40s%2Fs@h/x.json"), "n0call:p@s/s")
        self.assertEqual(sent("https://n0call:p@ss@h/x.json"), "n0call:p@ss")  # a bare @ works too
        self.assertEqual(sent("n0call:pw@h:1090"), "n0call:pw")  # no http://
        self.assertEqual(adsb.login("h:1090"), {})
        self.assertEqual(adsb.local_urls("https://u:p@h:8443/x.json"), ["https://h:8443/x.json"])

    def test_an_address_that_cannot_be_read(self):
        # a bare / or # ends the host early: said so, without the password and without stopping the polling
        for address in ("http://n0call:s3/cret@h/x.json", "http://n0call:s3#cret@h/x.json", "http://[h/x.json"):
            with self.subTest(address), self.assertRaises(adsb.AdsbError) as err:
                adsb.fetch_local(address, "ua")
            self.assertEqual(str(err.exception), adsb.BAD_ADDRESS)

    def test_the_original_dump1090(self):
        # antirez's dump1090 (EmComm Tools: --net-http-port 1090): /data.json, a bare list in its own fields
        old = [{"hex": "49b2c3", "flight": "TST123  ", "lat": 50.1, "lon": 14.3, "altitude": 34000, "track": 245,
                "speed": 394},
               {"hex": "49b2c4", "flight": "", "lat": 50.2, "lon": 14.4, "altitude": 0, "track": 16, "speed": 93},
               {"hex": "49b2c5", "flight": "", "lat": 0, "lon": 0, "altitude": 0, "track": 0, "speed": 0}]
        with mock.patch.object(_Receiver, "payload", old), mock.patch.object(_Receiver, "path_ok", "/data.json"), \
                ReceiverServer() as host:
            payload, url = adsb.fetch_local(host, "ua")
        self.assertTrue(url.endswith(":%s/data.json" % host.split(":")[1]))
        found = adsb.parse(payload, NOW)
        self.assertEqual(len(found), 2)  # no position (0, 0): left out
        first, second = found
        self.assertEqual((first["flight"], first["alt"], first["speed"], first["track"]), ("TST123", 34000, 394, 245))
        self.assertEqual((first["squawk"], first["time"], first["ground"]), ("", NOW, False))
        self.assertIsNone(second["alt"])  # 0: its altitude not heard yet, not "on the ground"
        self.assertEqual(adsb.name(second), "49B2C4")


class StoreTest(unittest.TestCase):
    def test_trail_age_and_drop(self):
        store = adsb.Aircraft()
        for i in range(5):
            store.update([{"hex": "a1", "lat": 50 + i / 100, "lon": 14.0, "time": NOW + i * 10}], NOW + i * 10)
        self.assertEqual(len(store.aircraft["a1"]["trail"]), 5)
        store.update([{"hex": "a1", "lat": 49.0, "lon": 14.0, "time": NOW}], NOW + 41)  # an older answer: ignored
        self.assertAlmostEqual(store.aircraft["a1"]["lat"], 50.04)
        for i in range(5, 50):  # flying on for 7 more minutes
            store.update([{"hex": "a1", "lat": 50 + i / 100, "lon": 14.0, "time": NOW + i * 10}], NOW + i * 10)
        trail = store.aircraft["a1"]["trail"]
        self.assertEqual(NOW + 490 - trail[0][0], adsb.TRAIL_SECONDS)  # the trail only goes back TRAIL_SECONDS
        store.expire(NOW + 490 + adsb.FADE_SECONDS)
        self.assertIn("a1", store.aircraft)
        store.expire(NOW + 490 + adsb.DROP_SECONDS + 1)
        self.assertEqual(store.aircraft, {})

    def test_wanted_runs_out(self):
        store = adsb.Aircraft()
        self.assertFalse(store.wanted())
        store.want(50.0, 14.0)
        self.assertTrue(store.wanted())
        with mock.patch.object(adsb.time, "monotonic", return_value=time.monotonic() + adsb.IDLE_SECONDS + 1):
            self.assertFalse(store.wanted())


def station(call, lat=50.0, lon=14.0, table="/", symbol="-", heard=NOW):
    return {"call": call, "latitude": lat, "longitude": lon, "symbol_table": table, "symbol": symbol,
            "last_heard": heard}


class AprsMatchTest(unittest.TestCase):
    AC = {"hex": "4b1234", "flight": "TST123", "reg": "N0CALL", "lat": 50.0, "lon": 14.0}

    def match(self, *entries, ac=None):
        return adsb.aprs_match(ac or self.AC, adsb.aprs_index(entries, NOW))

    def test_ogn_flarm_callsign_with_its_address(self):
        self.assertEqual(self.match(station("FLR4B1234", lat=10, lon=10)), "FLR4B1234")
        self.assertEqual(self.match(station("ICA4B1234")), "ICA4B1234")
        self.assertIsNone(self.match(station("FLR4B9999")))

    def test_flight_or_registration_flying_or_near(self):
        self.assertEqual(self.match(station("N0CALL-11", lat=10, lon=10)), "N0CALL-11")  # SSID -11, far: it flies
        self.assertEqual(self.match(station("N0CALL-9", lat=10, lon=10, symbol="'")), "N0CALL-9")  # a plane symbol
        self.assertEqual(self.match(station("TST123", lat=50.05, lon=14.0)), "TST123")  # near it
        self.assertIsNone(self.match(station("N0CALL", lat=40.0, lon=-80.0)))  # a ham's home far away: not a plane

    def test_old_or_unplaced_stations_do_not_match(self):
        self.assertIsNone(self.match(station("FLR4B1234", heard=NOW - adsb.MATCH_MINUTES * 60 - 1)))
        self.assertIsNone(self.match({**station("FLR4B1234"), "latitude": None}))


class TagTest(unittest.TestCase):
    def test_chosen_fields(self):
        ac = {"hex": "49c010", "flight": "TST123", "reg": "OK-TST", "type": "A320", "model_name": "", "alt": 34000,
              "ground": False, "rate": 0, "speed": 450.4, "track": 5.2, "squawk": "1000", "emergency": "",
              "time": NOW - 25}
        self.assertEqual(adsb.tag(ac), "FL340 · 450 kt")  # the default: altitude and speed, as before
        everything = adsb.tag_fields(",".join(adsb.TAG_FIELDS))
        self.assertEqual(adsb.tag(ac, everything, NOW), "FL340 · 450 kt · 005° · OK-TST · A320 · 1000 · 20 s")
        self.assertEqual(adsb.tag(ac, set(), NOW), "")
        self.assertEqual(adsb.tag({**ac, "flight": ""}, {"reg"}), "")  # the registration is already the name
        self.assertEqual(adsb.tag({**ac, "type": "", "model_name": "TC-1"}, {"type"}), "TC-1")  # FAA's model
        self.assertEqual(adsb.tag({**ac, "time": NOW - 5}, {"age"}, NOW), "")  # just heard: nothing
        self.assertEqual(adsb.tag({**ac, "time": NOW - 200}, {"age"}, NOW), "3 min")
        self.assertEqual(adsb.tag({**ac, "squawk": "7700"}, {"squawk"}), "")  # an emergency leads the line anyway
        self.assertEqual(adsb.tag_joined({"age", "altitude", "nonsense"}), "altitude,age")
        conf = Config.from_dict({**Config().to_dict(), "adsb_tag_fields": "speed, bogus ,altitude"}).validate()
        self.assertEqual(conf.adsb_tag_fields, "altitude,speed")
        self.assertEqual(Config().adsb_tag_fields, "altitude,speed")


class ColourTest(unittest.TestCase):
    def test_altitude_scale_and_legend(self):
        low, high = adsb.altitude_color(0), adsb.altitude_color(40000)
        self.assertNotEqual(low, high)
        self.assertEqual(adsb.altitude_color(1010), adsb.altitude_color(1000))  # 250 ft steps: fewer redraws
        self.assertEqual(adsb.altitude_color(None), adsb.GROUND_COLOR)
        self.assertEqual(adsb.altitude_color(3000, ground=True), adsb.GROUND_COLOR)
        self.assertNotIn(adsb.EMERGENCY_COLOR, {adsb.altitude_color(a) for a in range(0, 60001, 250)})  # red: alarms
        stops = adsb.legend_stops()
        self.assertEqual((stops[0][0], stops[-1][0]), (0.0, 1.0))
        self.assertEqual([p for p, _c in stops], sorted(p for p, _c in stops))
        self.assertEqual([adsb.legend_label(a) for a in (0, 2000, 50000)], ["0", "2k", "50k+"])

    def test_trail_remembers_altitude(self):
        store = adsb.Aircraft()
        store.update([{"hex": "a1", "lat": 50.0, "lon": 14.0, "alt": 1000, "time": NOW}], NOW)
        store.update([{"hex": "a1", "lat": 50.1, "lon": 14.0, "alt": 9000, "time": NOW + 5}], NOW + 5)
        self.assertEqual([p[3] for p in store.aircraft["a1"]["trail"]], [1000, 9000])


class KindTest(unittest.TestCase):
    def test_picture_from_category_then_type(self):
        self.assertEqual(adsb.kind({"category": "A7", "type": ""}), "helicopter")
        self.assertEqual(adsb.kind({"category": "B1"}), "glider")
        self.assertEqual(adsb.kind({"category": "B2"}), "balloon")
        self.assertEqual(adsb.kind({"category": "", "type": "BALL"}), "balloon")
        self.assertEqual(adsb.kind({"category": "", "type": "GLID"}), "glider")
        self.assertEqual(adsb.kind({"category": "A3", "type": "B738"}), "plane")
        self.assertEqual(adsb.kind({}), "plane")  # the original dump1090 sends neither
        # the category from a receiver's aircraft.json reaches it
        found = adsb.parse({"aircraft": [{"hex": "49b2c6", "lat": 50.0, "lon": 14.0, "category": "a7"}]}, NOW)
        self.assertEqual(adsb.kind(found[0]), "helicopter")


class ConfigTest(unittest.TestCase):
    def test_trails_can_be_turned_off_and_stay_off(self):
        self.assertTrue(Config().map_adsb_trails)  # on unless the map menu's "Aircraft trails" turns them off
        conf = Config.from_dict({**Config().to_dict(), "map_adsb_trails": False, "adsb_source": "local"}).validate()
        self.assertFalse(Config.from_dict(conf.to_dict()).map_adsb_trails)
        self.assertEqual(Config.from_dict({**Config().to_dict(), "adsb_source": "opensky"}).validate().adsb_source,
                         "off")  # a source this version doesn't offer


class MonitorTest(unittest.TestCase):
    def test_monitor_line(self):
        ac = {"hex": "49b2c1", "flight": "TST101", "reg": "OK-ABC", "type": "A320", "model": "", "lat": 50.1,
              "lon": 14.3, "alt": 35000, "ground": False, "speed": 450.4, "track": 270, "rate": 0, "squawk": "7700",
              "emergency": "", "time": 0}
        line = adsb.monitor_line(ac)
        self.assertTrue(line.startswith("[ADS-B] 49B2C1 TST101 · OK-ABC · A320 · FL350 · 450 kt · 270°"))
        self.assertIn("50.10000,14.30000 · 7700 · ⚠ EMERGENCY", line)
        bare = adsb.monitor_line({**ac, "flight": "", "reg": "", "type": "", "squawk": "", "alt": None, "speed": None,
                                  "track": None})
        self.assertEqual(bare, "[ADS-B] 49B2C1 50.10000,14.30000")

    def test_merged_by_the_clock(self):
        now = time.mktime((2026, 12, 20, 0, 5, 0, 0, 0, -1))  # just after midnight
        frames = ["23:59:50 << N0CALL>APRS: a", "00:01:00 << N1CALL>APRS: b", "00:04:00 << N2CALL>APRS: c"]
        air = ["23:59:59 << [ADS-B] 49B2C1 x", "00:01:00 << [ADS-B] 49B2C2 y", "00:04:30 << [ADS-B] 49B2C3 z"]
        self.assertEqual(adsb.merge_monitor(frames, air, now), [frames[0], air[0], frames[1], air[1], frames[2], air[2]])
        self.assertEqual(adsb.merge_monitor(frames, [], now), frames)
        self.assertTrue(adsb.is_adsb(air[0]))
        self.assertFalse(adsb.is_adsb(frames[0]))

    def test_engine_writes_a_line_now_and_then(self):
        from aprs_kiss_core.engine import Engine  # noqa: PLC0415

        with tempfile.TemporaryDirectory() as tmp:
            conf = Config(callsign="N0CALL", tnc_enabled=False, aprsis_enabled=False, adsb_source="local").validate()
            engine = Engine(conf, pathlib.Path(tmp))
            events = []
            engine.add_listener(lambda kind, data: events.append(kind))
            base = {"hex": "49b2c1", "flight": "TST101", "reg": "", "type": "", "model": "", "lat": 50.1, "lon": 14.3,
                    "alt": 3000, "ground": False, "speed": 100, "track": 90, "rate": 0, "squawk": "", "emergency": ""}
            for t in (1000.0, 1010.0, 1020.0, 1031.0):
                found = [{**base, "time": t}]
                engine.adsb.update(found, t)
                engine._adsb_monitor(found)
            self.assertEqual(len(engine.monitor_adsb), 2)  # first heard, then 30 s later
            self.assertEqual(events.count("adsb_line"), 2)
            self.assertNotIn("monitor", events)  # not a frame: no radio activity, nothing in the frame lists
            self.assertEqual(len(engine.monitor), 0)
            found = [{**base, "time": 1036.0, "squawk": "7700"}]  # an emergency: every 5 s
            engine.adsb.update(found, 1036.0)
            engine._adsb_monitor(found)
            self.assertEqual(len(engine.monitor_adsb), 3)
            self.assertIn("EMERGENCY", engine.monitor_adsb[-1])


class EngineAdsbTest(unittest.IsolatedAsyncioTestCase):
    async def test_asks_only_while_wanted_and_keeps_aircraft_apart(self):
        from aprs_kiss_core.engine import Engine  # noqa: PLC0415

        with tempfile.TemporaryDirectory() as tmp, ReceiverServer() as host:
            conf = Config(callsign="N0CALL", tnc_enabled=False, aprsis_enabled=False, adsb_source="local",
                          adsb_receiver=host).validate()
            engine = Engine(conf, pathlib.Path(tmp))
            events = []
            engine.add_listener(lambda kind, _data: events.append(kind))
            await engine.start()
            try:
                self.assertIsNone(engine._adsb_task)  # nobody looked at the map: nothing asked
                self.assertFalse(engine.status()["adsb"]["connected"])
                engine.adsb_check()  # Settings on screen asks too (around where we are)
                for _ in range(100):
                    if engine.adsb.aircraft:
                        break
                    await asyncio.sleep(0.05)
                self.assertIn("4b1234", engine.adsb.aircraft)
                st = engine.status()["adsb"]  # shown in Settings like the TNC's state
                self.assertTrue(st["connected"])
                self.assertEqual((st["source"], st["error"], st["aircraft"]), ("local", "", len(engine.adsb.aircraft)))
                self.assertIn(host.split(":")[0], st["where"])
                self.assertIn("adsb", events)
                self.assertEqual(engine.station.heard, {})  # never among the APRS stations
                engine.config.adsb_source = "off"
                engine.adsb_want(50.0, 14.0)  # off: asking stops, the aircraft go
                await asyncio.wait_for(engine._adsb_task, 10)
                self.assertEqual(engine.adsb.aircraft, {})
                self.assertIsNone(engine.status()["adsb"])  # off: no state shown
            finally:
                await engine.stop()


    async def test_says_connecting_then_how_it_ended(self):
        from aprs_kiss_core.engine import Engine  # noqa: PLC0415

        go, answer = threading.Event(), []

        def fetch(address, *_args):
            go.wait(10)
            go.clear()
            if isinstance(answer[0], Exception):
                raise answer[0]
            return answer[0], f"http://{address}/data.json"

        async def until(check):
            for _ in range(200):
                if check(engine.adsb_status()):
                    return engine.adsb_status()
                await asyncio.sleep(0.01)
            self.fail(engine.adsb_status())

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(adsb, "fetch_local", side_effect=fetch), \
                mock.patch.object(adsb, "LOCAL_SECONDS", 0.2):
            conf = Config(callsign="N0CALL", tnc_enabled=False, aprsis_enabled=False, adsb_source="local",
                          adsb_receiver="one").validate()
            engine = Engine(conf, pathlib.Path(tmp))
            shown = []
            engine.add_listener(lambda kind, _d: shown.append(engine.adsb_status()) if kind == "adsb" else None)
            await engine.start()
            try:
                answer[:] = [adsb.AdsbError("refused")]
                engine.adsb_check()
                st = await until(lambda _st: engine.adsb.trying)
                self.assertEqual((st["connecting"], st["error"], st["retry_in"]), (True, "", None))
                go.set()
                st = await until(lambda st: st["error"])
                self.assertEqual((st["connecting"], st["connected"], st["retry_in"]), (False, False, 0))
                st = await until(lambda st: st["connecting"])  # the next try: said again
                self.assertIsNone(st["retry_in"])
                answer[:] = [LOCAL]
                go.set()
                st = await until(lambda st: st["connected"])
                self.assertEqual((st["connecting"], st["error"], st["retry_in"]), (False, "", None))
                self.assertEqual([(s["connecting"], s["connected"]) for s in shown[:4]],
                                 [(True, False), (False, False), (True, False), (False, True)])
                await until(lambda _st: engine.adsb.trying)  # asked again while connected: stays connected
                self.assertTrue(engine.adsb_status()["connected"])
                go.set()
                same = Config(**{**conf.to_dict(), "comment": "x"}).validate()
                await engine.reconfigure(same)
                self.assertTrue(engine.adsb_status()["connected"])  # something else saved: nothing lost
                other = Config(**{**conf.to_dict(), "adsb_receiver": "two"}).validate()
                await engine.reconfigure(other)
                st = engine.adsb_status()  # another address: not the old one's answer
                self.assertEqual((st["connected"], st["connecting"], st["aircraft"], st["where"]), (False, True, 0, ""))
            finally:
                go.set()
                await engine.stop()

    @unittest.skipIf(importlib.util.find_spec("flet") is None, "flet is not installed")
    def test_state_in_words(self):
        from aprs_kiss_app.i18n import Translator  # noqa: PLC0415
        from aprs_kiss_app.views.aircraft import adsb_waiting  # noqa: PLC0415

        t = Translator("en")
        self.assertEqual(adsb_waiting(t, {"connecting": True, "error": "old", "retry_in": None}), "connecting…")
        self.assertEqual(adsb_waiting(t, {"connecting": False, "error": "refused", "retry_in": 16}),
                         "not connected – refused · again in 16 s")

    @unittest.skipIf(importlib.util.find_spec("flet") is None, "flet is not installed")
    def test_a_tapped_helicopter_is_drawn_as_one(self):
        import flet as ft  # noqa: PLC0415
        from aprs_kiss_app.i18n import Translator  # noqa: PLC0415
        from aprs_kiss_app.views.map import MapView  # noqa: PLC0415

        def title_picture(category: str):
            ac = {"hex": "a00001", "reg": "", "type": "", "flight": "TST101", "category": category,
                  "lat": 50.0, "lon": 14.0, "time": 0.0}
            view = mock.Mock(t=Translator("en"))
            view.engine.adsb.aircraft = {"a00001": ac}
            view.engine.my_position.return_value = None
            view.engine.config.adsb_source = "local"
            MapView._aircraft_tapped(view, "a00001")
            return view.app.show_dialog.call_args[0][0].title.controls[0]

        self.assertEqual(title_picture("A7").src, "aircraft_helicopter.svg")
        self.assertEqual(title_picture("B1").src, "aircraft_glider.svg")
        self.assertEqual(title_picture("A3").icon, ft.Icons.FLIGHT)

    async def test_adsbexchange_and_waiting_when_told(self):
        from aprs_kiss_core.engine import Engine  # noqa: PLC0415

        calls = []

        def busy(*args):
            calls.append(args)
            raise adsb.AdsbError("too many requests or credits used up: again in 2 min", retry_after=120)

        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(adsb, "fetch_adsbx", side_effect=busy), mock.patch.object(adsb, "ADSBX_SECONDS", 0.05):
            conf = Config(callsign="N0CALL", tnc_enabled=False, aprsis_enabled=False, adsb_source="adsbexchange",
                          adsb_adsbx_key="k3y").validate()
            engine = Engine(conf, pathlib.Path(tmp))
            await engine.start()
            try:
                engine.adsb_want(50.0, 14.0)
                await asyncio.sleep(0.6)
                self.assertEqual(len(calls), 1)  # told to wait two minutes: not asked again meanwhile
                self.assertEqual(calls[0][:2], (50.0, 14.0))
                self.assertEqual(calls[0][-1], "k3y")
                self.assertIn("2 min", engine.adsb.error)
                st = engine.adsb_status()
                self.assertFalse(st["connected"])
                self.assertIn("2 min", st["error"])
                self.assertGreater(st["retry_in"], 100)  # as told, not our own pause
                self.assertEqual(st["where"], "ADS-B Exchange")
            finally:
                await engine.stop()

        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(adsb, "fetch_adsbx", return_value=ONLINE):
            conf = Config(callsign="N0CALL", tnc_enabled=False, aprsis_enabled=False, adsb_source="adsbexchange",
                          adsb_adsbx_key="k3y").validate()
            engine = Engine(conf, pathlib.Path(tmp))
            await engine.start()
            try:
                engine.adsb_want(50.0, 14.0)
                for _ in range(100):
                    if engine.adsb.aircraft:
                        break
                    await asyncio.sleep(0.05)
                self.assertIn("4b5678", engine.adsb.aircraft)
                self.assertEqual(engine.station.heard, {})
            finally:
                await engine.stop()


if __name__ == "__main__":
    unittest.main()
