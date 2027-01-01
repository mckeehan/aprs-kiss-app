"""Settings: the menu behind ☰, the weather alerts and the APRSdos look wait for Save like the rest of the form, and
Save draws again only what changed."""

import types
import unittest
from unittest import mock

from aprs_kiss_core.config import Config

try:
    from aprs_kiss_app.app import App
    from aprs_kiss_app.views.settings import SettingsView
except ImportError:  # the CI's core-only install has no Flet
    App = SettingsView = None

CHOSEN = {"menu_hidden": True, "nws_alerts": False, "alert_opacity": 40, "map_dos_retro": True}


@unittest.skipIf(SettingsView is None, "flet is not installed")
class FormTest(unittest.TestCase):
    def test_part_of_the_form_and_nothing_changed_yet(self):
        conf = Config(callsign="N0CALL")
        view = mock.MagicMock(prof_rows=[mock.MagicMock()], prof_active=0)
        view.engine.config = conf
        view.menu_hidden.value, view.alerts_on.value, view.alerts_fill.value, view.dos_retro.value = CHOSEN.values()
        with mock.patch("aprs_kiss_app.views.settings.profiles"):  # not what is looked at here
            _call, data = SettingsView._form(view)
        self.assertEqual({k: data[k] for k in CHOSEN}, CHOSEN)
        self.assertEqual(conf, Config(callsign="N0CALL"))

    def test_the_slider_only_tells_its_number(self):
        view = mock.MagicMock()
        view.engine.config = conf = Config()
        view.t = lambda key, **kw: f"{key} {kw['pct']}"
        SettingsView._alerts_fill_changed(view, types.SimpleNamespace(control=types.SimpleNamespace(value=40.0)))
        self.assertEqual((view.alerts_fill_text.value, conf.alert_opacity), ("alerts_opacity 40", 15))


@unittest.skipIf(App is None, "flet is not installed")
class SavedTest(unittest.IsolatedAsyncioTestCase):
    async def drawn(self, **changed) -> list[str]:
        """What a Save with these settings changed draws again."""
        app, calls = mock.MagicMock(views=[]), []
        app.engine.config = Config(callsign="N0CALL")
        app._save_config = app.engine.reconfigure = app.apply_screen = mock.AsyncMock()
        for name in ("_show_menu", "base_maps_changed", "alerts_changed"):
            setattr(app, name, lambda name=name: calls.append(name))
        with mock.patch("aprs_kiss_app.app.shared.engine", return_value=None):
            await App.apply_config(app, Config(callsign="N0CALL", **changed))
        return calls

    async def test_only_what_changed(self):
        self.assertEqual(await self.drawn(), [])
        self.assertEqual(await self.drawn(menu_hidden=True), ["_show_menu"])
        self.assertEqual(await self.drawn(map_dos_retro=True), ["base_maps_changed"])
        self.assertEqual(await self.drawn(nws_alerts=False), ["alerts_changed"])
        self.assertEqual(await self.drawn(alert_opacity=40), ["alerts_changed"])

    def test_the_map_and_the_boards_drawn_anew(self):
        views = [mock.Mock(key=key, built=built, _signature=1) for key, built in
                 (("map", True), ("bulletins", True), ("wxalerts", False), ("stations", True))]
        App.alerts_changed(types.SimpleNamespace(views=views))
        self.assertEqual([v.force.called for v in views], [True, False, False, False])
        self.assertEqual([v.refresh.called for v in views], [False, True, False, False])
        self.assertIsNone(views[1]._signature)


if __name__ == "__main__":
    unittest.main()
