"""What runs after the start (computers), --start for one run only, and the APRS-IS filter typed in (#13)."""

import json
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from aprs_kiss_core import config as config_mod  # noqa: E402
from aprs_kiss_core import startmode  # noqa: E402
from aprs_kiss_core.config import Config, load_config, save_config  # noqa: E402
from aprs_kiss_core.engine import Engine  # noqa: E402


def ready(**kw) -> Config:
    return Config(callsign="N0CALL-7", licence_confirmed=True, **kw).validate()


class StartModeTest(unittest.TestCase):
    def test_modes(self):
        conf, tx, changed = startmode.apply(ready(), "tracker")
        self.assertTrue(conf.tracker_on and tx)
        self.assertIn("tracker_on", changed)
        conf, tx, _c = startmode.apply(ready(), "digi")
        self.assertEqual((conf.digi_mode, tx), ("fillin", True))
        conf, _tx, _c = startmode.apply(ready(digi_mode="wide"), "digi")
        self.assertEqual(conf.digi_mode, "wide")  # a mode set already stays
        conf, tx, _c = startmode.apply(ready(), "igate")
        self.assertTrue(conf.aprsis_enabled and conf.igate_rx)
        self.assertFalse(tx)  # receive-only iGate: nothing to transmit
        conf, tx, _c = startmode.apply(ready(igate_tx=True), "digigate")
        self.assertTrue(conf.igate_rx and conf.digi_mode == "fillin" and tx)
        conf, tx, _c = startmode.apply(ready(tak_enabled=True), "bbs")
        self.assertFalse(conf.bbs_enabled or tx)  # never switched on in the app (its sentence): not from here
        conf, tx, _c = startmode.apply(ready(bbs_sentence_ok=True, tak_enabled=True), "bbs")
        self.assertTrue(conf.bbs_enabled and tx and not conf.tak_enabled)
        conf, tx, changed = startmode.apply(ready(tracker_on=False), "last")
        self.assertEqual((conf.tracker_on, tx, changed), (False, False, {}))
        conf, tx, changed = startmode.apply(Config(), "tracker")  # no callsign yet: nothing
        self.assertEqual((conf.tracker_on, tx, changed), (False, False, {}))

    def test_igate_needs_the_licence_sentence(self):
        conf, _tx, _c = startmode.apply(Config(callsign="N0CALL").validate(), "igate")
        self.assertFalse(conf.aprsis_enabled)

    def test_arguments(self):
        self.assertEqual(startmode.from_args(["--start", "digi"]), "digi")
        self.assertEqual(startmode.from_args(["-x", "--start=BBS"]), "bbs")
        self.assertIsNone(startmode.from_args(["--start", "nonsense"]))
        self.assertIsNone(startmode.from_args([]))

    def test_one_run_only_is_not_saved(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = pathlib.Path(tmp.name)
        self.addCleanup(config_mod.SESSION_ONLY.clear)
        conf, _tx, changed = startmode.apply(ready(), "tracker")
        config_mod.SESSION_ONLY.update(changed)
        save_config(conf, folder)
        self.assertFalse(load_config(folder).tracker_on)  # as it was before this run
        conf.comment = "changed meanwhile"
        save_config(conf, folder)
        saved = json.loads((folder / "config.json").read_text())
        self.assertEqual((saved["tracker_on"], saved["comment"]), (False, "changed meanwhile"))


class FilterTest(unittest.TestCase):
    def test_filter_typed_in_wins_and_is_kept_per_server(self):
        conf = Config(callsign="N0CALL", aprsis_filter="  m/100   t/n\n-p/CW ", aprsis_host="firenet.aprs2.net").validate()
        self.assertEqual(conf.aprsis_filter, "m/100 t/n -p/CW")
        conf.keep_is_filter()
        self.assertEqual(conf.is_filter_for("FIRENET.aprs2.net"), "m/100 t/n -p/CW")
        self.assertEqual(conf.is_filter_for("euro.aprs2.net"), "")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        e = Engine(conf, pathlib.Path(tmp.name))
        self.assertEqual(e._is_area(), "m/100 t/n -p/CW")  # no position: no weather alerts asked for
        conf.latitude, conf.longitude = 36.16, -86.78  # in the US: the weather alerts' messages too
        self.assertEqual(e._is_area(), "m/100 t/n -p/CW g/NWS*/SKY*")
        self.assertEqual(conf.aprsis_filter, "m/100 t/n -p/CW")  # what was typed stays as it is
        conf.aprsis_filter = "m/100 g/NWS*"  # the alerts asked for already, their statements not
        self.assertEqual(e._is_area(), "m/100 g/NWS* g/SKY*")
        conf.aprsis_filter = "m/100 g/NWS*/SKY*"
        self.assertEqual(e._is_area(), "m/100 g/NWS*/SKY*")
        e2 = Engine(Config(callsign="N0CALL", latitude=50.0, longitude=13.0, aprsis_radius_km=30).validate(), pathlib.Path(tmp.name))
        self.assertTrue(e2._is_area().startswith("r/50.000/13.000/30"))

    def test_weather_alert_messages_asked_for_while_alerts_are_on(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = pathlib.Path(tmp.name)
        auto = Engine(Config(callsign="N0CALL", latitude=36.16, longitude=-86.78, aprsis_radius_km=30).validate(), folder)
        self.assertEqual(auto._is_area(), "r/36.160/-86.780/30 g/BLN*/NWS*/SKY*")
        auto.config.nws_alerts = False
        self.assertEqual(auto._is_area(), "r/36.160/-86.780/30 g/BLN*")
        europe = Engine(Config(callsign="N0CALL", latitude=50.0, longitude=13.0, aprsis_radius_km=30).validate(), folder)
        self.assertEqual(europe._is_area(), "r/50.000/13.000/30 g/BLN*")  # far from the US: not asked for
        europe.config.aprsis_filter = "m/100 t/n"
        self.assertEqual(europe._is_area(), "m/100 t/n")
        typed = Engine(Config(callsign="N0CALL", latitude=36.16, longitude=-86.78,
                              aprsis_filter="t/n g/NWS-*/NWS_*").validate(), folder)
        self.assertEqual(typed._is_area(), "t/n g/NWS-*/NWS_* g/SKY*")  # asks for the alerts already: their statements added
        typed.config.nws_alerts = False
        typed.config.aprsis_filter = "m/100 t/n"
        self.assertEqual(typed._is_area(), "m/100 t/n")  # alerts off: the typed filter alone


if __name__ == "__main__":
    unittest.main()
