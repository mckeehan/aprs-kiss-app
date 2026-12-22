"""The top bar's Connections: the switches for APRS-IS, GPS and TNC, and the way to their settings."""

import asyncio
import importlib.util
import pathlib
import tempfile
import types
import unittest
from unittest import mock

from aprs_kiss_core import profiles
from aprs_kiss_core.config import Config
from aprs_kiss_core.engine import Engine

FLET = importlib.util.find_spec("flet") is not None


class GpsOffTest(unittest.TestCase):
    """A phone with no position typed in uses its GPS again after a start – unless it was switched off."""

    def start(self, **settings):
        conf = Config(callsign="N0CALL", gps_type="phone", **settings).validate()
        return Config.from_dict(profiles.fix_sources(conf.to_dict(), mobile=True)).validate()

    def test_kept_off(self):
        self.assertEqual(self.start(gps_off=True).gps_source, "manual")
        self.assertEqual(self.start().gps_source, "phone")

    def test_a_gps_chosen_since_ends_it(self):
        self.assertFalse(Config(callsign="N0CALL", gps_source="phone", gps_off=True).validate().gps_off)


class SwitchLinkTest(unittest.IsolatedAsyncioTestCase):
    """One link switched: the others keep running, the same connections as before (local servers only)."""

    async def asyncSetUp(self):
        self.came = {"tnc": 0, "is": 0, "gps": 0}

        async def serve(kind):
            async def client(reader, writer):
                self.came[kind] += 1
                if kind == "is":
                    await reader.readline()
                    writer.write(b"# logresp N0CALL verified, server T2TEST\r\n")
                while await reader.read(1024):
                    pass
                writer.close()
            server = await asyncio.start_server(client, "127.0.0.1", 0)
            self.addCleanup(server.close)
            return server.sockets[0].getsockname()[1]

        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.conf = {"callsign": "N0CALL", "latitude": 50.0, "longitude": 14.0, "licence_confirmed": True,
                     "host": "127.0.0.1", "port": await serve("tnc"), "aprsis_enabled": True,
                     "aprsis_host": "127.0.0.1", "aprsis_port": await serve("is"),
                     "gps_source": "gpsd", "gps_type": "gpsd", "gpsd_host": "127.0.0.1", "gpsd_port": await serve("gps")}
        self.engine = Engine(Config(**self.conf).validate(), pathlib.Path(self.tmp.name))
        await self.engine.start()
        self.addAsyncCleanup(self.engine.stop)
        await self.until(lambda: self.up() == (True, True, True))
        self.session = types.SimpleNamespace(close=lambda: None)
        self.engine.sessions["N1CALL"] = self.session

    def up(self):
        e = self.engine
        return e.connection.connected, bool(e.aprsis and e.aprsis.verified), bool(e.gps) and self.came["gps"] > 0

    async def until(self, done):
        for _ in range(200):
            if done():
                return
            await asyncio.sleep(0.01)
        self.fail(f"timed out: {self.up()} {self.came}")

    async def switch(self, link, **changes):
        self.conf.update(changes)
        await self.engine.switch_link(Config(**self.conf).validate(), link)

    async def test_aprsis_alone(self):
        await self.switch("is", aprsis_enabled=False)
        self.assertEqual(self.up(), (True, False, True))
        self.assertIsNone(self.engine.station.send_is)  # nothing goes to a closed connection
        await self.switch("is", aprsis_enabled=True)
        await self.until(lambda: self.up() == (True, True, True))
        self.assertEqual(self.came, {"tnc": 1, "is": 2, "gps": 1})
        self.assertIn("N1CALL", self.engine.sessions)  # the packet link stays open

    async def test_gps_alone(self):
        await self.switch("gps", gps_source="manual")
        self.assertEqual(self.up(), (True, True, False))
        await self.switch("gps", gps_source="gpsd")
        await self.until(lambda: self.came["gps"] == 2)
        self.assertEqual(self.came, {"tnc": 1, "is": 1, "gps": 2})
        self.assertIn("N1CALL", self.engine.sessions)

    async def test_tnc_alone(self):
        await self.switch("tnc", tnc_enabled=False)
        self.assertEqual(self.up(), (False, True, True))
        self.assertEqual(self.engine.sessions, {})  # its packet links end with it
        await self.switch("tnc", tnc_enabled=True)
        await self.until(lambda: self.up() == (True, True, True))
        self.assertEqual(self.came, {"tnc": 2, "is": 1, "gps": 1})


