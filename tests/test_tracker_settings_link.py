"""The tracker's menu: Tracker settings… opens Settings at its Tracker block, not at the top."""

import asyncio
import importlib.util
import types
import unittest
from unittest import mock


@unittest.skipIf(importlib.util.find_spec("flet") is None, "flet is not installed")
class OpenTrackerTest(unittest.TestCase):
    def fake_settings(self, searched=""):
        from aprs_kiss_app.views import settings  # noqa: PLC0415

        calls = []

        async def scroll_to(**kw):
            calls.append(kw)

        fake = types.SimpleNamespace(
            search=types.SimpleNamespace(value=searched), trk_tile=types.SimpleNamespace(expanded=False),
            app=types.SimpleNamespace(update_shown=lambda: calls.append("shown")),
            form=types.SimpleNamespace(scroll_to=scroll_to),
            _search_changed=lambda: calls.append("search cleared"))
        return settings, fake, calls

    def test_opens_and_scrolls_to_the_block(self):
        settings, fake, calls = self.fake_settings()
        with mock.patch.object(settings.asyncio, "sleep", new=mock.AsyncMock()):
            asyncio.run(settings.SettingsView.open_tracker(fake))
        self.assertTrue(fake.trk_tile.expanded)
        self.assertEqual(calls[0], "shown")
        self.assertEqual(calls[-1]["scroll_key"], settings.TRACKER_KEY)

    def test_a_search_is_cleared_first(self):
        settings, fake, calls = self.fake_settings("callsign")
        with mock.patch.object(settings.asyncio, "sleep", new=mock.AsyncMock()):
            asyncio.run(settings.SettingsView.open_tracker(fake))
        self.assertEqual(fake.search.value, "")
        self.assertEqual(calls[0], "search cleared")


@unittest.skipIf(importlib.util.find_spec("flet") is None, "flet is not installed")
class MenuItemTest(unittest.TestCase):
    def run_item(self, stays_elsewhere=False):
        from aprs_kiss_app.tracker_ui import PositionButton  # noqa: PLC0415

        opened = []

        async def open_tracker():
            opened.append(True)

        app = types.SimpleNamespace(current_key="map", view=lambda _k: types.SimpleNamespace(open_tracker=open_tracker))

        def select(key):
            if not stays_elsewhere:
                app.current_key = key

        app.select = select
        asyncio.run(PositionButton._settings(types.SimpleNamespace(app=app), None))
        return app, opened

    def test_settings_at_the_tracker(self):
        app, opened = self.run_item()
        self.assertEqual(app.current_key, "settings")
        self.assertEqual(opened, [True])

    def test_nothing_scrolled_when_settings_was_not_shown(self):
        _app, opened = self.run_item(stays_elsewhere=True)
        self.assertEqual(opened, [])


if __name__ == "__main__":
    unittest.main()
