"""The APRS services of Messages › Services: groups, commands with arguments, recent stations."""

import unittest

from aprs_kiss_core import services
from aprs_kiss_core.services import GROUPS, SERVICES, Command, Slot

from aprs_kiss_app.i18n import TEXTS


def command(call: str, label: str) -> Command:
    """A service's command by its label or its word."""
    return next(c for c in services.BY_CALL[call].commands if (c.label or c.text) == label and c.slots)


class ServicesTest(unittest.TestCase):
    def test_every_service_in_a_group_with_texts(self):
        calls = [s.call for s in SERVICES]
        self.assertEqual(len(calls), len(set(calls)))
        for svc in SERVICES:
            self.assertIn(svc.group, GROUPS)
            self.assertTrue(svc.commands, svc.call)
            for lang in ("en", "cs"):
                self.assertIn(svc.key, TEXTS[lang])
                self.assertIn(svc.key + "_s", TEXTS[lang])
        for group in GROUPS:
            self.assertIn(f"svc_g_{group}", TEXTS["en"])
        self.assertEqual([g for g, _ in services.grouped()], list(GROUPS))
        self.assertTrue(all(members for _, members in services.grouped()))

    def test_every_argument_and_label_has_a_text(self):
        for lang in ("en", "cs"):
            for name in services.SLOT_NAMES:
                self.assertIn(f"svc_p_{name}", TEXTS[lang])
            for key in services.LABEL_KEYS:
                self.assertIn(key, TEXTS[lang])

    def test_commands_well_formed(self):
        for svc in SERVICES:
            for cmd in svc.commands:
                self.assertTrue(cmd.text.strip() or cmd.slots, (svc.call, cmd))
                self.assertLessEqual(len(cmd.build()), services.MAX_TEXT, cmd)
                for slot in cmd.slots:
                    if slot.default and slot.choices:
                        self.assertIn(slot.default, slot.choices, (svc.call, slot))
                    if slot.multi:
                        self.assertTrue(slot.choices)

    def test_build_plain(self):
        self.assertEqual(Command("nearest").build(), "nearest")
        self.assertEqual(Command("n 3 70cm").build({"x": "y"}), "n 3 70cm")

    def test_build_wxbot(self):
        form = command("WXBOT", "svc_c_forecast")
        self.assertEqual(form.build({"where": "Boston,MA", "when": "saturday night", "what": "full"}),
                         "Boston,MA saturday night full")
        self.assertEqual(form.build({"where": "KJFK", "what": "metar", "extra": "outnet"}), "KJFK metar outnet")
        self.assertEqual(form.build({}), "")  # nothing chosen: nothing to send
        self.assertEqual(form.missing({}), [])

    def test_build_repeat_filters(self):
        form = command("REPEAT", "nearest")
        self.assertEqual(form.build({}), "n 3 2m")  # the defaults
        self.assertEqual(form.build({"count": "5", "band": "70cm", "filter": "echolink dmr"}),
                         "n 5 70cm +echolink +dmr")
        self.assertNotIn("fm", form.slots[2].choices)  # "+fm" ends in m: REPEAT takes it for a band

    def test_build_wxreport(self):
        self.assertEqual(command("CA2RXU-15", "?HFR").build({}), "?HFR NE 3000")  # the defaults
        self.assertEqual(command("CA2RXU-15", "?HFR").build({"direction": "SW", "km": "8000"}), "?HFR SW 8000")
        self.assertEqual(command("CA2RXU-15", "W").build({"where": "Plzen"}), "W Plzen")
        self.assertEqual(command("CA2RXU-15", "W").missing({}), ["where"])

    def test_build_glued_and_prefixed(self):
        self.assertEqual(command("WLNK-1", "R").build({"number": "3"}), "R3")
        self.assertEqual(command("WLNK-1", "F").build({"number": "2", "address": "a@b.org"}), "F2 a@b.org")
        self.assertEqual(command("WLNK-1", "svc_c_alias").build({"name": "mom", "address": "a@b.org"}),
                         "A mom=a@b.org")
        self.assertEqual(command("MAIL", "svc_c_to_station").build({"call": "n1call", "text": "hi"}), "@N1CALL hi")
        self.assertEqual(command("MAIL", "svc_c_to_group").build({"group": "bigfoot", "text": "hi"}),
                         "#bigfoot hi")
        self.assertEqual(command("EMAIL-2", "svc_c_shortcut_list").build({"shortcut": "me"}), "me L")

    def test_missing_required(self):
        find = command("FIND", "")
        self.assertEqual(find.missing({}), ["call"])
        self.assertEqual(find.missing({"call": " "}), ["call"])
        self.assertEqual(find.missing({"call": "ok1sim"}), [])
        self.assertEqual(find.build({"call": "ok1sim-7"}), "OK1SIM-7")
        self.assertEqual(command("9M2PJU-4", "whereis").build({"call": "n0call"}), "whereis N0CALL")  # default "what"

    def test_multi_slot(self):
        cmd = Command("x", slots=(Slot("f", choices=("a", "b"), prefix="+", multi=True),))
        self.assertEqual(cmd.build({"f": "b a"}), "x +b +a")

    def test_find_by_call(self):
        self.assertIs(services.find("find"), services.BY_CALL["FIND"])
        self.assertIs(services.find(" email-2 "), services.BY_CALL["EMAIL-2"])
        self.assertIsNone(services.find("OK1SIM"))
        self.assertIsNone(services.find(None))

    def test_recent_partners(self):
        calls = ["ok1sim-7", "REPEAT", "OK1SIM-7", "#APRSThursday", "N0CALL", "N1CALL", "N2CALL", "N3CALL"]
        self.assertEqual(services.recent_partners(calls), ["OK1SIM-7", "N0CALL", "N1CALL", "N2CALL"])
        self.assertEqual(services.recent_partners(calls, limit=1), ["OK1SIM-7"])
        self.assertEqual(services.recent_partners([]), [])


if __name__ == "__main__":
    unittest.main()
