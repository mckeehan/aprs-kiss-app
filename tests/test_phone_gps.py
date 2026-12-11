"""Tests for PhoneGps lifecycle, error recovery during _first_fix, and shutdown."""

import asyncio
import pathlib
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from aprs_kiss_core.config import Config  # noqa: E402
from aprs_kiss_core.gps import PushedGps  # noqa: E402
from aprs_kiss_app import phone_gps  # noqa: E402


class FakePage:
    def run_task(self, coro_fn, *args):
        return asyncio.create_task(coro_fn(*args))


class FakeApp:
    def __init__(self, gps_source="phone"):
        self._closing = False
        self.mobile = True
        self.android = False
        self.ios = False
        self.hidden = False
        self.page = FakePage()
        self.gps = PushedGps(lambda _f: None)
        self.engine = types.SimpleNamespace(
            bbs_mode=False,
            gps=self.gps,
            config=Config(gps_source=gps_source, run_background=False),
        )

    def screen_hidden(self):
        return self.hidden

    def t(self, key):
        return key


class _FakeIosConfiguration(types.SimpleNamespace):
    """flet_geolocator.GeolocatorIosConfiguration's defaults (Flet is not installed where the tests run)."""

    def __init__(self, **kw):
        super().__init__(**{"accuracy": "best", "distance_filter": 0, "activity_type": "other",
                            "pause_location_updates_automatically": False,
                            "show_background_location_indicator": False,
                            "allow_background_location_updates": True, **kw})


def _fake_flet_modules(geolocator_cls):
    fake_ft = types.SimpleNamespace(Duration=lambda seconds=0: seconds)
    fake_fg = types.SimpleNamespace(
        Geolocator=geolocator_cls,
        GeolocatorConfiguration=lambda **kw: types.SimpleNamespace(**kw),
        GeolocatorIosConfiguration=_FakeIosConfiguration,
        GeolocatorIosActivityType=types.SimpleNamespace(OTHER="other"),
        GeolocatorPositionAccuracy=types.SimpleNamespace(HIGH="high", MEDIUM="medium", LOWEST="lowest"),
        GeolocatorPermissionStatus=types.SimpleNamespace(DENIED="denied", DENIED_FOREVER="denied_forever", GRANTED="granted"),
    )
    return {"flet": fake_ft, "flet_geolocator": fake_fg}


