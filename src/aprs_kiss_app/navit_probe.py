"""Prototype only, never for a PR: pans the map by itself and measures what that costs the event loop.
NAVIT_PROBE = seconds for each of: the map still, an MBTiles map panned, the Navit map panned. See prototype/README.md."""
import asyncio, dataclasses, json, logging, math, os, resource, sys, time
from pathlib import Path
from aprs_kiss_core import maplist
from . import offline_map

LOG = logging.getLogger(__name__)


def _place(words, maps):
    """Where to pan: place=latitude,longitude in the settings, else the middle of the Navit map."""
    from aprs_kiss_core import navitmap
    given = next((w[6:] for w in words if w.startswith("place=")), "")
    if given:
        lat, lon = given.split(",")
        return float(lat), float(lon)
    file = navitmap.NavitFile(next(m for m in maps if str(m).endswith(".bin")))
    west, south, east, north = file.bounds
    file.close()
    return (south + north) / 2, (west + east) / 2


def _footprint():
    """MB as iOS counts them against the app (task_vm_info.phys_footprint)."""
    import ctypes
    lib = ctypes.CDLL(None)
    buf, count = (ctypes.c_uint64 * 64)(), ctypes.c_uint32(128)
    lib.mach_task_self.restype = ctypes.c_uint32
    if lib.task_info(lib.mach_task_self(), 22, buf, ctypes.byref(count)):
        raise OSError("task_info")
    return round(buf[18] / 1e6)


def _rss():
    if sys.platform in ("ios", "darwin"):
        return _footprint()
    if sys.platform.startswith(("linux", "android")):
        return round(int(Path("/proc/self/statm").read_text().split()[1]) * resource.getpagesize() / 1e6)
    try:
        import subprocess
        return round(int(subprocess.run(["ps", "-o", "rss=", "-p", str(os.getpid())], capture_output=True).stdout) / 1e3)
    except Exception:
        return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6)


def _shared():
    """Android: the test app's folder that a computer can write to and read from over the cable."""
    if sys.platform == "ios":
        return Path.home() / "Documents"
    from aprs_kiss_core import android_usb
    return Path(android_usb._activity().getExternalFilesDir(None).getAbsolutePath())


def phone_setup():
    """Android and iOS: only when probe.txt (as NAVIT_PROBE) and the maps were copied to the app's folder from a
    computer. The test then has settings of its own in a folder of its own; the user's stay as they are."""
    if "ANDROID_ROOT" not in os.environ and sys.platform != "ios":
        return
    try:
        shared = _shared()
        if not (shared / "probe.txt").exists():
            return
        words = (shared / "probe.txt").read_text().split()
        maps = [str(p) for p in sorted(shared.iterdir()) if p.suffix in (".bin", ".mbtiles")]
        if not words or not any(m.endswith(".bin") for m in maps):
            return
        from aprs_kiss_core.config import Config, data_dir
        lat, lon = _place(words, maps)
        os.environ["APRS_KISS_DATA"] = str(shared / "probe-data")
        host = next((w[5:] for w in words if w.startswith("host=")), "127.0.0.1")
        c = Config(callsign="N0CALL-7", latitude=round(lat, 2), longitude=round(lon, 2), host=host, port=8971,
                   disclaimer_accepted=True, licence_confirmed=True, tx_on_start=True, digi_mode="fillin",
                   digi_viscous=False, accept_incoming=True, map_offline=True, map_view=f"{lat},{lon},14",
                   map_files="\n".join(maps), keep_screen_on="always", language="en")
        (data_dir() / "config.json").write_text(json.dumps(dataclasses.asdict(c)))
        os.environ["NAVIT_PROBE"] = " ".join(words)
        os.environ["NAVIT_OUT"] = str(shared)
    except Exception as err:
        print("navit probe setup failed:", repr(err), flush=True)


