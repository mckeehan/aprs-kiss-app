import os
import unittest
from unittest import mock

from aprs_kiss_app import i18n
from aprs_kiss_core.units import Units, system_distance, system_pressure, system_temperature


class UnitsTest(unittest.TestCase):
    def test_metric(self):
        u = Units("km", "C", comma=True)
        self.assertEqual(u.distance_text(0.35), "350 m")
        self.assertEqual(u.distance_text(4.254), "4,25 km")
        self.assertEqual(u.distance_short(12.4), "12 km")
        self.assertEqual(u.speed(90), "90 km/h")
        self.assertEqual(u.temperature_text(4.8), "4,8 °C")
        self.assertEqual(u.reach_choices(), ((20, "20"), (50, "50"), (100, "100")))
        self.assertEqual(u.choice(5), "5 km")
        self.assertEqual(Units("mi").choice(5), "3.1 mi")

    def test_imperial(self):
        u = Units("mi", "F")
        self.assertEqual(u.distance_text(0.1), "330 ft")
        self.assertEqual(u.distance_text(16.09344), "10.0 mi")
        self.assertEqual(u.distance_short(4.0), "2.5 mi")
        self.assertEqual(u.speed(100), "62 mph")
        self.assertEqual(u.length(100), "328 ft")
        self.assertEqual(u.temperature_text(0), "32.0 °F")
        self.assertEqual(u.temperature_text(-40), "-40.0 °F")
        self.assertEqual(u.reach_choices(), ((16, "10"), (48, "30"), (97, "60")))
        self.assertAlmostEqual(u.to_km(u.from_km(50)), 50)

    def test_reach_nearest(self):
        self.assertEqual([Units("km").reach_nearest(km) for km in (0, 20, 48, 150, 500)], [0, 20, 50, 100, 100])
        self.assertEqual([Units("mi").reach_nearest(km) for km in (0, 16, 50, 150, 500)], [0, 16, 48, 97, 97])

    def test_rain(self):
        self.assertEqual(Units("km").rain(2.54), "2.5 mm")
        self.assertEqual(Units("km", comma=True).rain(2.54), "2,5 mm")
        self.assertEqual(Units("mi").rain(2.54), "0.10 in")

    def test_pressure(self):
        self.assertEqual(Units().pressure_text(1013.25), "1013 hPa")
        self.assertEqual(Units(pressure="inHg").pressure_text(1013.25), "29.92 inHg")
        self.assertEqual(Units(comma=True, pressure="inHg").pressure_text(1013.25), "29,92 inHg")
        self.assertEqual([system_pressure(c) for c in ("US", "GB", "AU", "CZ", None)],
                         ["inHg", "hPa", "hPa", "hPa", "hPa"])
        self.assertEqual(Units.choose("", "", "US").pressure, "inHg")
        self.assertEqual(Units.choose("", "", "US", pressure="hPa").pressure, "hPa")

    def test_system_default(self):
        self.assertEqual((system_distance("US"), system_temperature("US")), ("mi", "F"))
        self.assertEqual((system_distance("GB"), system_temperature("GB")), ("mi", "C"))
        self.assertEqual((system_distance("CZ"), system_temperature("CZ")), ("km", "C"))
        self.assertEqual((system_distance(None), system_temperature(None)), ("km", "C"))
        us = {"pressure": "inHg", "date_format": "mdy", "clock": "12", "country": "US"}
        self.assertEqual(Units.choose("", "", "US"), Units("mi", "F", **us))
        self.assertEqual(Units.choose("km", "", "US"), Units("km", "F", **us))

    def test_dates_and_clock(self):
        import datetime as dt
        ts = dt.datetime(2026, 11, 28, 14, 30, 5).timestamp()
        cz, us, gb, se = (Units.choose("", "", c) for c in ("CZ", "US", "GB", "SE"))
        self.assertEqual([u.date_text(ts) for u in (cz, us, gb, se)],
                         ["28.11.2026", "11/28/2026", "28/11/2026", "2026-11-28"])
        self.assertEqual([u.date_text(ts, year=False) for u in (cz, us)], ["28.11.", "11/28"])
        self.assertEqual((cz.time_text(ts), us.time_text(ts), us.time_text(ts, seconds=True)),
                         ("14:30", "2:30 PM", "2:30:05 PM"))
        self.assertEqual(Units(clock="12").time_text(dt.datetime(2026, 1, 1, 0, 5).timestamp()), "12:05 AM")
        day = dt.datetime(2027, 5, 10).timestamp()
        self.assertEqual([u.parse_date(t) for u, t in ((cz, "10.5.2027"), (us, "5/10/2027"), (gb, "10/05/2027"),
                                                         (se, "2027-05-10"), (us, "2027-05-10"))], [day] * 5)
        self.assertEqual(us.parse_date("5/10/2027", end=True), dt.datetime(2027, 5, 11).timestamp())
        self.assertEqual(Units.choose("", "", "US", date_format="dmy").date_text(ts), "28.11.2026")  # chosen
        self.assertEqual(Units.choose("", "", None, language="en").date_format, "mdy")
        self.assertEqual(Units.choose("", "", None, language="cs").date_format, "dmy")
        self.assertEqual((us.calendar_locale("en"), gb.calendar_locale("en"), cz.calendar_locale("cs")),
                         (("en", "US"), ("en", "GB"), ("cs", "CZ")))
        self.assertEqual(Units.choose("", "", "US", date_format="dmy").calendar_locale("en"), ("en", "GB"))
        self.assertTrue(us.week_starts_sunday)
        self.assertFalse(cz.week_starts_sunday)
        with self.assertRaises(ValueError):
            cz.parse_date("31.2.2027")

    def test_country_from_the_environment(self):
        with mock.patch.object(i18n, "DEVICE_COUNTRY", None), \
                mock.patch.dict(os.environ, {"LC_MEASUREMENT": "", "LC_ALL": "", "LANG": "en_US.UTF-8"}):
            self.assertEqual(i18n.system_country(), "US")
        with mock.patch.object(i18n, "DEVICE_COUNTRY", "GB"):
            self.assertEqual(i18n.system_country(), "GB")

    def test_parse_date_overflow_raises_value_error(self):
        with self.assertRaises(ValueError):
            Units().parse_date("9999-12-31", end=True)


if __name__ == "__main__":
    unittest.main()
