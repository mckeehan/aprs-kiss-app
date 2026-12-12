"""The ■ beside the position button: shown only while the tracker runs, one tap stops it. The button's own
tooltip only on a computer: on a touch screen it would take the long press that opens the menu."""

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
class StopButtonTest(unittest.TestCase):
    def setUp(self) -> None:
        from aprs_kiss_app.tracker_ui import PositionButton  # noqa: PLC0415

        self.app = _App()
        self.btn = PositionButton(self.app, compact=True)

    def test_hidden_while_off(self) -> None:
        self.assertFalse(self.btn.stop.visible)

    def test_shown_while_running_and_one_tap_stops(self) -> None:
        self.btn._toggle(None)  # started from the menu
        self.assertTrue(self.btn.stop.visible)
        self.btn._stop_now(None)
        self.assertEqual(self.app.engine.calls, [True, False])
        self.assertFalse(self.app.engine.config.tracker_on)
        self.assertFalse(self.btn.stop.visible)
        self.assertEqual(self.app.toasts[-1], "trk_stopped")

    def test_a_second_tap_does_not_start_it_again(self) -> None:
        self.btn._toggle(None)
        self.btn._stop_now(None)
        self.btn._stop_now(None)
        self.assertEqual(self.app.engine.calls, [True, False])

    def test_hidden_in_an_exclusive_mode(self) -> None:
        self.app.engine.config.tracker_on = True
        self.btn.control.visible = False  # BBS or another mode that hides the position button
        self.btn.refresh()
        self.assertFalse(self.btn.stop.visible)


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
