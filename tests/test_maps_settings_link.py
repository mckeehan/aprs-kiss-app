"""The map button's menu: Manage maps… opens Settings at its Offline maps block, not at the top."""

import asyncio
import importlib.util
import types
import unittest
from unittest import mock


@unittest.skipIf(importlib.util.find_spec("flet") is None, "flet is not installed")
class OpenMapsTest(unittest.TestCase):
    def open_maps(self, searched=""):
        from aprs_kiss_app.views import settings  # noqa: PLC0415

        calls = []

        async def scroll_to(**kw):
            calls.append(kw["scroll_key"])

        fake = types.SimpleNamespace(
            search=types.SimpleNamespace(value=searched), maps_tile=types.SimpleNamespace(expanded=False),
            app=types.SimpleNamespace(update_shown=lambda: calls.append("shown")),
            form=types.SimpleNamespace(scroll_to=scroll_to),
            _search_changed=lambda: calls.append("search cleared"))
        with mock.patch.object(settings.asyncio, "sleep", new=mock.AsyncMock()):
            asyncio.run(settings.SettingsView.open_maps(fake))
        return settings, fake, calls

    def test_opens_and_scrolls_to_the_block(self):
        settings, fake, calls = self.open_maps()
        self.assertTrue(fake.maps_tile.expanded)
        self.assertEqual(calls, ["shown", settings.MAPS_KEY])

    def test_a_search_is_cleared_first(self):
        settings, fake, calls = self.open_maps("callsign")
        self.assertEqual(fake.search.value, "")
        self.assertEqual(calls, ["search cleared", "shown", settings.MAPS_KEY])


@unittest.skipIf(importlib.util.find_spec("flet") is None, "flet is not installed")
class MenuItemTest(unittest.TestCase):
    def run_item(self, stays_elsewhere=False):
        from aprs_kiss_app.views.map_source import MapSourceButton  # noqa: PLC0415

        opened = []

        async def open_maps():
            opened.append(True)

        app = types.SimpleNamespace(current_key="map", view=lambda _k: types.SimpleNamespace(open_maps=open_maps))

        def select(key):
            if not stays_elsewhere:
                app.current_key = key

        app.select = select
        asyncio.run(MapSourceButton._manage(types.SimpleNamespace(app=app), None))
        return app, opened

    def test_settings_at_the_offline_maps(self):
        app, opened = self.run_item()
        self.assertEqual(app.current_key, "settings")
        self.assertEqual(opened, [True])

    def test_nothing_scrolled_when_settings_was_not_shown(self):
        _app, opened = self.run_item(stays_elsewhere=True)
        self.assertEqual(opened, [])


if __name__ == "__main__":
    unittest.main()