def _screens(source, place):
    """Seconds for 3 x 5 tiles with nothing in memory, by zoom."""
    from aprs_kiss_core import navitmap as nm
    res = {}
    for z in (16, 14, 12, 10, 7):
        mx, my = nm.to_metres(*place)
        side = 2 * nm.WORLD / (1 << z)
        x, y = int((mx + nm.WORLD) / side), int((nm.WORLD - my) / side)
        with source.file._lock:
            source.file._cache.clear()
            source.file._cached = 0
        blocks = {((x + i) // 2, (y + j) // 2) for i in (-1, 0, 1) for j in range(-2, 3)}
        t = time.perf_counter()
        for b in sorted(blocks):
            source._draw(z, *b)
        res[z] = round(time.perf_counter() - t, 2)
    return res


async def run(app):
    seconds, out = float(os.environ["NAVIT_PROBE"].split()[0]), {}
    folder = Path(os.environ.get("NAVIT_OUT") or app.folder)
    place = await asyncio.to_thread(_place, os.environ["NAVIT_PROBE"].split(), app.engine.config.map_paths)
    await asyncio.sleep(12)
    app.select("map")
    view = app.view("map")
    from flet_map import MapLatitudeLongitude
    from .views.map import map_call
    if not await map_call(view.map.center_on(MapLatitudeLongitude(*place), 14)):
        return  # the copy of the app a web server starts without a screen
    stats = {"asked": 0, "done": 0, "last": 0.0, "ms": []}
    for _url, source in offline_map.custom_maps():
        def timed(z, x, y, tile=source.tile):
            stats["asked"] += 1
            t = time.perf_counter()
            try:
                return tile(z, x, y)
            finally:
                now = time.perf_counter()
                stats["done"] += 1
                stats["last"] = now
                stats["ms"].append((now - t) * 1e3)
        source.tile = timed
    paths = app.engine.config.map_paths
    from aprs_kiss_core import navitdraw
    # "300 place=latitude,longitude parts=still,navit screens=1"
    knobs = dict(k.split("=") for k in os.environ["NAVIT_PROBE"].split()[1:])
    navitdraw.SWITCH = float(knobs.get("switch", 0))
    navitdraw.REST = float(knobs.get("rest", 0))
    if "screens" in knobs:
        nav = next(s for _u, s in offline_map.custom_maps() if s.drawn)
        out["screens"] = await asyncio.to_thread(_screens, nav, place)
        (folder / "navit-screens.json").write_text(json.dumps(out.pop("screens")))
    for name in knobs.get("parts", "still,mbtiles,navit").split(","):
        kept = maplist.MapList.load(app.engine.config.map_list)
        for p in paths:
            kept.show(p, name != "still" and p.endswith(".bin") == (name == "navit"))
        app.set_map_list(kept)
        app.update_shown()
        await view.centre(*place, 14)
        await asyncio.sleep(6)
        stats.update(asked=0, done=0, ms=[])
        late, settle, moves, stop = [], [], [], False
        begun = time.time()
        (folder / "navit-phase.txt").write_text(name)

        async def ticks():
            while not stop:
                t = time.perf_counter()
                await asyncio.sleep(.01)
                late.append((time.perf_counter() - t - .01) * 1e3)
        task = asyncio.ensure_future(ticks())
        end, step, high = time.perf_counter() + seconds, 0, _rss()
        while time.perf_counter() < end:
            if name == "still":
                await asyncio.sleep(1)
                continue
            for _ in range(24):  # 12 s of dragging, then let go
                step += 1
                zoom = (14, 15, 13)[step // 24 % 3]
                a = step * .27
                t = time.perf_counter()
                await view.centre(place[0] + .07 * math.sin(a * .7), place[1] + .09 * math.sin(a), zoom)
                moves.append(time.perf_counter() - t)
                await asyncio.sleep(.5)
            let_go = time.perf_counter()
            await asyncio.sleep(1)
            while stats["done"] < stats["asked"]:
                await asyncio.sleep(.05)
            settle.append(max(0., stats["last"] - let_go))
            high = max(high, await asyncio.to_thread(_rss))
        stop = True
        await task
        s = sorted(late)
        ms = sorted(stats["ms"]) or [0]
        out[name] = dict(begun=begun, ended=time.time(), ticks=len(s), median=round(s[len(s) // 2], 1),
                         p99=round(s[int(len(s) * .99)], 1), max=round(s[-1], 1), over100=sum(v > 100 for v in s),
                         tiles=stats["done"], tile_median_ms=round(ms[len(ms) // 2]), tile_p95_ms=round(ms[int(len(ms) * .95)]),
                         settle=[round(v, 2) for v in settle], rss_mb=high, moves=len(moves), stalled=sum(v > 2 for v in moves))
        (folder / "navit-probe.json").write_text(json.dumps(out, indent=1))
        LOG.warning("probe %s %s", name, out[name])
    (folder / "navit-phase.txt").write_text("finished")
