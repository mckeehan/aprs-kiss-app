"""Settings, the whole form: the floating Save follows what is typed in blocks added since the form was built
(a travel type, a station profile), also after a Save in between."""

import inspect
import pathlib
import tempfile
import unittest
from unittest import mock

from aprs_kiss_core.config import Config
from aprs_kiss_core.engine import Engine

try:
    import flet as ft

    from aprs_kiss_app.i18n import Translator
    from aprs_kiss_app.views.settings import SettingsView
except ImportError:  # the CI's core-only install has no Flet
    ft = Translator = SettingsView = None


def button(control, text: str):
    """The button that says `text`, anywhere inside."""
    if isinstance(control, (ft.TextButton, ft.OutlinedButton)) and control.content == text:
        return control
    for name in ("content", "controls"):
        child = getattr(control, name, None)
        for c in child if isinstance(child, list) else [child]:
            found = button(c, text) if isinstance(c, ft.Control) else None
            if found:
                return found
    return None


async def fire(control, event: str) -> None:
    result = getattr(control, event)(None)
    if inspect.isawaitable(result):
        await result


@unittest.skipIf(ft is None, "flet is not installed")
class FloatingSaveTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = pathlib.Path(tmp.name)
        app = self.app = mock.MagicMock()
        app.t, app.folder = Translator("en"), folder
        app.mobile = app.ios = app.compact = True
        app.engine = Engine(Config(callsign="N0CALL-9").validate(), folder)
        self.view = SettingsView(app)
        self.view._control = self.view.build()
        self.save()

    def save(self) -> None:
        self.app.engine.config = Config.from_dict(self.view._form()[1]).validate()
        self.view._show_float_save()
        self.assertFalse(self.shown)

    @property
    def shown(self) -> bool:
        return not self.view.float_save.disabled

    async def press(self, control, text: str) -> None:
        await fire(button(control, text), "on_click")

    async def type_in(self, box, text: str) -> bool:
        box.value = text
        await fire(box, "on_change")
        return self.shown

    async def follows(self, box, valid: str, invalid: str) -> None:
        before = box.value
        self.assertTrue(await self.type_in(box, valid))
        self.assertFalse(await self.type_in(box, before))  # changed back: nothing to save
        self.assertTrue(await self.type_in(box, invalid))  # Save says what is wrong
        self.assertFalse(await self.type_in(box, before))

    async def test_a_travel_type_added(self):
        travel = self.view.travel
        await self.press(travel.rows[2]["tile"].controls[0], "Make a copy")
        self.assertTrue(self.shown)
        self.save()
        own = travel.rows[-1]
        await self.follows(own["fields"]["fast_rate"], "110", "5")
        await self.follows(own["name"], "Motorcycle", "")
        await self.press(own["tile"].controls[0], "Remove")
        self.assertTrue(self.shown)
        self.save()
        await fire(travel.new_btn, "on_click")
        self.assertTrue(self.shown)
        self.save()
        await self.follows(travel.rows[-1]["fields"]["turn_min"], "20", "5")

    async def test_a_station_profile_added(self):
        await fire(self.view.prof_add_btn, "on_click")
        self.assertTrue(self.shown)
        self.save()
        self.assertTrue(await self.type_in(self.view.prof_rows[-1]["comment"], "Hello"))


if __name__ == "__main__":
    unittest.main()
