"""The in-app help (aprs_kiss_app.manual): both manuals have the same chapters, search and chapter lookup."""

import unittest

try:
    import flet  # noqa: F401
except ImportError:
    raise unittest.SkipTest("flet is not installed") from None

from aprs_kiss_app import manual
from aprs_kiss_app.i18n import TEXTS


class ManualTest(unittest.TestCase):
    def test_both_languages_have_the_same_chapters(self):
        cs, en = manual.chapters("cs"), manual.chapters("en")
        self.assertGreater(len(en), 25)
        self.assertEqual(len(cs), len(en))
        for (_t1, b1), (_t2, b2) in zip(cs, en):
            self.assertTrue(b1 and b2)

    def test_other_languages_read_english(self):
        self.assertEqual(manual.chapters("de"), manual.chapters("en"))

    def test_search_ignores_accents_and_case(self):
        found = manual.find("cs", "PRIJEM soubor")
        self.assertTrue(found)
        self.assertTrue(all("soubor" in manual.plain(manual.chapters("cs")[i][1]) for i in found))
        self.assertEqual(manual.find("cs", ""), list(range(len(manual.chapters("cs")))))
        self.assertEqual(manual.find("en", "xyzzy"), [])

    def test_settings_chapter(self):
        self.assertTrue(manual.chapters("cs")[manual.settings_chapter("cs")][0].startswith("Nastavení"))
        self.assertTrue(manual.chapters("en")[manual.settings_chapter("en")][0].startswith("Settings"))

    def test_each_settings_block_opens_its_own_chapter(self):
        for lang in ("cs", "en", "de", "uk"):  # German and Ukrainian read the English manual
            texts = TEXTS.get(lang, {})
            for key in manual.SECTION_KEYS:
                title = texts.get(key, TEXTS["en"][key])
                with self.subTest(lang=lang, key=key):
                    i = manual.section_chapter(lang, title)
                    self.assertIsNotNone(i)
                    self.assertIn(TEXTS["cs" if lang == "cs" else "en"][key].split(" (")[0],
                                  manual.chapters(lang)[i][0])
            for literal in ("VARA · Data2G", "SmartBeaconing"):  # blocks named the same in every language
                self.assertIsNotNone(manual.section_chapter(lang, literal))
        self.assertIsNone(manual.section_chapter("cs", "Nic takového"))

    def test_every_settings_block_has_a_chapter(self):
        titles = [t for t, _b in manual.chapters("cs")]
        for key in manual.SECTION_KEYS:
            name = TEXTS["cs"][key]
            self.assertTrue(any(name.split(" (")[0] in t for t in titles), name)

    def test_every_block_in_settings_has_its_question_mark(self):
        """Each block Settings builds (_section(t("…"), …)) is in SECTION_KEYS, so its ? opens its chapter in
        every language – a new block without one fails here."""
        import re  # noqa: PLC0415
        from pathlib import Path  # noqa: PLC0415

        source = (Path(manual.__file__).parent / "views" / "settings.py").read_text(encoding="utf-8")
        keys = set(re.findall(r'_section\(t\("(\w+)"\)', source))
        self.assertGreater(len(keys), 10)
        self.assertEqual(keys - set(manual.SECTION_KEYS), set())
        for lang in TEXTS:
            for key in keys:
                with self.subTest(lang=lang, key=key):
                    self.assertIsNotNone(manual.section_chapter(lang, TEXTS[lang].get(key, TEXTS["en"][key])))


if __name__ == "__main__":
    unittest.main()
