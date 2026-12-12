"""The position button's tooltip only on a computer: on a touch screen a tooltip opens on a long press and takes
it, so the menu (start or stop the tracker) never came up."""

import importlib.util
import types
import unittest


class _Engine:
    def __init__(self) -> None:
        self.config = types.SimpleNamespace(tracker_on=False, road_alerts=False, meet_alerts=False,
                                            run_background=True)
        self.exclusive_mode = None
        self.gps = object()
        self.station = types.SimpleNamespace(tx_enabled=True)
        self.calls = []

    def set_tracking(self, on: bool) -> None:
        self.calls.append(on)
        self.config.tracker_on = on

    def tracker_status(self):
        return {"on": self.config.tracker_on, "gps": True, "can_send": True, "last": None, "next_in": 30}


class _App:
    mobile = True

    def __init__(self) -> None:
        self.engine = _Engine()
        self.toasts = []
        self.saved = 0
        self.page = types.SimpleNamespace(update=lambda: None)

    def t(self, key: str, **_kw) -> str:
        return key

    def toast(self, text, **_kw) -> None:
        self.toasts.append(text)

    def save_config_soon(self) -> None:
        self.saved += 1


@unittest.skipIf(importlib.util.find_spec("flet") is None, "flet is not installed")
class PositionButtonTooltipTest(unittest.TestCase):
    def setUp(self) -> None:
        from aprs_kiss_app.tracker_ui import PositionButton  # noqa: PLC0415

        self.app = _App()
        self.btn = PositionButton(self.app, compact=True)

    def test_no_tooltip_on_a_touch_screen(self) -> None:
        self.assertIsNone(self.btn.face.tooltip)
        self.btn._toggle(None)  # refresh with the tracker running must not put it back
        self.assertIsNone(self.btn.face.tooltip)

    def test_tooltip_on_a_computer(self) -> None:
        from aprs_kiss_app.tracker_ui import PositionButton  # noqa: PLC0415

        app = _App()
        app.mobile = False
        btn = PositionButton(app, compact=False)
        self.assertEqual(btn.face.tooltip, "beacon_tip")


if __name__ == "__main__":
    unittest.main()
