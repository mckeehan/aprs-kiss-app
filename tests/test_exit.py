"""App.exit_soon: the desktop app's process ends a little after its window closed (#67), never on a phone or
for the station server."""

import pathlib
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

try:
    import flet as ft  # noqa: E402

    from aprs_kiss_app import app as app_mod  # noqa: E402
except ImportError:
    raise unittest.SkipTest("flet is not installed")


class ExitSoonTest(unittest.TestCase):
    def timers(self, platform, web=False, station=None):
        fake = types.SimpleNamespace(page=types.SimpleNamespace(platform=platform, web=web))
        fake.can_quit = lambda: app_mod.App.can_quit(fake)  # the same rule as for the Quit button
        with mock.patch.object(app_mod.threading, "Timer") as timer, \
                mock.patch.object(app_mod.shared, "engine", return_value=station):
            app_mod.App.exit_soon(fake)
        return timer

    def test_desktop_exits_after_the_grace(self):
        for platform in (ft.PagePlatform.WINDOWS, ft.PagePlatform.LINUX, ft.PagePlatform.MACOS):
            timer = self.timers(platform)
            timer.assert_called_once()
            self.assertEqual(timer.call_args[0][0], app_mod.EXIT_GRACE_SECONDS)
            self.assertTrue(timer.return_value.daemon)
            timer.return_value.start.assert_called_once()

    def test_not_on_phones_web_or_the_station_server(self):
        self.timers(ft.PagePlatform.ANDROID).assert_not_called()
        self.timers(ft.PagePlatform.IOS).assert_not_called()
        self.timers(ft.PagePlatform.WINDOWS, web=True).assert_not_called()
        self.timers(ft.PagePlatform.LINUX, station=object()).assert_not_called()


if __name__ == "__main__":
    unittest.main()
