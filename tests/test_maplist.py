"""The imported offline maps as the user keeps them: hidden, renamed, in an order of their own."""

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from aprs_kiss_core.config import Config  # noqa: E402
from aprs_kiss_core.maplist import NAME_MAX, MapList, moved  # noqa: E402

A, B, C = "/maps/a.mbtiles", "/maps/b.pmtiles", "/maps/č d.map"


class MapListTest(unittest.TestCase):
    def test_nothing_chosen(self):
        kept = MapList.load("")
        self.assertEqual((kept.hidden, kept.names, kept.listed([B, A])), (set(), {}, [B, A]))
        self.assertEqual(kept.dump(), "")

    def test_kept_over_a_restart(self):
        kept = MapList()
        kept.show(B, False)
        kept.rename(C, "  Hiking \n north ")
        kept.move([A, B, C], 2, 0)
        conf = Config.from_dict(Config(map_files="\n".join([A, B, C]), map_list=kept.dump()).to_dict()).validate()
        again = MapList.load(conf.map_list)
        self.assertEqual(again, kept)
        self.assertEqual((again.hidden, again.names), ({B}, {C: "Hiking north"}))
        self.assertEqual(again.listed(conf.map_paths), [C, A, B])
        self.assertEqual(conf.map_paths, [A, B, C])  # the order of drawing is not touched

    def test_settings_of_an_older_version(self):
        data = Config(map_files=f"{A}\n{B}").to_dict()
        del data["map_list"]
        conf = Config.from_dict(data)
        kept = MapList.load(conf.map_list)
        self.assertEqual((kept.hidden, kept.names, kept.listed(conf.map_paths)), (set(), {}, [A, B]))

    def test_damaged_hides_nothing(self):
        for text in ("{", "[]", "null", "7", '{"hidden": "x", "names": [1], "order": {"a": 1}}',
                     '{"hidden": [1, null], "names": {"a": 5, "b": " "}, "order": [2]}'):
            with self.subTest(text=text):
                self.assertEqual(MapList.load(text), MapList())

    def test_new_map_shown_and_last(self):
        kept = MapList(hidden={A}, order=[B, A])
        self.assertEqual(kept.listed([A, B, C]), [B, A, C])
        self.assertNotIn(C, kept.hidden)

    def test_removed_map_leaves_nothing(self):
        kept = MapList(hidden={A, B}, names={A: "One", B: "Two"}, order=[B, A])
        kept.keep([B])
        self.assertEqual(kept, MapList(hidden={B}, names={B: "Two"}, order=[B]))
        kept.keep([])
        self.assertEqual(kept.dump(), "")

    def test_the_apps_folder_renamed_by_an_update(self):
        old, new = "/x/OLD-ID/data/maps/", "/x/NEW-ID/data/maps/"
        kept = MapList(hidden={old + "a.mbtiles", A}, names={old + "set/b.map": "Mine"},
                       order=[old + "set/b.map", A, old + "a.mbtiles", old + "gone.mbtiles"])
        paths = [new + "a.mbtiles", A, new + "set/b.map"]
        kept.follow(paths)
        self.assertEqual(kept.hidden, {new + "a.mbtiles", A})
        self.assertEqual(kept.names, {new + "set/b.map": "Mine"})
        self.assertEqual(kept.listed(paths), [new + "set/b.map", A, new + "a.mbtiles"])
        same = kept.dump()
        kept.follow(paths)
        self.assertEqual(kept.dump(), same)

    def test_empty_name_is_the_original(self):
        kept = MapList()
        kept.rename(A, "x" * 200)
        self.assertEqual(len(kept.names[A]), NAME_MAX)
        kept.rename(A, "  ")
        self.assertEqual(kept.names, {})

    def test_moved(self):
        self.assertEqual(moved([A, B, C], 0, 2), [B, C, A])
        self.assertEqual(moved([A, B, C], 2, 1), [A, C, B])
        for old, new in ((-1, 0), (0, 3), (3, 0)):
            self.assertEqual(moved([A, B, C], old, new), [A, B, C])


if __name__ == "__main__":
    unittest.main()