class PhoneGpsTest(unittest.IsolatedAsyncioTestCase):
    async def test_error_during_first_fix_retries_and_skips_stale_fix(self):
        attempts = 0
        pushed = []

        class FakeGeolocator:
            def __init__(self, configuration=None):
                self.configuration = configuration
                self.on_position_change = None
                self.on_error = None
                self.updates = 0

            async def request_permission(self):
                return "granted"

            async def is_location_service_enabled(self):
                return True

            def update(self):
                self.updates += 1

            async def get_last_known_position(self):
                nonlocal attempts
                attempts += 1
                if attempts == 1:
                    # Simulate _error() firing while waiting for the first fix
                    self.on_error(types.SimpleNamespace(data="location off"))
                    return types.SimpleNamespace(
                        latitude=49.0, longitude=13.0, altitude=100.0, speed=0.0, heading=0.0, accuracy=10.0
                    )
                return types.SimpleNamespace(
                    latitude=50.0, longitude=14.0, altitude=200.0, speed=0.0, heading=0.0, accuracy=5.0
                )

            async def get_current_position(self, _cfg):
                return None

        app = FakeApp()
        app.gps = PushedGps(lambda f: pushed.append((f.latitude, f.longitude)))
        app.engine.gps = app.gps
        pg = phone_gps.PhoneGps(app)

        old_retry = phone_gps.RETRY_SECONDS
        phone_gps.RETRY_SECONDS = 0.01
        try:
            with mock.patch.dict(sys.modules, _fake_flet_modules(FakeGeolocator)):
                pg.sync()
                for _ in range(100):
                    if pushed:
                        break
                    await asyncio.sleep(0.01)
                self.assertEqual(attempts, 2)
                self.assertEqual(pushed, [(50.0, 14.0)])
                self.assertTrue(pg.running)
        finally:
            phone_gps.RETRY_SECONDS = old_retry
            pg.stop()

    async def test_stop_cancels_task_detaches_handlers_and_closing_disables_wanted(self):
        class FakeGeolocator:
            def __init__(self, configuration=None):
                self.on_position_change = None
                self.on_error = None

            def update(self):
                raise RuntimeError("page already closed")

        app = FakeApp()
        pg = phone_gps.PhoneGps(app)
        self.assertTrue(pg.wanted)
        app._closing = True
        self.assertFalse(pg.wanted)

        pg.geo = FakeGeolocator()
        pg.geo.on_position_change = pg._position
        pg.geo.on_error = pg._error
        pg.running = True
        pg._task = asyncio.create_task(asyncio.sleep(10))
        pg.stop()
        await asyncio.sleep(0)
        self.assertTrue(pg._task is None)
        self.assertFalse(pg.running)
        self.assertIsNone(pg.geo.on_position_change)
        self.assertIsNone(pg.geo.on_error)

    async def test_background_service_without_phone_gps_is_passive(self):
        """Another position source: the stream only holds the service - passive, rare, its fixes unused."""
        asked = []

        class FakeGeolocator:
            def __init__(self, configuration=None):
                self.configuration = configuration
                self.on_position_change = None
                self.on_error = None

            async def request_permission(self):
                return "granted"

            async def is_location_service_enabled(self):
                return True

            def update(self):
                pass

            async def get_last_known_position(self):
                asked.append("last")
                return types.SimpleNamespace(
                    latitude=50.0, longitude=14.0, altitude=200.0, speed=0.0, heading=0.0, accuracy=5.0)

            async def get_current_position(self, _cfg):
                return None

        app = FakeApp(gps_source="manual")
        app.android = True
        app.engine.config.run_background = True
        pg = phone_gps.PhoneGps(app)
        settings = lambda ft, fg: lambda **kw: types.SimpleNamespace(**kw)  # noqa: E731

        with mock.patch.dict(sys.modules, _fake_flet_modules(FakeGeolocator)),                 mock.patch.object(phone_gps, "background_settings", settings),                 mock.patch.object(pg, "_restyle_soon", lambda: None):
            pg.sync()
            await pg._task
            self.assertTrue(pg.running)
            self.assertEqual(pg.geo.configuration.accuracy, "lowest")
            self.assertEqual(pg.geo.configuration.interval_duration, phone_gps.IDLE_SECONDS)
            self.assertTrue(pg.geo.configuration.foreground_notification_enable_wake_lock)
            pg._position(types.SimpleNamespace(position=await pg.geo.get_last_known_position()))
            self.assertIsNone(pg.last)
            self.assertEqual(asked, ["last"])  # only the call just above: no first fix asked for

            app.engine.config.gps_source = "phone"  # chosen while the stream runs
            pg.sync()
            for _ in range(100):
                if pg.last:
                    break
                await asyncio.sleep(0.01)
            self.assertEqual(pg.geo.configuration.accuracy, "high")
            self.assertEqual(pg.geo.configuration.interval_duration, phone_gps.CALM_SECONDS)
            self.assertEqual(app.gps.fix.latitude, 50.0)

            app.engine.config.gps_source = "manual"  # and back
            pg.sync()
            self.assertEqual(pg.geo.configuration.accuracy, "lowest")
            self.assertIsNone(pg.last)
            pg.stop()

    async def test_wifi_lock_follows_the_settings(self):
        app = FakeApp()
        app.android = True
        app.engine.config.run_background = True
        app.engine.config.tnc_enabled = False
        pg = phone_gps.PhoneGps(app)
        updates = []
        pg.geo = types.SimpleNamespace(update=lambda: updates.append(1))
        pg.running = True
        pg._task = asyncio.create_task(asyncio.sleep(10))
        settings = lambda ft, fg: lambda **kw: types.SimpleNamespace(**kw)  # noqa: E731

        built = mock.patch.object(phone_gps, "background_settings", settings)
        quiet = mock.patch.object(pg, "_restyle_soon", lambda: None)
        with mock.patch.dict(sys.modules, _fake_flet_modules(None)), built, quiet:
            pg._configure()
            self.assertFalse(pg.geo.configuration.foreground_notification_enable_wifi_lock)
            app.engine.config.tak_net_in = True
            pg.sync()
            self.assertTrue(pg.geo.configuration.foreground_notification_enable_wifi_lock)
            self.assertEqual(len(updates), 1)
        pg.stop()

    def test_wifi_lock_only_for_the_local_network(self):
        def needs(**kw):
            return phone_gps.needs_wifi_lock(Config(**kw))

        self.assertFalse(needs(tnc_enabled=False, host="192.168.1.5"))
        self.assertFalse(needs(connection="tcp", host="127.0.0.1"))
        self.assertFalse(needs(connection="ble", host="192.168.1.5"))
        self.assertFalse(needs(tnc_enabled=False, aprsis_enabled=True))
        self.assertFalse(needs(tnc_enabled=False, tak_net_out=True))  # ATAK on this phone
        self.assertFalse(needs(tnc_enabled=False, api_enabled=True))
        self.assertTrue(needs(connection="tcp", host="192.168.1.5"))
        self.assertTrue(needs(tnc_enabled=False, tak_net_in=True))
        self.assertTrue(needs(tnc_enabled=False, tak_net_out=True, tak_net_targets="192.168.1.9:4242"))
        self.assertTrue(needs(tnc_enabled=False, api_enabled=True, api_lan=True))

    async def test_fixes_closer_only_while_tracker_or_navigation_runs(self):
        app = FakeApp()
        app.android = True
        app.engine.config.run_background = True
        pg = phone_gps.PhoneGps(app)
        updates = []
        pg.geo = types.SimpleNamespace(update=lambda: updates.append(1))
        pg.running = True
        settings = lambda ft, fg: lambda **kw: types.SimpleNamespace(**kw)  # noqa: E731

        with mock.patch.dict(sys.modules, _fake_flet_modules(None)), \
                mock.patch.object(phone_gps, "background_settings", settings), \
                mock.patch.object(pg, "_restyle_soon", lambda: None):
            pg._configure()
            self.assertEqual(pg.geo.configuration.interval_duration, phone_gps.CALM_SECONDS)
            pg.check()
            self.assertEqual(updates, [])  # nothing changed: the stream is left alone

            app.engine.config.tracker_on = True
            pg.check()
            self.assertEqual(pg.geo.configuration.interval_duration, phone_gps.GUIDING_SECONDS)

            app.engine.config.tracker_on = False
            app.hidden = True
            pg.check()  # off screen the service is not started again
            self.assertEqual(pg.geo.configuration.interval_duration, phone_gps.GUIDING_SECONDS)
            app.hidden = False
            pg.screen_changed()
            self.assertEqual(pg.geo.configuration.interval_duration, phone_gps.CALM_SECONDS)

            app.engine.config.nav_target = '{"kind": "place", "lat": 1, "lon": 2}'
            pg.check()
            self.assertEqual(pg.geo.configuration.interval_duration, phone_gps.GUIDING_SECONDS)
            self.assertEqual(len(updates), 3)

    async def test_stream_rests_off_screen_only_without_background_and_use(self):
        class FakeGeolocator:
            def __init__(self, configuration=None):
                self.on_position_change = None
                self.on_error = None

            async def request_permission(self):
                return "granted"

            async def is_location_service_enabled(self):
                return True

            def update(self):
                pass

            async def get_last_known_position(self):
                return None

            async def get_current_position(self, _cfg):
                return None

        app = FakeApp()
        pg = phone_gps.PhoneGps(app)
        with mock.patch.dict(sys.modules, _fake_flet_modules(FakeGeolocator)):
            pg.sync()
            await pg._task
            for name, value in (("tracker_on", True), ("beacon_minutes", 10), ("tak_enabled", True)):
                default = getattr(app.engine.config, name)
                setattr(app.engine.config, name, value)
                app.hidden = True
                pg.screen_changed()
                self.assertTrue(pg.running, name)
                app.hidden = False
                pg.screen_changed()
                setattr(app.engine.config, name, default)

            app.hidden = True
            pg.screen_changed()
            self.assertFalse(pg.running)
            self.assertIsNone(pg.geo.on_position_change)
            app.hidden = False
            pg.screen_changed()
            await pg._task
            self.assertTrue(pg.running)
            self.assertIsNotNone(pg.geo.on_position_change)
            pg.stop()