@unittest.skipUnless(FLET, "flet is not installed")
class SwitchedTest(unittest.TestCase):
    def test_gps_off_and_on_again_is_the_same_gps(self):
        from aprs_kiss_app.links_ui import is_on, switched  # noqa: PLC0415

        items = [{"ssid": 0, "symbol": "/-", "gps_source": "gps"}, {"ssid": 9, "symbol": "/>", "gps_source": "gps"}]
        conf = Config(callsign="N0CALL", gps_type="gpsd", gps_source="gpsd", profiles=profiles.dump(items)).validate()
        off = switched(conf, "gps", False, False)
        self.assertEqual((is_on(conf, "gps"), is_on(off, "gps"), off.gps_type), (True, False, "gpsd"))
        self.assertEqual([p["gps_source"] for p in profiles.load(off)], ["manual", "gps"])  # the active profile's only
        self.assertEqual(switched(off, "gps", True, False).gps_source, "gpsd")

    def test_the_others_change_nothing_else(self):
        from aprs_kiss_app.links_ui import switched  # noqa: PLC0415

        conf = Config(callsign="N0CALL", licence_confirmed=True).validate()
        for kind, key in (("is", "aprsis_enabled"), ("tnc", "tnc_enabled")):
            for on in (True, False):
                self.assertEqual(switched(conf, kind, on, False).to_dict(), {**conf.to_dict(), key: on})

    def test_what_is_missing(self):
        from aprs_kiss_app.links_ui import is_on, missing  # noqa: PLC0415

        conf = Config(callsign="N0CALL", aprsis_enabled=True)
        self.assertEqual(missing(conf, "is", False), "licence_required")
        self.assertFalse(is_on(conf, "is"))  # on in the settings, but never without the licence sentence
        self.assertIsNone(missing(Config(licence_confirmed=True), "is", False))
        self.assertIsNone(missing(conf, "gps", True))  # a phone's own
        self.assertEqual(missing(conf, "gps", False), "links_setup")  # a USB one without its port
        self.assertIsNone(missing(Config(gps_type="gpsd"), "gps", False))
        self.assertEqual(missing(Config(connection="serial", device="COM3", gps_device="COM3"), "gps", False),
                         "gps_same_port")
        self.assertIsNone(missing(conf, "tnc", False))
        self.assertEqual(missing(Config(connection="ble"), "tnc", True), "links_setup")
        self.assertIsNone(missing(Config(connection="ble", device="radio"), "tnc", True))


class _T:
    def __call__(self, key, **_kw):
        return key

    def error(self, text):
        return text or ""


class _App:
    mobile = False
    current_key = "map"

    def __init__(self, conf, **status):
        self.did = []
        self.t = _T()
        self.links_dialog = None
        self.gps_text = types.SimpleNamespace(value="8 sat.")
        st = {"tnc_connected": False, "aprsis": None, "gps": None, **status}
        self.engine = types.SimpleNamespace(config=conf, exclusive_mode="", bbs_mode=False, status=lambda: st)
        self.settings = types.SimpleNamespace(open_link=self._open_link, require_call=self._require_call,
                                              show_link=lambda kind, on: self.did.append(("form", kind, on)))

    async def _open_link(self, kind, turn_on=False):
        self.did.append(("settings", kind, turn_on))

    async def _require_call(self):
        self.did.append("callsign")

    async def apply_config(self, conf, link=None):
        self.engine.config = conf
        self.did.append(("applied", link))

    def view(self, _key):
        return self.settings

    has_view = staticmethod(lambda _key: True)

    def select(self, key):
        self.current_key = key

    def toast(self, text, **_kw):
        self.did.append(text)

    def _tnc_why(self, st):
        return st.get("tnc_error") or ""

    def close_dialog(self, _dialog):
        self.did.append("closed")

    def update_shown(self):
        pass

    refresh_now = update_shown


