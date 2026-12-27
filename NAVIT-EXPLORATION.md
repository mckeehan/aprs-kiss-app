# Navit offline maps (`.bin`) in APRS & Packet: how big a change?

Explored 2026-12-22 against 2.15.0 (590402ce). No app code changed. Timings are from an Apple M3 Max with the
app's own Python and Pillow, except section 7: a separate test app on an iPhone 12 Pro Max. **Nothing was run on
Android, a Raspberry Pi or inside APRS & Packet.**

## Short answer

A medium change: about 700–900 lines including tests, no new library, and little change to existing code. The app
would draw picture tiles from the file on demand and hand them to the tile server it already has. The hard part is
map drawing (style, labels, speed on phones), not reading the file.

| Option | Size (estimate) | App change | User gets | Main risk |
|---|---|---|---|---|
| a. Vectors as Flet layers | 500–700 lines | medium | roads and names, close up only | far too many objects per screen |
| **b. Draw tiles on the fly** | **700–900 lines** | **small: one new tile source** | **full street map, all zooms, night colours possible** | **speed on phones; upkeep of a renderer** |
| c. Convert on a computer | 400–500 lines, a separate tool | none | the same picture, fixed zooms and colours | big files, extra step |
| d. A raster map of the same area | 0 | none | works today | finding or making one |
| e. Option b's renderer, fed by vector PMTiles/MBTiles | b + 200–300 lines | small | the same, from a widely used format | as b |

Recommendation, after the user's answers (phones too, night colours, navigation later) and the iPhone test: (b), with
the Navit reader first, because that file holds the road network and display formats do not. Ask upstream first.

## 1. The format

`tennessee.bin`: 168,110,975 bytes, a ZIP64 archive.

- 6,769 members, all deflated: 167 MB packed, 525 MB unpacked. Largest tile: 2.1 MB unpacked.
- Member names are quadtree paths of 3–14 letters `a`–`d`, padded with `_`. The last member, `index`, points to the
  others by member number, with a bounding box and a zoom range. `…s0`, `…s1` members are an alphabetical town index.
- A tile is a run of items in 32-bit little-endian integers: length, type, coordinate count, coordinates, then
  attributes (length, type, value).
- Coordinates are metres in Mercator with an earth radius of 6,371,000 m, not WGS84's 6,378,137 m. The State Capitol
  in Nashville lands where it should with that radius.
- 5,821,362 items, including 2,239,528 road pieces, 972,330 buildings, 149,724 house numbers and 111,551 distinct
  street names.
- Compression varies between files: the other Navit-looking file in Downloads (3.5 GB) is reported by `file` as
  stored, not deflated. It was not parsed.

