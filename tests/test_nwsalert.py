"""Weather service alerts: their level, end, kind and areas, and how the bulletin board keeps them."""

import calendar
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from aprs_kiss_core import bulletins as bln  # noqa: E402
from aprs_kiss_core import nwsalert  # noqa: E402
from aprs_kiss_core.parser import parse  # noqa: E402

NOW = calendar.timegm((2026, 12, 6, 18, 0, 0))


class ParseTest(unittest.TestCase):
    def test_compressed_every_area_kept(self):
        a = nwsalert.parse("NWS-WARN", "061930z,TORNADO,ALC043,ALC095{H00AA", NOW)
        self.assertEqual(a, {"level": "warn", "kind": "TORNADO", "ends": calendar.timegm((2026, 12, 6, 19, 30, 0)),
                             "guessed": False, "areas": ["ALC043", "ALC095"], "seq": "H00AA"})

    def test_ranges_and_lists(self):
        self.assertEqual(nwsalert.areas_of("ARZ003>007-012"),
                         ["ARZ003", "ARZ004", "ARZ005", "ARZ006", "ARZ007", "ARZ012"])
        self.assertEqual(nwsalert.areas_of("AL_C043>C045"), ["ALC043", "ALC044", "ALC045"])
        self.assertEqual(nwsalert.areas_of("NY_Z031"), ["NYZ031"])
        self.assertEqual(nwsalert.areas_of("TORNADO"), [])
        self.assertEqual(nwsalert.areas_of("ALC045>043"), [])  # backwards: not trusted
        self.assertEqual(nwsalert.areas_of("ALC001>999"), [])  # too many

    def test_aprs_is_net_examples(self):
        # aprs-is.net/wx: numbers without their leading zeros, and a list going on into another state
        self.assertEqual(nwsalert.areas_of("COZ91-92-KSZ27>29-41-42"),
                         ["COZ091", "COZ092", "KSZ027", "KSZ028", "KSZ029", "KSZ041", "KSZ042"])
        self.assertEqual(nwsalert.areas_of("TXC67-183-203-315-459-LAC17"),
                         ["TXC067", "TXC183", "TXC203", "TXC315", "TXC459", "LAC017"])
        a = nwsalert.parse("NWS_WARN", "061930z,FLOOD,COZ91-92-KSZ27>29-41-42{1A2AA", NOW)
        self.assertEqual((a["level"], a["kind"], len(a["areas"]), a["seq"]), ("warn", "FLOOD", 7, "1A2AA"))

    def test_as_sent_on_aprs_is(self):
        # both forms of one alert, as the NWS feed on APRS-IS sent them (10 Dec 2026)
        plain = nwsalert.parse("NWS-WARN", "110400z,FLOOD,FL_C069,FL_C127{300AA", NOW)
        packed = nwsalert.parse("NWS_WARN", "110400z,FLOOD,FLC069-127{300AA", NOW)
        self.assertEqual(plain, packed)
        self.assertEqual(packed["areas"], ["FLC069", "FLC127"])
        storm = nwsalert.parse("NWS_WARN", "110400z,Storm Warning,PKZ413{fZ3AA", NOW)
        self.assertEqual((storm["kind"], storm["areas"]), ("STORM WARNING", ["PKZ413"]))

    def test_not_area_lists(self):
        for field in ("FLOOD2", "SEVERE_WEATHER", "123", "COZ91-", "ALC043--5", "COZ91>KSZ95", "AL_C043>Z045"):
            self.assertEqual(nwsalert.areas_of(field), [], field)

    def test_plain_form_several_fields(self):
        a = nwsalert.parse("NWS-WATCH", "070300z,WINTER_STORM,NY_Z031>Z032,NY_Z036", NOW)
        self.assertEqual((a["level"], a["areas"]), ("watch", ["NYZ031", "NYZ032", "NYZ036"]))
        self.assertEqual(nwsalert.kind_text(a["kind"]), "Winter storm")

    def test_levels(self):
        for addr, level in (("NWS-WARN", "warn"), ("NWS-CIVIL", "warn"), ("NWS-WATCH", "watch"),
                            ("NWS-ADVIS", "advisory"), ("NWS-CANCL", "cancel"), ("NWS-TEST", "test"),
                            ("NWS-OTHER", "")):
            self.assertEqual(nwsalert.level_of(addr), level, addr)
        self.assertIsNone(nwsalert.parse("BLN1", "061930z,TORNADO,ALC043", NOW))
        self.assertIsNone(nwsalert.parse("NWS-WARN", "Flood waters rising", NOW))  # not in the alert form

    def test_no_end_time_lasts_a_day(self):
        a = nwsalert.parse("NWS-ADVIS", "WIND,CA_Z007{B12", NOW)
        self.assertEqual((a["kind"], a["areas"], a["ends"], a["guessed"]), ("WIND", ["CAZ007"], NOW + 86400, True))
        self.assertEqual(nwsalert.parse("NWS-WARN", "TNC093,TNC155", NOW)["areas"], ["TNC093", "TNC155"])

    def test_a_cancel_by_its_kind(self):
        a = nwsalert.parse("NWS-ADVIS", "071200z,WIND_ADVIS_CANCEL,CA_Z007", NOW)
        self.assertEqual(a["level"], "cancel")  # CANCEL in the kind, whatever the addressee

    def test_what_a_cancel_ends(self):
        warn = nwsalert.parse("NWS-ADVIS", "071200z,WIND,CAZ007,CAZ008{B12AA", NOW)
        same_number = nwsalert.parse("NWS-CANCL", "071200z,WIND_ADVIS_CANCEL,CAZ007{B12AB", NOW)
        self.assertTrue(nwsalert.cancels(same_number, warn))  # another kind, the same number: it is the one
        other = nwsalert.parse("NWS-CANCL", "071200z,WIND,CAZ007{C99AA", NOW)
        self.assertFalse(nwsalert.cancels(other, warn))  # another alert's cancel
        elsewhere = nwsalert.parse("NWS-CANCL", "071200z,WIND,CAZ050{B12AB", NOW)
        self.assertFalse(nwsalert.cancels(elsewhere, warn))  # no area in common
        no_numbers = (nwsalert.parse("NWS-ADVIS", "071200z,WIND,CAZ007", NOW),
                      nwsalert.parse("NWS-CANCL", "071200z,WIND_ADVIS_CANCEL,CAZ007", NOW),
                      nwsalert.parse("NWS-CANCL", "071200z,WINDY,CAZ007", NOW))
        self.assertTrue(nwsalert.cancels(no_numbers[1], no_numbers[0]))  # WIND → WIND_ADVIS_CANCEL
        self.assertFalse(nwsalert.cancels(no_numbers[2], no_numbers[0]))

    def test_end_in_the_nearest_month(self):
        self.assertEqual(nwsalert.end_time("302359z", NOW), calendar.timegm((2026, 11, 30, 23, 59, 0)))
        early = calendar.timegm((2026, 12, 31, 23, 0, 0))
        self.assertEqual(nwsalert.end_time("010300z", early), calendar.timegm((2027, 1, 1, 3, 0, 0)))
        self.assertIsNone(nwsalert.end_time("321200z", NOW))


