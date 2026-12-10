"""Message Groups (APRS 1.2 ch. 14): messages to ALL, QST, CQ… are read too, never acknowledged."""

import asyncio
import pathlib
import tempfile
import types
import unittest

from aprs_kiss_core import ax25
from aprs_kiss_core.config import Config
from aprs_kiss_core.engine import Engine
from aprs_kiss_core.parser import parse


class GroupsConfigTest(unittest.TestCase):
    def test_default_and_parsing(self):
        self.assertEqual(Config().groups(), [])  # none unless chosen
        c = Config(callsign="OK1SIM-7", message_groups="cq; club,  ok1sim-7 BLN1 nws-warn CQ toolongname1 a/b, WX-2")
        self.assertEqual(c.groups(), ["CQ", "CLUB", "WX-2"])  # own callsign, bulletins, alerts, junk, twice: out
        self.assertEqual(c.validate().message_groups, "CQ, CLUB, WX-2")
        self.assertEqual(Config(message_groups="").groups(), [])

    def test_the_old_default_is_switched_off(self):
        """2.10.0 saved "ALL, QST, CQ" as its default: read back without groups_opt_in it is cleared once; saved
        again (or chosen later) it stays."""
        self.assertEqual(Config.from_dict({"message_groups": "ALL, QST, CQ"}).groups(), [])
        self.assertEqual(Config.from_dict({"message_groups": "ALL, QST, CQ", "groups_opt_in": True}).groups(),
                         ["ALL", "QST", "CQ"])
        self.assertEqual(Config.from_dict({"message_groups": "CQ, CLUB"}).groups(), ["CQ", "CLUB"])
        self.assertIn("groups_opt_in", Config().to_dict())


class GroupMessagesTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.engine = Engine(Config(callsign="OK1SIM-7", message_groups="ALL, QST, CQ").validate(), pathlib.Path(self.tmp.name))
        self.infos = []

        async def send_info(info, rf=True, to_is=True, dest=None, path=None):
            self.infos.append(info)

        self.engine.station.send_info = send_info
        self.engine.station.retry_delays = (0.01,) * 3

    async def asyncTearDown(self):
        self.tmp.cleanup()

    async def settle(self):
        await asyncio.sleep(0.1)

    def radio(self, sender, info):
        frame = ax25.Frame(ax25.Address.parse("APRS"), ax25.Address.parse(sender), [], info.encode())
        self.engine.station.handle_frame(frame.encode())

    def internet(self, sender, info):
        return self.engine.station.handle_is_packet(parse(f"{sender}>APRS,TCPIP*:{info}"))

    async def test_group_message_read_not_acked(self):
        self.radio("N1CALL-9", ":CQ       :Anyone on 145.500?{12")
        await self.settle()
        item = self.engine.messages[-1]
        self.assertEqual((item["from"], item["to"], item["group"], item["text"]),
                         ("N1CALL-9", "CQ", "CQ", "Anyone on 145.500?"))
        self.assertEqual(self.engine.party(item), "CQ")  # the group's conversation
        self.assertEqual(self.infos, [])  # never acknowledged

    async def test_own_callsign_still_acked(self):
        self.radio("N1CALL-9", ":OK1SIM-7 :hello{12")
        await self.settle()
        self.assertEqual(self.infos, [":N1CALL-9 :ack12"])
        self.assertNotIn("group", self.engine.messages[-1])

    async def test_other_addressees_ignored(self):
        self.radio("N1CALL-9", ":OK2XYZ   :not for us{3")
        self.radio("N1CALL-9", ":BLN1     :a bulletin")  # the bulletin board's, not a group conversation
        await self.settle()
        self.assertFalse(any(m.get("group") for m in self.engine.messages))
        self.assertFalse(any(m["text"] == "not for us" for m in self.engine.messages))

    async def test_each_once(self):
        self.radio("N1CALL-9", ":QST      :Net tonight 20:00{7")
        self.assertFalse(self.internet("N1CALL-9", ":QST      :Net tonight 20:00{7"))  # also via the internet
        self.radio("N1CALL-9", ":ALL      :no number")
        self.radio("N1CALL-9", ":ALL      :no number")
        await self.settle()
        self.assertEqual([m["text"] for m in self.engine.messages], ["Net tonight 20:00", "no number"])

    async def test_acks_and_own_echo_ignored(self):
        self.radio("N1CALL-9", ":CQ       :ack12")
        self.internet("OK1SIM-7", ":CQ       :my own CQ")
        await self.settle()
        self.assertEqual(list(self.engine.messages), [])

    async def test_send_to_group_once_without_number(self):
        sent = await self.engine.send_aprs_message("cq", "CQ CQ from OK1SIM")
        await self.settle()
        self.assertEqual(self.infos, [":CQ       :CQ CQ from OK1SIM"])  # no {number}, no retries
        self.assertEqual(sent["state"], "sent")
        self.assertEqual(self.engine.party(self.engine.messages[-1]), "CQ")

    async def test_groups_follow_settings(self):
        self.engine.station.groups = frozenset({"CLUB"})
        self.radio("N1CALL-9", ":CQ       :not read now")
        self.radio("N1CALL-9", ":CLUB     :meeting moved")
        await self.settle()
        self.assertEqual([m["text"] for m in self.engine.messages], ["meeting moved"])

    def test_is_filter_asks_for_the_groups(self):
        self.engine.config.latitude, self.engine.config.longitude = 50.0, 14.0
        self.engine.config.aprsis_radius_km = 50
        self.assertTrue(self.engine._is_area().endswith(" g/BLN*/ALL/QST/CQ"))
        self.engine.config.aprsis_filter = "r/50/14/100"
        self.assertEqual(self.engine._is_area(), "r/50/14/100 g/ALL/QST/CQ")
        self.engine.config.aprsis_filter = "r/50/14/100 g/ALL/QST/CQ"  # asked already: not twice
        self.assertEqual(self.engine._is_area(), "r/50/14/100 g/ALL/QST/CQ")
        self.engine.config.message_groups = ""
        self.assertEqual(self.engine._is_area(), "r/50/14/100 g/ALL/QST/CQ")


