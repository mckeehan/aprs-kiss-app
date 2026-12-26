"""Tactical callsigns: set here, kept in the state, received in messages to TACTICAL (as Xastir), sent on request."""

import asyncio
import pathlib
import tempfile
import unittest

from aprs_kiss_core import ax25, tactical
from aprs_kiss_core.config import Config, load_state
from aprs_kiss_core.engine import Engine


class TacticalTextTest(unittest.TestCase):
    def test_clean(self):
        self.assertEqual(tactical.clean("  Aid   3 "), "Aid 3")
        self.assertEqual(tactical.clean(""), "")
        self.assertEqual(tactical.clean(None), "")
        for bad in ("A=B", "A;B", "A{1", "A|B", "A~B", "X" * 58, "A\x07"):
            self.assertIsNone(tactical.clean(bad), bad)
        self.assertEqual(tactical.clean("X" * 57), "X" * 57)
        self.assertEqual(tactical.clean("Hasiči 1"), "Hasiči 1")  # UTF-8 is fine in a message

    def test_valid_call(self):
        self.assertEqual(tactical.valid_call(" n0call-9 "), "N0CALL-9")
        self.assertIsNone(tactical.valid_call("TOOLONGNAME"))
        self.assertIsNone(tactical.valid_call("A B"))
        self.assertIsNone(tactical.valid_call(""))

    def test_parse_message_like_xastir(self):
        self.assertEqual(tactical.parse_message("n0call-9", "MEDIC1"), [("N0CALL-9", "MEDIC1")])
        self.assertEqual(tactical.parse_message("N0CALL", "N1CALL=AID 3;n2call-7=Net Control"),
                         [("N1CALL", "AID 3"), ("N2CALL-7", "Net Control")])
        self.assertEqual(tactical.parse_message("N0CALL", "N1CALL="), [("N1CALL", "")])  # cleared
        self.assertEqual(tactical.parse_message("N0CALL", "N1CALL=A;junk;=B;TOOLONGCALL=C"), [("N1CALL", "A")])
        self.assertEqual(tactical.parse_message("N0CALL", "X"), [])  # as Xastir: one character is nothing
        self.assertEqual(tactical.parse_message("N0CALL", ""), [])

    def test_apply_received_spares_local(self):
        tacs = {"N1CALL": {"tac": "MINE", "from": ""}}
        changed = tactical.apply_received(tacs, [("N1CALL", "THEIRS"), ("N2CALL", "AID"), ("N3CALL", "")], "n4call")
        self.assertEqual(changed, ["N2CALL"])
        self.assertEqual(tacs["N1CALL"]["tac"], "MINE")
        self.assertEqual(tacs["N2CALL"], {"tac": "AID", "from": "N4CALL"})
        self.assertEqual(tactical.apply_received(tacs, [("N2CALL", "AID")], "N4CALL"), [])  # no change
        self.assertEqual(tactical.apply_received(tacs, [("N2CALL", "")], "N5CALL"), ["N2CALL"])
        self.assertNotIn("N2CALL", tacs)

    def test_state_round_trip(self):
        tacs = {"N1CALL": {"tac": "MINE", "from": ""}, "N2CALL-9": {"tac": "AID", "from": "N4CALL"}}
        saved = tactical.to_state(tacs)
        self.assertEqual(saved["N1CALL"], {"tac": "MINE"})
        self.assertEqual(tactical.from_state(saved), tacs)
        self.assertEqual(tactical.from_state({"bad call": {"tac": "X"}, "N3CALL": {"tac": "A=B"}, "N4CALL": 5}), {})
        self.assertEqual(tactical.from_state(None), {})
        sent = {"N1CALL": {"tac": "MINE", "from": "", "sent": "internet"}}
        self.assertEqual(tactical.to_state(sent)["N1CALL"], {"tac": "MINE", "sent": "internet"})
        self.assertEqual(tactical.from_state(tactical.to_state(sent)), sent)
        self.assertNotIn("sent", tactical.from_state({"N1CALL": {"tac": "X", "sent": "carrier pigeon"}})["N1CALL"])
        self.assertNotIn("sent", tactical.from_state({"N1CALL": {"tac": "X", "from": "N4CALL", "sent": "radio"}})
                         ["N1CALL"])  # someone else's: we never sent it

    def test_labels_and_search(self):
        names = {"N1CALL-9": "MEDIC1"}
        self.assertEqual(tactical.label("n1call-9", names), "MEDIC1")
        self.assertEqual(tactical.label("N2CALL", names), "N2CALL")
        self.assertEqual(tactical.both("N1CALL-9", names), "MEDIC1 · N1CALL-9")
        self.assertEqual(tactical.both("N2CALL", names), "N2CALL")
        self.assertTrue(tactical.matches("N1CALL-9", names, "MED"))
        self.assertTrue(tactical.matches("N1CALL-9", names, "N1CALL"))
        self.assertFalse(tactical.matches("N2CALL", names, "MED"))

    def test_message_texts_split_at_67(self):
        pairs = [(f"N{i}CALL-1{i}", f"Checkpoint {i}") for i in range(8)]
        texts = tactical.message_texts(pairs)
        self.assertGreater(len(texts), 1)
        self.assertTrue(all(len(t) <= 67 for t in texts))
        back = [p for t in texts for p in tactical.parse_message("N0CALL", t)]
        self.assertEqual(back, [(c, tac) for c, tac in pairs])
        self.assertEqual(tactical.message_texts([("N1CALL", "")]), ["N1CALL="])
        longest = tactical.message_texts([("N1CALL-15", "X" * 57)])
        self.assertEqual(len(longest[0]), 67)
        self.assertEqual(tactical.message_texts([]), [])


class TacticalEngineTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = pathlib.Path(self.tmp.name)
        self.engine = Engine(Config(callsign="N0CALL-7").validate(), self.folder)
        self.infos = []
        self.events = []

        async def send_info(info, rf=True, to_is=True, dest=None, path=None):
            self.infos.append(info)

        self.engine.station.send_info = send_info
        self.engine.add_listener(lambda kind, data: self.events.append((kind, data)))

    async def asyncTearDown(self):
        self.tmp.cleanup()

    def radio(self, sender, info):
        frame = ax25.Frame(ax25.Address.parse("APRS"), ax25.Address.parse(sender), [], info.encode())
        self.engine.station.handle_frame(frame.encode())

    async def test_set_and_clear_local(self):
        self.assertTrue(self.engine.set_tactical("n1call-9", "MEDIC1"))
        self.assertEqual(self.engine.tactical_names, {"N1CALL-9": "MEDIC1"})
        self.assertIn(("tactical", {"calls": ["N1CALL-9"], "from": ""}), self.events)
        self.assertFalse(self.engine.set_tactical("N1CALL-9", "A;B"))
        self.assertTrue(self.engine.set_tactical("N1CALL-9", ""))
        self.assertEqual(self.engine.tactical_names, {})

    async def test_tak_gateway_hears_renames(self):
        class Gate:
            renames = []

            def renamed(self, calls):
                self.renames.append(calls)
        self.engine.takgate = Gate()
        self.engine.set_tactical("N1CALL-9", "MEDIC1")
        self.assertEqual(Gate.renames, [["N1CALL-9"]])

    async def test_kept_across_restarts(self):
        self.engine.set_tactical("N1CALL-9", "MEDIC1")
        await self.engine.save()
        self.assertEqual(load_state(self.folder)["tactical"], {"N1CALL-9": {"tac": "MEDIC1"}})
        again = Engine(Config(callsign="N0CALL-7").validate(), self.folder)
        await again.start()
        try:
            self.assertEqual(again.tactical_names, {"N1CALL-9": "MEDIC1"})
        finally:
            await again.stop()

    async def test_received_only_when_allowed(self):
        self.assertTrue(Config().tactical_receive)  # on by default
        self.engine.config.tactical_receive = False
        self.radio("N2CALL", ":TACTICAL :AID3")
        self.assertEqual(self.engine.tactical_names, {})  # switched off: nothing
        self.engine.config.tactical_receive = True
        self.radio("N2CALL", ":TACTICAL :AID 3")  # (the same packet again within 30 s is a duplicate)
        self.assertEqual(self.engine.tacticals["N2CALL"], {"tac": "AID 3", "from": "N2CALL"})

    async def test_received_never_over_local(self):
        self.engine.config.tactical_receive = True
        self.engine.set_tactical("N1CALL-9", "MEDIC1")
        self.radio("N2CALL", ":TACTICAL :N1CALL-9=OTHER;N3CALL=SAG{12")
        self.assertEqual(self.engine.tactical_names, {"N1CALL-9": "MEDIC1", "N3CALL": "SAG"})
        self.radio("N2CALL", ":TACTICAL :N3CALL=")
        self.assertNotIn("N3CALL", self.engine.tactical_names)

    async def test_received_from_internet(self):
        self.engine.config.tactical_receive = True
        self.engine._on_is_line("N2CALL>APRS,TCPIP*,qAC,T2TEST::TACTICAL :Net Control")
        self.assertEqual(self.engine.tactical_names, {"N2CALL": "Net Control"})

    async def test_own_and_other_addressees_ignored(self):
        self.engine.config.tactical_receive = True
        self.engine._on_is_line("N0CALL-7>APRS,TCPIP*::TACTICAL :N1CALL=X")  # our own coming back
        self.radio("N2CALL", ":TACTICAL2:N1CALL=X")
        self.radio("N2CALL", ":N0CALL-7 :N1CALL=X{5")
        self.assertEqual(self.engine.tactical_names, {})

    async def test_send_goes_once_unnumbered(self):
        pairs = [(f"N{i}CALL-1{i}", f"Checkpoint {i}") for i in range(8)]
        n = await self.engine.send_tacticals(pairs, via="radio")
        await asyncio.sleep(0.05)
        self.assertEqual(n, len(self.infos))
        self.assertGreater(n, 1)
        for info in self.infos:
            self.assertTrue(info.startswith(":TACTICAL :"))
            self.assertNotIn("{", info)  # no message number: nobody acknowledges TACTICAL
            self.assertLessEqual(len(info) - 11, 67)
        self.assertFalse(self.engine.station.outgoing or any(
            m.state == "pending" for m in self.engine.station.outgoing.values()))


    def record_sends(self):
        sends = []

        async def send(to, text, via="both", path=None, want_ack=True):
            sends.append((to, text, via, want_ack))
        self.engine.send_aprs_message = send
        return sends

    async def test_clear_goes_the_way_it_was_sent(self):
        sends = self.record_sends()
        self.engine.set_tactical("N1CALL-9", "MEDIC1")
        self.assertEqual(await self.engine.clear_tactical("N1CALL-9"), "")  # never sent: cleared quietly
        self.assertEqual(sends, [])
        self.engine.set_tactical("N1CALL-9", "MEDIC1")
        await self.engine.send_tacticals([("N1CALL-9", "MEDIC1")], via="internet")
        self.assertEqual(self.engine.clear_sends("N1CALL-9"), "internet")
        self.engine.set_tactical("N1CALL-9", "MEDIC2")  # renamed, not sent: others still know MEDIC1
        self.assertEqual(self.engine.clear_sends("N1CALL-9"), "internet")
        self.assertEqual(await self.engine.clear_tactical("n1call-9"), "internet")
        self.assertEqual(sends[-1], ("TACTICAL", "N1CALL-9=", "internet", False))
        self.assertEqual(self.engine.tactical_names, {})
        self.assertEqual(await self.engine.clear_tactical("N1CALL-9"), "")  # nothing left to clear
        self.assertEqual(len(sends), 2)

    async def test_way_kept_across_restarts(self):
        self.record_sends()
        self.engine.set_tactical("N1CALL-9", "SAG1")
        await self.engine.send_tacticals([("N1CALL-9", "SAG1")], via="radio")
        await self.engine.save()
        again = Engine(Config(callsign="N0CALL-7").validate(), self.folder)
        await again.start()
        try:
            self.assertEqual(again.clear_sends("N1CALL-9"), "radio")
        finally:
            await again.stop()

    async def test_received_clears_quietly(self):
        self.engine.config.tactical_receive = True
        sends = self.record_sends()
        self.radio("N9CALL", ":TACTICAL :N1CALL-9=AID 3")
        self.assertEqual(self.engine.tactical_names, {"N1CALL-9": "AID 3"})
        self.assertEqual(self.engine.clear_sends("N1CALL-9"), "")
        self.assertEqual(await self.engine.clear_tactical("N1CALL-9"), "")
        self.assertEqual((sends, self.engine.tactical_names), ([], {}))


class TacticalFilterTest(unittest.TestCase):
    def test_only_tactical(self):
        try:
            from aprs_kiss_app.i18n import Translator
            from aprs_kiss_app.views.stationfilter import hidden_names, passes
        except ImportError:
            self.skipTest("flet is not installed")

        conf = Config(callsign="N0CALL-7").validate()
        with_tac = {"call": "N1CALL-9", "last_heard": 0, "path": ["WIDE1-1"], "last_rf": 1}
        without = {"call": "N2CALL", "last_heard": 0, "path": ["WIDE1-1"], "last_rf": 1}
        tacs = {"N1CALL-9": "MEDIC1"}
        self.assertTrue(passes(without, conf, 0, None, tacs))
        conf.tactical_only = True
        self.assertTrue(passes(with_tac, conf, 0, None, tacs))
        self.assertFalse(passes(without, conf, 0, None, tacs))
        self.assertFalse(passes(with_tac, conf, 0, None))  # no tactical callsigns at all: nothing
        self.assertIn("tactical only", hidden_names(Translator("en"), conf))


if __name__ == "__main__":
    unittest.main()