class IosBackgroundTest(unittest.TestCase):
    """iOS keeps the app running off screen only while it follows the location: the stream asks for as little as
    it can, GPS-class fixes only while the tracker or navigation runs."""

    def setUp(self):
        modules = _fake_flet_modules(None)
        patcher = mock.patch.dict(sys.modules, modules)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.fg = modules["flet_geolocator"]
        self.app = FakeApp()
        self.app.ios = True
        self.pg = phone_gps.PhoneGps(self.app)

    def settings(self):
        return self.pg._settings()

    def test_off_no_background_updates(self):
        s = self.settings()
        self.assertIsInstance(s, self.fg.GeolocatorIosConfiguration)
        self.assertFalse(s.allow_background_location_updates)  # iOS stops it when the app leaves the screen
        self.assertFalse(self.pg.background)

    def test_on_rough_unless_guiding(self):
        fg, conf = self.fg, self.app.engine.config
        conf.run_background = True
        self.assertTrue(self.pg.background and self.pg.wanted)
        s = self.settings()
        self.assertTrue(s.allow_background_location_updates)
        self.assertTrue(s.show_background_location_indicator)
        self.assertFalse(s.pause_location_updates_automatically)  # paused = suspended until opened
        self.assertEqual((s.accuracy, s.distance_filter),
                         (fg.GeolocatorPositionAccuracy.MEDIUM, phone_gps.IOS_CALM_METERS))
        for name, value in (("tracker_on", True), ("nav_target", '{"kind": "place", "lat": 1, "lon": 2}')):
            setattr(conf, name, value)
            s = self.settings()
            self.assertEqual((s.accuracy, s.distance_filter), (fg.GeolocatorPositionAccuracy.HIGH, 0), name)
            setattr(conf, name, Config().__getattribute__(name))

    def test_on_with_another_gps_only_keeps_the_app_running(self):
        fg, conf = self.fg, self.app.engine.config
        conf.run_background, conf.gps_source, conf.tracker_on = True, "serial", True
        self.assertTrue(self.pg.wanted)  # the stream is wanted although its fixes are not used
        s = self.settings()
        self.assertEqual((s.accuracy, s.distance_filter),
                         (fg.GeolocatorPositionAccuracy.LOWEST, phone_gps.IOS_IDLE_METERS))
        self.assertTrue(s.allow_background_location_updates)

    def test_keeps_running_off_screen_and_no_android_notification(self):
        conf = self.app.engine.config
        conf.run_background = True
        restyled = []
        self.app.page = types.SimpleNamespace(run_task=lambda fn, *a: restyled.append(fn))
        self.pg.running, self.pg.geo = True, types.SimpleNamespace(update=lambda: None)
        self.app.hidden = True
        self.pg.screen_changed()
        self.assertTrue(self.pg.running)
        self.pg._restyle_soon()
        self.assertEqual(restyled, [])  # the notification restyling is Android's

    def test_android_unchanged(self):
        self.app.ios, self.app.android = False, True
        self.app.engine.config.run_background = True
        self.assertTrue(self.pg.background)
        self.app.android = False  # a computer: never
        self.assertFalse(self.pg.background)


if __name__ == "__main__":
    unittest.main()