@unittest.skipUnless(FLET, "flet is not installed")
class DialogTest(unittest.TestCase):
    def dialog(self, conf=None, **status):
        from aprs_kiss_app.links_ui import LinksDialog  # noqa: PLC0415

        app = _App(conf or Config(callsign="N0CALL", licence_confirmed=True), **status)
        app.links_dialog = LinksDialog(app)
        return app, app.links_dialog

    def test_switch_applies_saves_and_tells_the_form(self):
        app, dialog = self.dialog()
        asyncio.run(dialog._switch("is", True))
        self.assertTrue(app.engine.config.aprsis_enabled)
        self.assertEqual(app.did, [("applied", "is"), ("form", "is", True)])
        self.assertIs(app.links_dialog, dialog)  # stays open: the state follows
        dialog.refresh()
        self.assertFalse(dialog.switches["is"].disabled)

    def test_no_licence_sentence_nothing_applied(self):
        app, dialog = self.dialog(Config(callsign="N0CALL"))
        asyncio.run(dialog._switch("is", True))
        self.assertFalse(app.engine.config.aprsis_enabled)
        self.assertEqual(app.did, ["closed", ("settings", "is", True), "licence_required"])
        self.assertIsNone(app.links_dialog)

    def test_no_callsign(self):
        app, dialog = self.dialog(Config())
        asyncio.run(dialog._switch("tnc", True))
        self.assertEqual(app.did, ["closed", "call_required", "callsign"])

    def test_the_cog(self):
        app, dialog = self.dialog()
        asyncio.run(dialog._settings("gps"))
        self.assertEqual((app.current_key, app.did), ("settings", ["closed", ("settings", "gps", False)]))

    def test_one_at_a_time(self):
        app, dialog = self.dialog()
        dialog.busy = True
        asyncio.run(dialog._switch("is", True))
        self.assertEqual(app.did, [])

    def test_states(self):
        _app, dialog = self.dialog(tnc_error="refused")
        self.assertEqual([dialog.state(k)[0] for k in ("is", "gps", "tnc")],
                         ["tel_off", "links_gps_none", "tnc_connecting – refused"])
        conf = Config(callsign="N0CALL", licence_confirmed=True, aprsis_enabled=True, gps_type="gpsd", gps_source="gpsd")
        for aprsis, gps, texts in (
                ({"connected": False}, {"connecting": True}, ["tnc_connecting", "gps_gpsd: tnc_connecting"]),
                ({"connected": True}, {"connecting": True}, ["tnc_connecting", "gps_gpsd: tnc_connecting"]),
                ({"connected": True, "server": "T2TEST"}, {"connected": True}, ["unverified", "gps_gpsd: gps_nofix"]),
                ({"error": "no route"}, {"error": "refused"}, ["tnc_connecting – no route", "refused"]),
                ({"connected": True, "verified": True}, {"fix": True}, ["verified", "gps_gpsd: 8 sat."])):
            _app, dialog = self.dialog(conf, aprsis=aprsis, gps=gps, tnc_connected=True)
            self.assertEqual([dialog.state(k)[0] for k in ("is", "gps", "tnc")], [*texts, "connected"])


@unittest.skipUnless(FLET, "flet is not installed")
class SettingsFormTest(unittest.TestCase):
    def test_opens_and_scrolls_to_each_block(self):
        from aprs_kiss_app.views import settings  # noqa: PLC0415

        for kind, key in settings.LINK_KEYS.items():
            calls = []

            async def scroll_to(calls=calls, **kw):
                calls.append(kw["scroll_key"])

            fake = types.SimpleNamespace(
                search=types.SimpleNamespace(value="sound"), link_tiles={kind: types.SimpleNamespace(expanded=False)},
                app=types.SimpleNamespace(update_shown=lambda: None), form=types.SimpleNamespace(scroll_to=scroll_to),
                show_link=lambda *a, calls=calls: calls.append(a), _search_changed=lambda calls=calls: calls.append("all"))
            with mock.patch.object(settings.asyncio, "sleep", new=mock.AsyncMock()):
                asyncio.run(settings.SettingsView.open_link(fake, kind, True))
            self.assertTrue(fake.link_tiles[kind].expanded)
            self.assertEqual((fake.search.value, calls), ("", ["all", (kind, True), key]))

    def test_a_form_never_shown_is_left_alone(self):
        from aprs_kiss_app.views.settings import SettingsView  # noqa: PLC0415

        SettingsView.show_link(types.SimpleNamespace(built=False), "tnc", True)


if __name__ == "__main__":
    unittest.main()