Sources: [Navit's binfile page](https://navit.readthedocs.io/en/trunk/user/configuration/maps/binfile.html), and at
[navit-gps/navit](https://github.com/navit-gps/navit) (trunk, 8915eae1) `navit/map/binfile/binfile.c`,
`navit/maptool/tile.c`, `navit/item_def.h`, `navit/attr_def.h`, `navit/transform.c`.

**Licence.** `binfile.c` is GPL version 2; `item_def.h` is Library GPL version 2. Neither may be copied into this MIT
app. The layout is documented, so a reader can be written independently; the test script was. The type numbers are
positions in `item_def.h`; the app needs only some 60 of them, which should go into a table of our own. This is an
engineering reading, not legal advice. The data is OpenStreetMap's, under the
[ODbL](https://www.openstreetmap.org/copyright): the map must show "© OpenStreetMap contributors". The app's credit
line already shows each imported map's attribution.

## 2. What the app does today

- `aprs_kiss_core/tilemaps.py`: MBTiles, SQLiteDB, PMTiles, ZIP and folder tiles are `TileSource` classes with
  `tile(z, x, y) -> bytes`. `open_source()` picks one, and `TileServer` serves them on 127.0.0.1.
- `offline_map._custom_layer()` shows each one as a `TileLayer` over the bundled map.
- Vector tiles are refused on purpose (`_check_format`, and PMTiles tile type 1), as the settings text says.
- `aprsdos.py` with `DosLayers` is the vector precedent: every line goes to the screen once, whatever the zoom.
  `OfflineLayers` sends only a box around the view. Both suit thousands of lines, not the numbers below.
- On phones an import is copied into the app's folder (+168 MB here); on computers the file stays in place.

A Navit file fits as one more `TileSource`. Choosing, ordering, removing and crediting maps would work unchanged.

## 3. Measurements

Throwaway reader (51 lines) and renderer (69 lines), pure Python plus Pillow. Opening the file: 23 ms.

One 256 px tile, best of three, PNG encoding not included:

| Place, zoom | Tiles opened | Items scanned | Items drawn from | Read | Draw |
|---|---|---|---|---|---|
| Nashville z16 | 17 | 52,632 | 1,134 | 45 ms | 17 ms |
| Nashville z14 | 17 | 52,632 | 11,779 | 52 ms | 54 ms |
| Nashville z12, much detail | 46 | 198,184 | 116,954 | 247 ms | 286 ms |
| Rural z14 | 21 | 23,908 | 145 | 25 ms | 13 ms |
| State z7 | 46 | 41,467 | 21,484 | 80 ms | 140 ms |

A whole screen, one tile after another, nothing cached, PNG included:

| View | 3×5 tiles | 7×5 tiles |
|---|---|---|
| Nashville z14 | 1.6 s | 3.2 s |
| Nashville z12, much detail | 3.5 s | 5.1 s |
| Nashville z12, footpaths, buildings, service roads and parking left out | 0.7 s | 1.5 s |
| State z7, less / more detail | 0.2 / 0.8 s | 0.3 / 0.9 s |

- These are for the first, naive script. Caching and leaving detail out by zoom made it much faster: section 7.
- The test decompresses the same members again for every tile; keeping recent ones should save a good part of that.
- Drawing competes with the rest of the app. A 10 ms timer fired up to 17 ms late with one drawing thread and up to
  65 ms late with six (4.6 ms with none). Draw one tile at a time, and check packet timing on a slow device.
- Peak memory for the test run: 250 MB, including the file's mapped pages. Not measured on a phone.

Proof pictures, drawn from the file: `navit/nashville.png` and `navit/state.png` in the shared notes folder, with the
scripts.

## 4. The options

**a. Flet map layers.** One z14 screen of central Nashville holds 26,176 lines on a phone-sized view and 68,204 on a
desktop one, before areas and names. Creating the Python objects took 0.24 s and 0.61 s; sending and drawing them was
not tested, but the app's own comments already call tens of thousands of points slow. Workable only for main roads or
very close up.

**b. Tiles on the fly.** Reader ~120 lines, renderer and style ~300, the tile source with cache ~80, tests ~250, plus
the settings text in every language, the README and the help. Pillow is already a dependency and has mobile wheels on
[Flet's index](https://pypi.flet.dev/pillow/), so app size barely changes. skia-python, pycairo, aggdraw, mapnik and
blend2d are not on that index. numpy is, but the app does not use it. Still to solve: names cut at tile edges, holes
in areas, one-pixel seams, letters outside the default font. Night colours would be a second table, plus a way to
choose it.

**c. Convert beforehand.** No existing Navit-to-MBTiles converter turned up, but I did not search for one
specifically. Ours would be option b's reader and renderer writing MBTiles. From up to 200 random tiles per zoom over
the state's bounding box:

| Zoom | Tiles | One core | Size |
|---|---|---|---|
| 12 | 2,500 | 2 min | 0.1 GB |
| 14 | 37,525 | 18 min | 0.9 GB |
| 15 | 149,910 | 1 h | 1.8 GB |
| 16 | 595,728 | 3.9 h | 3.4 GB |

So a state to z15 is about 3 GB, against 168 MB for the original. Fine for a county, poor for a state on a phone.

**d. A format the app reads.** Any raster MBTiles or PMTiles works today; several `.mbtiles` files are already in
Downloads (not opened). OpenStreetMap's own servers
[forbid bulk and offline downloads](https://operations.osmfoundation.org/policies/tiles/), so the map must come from a
provider that allows it or be drawn locally.

**e. Vector PMTiles/MBTiles.** Same renderer, another reader. Protomaps documents
[cutting any area](https://docs.protomaps.com/guide/getting-started) out of a planet file with one command, so users
could get maps more easily than Navit files. Better value for upstream; Navit's file has the advantage for search and
routing. Flutter has vector tile plugins (for example
[vector_map_tiles](https://pub.dev/packages/vector_map_tiles/versions/3.3.5/score)), but Flet's map does not include
one; using it means maintaining a Dart extension.

## 5. What else the file offers

- **Town search:** easy; the index is alphabetical.
- **Street search:** realistic. Reading the whole file took 7 s here, so build an index once at import.
  House numbers are few (149,724 for the state), so address search would be patchy.
- **Routing:** possible, but a project of its own, larger than the map. Road pieces meet at shared end points
  (1.32 of 2.13 million end points are used more than once), and flags, some speed limits (100,464 pieces) and about
  5,000 turn restrictions are there. A statewide graph in plain Python would be heavy on a phone.

## 6. What the user decided

Navigation is the long-term aim; phones and computers both; night colours wanted; tiles drawn on the fly with caching.
Still open: when to ask upstream's owner, who would maintain the renderer.

For navigation, the app's heading-up mode turns the map, so names drawn into tiles turn with it. The main names should
be a separate upright layer.

## 7. iPhone test

iPhone 12 Pro Max, a throwaway Flet app, pure Python and Pillow, one drawing thread. Improved script: 512 px tiles
(sharp on a phone), up to 250,000 parsed items kept in memory, less detail when zoomed out, names on. A screen is
3×5 tiles, PNG encoding included; "cold" starts with nothing cached.

| Screen | iPhone, cold | iPhone, map data in memory | Mac M3 Max, cold |
|---|---|---|---|
| City z16 | 0.44 s | 0.35 s | 0.28 s |
| City z14 | 0.87 s | 0.63 s | 0.64 s |
| City z12 | 0.35 s | 0.20 s | 0.23 s |
| City z10 | 0.45 s | 0.28 s | 0.30 s |
| Rural z14 | 0.19 s | 0.14 s | 0.12 s |
| State z7 | 0.44 s | 0.26 s | 0.29 s |

- Slowest single tile with these settings: 117 ms. Night colours cost nothing extra. Smoothed edges took 1.46 s for
  the city z14 screen, against 0.63 s without.
- A 10 ms timer ran 13 ms late at the median and 79 ms at worst during constant drawing (2 ms at worst when idle).
  Must be tried with the real app's radio link.
- Peak memory 401 MB, of which 131 MB before drawing began; includes the file's mapped pages. The cache can be smaller.
- Python was 3.14 on the phone and 3.12 on the Mac, so the comparison is approximate. One short run: heat, battery
  and long drives were not tested.
