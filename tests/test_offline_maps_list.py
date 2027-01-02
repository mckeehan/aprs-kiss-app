"""Settings › Offline maps: maps shown and hidden, renamed and put in order, and what the map then draws."""

import asyncio
import json
import pathlib
import sqlite3
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.request
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from aprs_kiss_core.config import Config  # noqa: E402
from aprs_kiss_core.maplist import MapList  # noqa: E402
from aprs_kiss_core.tilemaps import MapError  # noqa: E402

try:
    import flet as ft
    import flet_map as fm

    from aprs_kiss_app import offline_map
    from aprs_kiss_app.app import App
    from aprs_kiss_app.i18n import Translator
    from aprs_kiss_app.views.map_source import MapSourceButton
    from aprs_kiss_app.views.settings import SettingsView
except ImportError:  # the CI's core-only install has no Flet
    ft = fm = offline_map = App = Translator = MapSourceButton = SettingsView = None

PNG = b"\x89PNG\r\n\x1a\n" + b"tile"


def make_map(path: pathlib.Path, name: str, top: int, bounds: str = "10,40,20,50") -> str:
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE metadata (name TEXT, value TEXT)")
    db.execute("CREATE TABLE tiles (zoom_level INTEGER, tile_column INTEGER, tile_row INTEGER, tile_data BLOB)")
    db.executemany("INSERT INTO metadata VALUES (?, ?)", [("name", name), ("format", "png"), ("bounds", bounds)])
    db.executemany("INSERT INTO tiles VALUES (?, 0, 0, ?)", [(z, PNG) for z in (4, top)])
    db.commit()
    db.close()
    return str(path)


class Page:
    def __init__(self):
        self.tasks = []

    def run_task(self, func, *args):
        self.tasks.append(func(*args))