class GroupScreenTest(unittest.TestCase):
    """The Messages screen: start a message to a group, a group marked as one, its sender opens its panel."""

    def setUp(self):
        try:
            import flet as ft  # noqa: F401
            from aprs_kiss_app.views.messages import MessagesView
        except ImportError:
            self.skipTest("flet is not installed")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        engine = Engine(Config(callsign="OK1SIM-7", message_groups="ALL, QST, CQ").validate(), pathlib.Path(self.tmp.name))
        self.shown, self.toasts = [], []
        app = types.SimpleNamespace(t=lambda key, **kw: f"{key}{kw or ''}", engine=engine, folder=pathlib.Path(self.tmp.name),
                                    show_station=self.shown.append, toast=lambda text, **_kw: self.toasts.append(text))
        view = MessagesView.__new__(MessagesView)
        view.app = app
        view._group_names = set()
        view.to = ft.TextField(visible=True)
        view.group_row = ft.Row(visible=False)
        view.opened = []
        view.open_conversation = view.opened.append
        self.view, self.engine, self.ft = view, engine, ft

    def test_pick_a_group(self):
        self.view._group_choice()
        buttons = [c for c in self.view.group_row.controls if isinstance(c, self.ft.OutlinedButton)]
        self.assertTrue(self.view.group_row.visible)
        self.assertEqual([b.content for b in buttons], ["ALL", "QST", "CQ"])  # the groups monitored
        buttons[2].on_click(None)
        self.assertEqual(self.view.opened, ["CQ"])
        self.engine.config.message_groups = ""
        self.view._group_choice()
        self.assertFalse(self.view.group_row.visible)  # none monitored: no row

    def test_group_known(self):
        self.assertTrue(self.view._is_group("CQ"))
        self.assertFalse(self.view._is_group("N1CALL-9"))
        self.engine.config.message_groups = ""
        self.view._group_names = {"CLUB"}  # no longer monitored, but its messages are kept
        self.assertTrue(self.view._is_group("CLUB"))
        self.assertFalse(self.view._is_group("CQ"))

    def test_sender_opens_its_station(self):
        self.engine.station.heard["W1ABC-7"] = {"call": "W1ABC-7"}
        sender = self.view._sender({"from": "W1ABC-7", "group": "CQ"})
        sender.on_click(None)
        self.assertEqual(self.shown, ["W1ABC-7"])
        self.view._sender({"from": "N0HEARD", "group": "CQ"}).on_click(None)
        self.assertEqual(self.shown, ["W1ABC-7"])  # never heard: nothing to show but a note
        self.assertTrue(self.toasts and "msg_station_unknown" in self.toasts[0])


if __name__ == "__main__":
    unittest.main()
