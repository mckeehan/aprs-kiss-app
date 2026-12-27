# Navit offline maps (`.bin`): implementation plan

Written 2026-12-27 against `main` at 09140b04 (2.16.0 plus one CI commit). No app code is written yet. Sources:
[issue 120](https://github.com/michalsiman/aprs-kiss-app/issues/120), `NAVIT-EXPLORATION.md` (2026-12-22), today's code,
and new measurements marked **new**. Those ran on the Mac only (M3 Max, Python 3.12, Pillow 13.0.0).

## 1. Recommendation

1. **Prototype first**, on a throwaway branch: the reader and the drawing in two new files, plus a hook of a few lines
   in `open_source()`. The real app then imports, orders, hides and shows the map without further change.
2. Go on only if it passes the limits in section 4, which are fixed before measuring.
3. Then the two PRs Michal asked for: the reader, then the drawing. Send the reader only after the prototype has
   passed, so upstream never holds a reader that nothing uses.
4. Draw in **one background thread**, on every platform. A separate process is not possible on iOS or Android.

## 2. What Michal asked for, and where the plan covers it

| Condition in the issue | Where |
|---|---|
| PR 1: the reader, tests on a small file made in the tests | section 6 |
| PR 2: tiles, colours, zoom rules, names, as one more imported map | section 7 |
| Drawing never holds up the radio; off the event loop | sections 4 and 5 |
| A short test with a TNC connected and the map panned | section 4, question 3 |
| Raspberry Pi and Android at least work; if a Pi 4/5 is too slow, say so in the help | section 4, question 1 |
| Off unless a map file is imported | sections 6 and 7 |
| A short table of colours, widths and zooms; night colours welcome | section 7 |
| Street search and a route line later, as separate proposals | section 9 |

## 3. What the checks showed

**The app is ready for it**
- `open_source()` chooses the reader by file content. A Navit file starts with `PK`, so today it is taken for a ZIP of
  tiles and refused: "there are no tiles in it" (**new**, tried).
- `import_file()` needs no change: the file picker has no filter, and a `.bin` ends in the general "check and keep" path.
  On a phone the file moves into the app's folder; on a computer it stays in place.
- Tiles are already served off the event loop, one thread per request.
- The credit line shows a map's `attribution`, so "© OpenStreetMap contributors" appears by itself.

**Things the exploration did not have (all new)**

| Finding | What it means |
|---|---|
| About half of the worst delay is Python's garbage collector walking the cached map data: 47 ms worst with it, 19 ms with a flatter cache, 10 ms with thread switching at 1 ms instead of 5 ms | The radio condition looks reachable with a thread. The cache's layout matters more than the drawing speed. |
| The same drawing in a separate process: 1 ms, no delay at all | The fallback for computers, if a thread is not good enough there |
| Pillow's built-in font has none of the accented or non-Latin letters tried: é, ñ, ř, Ł, ß, Cyrillic, Japanese | A font file must be bundled, or most of the world's names are broken |
| A 3.5 GB Navit file (south-east USA) has 1.9 million entries. Opened with Python's `zipfile` it took 4.5 s, and that run peaked at nearly 2 GB of memory, the file's mapped pages included. The exploration's script could not open it. | Entries have a fixed size in both files, so the reader can go straight to entry number *n* and keep no list |
| Once open, that file draws about as fast as Tennessee; the first tile in a new place took up to 0.5 s (zoom 7) | Large areas are realistic |
| The box in Tennessee's index is 30–40° N, 98.7–77.6° W, several times the state | The map would claim places it knows nothing about. Tighter bounds are needed. |
| 256 px tiles are only 17 % faster than 512 px ones (0.35 s against 0.42 s for 15 tiles) | Use 512 px everywhere: sharp on phones, one path |
| Upstream's CI does not install Pillow | Reader tests must run without it. Drawing tests skip there, as `test_shrink.py` does. |

**A design trap.** With *most detailed on top*, `draw_order()` puts the map with the deepest zoom on top. A Navit map
that reports zoom 17 would hide every imported topographic map below that. See decision 2.

**Nearby work.** [PR 132](https://github.com/michalsiman/aprs-kiss-app/pull/132) changes `TileServer` and
`set_custom_maps()`. This plan needs no
change there, unless dropped tile requests or night colours call for a small one. That PR keeps the opened maps when it restarts the server, which suits us. The
uncommitted zoom-by-speed work reads each map's `bounds` and zooms, another reason for tight bounds. Start PR 2 from
whatever `main` is then.

## 4. The prototype

### Which way

| Way | Proves | Cannot prove | App change |
|---|---|---|---|
| A. A script that draws and serves tiles | looks, speed, tile edges, on any computer | anything about the radio or the real map screen | none |
| **B. Two new files and a small hook, on a throwaway branch** | **all four questions, in the real app, on every device** | long-term behaviour (heat, battery, a full day) | **about 5 lines, never merged** |
| C. Export a county to MBTiles, import it in the unchanged app | looks in the real app, on any phone, with no build | drawing speed, memory, effect on the radio | none |

**Use B, with A as its first step.** The same two files run from a script on the Mac until the pictures look right, then
in the app. C answers only the question of looks, and the iPhone test app already showed that panning feels good. Keep C
for one case: someone wants to judge the looks on a device we have no build for.

### Steps

1. **Mac, script only.** Reader, drawing and style table. Contact sheets of fixed places, by day and night.
2. **Mac, real app** through the hook, in the built-in browser with a separate data folder, connected to
   `tests/fake_tnc.py`. Nothing goes on the air: the simulated TNC is a program on the network.
3. **iPhone or iPad, Android, Raspberry Pi.** Same branch, same test, the simulated TNC on the Mac.
4. **You look at it**, then decide: go on, change something, or stop.

If step 2 fails its limits and the remedies in section 5 don't help, stop before building for any device.

### The four questions and their limits

A "screen" is 3×5 tiles of 512 px with names, starting with nothing in memory. The places are those of the exploration:
city at zoom 16, 14, 12 and 10, countryside at 14, the state at 7.

| Question | How it is measured | Pass | Stop or change course |
|---|---|---|---|
| **1. Fast enough?** | time per screen, and time from the end of a fast pan until the screen is full | iPhone and Mac 1 s, Android 1.5 s, Pi 4/5 3 s per screen; 2 s after a pan (Pi: 5 s) | Android over 4 s after tuning. A slow Pi is no stop: the help says so, as Michal suggested. |
| **2. Looks right?** | contact sheets, then you in the app: names at tile edges, seams, holes in lakes, accents, station symbols on night colours | no cut names or visible seams; you say it is good enough | names cannot be fixed within the small style table |
| **3. Radio unaffected?** | see below | see below | still over after the remedies in section 5 |
| **4. Memory?** | peak of the app with the map panned for 5 minutes, less the same with an MBTiles map | at most 100 MB more | the system closes the app, or over 200 MB more |

**The radio test.** In the app, connected to the simulated TNC, for 5 minutes with the map panned all the time: a terminal
session receiving a file, and a digipeater handling a frame every few seconds. Run it three times: map still, panning an
MBTiles map, panning the Navit map. MBTiles is the fair comparison, since panning any map costs something today.

- *Event loop:* a 10 ms timer inside the app. Pass: 99 % of ticks at most 50 ms late, and the worst at most 100 ms later
  than with MBTiles.
- *Packet terminal:* no repeated frame and no expired timer beyond the MBTiles run; transfer time within 5 %.
- *Digipeater:* every frame repeated, and at most 100 ms later than with MBTiles.

Why 100 ms: the shortest timer in the packet code is the 1 s wait before an acknowledgement (`T2`). The others are longer:
10 s for `T1`, 5 s for the fill-in digipeater, 3 s between transmissions.

### Results so far (27 December 2026)

Bold: over the limit. Each radio test: 5 minutes per part, simulated TNC, nothing on the air.

| Seconds per empty screen | Mac M3 Max | iPhone 12 Pro Max | Moto G Play 2024 (Android 14, 4 GB) |
|---|---|---|---|
| limit | 1 | 1 | 1.5 |
| city, zoom 16 | 0.31 | 0.60 | **2.64** |
| city, zoom 14 | 0.47 | **1.02** | **3.98** (7.38 before tuning) |
| city, zoom 12 | 0.22 | 0.35 | **2.00** |
| city, zoom 10 | 0.25 | 0.41 | **2.29** |
| countryside, zoom 14 | 0.12 | 0.24 | 0.97 |
| state, zoom 7 | 0.20 | 0.35 | **2.20** |

| Radio test | Map still | MBTiles | Navit | Limit for Navit |
|---|---|---|---|---|
| **Mac** (drawing not tuned yet): 99 % of ticks late by at most | 6.1 ms | 9.3 ms | 10.5 ms | 50 ms |
| worst | 17.3 ms | 29.5 ms | 44.6 ms | 129.5 ms |
| digipeated | 86 of 86 | 88 of 88 | 87 of 87 | all |
| memory | 241 MB | 207 MB | 257 MB | 307 MB |
| **Moto**: 99 % of ticks late by at most | 46.3 ms | 53.6 ms | **55.8 ms** | 50 ms |
| worst | 175.4 ms | 112.6 ms | 205.8 ms | 212.6 ms |
| digipeated (slowest) | 85 of 85 (96 ms) | 93 of 93 (101 ms) | 86 of 86 (59 ms) | all (201 ms) |
| terminal, frames a minute | 123 | 122 | 123 | 116 |
| peak memory (PSS) | 341 MB | 952 MB | 990 MB | 1052 MB |
| **iPhone**: 99 % of ticks late by at most | 26.6 ms | 30.5 ms | 34.1 ms | 50 ms |
| worst | 55.1 ms | 62.9 ms | 92.2 ms | 162.9 ms |
| digipeated (slowest, over Wi-Fi) | 86 of 86 (138 ms) | 89 of 89 (115 ms) | 90 of 90 (119 ms) | all (215 ms) |
| terminal, frames a minute | 124 | 123 | 124 | 117 |
| memory at the end of the part | 348 MB | 868 MB | 913 MB | 968 MB |

No terminal timeout and no repeated frame in any part. On the Moto 2 of 11 fast pans took more than 2 s to fill the
screen (longest 3.03 s). On the iPhone all 12 were full at once.

**After the second round of tuning** (same day, same tests; the tables above are from before it):

| Seconds per empty screen | iPhone (limit 1) | Moto (limit 1.5) |
|---|---|---|
| city, zoom 16 | 0.28 | 1.29 |
| city, zoom 14 | 0.43 | **1.85** |
| city, zoom 12 | 0.25 | 1.37 |
| city, zoom 10 | 0.31 | **1.71** |
| countryside, zoom 14 | 0.10 | 0.40 |
| state, zoom 7 | 0.23 | **1.53** |

| Radio test | Map still | MBTiles | Navit | Limit for Navit |
|---|---|---|---|---|
| **Moto**: 99 % of ticks late by at most | 41.7 ms | 52.7 ms | **54.1 ms** | 50 ms |
| worst | 60.3 ms | 113.6 ms | **249.7 ms** | 213.6 ms |
| ticks over 100 ms late | 0 | 34 | 34 | |
| digipeated (slowest) | 86 of 86 (57 ms) | 93 of 93 (84 ms) | 93 of 93 (111 ms) | all (184 ms) |
| terminal, frames a minute | 123 | 122 | 122 | 116 |
| peak memory (PSS, looked at about 20 times) | 332 MB | 773 MB | **881 MB** | 873 MB |
| **iPhone**: 99 % of ticks late by at most | 28.4 ms | 33.1 ms | 32.1 ms | 50 ms |
| worst | 45.4 ms | 57.0 ms | 50.4 ms | 157.0 ms |
| digipeated (slowest, over Wi-Fi) | 86 of 86 (126 ms) | 89 of 89 (119 ms) | 89 of 89 (123 ms) | all (219 ms) |
| terminal, frames a minute | 124 | 124 | 123 | 118 |
| memory at the end of the part | 334 MB | 842 MB | 864 MB | 942 MB |

Again no terminal timeout and no repeated frame. After fast pans the Moto's screen was full within 1.53 s, the iPhone's
at once (12 pans each). Open: what caused the one delay of 250 ms, and memory on Android measured with Navit first, since
it always ran last.

What helped, first round: reading only the kinds a zoom draws, no service roads at zoom 14, waking one waiting request at
a time. Second round: one byte per pixel with a fixed palette, joining road pieces that follow each other, rounding only
the widest roads, names drawn once and kept, a blur for the halo.
What did not: a shorter interpreter switch interval (worse on the Moto), short rests while drawing (no gain).

### What is known already, and what needs you

| Device | Known | Still to do | Needs you |
|---|---|---|---|
| Mac M3 Max | see the results above | the radio test with the tuned drawing | your eye on the pictures |
| iPhone 12 Pro Max | see the results above | nothing for the radio | your eye on the pictures |
| Android | see the results above | the 250 ms delay, memory with Navit first | your eye on the pictures |
| Raspberry Pi | nothing | everything; the README also names the 3B, which will be slower | a Pi, access to it or running a command |

On a Pi in server mode, use the Pi's own browser: imported maps are served at 127.0.0.1 and don't reach other computers today.

### What the prototype also has to settle

- **Names at tile edges.** Compare three ways: leave out names that would be cut (today's script, loses many); draw a
  margin and place names by a fixed rule, so neighbouring tiles agree; draw 2×2 tiles as one picture and cut it up.
- **Tiles nobody wants any more.** After a fast pan, old requests queue up in front of new ones. First try serving the
  newest first. If that is not enough, `TileServer` needs a small change to notice requests the map has dropped.
- **Outside the area.** A tile with nothing in it is reported as missing, so the bundled map shows. Check how edge tiles
  look, and find a cheap way to tight bounds. Simply halving boxes by entry name gave wrong ones.

### Kept and thrown away

- **Kept, cleaned up, with tests:** the reader (PR 1); the drawing and style table (PR 2); the numbers, for the PR text.
- **Thrown away:** the branch and hook, the timer inside the app, the contact sheet script, all test builds.

## 5. Thread or process

**One background thread, on every platform.**

- iOS and Android rule out a process: Python's
  [multiprocessing](https://docs.python.org/3/library/multiprocessing.html) and
  [subprocess](https://docs.python.org/3/library/subprocess.html) are not supported there.
- Python 3.14's subinterpreters could have been a middle way, but Pillow refuses to load in one (**new**, tried).
- A process on computers only would mean two paths to maintain. How it starts from a packaged app is also untested.

A thread shares Python's interpreter lock with the radio code, so "off the event loop" alone is not enough. Rules:

1. One drawing at a time, whatever the number of tile requests.
2. Cached map data stays in flat tuples of numbers and bytes, which the garbage collector soon stops tracking.
3. Finished tiles are kept too, so panning back draws nothing.

If the limits are still missed, in this order: a shorter thread switch interval (affects the whole app, so only while
drawing), smaller drawing steps, and last a process on the Pi and computers. To keep that last step cheap, drawing is one
plain function: file, tile and colours in, PNG bytes out.

## 6. PR 1: the file reader

**State (27 December 2026):** open as michalsiman/aprs-kiss-app#133 (63a24f72). The PR text is in
`NAVIT-PR1.md`. The cache is now limited by memory (48 MB) instead of by items; panning is as fast as before.

**Files:** `src/aprs_kiss_core/navitmap.py` and `tests/test_navitmap.py`, both new. Nothing imports the reader yet.
About 150 lines plus 200 of tests. Standard library only.

**Interface**

```python
def is_navit(path) -> bool             # cheap: a ZIP whose last entry is "index"
class NavitFile:
    def __init__(self, path)           # raises NavitError
    bounds                             # west, south, east, north
    def items(self, box, order, types) # the wanted items touching a box (Navit's metres), at a level of detail
    def close(self)
class Item                             # type, its box, points(), text(attribute)
def to_metres(lat, lon) / to_degrees(x, y)   # Navit's earth radius, 6,371,000 m
```

It knows nothing of tiles, pictures or colours, so street search can use it later. The roughly 60 type numbers go into a
table of our own. No Navit code is copied; the source is the
[documented format](https://navit.readthedocs.io/en/trunk/user/configuration/maps/binfile.html).

**Tests**, on a file of a few items written by the test itself:
- entries stored and compressed; with and without ZIP64; more than 65,535 entries (a count that overflows)
- the right items for a box and level; names with accents; coordinates there and back
- damaged files end in `NavitError`, never a hang or a flood of memory: cut short, a length of zero, a submap that
  points to itself, an entry that unpacks to far more than it should
- an ordinary ZIP is not taken for a Navit file

**For everyone else:** nothing changes. **Backing out:** delete the two files.

## 7. PR 2: the drawing

**State (27 December 2026):** first version on the local branch `navit-drawing` (on the reader and `main` 2.16.1 beta), not
pushed; PR text in `NAVIT-PR2.md`. Changed from this plan: no night colours (the app keeps all maps light in dark mode,
and the basic map around an imported one too); at most 7 names for each tile. Radio tests with this
version: see `NAVIT-PR2.md`. iPhone within all limits. Moto: worst delay 167 ms (MBTiles 177), memory +81 MB with Navit
first; over the limits: 99 % of ticks 52.8 ms (MBTiles 53.0, limit 50), zoom 10 1.79 s and state 1.99 s (limit 1.5; the
state took 1.53 s with the prototype). Areas are cut to the picture now (Michal's idea). Raspberry Pi 4: every frame repeated,
99 % of ticks 93 ms (MBTiles 88, still 82); over the limits: worst delay 453 ms (MBTiles 239 + 100), slowest repeat
262 ms (117 + 100), one wait after a pan 4.41 s (limit 2), ticks over 100 ms late 162 (63). Cause: the app's own work
after a move (75 to 200 ms, any map) doubled by the drawing's turns; since it steps aside: worst 281 ms (227), repeat
190 ms (236), within the limits; screens up to 3.4 s, one wait 3.9 s. Moto since: worst 140 ms (152), zoom 10 1.96 s,
state 2.14 s, city 1.43 to 1.61 s (limit 1.5). iPhone within all. Open: Michal's Pi 5, a longer run.

| File | Change |
|---|---|
| `src/aprs_kiss_core/navitdraw.py` (new, about 300 lines) | the style table, day and night; drawing one tile; `NavitTiles(TileSource)` with its lock and caches |
| `src/aprs_kiss_core/tilemaps.py` (about 10 lines) | `open_source()` asks `is_navit()` before `ZipTiles`; the drawing order from decision 2; the text at the top |
| `offline_map.py` and `app.py` (a few lines) | only for night colours: reopen the maps when the app turns light or dark |
| a font file and `pyproject.toml` (1 line) | see decision 1 |
| `i18n.py` and the 18 files in `lang/`; help and README in English and Czech; changelogs | the import hint names Navit files; "vector maps are not supported" becomes exact; where to get a file; slow on a Pi, if so |
| `tests/test_navitdraw.py` (new, about 200 lines) | below |

**The style** is one table, a row per kind of thing: day colour, night colour, width, first zoom. No other special cases.

**Tests:** a small map drawn and single pixels checked (water, road, background); a zoom rule; night differs from day; an
empty tile is missing; one drawing at a time; closing waits for the tile being drawn; `open_source()` picks the right
reader for a Navit file and still for a ZIP of tiles. No timing in automatic tests: it would fail at random on a busy CI
machine. The radio test's numbers go into the PR text instead.

**Night colours** are the last commit of the PR, so they can be left out. The map library caches by address, so a
change between day and night reopens the maps, which already gives them new addresses.

**For everyone else:** without such a map, Pillow and the font are not loaded, no thread starts, and the drawing order is
the same. `is_navit()` runs only for files that start with `PK`. The download grows by the font.

**Backing out:** revert the PR. An imported `.bin` then shows as a broken map in the list and can be removed there. No
setting or saved format changes unless you choose a night switch in decision 3.

**Total:** about 850 lines with tests, plus translations. The exploration said 700–900.

## 8. Risks

| Risk | What we do |
|---|---|
| Radio delayed on slow devices, where one step takes longer | measured first; remedies in order in section 5 |
| Names look poor, or turn with the map in heading-up mode | first part: prototype. Turning names are a known limit; an upright layer of names can come later. |
| iOS closes the app for memory | ordinary file reads instead of mapping the file, a smaller cache, question 4 |
| Bad or hostile files | bounds checks and limits in the reader, tests in PR 1 |
| Files from other sources differ | only two files checked so far; try a small one from outside the USA before PR 1 |
| Licence doubts | our own code from the public format; OpenStreetMap credited on the map. An engineering view, not legal advice. |
| Upkeep of a renderer | Michal accepted "a small style"; the table is the only place to change looks |

## 9. Not in this work

Street and address search, a route line, navigation, vector MBTiles/PMTiles, Navit files inside a ZIP or 7z, downloading
maps in the app, and an upright layer of names.

## 10. Decisions for you

1. **The font.** I recommend bundling DejaVu Sans, a free font covering Latin, Cyrillic and Greek; roughly 0.75 MB, to be
   confirmed with its licence. Names it cannot draw (Japanese, Hindi, Chinese) are left out instead of shown as boxes.
   It is not a library, but Michal should hear of it before PR 2.
2. **Navit map and picture map over the same place.** I recommend the picture map on top in the automatic order, since
   someone chose it for that place. The manual order stays as it is.
3. **Night colours.** I recommend following the app's light or dark look, with no new setting. The alternative is a
   switch under Settings › Offline maps.
4. **Devices.** Which Android phone and which Raspberry Pi can you test on? Without a Pi, we could tell Michal it is
   untested and ask whether someone else can try it.
5. **Local commits** on a throwaway branch for the prototype, not pushed: is that all right?

**To tell Michal, when you want to:** the font file; that drawing tests skip in his CI unless he adds Pillow there
(`.github/` files stay out of our PRs).

---
*Scripts behind the new numbers: `navit/plan-checks/` in the shared notes folder.*