@unittest.skipIf(SettingsView is None, "flet is not installed")
class Case(unittest.IsolatedAsyncioTestCase):
    """The settings block and the real App methods it uses, without a screen."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(offline_map.set_custom_maps, [])  # closes the files before the folder goes (Windows)
        self.dir = pathlib.Path(tmp.name)
        self.maps = self.dir / "maps"
        self.maps.mkdir()
        # the same depth and area for two of them: a tie, decided by the order of the files
        self.wide = make_map(self.maps / "wide.mbtiles", "Wide", 8, "0,30,30,60")
        self.tie1 = make_map(self.maps / "tie1.mbtiles", "Tie 1", 12)
        self.tie2 = make_map(self.maps / "tie2.mbtiles", "Tie 2", 12)
        self.paths = [self.wide, self.tie1, self.tie2]

    async def start(self, **conf):
        """As after the start of the app: the maps opened, the block built."""
        config = Config(map_offline=True, **{"map_files": "\n".join(self.paths), **conf})
        app = types.SimpleNamespace(t=Translator("en"), folder=self.dir, page=Page(), mobile=False, views=[],
                                    engine=types.SimpleNamespace(config=config), no_internet=False,
                                    redrawn=0, saved=0, dialogs=[], update_shown=lambda: None)
        app.save_config_soon = lambda: setattr(app, "saved", app.saved + 1)
        app.base_maps_changed = lambda: setattr(app, "redrawn", app.redrawn + 1)
        app.show_dialog, app.pop_dialog = app.dialogs.append, lambda: app.dialogs.pop()
        for name in ("set_map_files", "set_map_list", "has_imported_maps", "imported_maps_hidden", "wanted_map_mode",
                     "map_mode", "imported_shown", "offline_map", "set_map_mode"):
            setattr(app, name, types.MethodType(getattr(App, name), app))
        offline_map.set_custom_maps(config.map_paths, config.map_auto_order, MapList.load(config.map_list).hidden)
        self.app, self.config = app, config
        self.view = SettingsView.__new__(SettingsView)
        self.view.app = app
        self.view._maps_section()
        self.base = offline_map.BaseMap(fm.MarkerLayer(markers=[]), (45, 15), 6)

    def drawn(self) -> list[str]:
        """The imported tile maps on the map, bottom first."""
        layers = self.base.layers(self.app.offline_map(), self.app.imported_shown())
        names = {url: source.name for url, source in offline_map._custom}
        return [names[la.url_template] for la in layers if isinstance(la, fm.TileLayer) and la.url_template in names]

    def rows(self) -> list:
        return [row.content.controls for row in self.view.maps_list.controls]

    def texts(self) -> list[tuple[str, str]]:
        return [tuple(text.value for text in row[2].controls) for row in self.rows()]

    def eye(self, i: int) -> None:
        self.rows()[i][1].on_click(None)

    async def tasks(self) -> None:
        while self.app.page.tasks:
            await self.app.page.tasks.pop(0)

    async def drag(self, old: int, new: int) -> None:
        await self.view.maps_list.on_reorder(types.SimpleNamespace(old_index=old, new_index=new))


class ImportPdfTest(Case):
    """A PDF map: converted in a thread, with its progress and a way to stop."""

    async def asyncSetUp(self):
        await self.start(map_files="")
        self.app._closing, self.app.toasts, self.app.update_shown = False, [], self.seen
        self.app.toast = lambda text, **_kw: self.app.toasts.append(text)
        self.states, self.go = [], threading.Event()
        picker = mock.Mock(pick_files=mock.AsyncMock(return_value=[
            types.SimpleNamespace(path=str(self.dir / "trail.pdf"), name="trail.pdf")]))
        patch = mock.patch.object(ft, "FilePicker", return_value=picker)
        patch.start()
        self.addCleanup(patch.stop)

    def seen(self):
        view = self.view
        self.states.append((view.maps_busy.visible, view.maps_import.disabled, view.maps_cancel.visible,
                            view.maps_busy_text.value))

    def convert(self, source, maps_dir, _keep, progress):
        while progress(0.42) and not self.go.is_set():
            time.sleep(0.01)
        if not progress(0.5):
            raise MapError("cancelled")
        return [pathlib.Path(make_map(maps_dir / "trail.mbtiles", "Trail", 12))]

    async def run_import(self, meanwhile):
        with mock.patch("aprs_kiss_core.tilemaps.import_file", side_effect=self.convert):
            work = asyncio.ensure_future(self.view._import_maps(None))
            for _ in range(300):
                if self.view.maps_cancel.visible:
                    break
                await asyncio.sleep(0.02)
            self.assertEqual(self.states[-1], (True, True, True, "trail.pdf: converting, 42 %"))
            meanwhile()
            await asyncio.wait_for(work, 10)
        self.assertFalse(self.view.maps_busy.visible)
        self.assertFalse(self.view.maps_import.disabled)

    async def test_import_then_remove(self):
        await self.run_import(self.go.set)
        path = self.maps / "trail.mbtiles"
        self.assertEqual(self.config.map_paths, [str(path)])
        self.assertEqual(self.texts()[0][0], "Trail")
        self.assertEqual(self.drawn(), ["Trail"])
        await self.view._remove_map(str(path))
        self.assertFalse(path.exists())
        self.assertEqual(self.config.map_paths, [])

    async def test_cancel(self):
        await self.run_import(lambda: self.view._cancel_import(None))
        self.assertEqual(self.config.map_paths, [])
        self.assertEqual(self.app.toasts, [])  # the user's own wish: no error

    async def test_refused(self):
        with mock.patch("aprs_kiss_core.tilemaps.import_file", side_effect=MapError("nogeo")):
            await self.view._import_maps(None)
        self.assertEqual(self.app.toasts, ["trail.pdf: " + Translator("en")("map_err_nogeo")])


class DrawingTest(Case):
    async def test_all_shown_as_before(self):
        await self.start()
        self.assertEqual(self.drawn(), ["Wide", "Tie 2", "Tie 1"])  # the most detailed on top; a tie: the first
        self.assertEqual(self.texts(), [("Wide", "zoom 4–8"), ("Tie 1", "zoom 4–12"), ("Tie 2", "zoom 4–12")])

    async def test_a_hidden_map_is_not_drawn_nor_credited(self):
        await self.start()
        self.eye(1)
        self.assertEqual(self.drawn(), ["Wide", "Tie 2"])
        self.assertNotIn("Tie 1", self.base.credit_text.value)
        self.assertEqual((self.app.redrawn, self.app.saved), (1, 1))  # at once, no Save
        self.eye(1)
        self.assertEqual(self.drawn(), ["Wide", "Tie 2", "Tie 1"])

    async def test_showing_one_again_keeps_the_layers_of_the_others(self):
        await self.start()
        self.drawn()
        before = dict(self.base._custom)
        self.eye(1)
        self.drawn()
        for url, layer in self.base._custom.items():
            self.assertIs(layer, before[url])  # not loaded anew

    async def test_the_list_order_changes_nothing_on_the_map(self):
        await self.start()
        before = self.drawn()
        for old, new in ((0, 2), (0, 1), (2, 0)):  # also with the two that tie the other way round
            await self.drag(old, new)
            self.assertEqual(self.drawn(), before)
        self.assertEqual(self.app.redrawn, 0)
        self.assertEqual(self.config.map_paths, self.paths)
        self.assertEqual([t[0] for t in self.texts()], ["Wide", "Tie 2", "Tie 1"])

    async def test_hidden_after_a_restart(self):
        await self.start(map_list=json.dumps({"hidden": [self.tie1, self.wide]}))
        self.assertEqual(self.drawn(), ["Tie 2"])
        self.assertEqual(self.texts()[0], ("Wide", "zoom 4–8"))  # still told what it is

    async def test_order_by_hand_among_the_shown(self):
        await self.start(map_auto_order=False)
        self.assertEqual(self.drawn(), ["Tie 2", "Tie 1", "Wide"])  # the first in the list on top
        self.eye(1)
        self.assertEqual(self.drawn(), ["Tie 2", "Wide"])

    async def test_all_hidden_is_the_basic_map(self):
        await self.start()
        button = MapSourceButton(self.app)
        for i in range(3):
            self.eye(i)
        self.assertEqual((self.app.map_mode(), self.drawn()), ("basic", []))
        self.assertTrue(all(la.visible for la in self.base.offline.layers))
        self.assertTrue(self.view.maps_all_hidden.visible)
        button.refresh()
        self.assertTrue(button.items["imported"].disabled)
        self.assertTrue(self.app.imported_maps_hidden())
        self.eye(0)  # one shown again: the imported map is back by itself
        self.assertEqual((self.app.map_mode(), self.drawn()), ("imported", ["Wide"]))
        self.assertFalse(self.view.maps_all_hidden.visible)

    async def test_aprsdos_map_hidden(self):
        await self.start()
        dos = types.SimpleNamespace(path=self.maps / "X.MAP", title=lambda: "X.MAP", details=lambda: "APRSdos")
        offline_map._dos[:] = [dos]
        self.assertEqual(offline_map.dos_maps(), [dos])
        offline_map.set_hidden([str(dos.path)])
        self.assertEqual(offline_map.dos_maps(), [])
        self.assertIn(str(dos.path), offline_map.opened_maps())


class ListTest(Case):
    async def test_two_orders_kept_apart(self):
        await self.start()
        await self.drag(2, 0)
        self.assertEqual([t[0] for t in self.texts()], ["Tie 2", "Wide", "Tie 1"])
        await self.view._maps_auto_changed(types.SimpleNamespace(control=types.SimpleNamespace(value=False)))
        self.assertEqual([t[0] for t in self.texts()], ["Wide", "Tie 1", "Tie 2"])  # as they are drawn
        self.rows()[0][4].on_click(None)  # the first one lower
        await self.tasks()
        self.assertEqual(self.drawn(), ["Tie 2", "Wide", "Tie 1"])
        await self.view._maps_auto_changed(types.SimpleNamespace(control=types.SimpleNamespace(value=True)))
        self.assertEqual([t[0] for t in self.texts()], ["Tie 2", "Wide", "Tie 1"])

    async def test_removing_a_missing_map_leaves_the_others_alone(self):
        gone = str(self.maps / "gone.mbtiles")
        bad = self.maps / "bad.mbtiles"
        bad.write_bytes(b"nothing of the kind")
        self.paths += [gone, str(bad)]
        with self.assertLogs("aprs_kiss_app.offline_map", "WARNING") as log:
            await self.start()
        self.assertEqual(len(log.output), 2)
        self.assertEqual(self.texts()[3:], [("gone.mbtiles", "the file was not found"),
                                            ("bad.mbtiles", "not a supported map file")])
        before = list(offline_map._custom)
        self.rows()[3][-1].items[1].on_click(None)
        with self.assertLogs("aprs_kiss_app.offline_map", "WARNING") as log:  # said in the log from here too
            await self.tasks()
        self.assertIn("bad.mbtiles", log.output[0])
        self.assertEqual([t[0] for t in self.texts()], ["Wide", "Tie 1", "Tie 2", "bad.mbtiles"])
        self.assertEqual(offline_map._custom, before)  # still open, at the same addresses

    async def test_rename_and_back(self):
        await self.start()
        for typed, expected in (("Hiking", ("Hiking", "zoom 4–8 · Wide")), ("", ("Wide", "zoom 4–8")),
                                ("Wide", ("Wide", "zoom 4–8"))):
            self.rows()[0][-1].items[0].on_click(None)
            field = self.app.dialogs[-1].content.controls[0]
            field.value = typed
            field.on_submit(None)
            self.assertEqual((self.texts()[0], self.app.dialogs), (expected, []))
        self.assertEqual(self.config.map_list, "")
        self.assertTrue(pathlib.Path(self.wide).exists())
        self.assertEqual(self.app.redrawn, 0)

    async def test_removed_leaves_nothing(self):
        await self.start()
        self.view._show_map(self.tie1, False)
        kept = self.view._maps_kept()
        kept.rename(self.tie1, "Old")
        kept.move(self.paths, 1, 0)
        self.view._maps_changed(kept)
        self.rows()[0][-1].items[1].on_click(None)
        await self.tasks()
        self.assertNotIn("tie1", self.config.map_list + self.config.map_files)
        self.assertFalse(pathlib.Path(self.tie1).exists())
        self.assertEqual([t[0] for t in self.texts()], ["Wide", "Tie 2"])

    async def test_missing_and_replaced_files(self):
        pathlib.Path(self.tie1).unlink()
        pathlib.Path(self.tie2).write_bytes(b"not a map")
        await self.start(map_list=json.dumps({"names": {self.tie1: "Gone"}, "hidden": [self.tie2, "/nowhere"]}))
        self.assertEqual(self.texts()[1:], [("Gone", "the file was not found · tie1.mbtiles"),
                                            ("tie2.mbtiles", "not a supported map file")])
        self.assertEqual(self.drawn(), ["Wide"])
        self.eye(1)
        self.eye(2)
        await self.drag(0, 2)
        self.assertEqual(self.drawn(), ["Wide"])

    async def test_back_from_the_background_with_the_ports_closed(self):
        # iOS closes the ports of an app it has put to sleep: the maps came back only with a restart of the app
        await self.start(map_list=json.dumps({"hidden": [self.tie2]}))
        self.app._revive_maps = types.MethodType(App._revive_maps, self.app)
        self.drawn()
        before = dict(self.base._custom)
        await self.app._revive_maps()
        self.assertEqual(self.app.redrawn, 0)  # the ports are fine: nothing drawn anew
        server = offline_map._server
        server._pause()
        for one in server._servers:
            one.socket.close()
        await self.app._revive_maps()
        self.assertEqual(self.app.redrawn, 1)
        self.assertEqual(self.drawn(), ["Wide", "Tie 1"])  # as before, the hidden one still hidden
        self.assertFalse(set(before) & set(self.base._custom))  # new layers: the tiles are asked for again
        for url, layer in self.base._custom.items():
            self.assertEqual(layer.subdomains, [str(port) for port in server.ports])
            with urllib.request.urlopen(url.format(s=layer.subdomains[0], z=4, x=0, y=15), timeout=5) as answer:
                self.assertEqual(answer.read(), PNG)

    async def test_nothing_to_start_again_without_maps(self):
        await self.start(map_files="")
        self.assertFalse(offline_map.revive_custom_maps())

    async def test_no_maps(self):
        await self.start(map_files="")
        self.assertTrue(self.view.maps_empty.visible)
        self.assertFalse(self.view.maps_list.visible or self.view.maps_all_hidden.visible
                         or self.view.maps_list_hint.visible)
        self.assertFalse(self.app.imported_maps_hidden())


if __name__ == "__main__":
    unittest.main()