class BoardTest(unittest.TestCase):
    def packet(self, line):
        return {**parse(line), "received_at": NOW}

    def test_from_packet_keeps_the_alert(self):
        item = bln.from_packet(self.packet("HUNTOR>APRS,qAO,N0CALL-WX::NWS-WARN :061930z,TORNADO,ALC043,ALC095{H00AA"))
        self.assertEqual(item["text"], "061930z,TORNADO,ALC043,ALC095")
        self.assertEqual(item["alert"]["areas"], ["ALC043", "ALC095"])

    def test_two_warnings_of_one_sender_both_kept_and_cancel_removes_one(self):
        board = bln.Board()
        for line in ("HUNTOR>APRS::NWS-WARN :061930z,TORNADO,ALC043,ALC095{H00AA",
                     "HUNTOR>APRS::NWS-WARN :061945z,TORNADO,ALC103{H00AB",
                     "HUNTOR>APRS::NWS-WARN :061930z,TORNADO,ALC043,ALC095{H00AA"):  # a repeat
            board.add(bln.from_packet(self.packet(line)), NOW, "internet")
        self.assertEqual(len(board.heard), 2)
        board.add(bln.from_packet(self.packet("HUNTOR>APRS::NWS-CANCL:061930z,TORNADO,ALC043,ALC095{H00AC")),
                  NOW + 60, "internet")
        self.assertEqual(sorted(e["addressee"] for e in board.heard), ["NWS-CANCL", "NWS-WARN"])
        self.assertEqual([e["alert"]["areas"] for e in board.heard if e["addressee"] == "NWS-WARN"], [["ALC103"]])

    def test_a_cancel_ends_only_its_areas_and_a_late_copy_stays_off(self):
        board = bln.Board()
        board.add(bln.from_packet(self.packet("SFONPW>APRS::NWS-ADVIS:071200z,WIND,CA_Z007,CA_Z008{B12AA")),
                  NOW, "internet")
        board.add(bln.from_packet(self.packet("SFONPW>APRS::NWS-CANCL:071200z,WIND_ADVIS_CANCEL,CA_Z007{B12AB")),
                  NOW + 60, "internet")
        advis = [e for e in board.heard if e["addressee"] == "NWS-ADVIS"]
        self.assertEqual(advis[0]["alert"]["areas"], ["CAZ008"])  # Z007 cancelled, Z008 still on
        late = bln.from_packet(self.packet("SFONPW>APRS::NWS-ADVIS:071300z,WIND,CA_Z007,CA_Z008{B12AA"))
        board.add(late, NOW + 120, "internet")  # a copy (a new end) heard after the cancel
        advis = [e for e in board.heard if e["addressee"] == "NWS-ADVIS"]
        self.assertEqual([e["alert"]["areas"] for e in advis], [["CAZ008"]])
        self.assertIsNone(board.add(bln.from_packet(self.packet(
            "SFONPW>APRS::NWS-ADVIS:071200z,WIND,CA_Z007{B12AA")), NOW + 180, "internet"))  # only Z007: stays off
        stored = bln.Board()
        stored.load(board.state(), NOW + 200)
        self.assertEqual(len(stored.cancels), 1)  # remembered over a restart
        stored.expire(NOW + 2 * 86400)
        self.assertEqual(stored.cancels, [])

    def test_nws_dash_and_underscore_are_one_alert(self):
        board = bln.Board()
        text = "070030z,FLASH_FLOOD,TNC003,TNC015{A1B2C"
        first = board.add(bln.from_packet(self.packet(f"OHXFFW>APRS::NWS-WARN :{text}")), NOW, "internet")
        again = board.add(bln.from_packet(self.packet(f"OHXFFW>APRS::NWS_WARN :{text}")), NOW + 5, "internet")
        self.assertIsNotNone(first)
        self.assertIsNone(again)  # the same alert in its other form: a repeat
        self.assertEqual([(e["addressee"], e["count"]) for e in board.heard], [("NWS-WARN", 2)])

    def test_duplicates_stored_by_older_versions_merged(self):
        old = bln.Board()
        for addr in ("NWS_WARN", "NWS-WARN", "NWS_WARN"):  # stored before the fix: kept apart
            item = bln.from_packet(self.packet("OHXFFW>APRS::NWS-WARN :070030z,FLASH_FLOOD,TNC003"))
            item["addressee"], item["key"] = addr, f"{addr}|{nwsalert.key(item['alert'])}"
            old.heard.append({**item, "time": NOW, "last": NOW, "count": 1, "via": "internet", "read": False})
        board = bln.Board()
        board.load(old.state(), NOW)
        self.assertEqual([(e["addressee"], e["key"]) for e in board.heard],
                         [("NWS-WARN", "NWS-WARN|FLASH_FLOOD|TNC003")])

    def test_ends_and_shown_without_a_sender_position(self):
        board = bln.Board()
        entry = board.add(bln.from_packet(self.packet("HUNTOR>APRS::NWS-WARN :061930z,TORNADO,ALC043")), NOW,
                          "internet")
        self.assertTrue(board.shown(entry, 150))  # HUNTOR has no position: the alert is shown anyway
        self.assertFalse(board.shown({**entry, "km": 900}, 150))
        self.assertFalse(board.expire(NOW + 3600))
        self.assertTrue(board.expire(NOW + 2 * 3600))  # 19:30 has passed
        self.assertEqual(board.heard, [])

    def test_delete_only_that_alert(self):
        board = bln.Board()
        for line in ("HUNTOR>APRS::NWS-WARN :061930z,TORNADO,ALC043", "HUNTOR>APRS::NWS-WARN :061930z,TORNADO,ALC103"):
            board.add(bln.from_packet(self.packet(line)), NOW, "internet")
        board.remove("HUNTOR", "NWS-WARN", board.heard[0]["key"])
        self.assertEqual([e["alert"]["areas"] for e in board.heard], [["ALC103"]])


if __name__ == "__main__":
    unittest.main()
