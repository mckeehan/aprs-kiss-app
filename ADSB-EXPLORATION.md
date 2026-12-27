# ADS-B aircraft on the map — exploration (not implemented)

Status: built after your decisions: your own receiver plus airplanes.live (with your own API key), map only, a matching APRS station hides the aircraft, emergency squawks only highlighted.

## 1. Data sources

| Source | How the app gets it | Desktop | Pi station server | iOS | Android | Cost and terms |
|---|---|---|---|---|---|---|
| **`aircraft.json` over HTTP** (readsb, dump1090-fa, tar1090, piaware, FR24/ADSBx feeder images) | GET `http://host/data/aircraft.json` (or `/tar1090/data/…`, `/skyaware/data/…`) every 1–2 s | yes | yes, usually the same Pi (`localhost`) | yes, over Wi-Fi to the receiver. Needs `NSLocalNetworkUsageDescription` (iOS asks once) | yes | free, your own receiver |
| **SBS / BaseStation, TCP 30003** | text lines (`MSG,3,…`), one per message; position, altitude, speed and squawk arrive on different lines, so they must be merged per ICAO hex | yes | yes | yes, but it needs a socket kept open (the same iOS background limits as APRS-IS) | yes | free |
| **Beast, TCP 30005** | binary raw Mode S. Needs a full CPR position decoder (`pyModeS`) | possible | possible | heavy | heavy | free, but a lot of decoding in Python. **Not recommended** |
| **RTL-SDR on the same machine** | the app would have to run dump1090/readsb itself (C, librtlsdr) | possible with an external program | **best fit**: `apt install readsb`, then the app reads it as above | **no** (no USB SDR) | only with a separate SDR app (no clean way) | free. The app should **not** drive the SDR itself: point it at readsb |
| **adsb.lol** | `https://api.adsb.lol/v2/point/{lat}/{lon}/{nm}` (ADSBx v2 JSON format) | yes | yes | yes | yes | free, no key today; "rate limits are dynamic", and it says a feeder key may be required later. ODbL data (attribution needed) |
| **airplanes.live** | `https://api.airplanes.live/v2/point/{lat}/{lon}/{nm}` (same format, radius ≤ 250 nm) | yes | yes | yes | yes | **Update, Dec 2026: now needs a personal API key** (`X-API-Key` header, from an airplanes.live account; requests without one get 403). Terms: personal, non-commercial use. API docs moved to https://airplanes.live/api-docs/ |
| **adsb.fi open data** | `https://opendata.adsb.fi/api/v2/lat/{lat}/lon/{lon}/dist/{nm}` (same format) | yes | yes | yes | yes | free, non-commercial, 1 request/s |
| **ADS-B Exchange** | RapidAPI, needs a key | yes | yes | yes | yes | about $10/month for 10k requests (personal), or a free key for feeders. A 10k quota runs out in a few hours at 1 request every 2 s. Use it only with the user's own key |
| **OpenSky** | `/api/states/all?lamin…` bounding box, OAuth2 client credentials | yes | yes | yes | yes | anonymous: 400 credits a day at 10 s resolution (≈100 calls for a 400 km box). An account gives 4000 a day. Too little for live use; the trickiest of the five |

**Data format:** readsb's `aircraft.json` and the adsb.lol, airplanes.live and adsb.fi `v2` endpoints share one JSON schema: `hex, flight, r (registration), t (type), lat, lon, alt_baro, alt_geom, gs, track, baro_rate, squawk, emergency, category, seen, seen_pos, dbFlags`. **One parser covers the local receiver and three free online feeds.** SBS and OpenSky would each need their own adapter.

## 2. How it fits the existing code

The closest precedent is **TAK units on the network**: they are not APRS, they live outside the station list, and they are drawn in their own layer.

- `engine.tak_stations` (`src/aprs_kiss_core/engine.py:237`) is a dict kept separate from `station.heard`. Aircraft would get the same: `engine.aircraft: dict[hex, dict]`, fed by a new `src/aprs_kiss_core/adsb.py` (fetch, parse, age-out, per-aircraft trail). It never touches `Station`, `send_info`, the iGate, the digipeater or APRS-IS, so **nothing can be transmitted or gated**. A unit test can prove that.
- Map: `MapView._show_tak_net` (`views/map.py:1449`) draws its own `fm.MarkerLayer` (`self.tak_net`, added to `overlays=` in `BaseMap`, line 234), with a change key so it redraws only when something changes. Aircraft would get `self.aircraft_layer` plus a `PolylineLayer` for trails, built the same way, called from `refresh()`.
- Rotation by heading: `_symbol(icon, course)` already rotates by course (`_course`, `_map_rotation` for heading-up). Use one plane glyph rotated by `track`.
- Hiding: `mapfilter.SOURCES` / `HIDEABLE_SOURCES` (`src/aprs_kiss_core/mapfilter.py:51`) already has `tak_net`. Adding `"adsb"` would put aircraft in the existing map filter for free.
- Map menu: `_offline_btn()` builds the tools popup with `check_item(...)` for "Weather warning areas" (`map_wx_shapes`, line 1085) and "Count". An **"Aircraft (ADS-B)"** check item goes there, saved to `config.map_adsb`.
- Settings: a new `_section("ADS-B aircraft", ft.Icons.FLIGHT, …)` in `views/settings.py`, next to the TAK block (line ~450, saved at ~1949). Fields: source (Off / Local receiver URL / adsb.lol / airplanes.live / adsb.fi), URL or host, radius, maximum altitude, refresh time, "only when the map is on screen".
- Config: new fields in `src/aprs_kiss_core/config.py` near `tak_net_in` (line 205).
- Fetching: the engine already does HTTP with `asyncio.to_thread(<module>.fetch, …)` and a polite User-Agent (`aprsfi.fetch`, `nwsareas.fetch`, lines 1744 and 2498). Same pattern.
- Mobile: `app.py` already stops drawing in the background (`_lifecycle`, line ~1826) and pauses network checks after a resume (`_checking_paused`). The ADS-B poller should check the same flags: **no polling while the map isn't on screen or the app is in the background.**
- Pi server: the server runs the same engine and serves the screens as a web page, so a local readsb on the Pi works there with no extra code. It is the natural home for RTL-SDR users.
- Last-heard box, trails and fading: `lastheard_box.py` and `trails.py` work on `station.heard`. Keep aircraft **out** of them in v1 (the user decides "mix into list" later). Aircraft get their own short trail (for example 5 min, kept in `adsb.py`, thinned like `station._thin`), and fade after 30–60 s without a position. They are dropped after 60–120 s, because ADS-B is real-time and APRS-style 30–60 min ages make no sense.
- Limits: `MAX_MARKERS = 400` / `MAX_MARKERS_PHONE = 150`, and `REBUILD_SECONDS = 2.0`. Aircraft need their own cap (for example 200 desktop / 60 phone, nearest first). Clip to `self._area` like stations.

## 3. What to show

- **Marker:** a plane glyph rotated by `track`, coloured by altitude band (the tar1090-style gradient, or a few steps). The label is `flight` (callsign) or else registration or hex, with a second line like `FL350 · 450 kt` or `3500 ft ↑`. Use the app's units (`units.py`).
- **Tap:** a sheet with hex, flight, registration, type, altitude (baro/geom), vertical rate, ground speed, track, squawk, distance and bearing from us, age, plus links to a tracker (adsb.lol / tar1090 / airplanes.live with `?icao=`).
- **Squawk 7500 / 7600 / 7700** (or `emergency` ≠ `none`): a red marker and label, never faded, ideally reusing the app's existing emergency styling (`emergency()` in map.py). Optionally a notification, off by default.
- **Trail:** a short polyline, the last N minutes.
- **Age-out:** faded after `seen_pos` > 30 s, removed after 120 s.
- **Duplicates with APRS:** aircraft that are also in APRS are typically:
  - balloon, glider or GA pilots with an SSID **-11** and symbols `/'` (small aircraft), `/^` (large), `\^`, `/O` (balloon);
  - OGN/FLARM traffic gated as `FLRxxxxxx` / `ICAxxxxxx` / `OGNxxxxxx`, whose suffix *is* the 24-bit ICAO hex;
  - occasional ADS-B→APRS objects named by flight or registration.

  **Match rules**, in order:
  1. An APRS call or object whose `ICA`/`FLR`/`OGN` suffix equals the hex.
  2. A station or object name equal to `flight` or the registration (`N12345` vs `N12345-11`, ignoring the SSID).
  3. Optionally, an aircraft-symbol station within about 1 km and 1000 ft of an aircraft heard in the same minute.

  When they match, the **APRS station wins** (it is the ham's own report) and the ADS-B marker is hidden or merged. The station's details sheet gains "ADS-B: FL085, 120 kt, squawk 1200".

## 4. Proposed design and phases

**Phase 1 — minimal (about 2–3 days with tests):**
- `aprs_kiss_core/adsb.py`: a parser for the readsb/v2 JSON, an aircraft store with age-out and short trails, and a poller (one `to_thread` GET every 2 s locally, 5 s online).
- Sources: **local `aircraft.json` URL** and **one free online feed** (airplanes.live or adsb.lol) with radius around my position, both behind one setting. Off by default.
- Its own map layer, a map-menu toggle, a map filter source `adsb`, heading-rotated icons, a label, a tap sheet, highlighted emergency squawks, a 5-minute trail, age-out.
- Polling only while the map is shown and the app is in the foreground; the cap applies.
- Tests: the parser with fixture JSON, age-out, the cap, and a "never reaches Station/IS" test. Help text and translations (the app is bilingual EN/CS, plus other `lang/` files).

**Phase 2:**
- APRS ↔ ADS-B duplicate matching (the rules above), and ADS-B info on the APRS station sheet.
- An SBS 30003 TCP source (for receivers without HTTP).
- Altitude and distance filters; an "aircraft list" view, or an option to mix aircraft into the station list or last-heard box (the user's choice, off by default).
- Emergency-squawk notification.

**Phase 3 (maybe):**
- ADS-B Exchange (own key) and OpenSky (OAuth2) adapters.
- Pi-server "readsb setup" help page; the `/display` dashboard showing a count of aircraft overhead.
- A type icon by `category` (heavy, rotorcraft, glider, balloon, drone).

**Risks:**
- **Performance:** hundreds of aircraft over a big city. Each Flet marker is a control sent to the Flutter side, and rebuilding 300 markers every 2 s will stutter, especially on phones and in the Pi's web UI over Wi-Fi. Mitigations: the cap, nearest first; clip to the visible area; a change key (round positions to about 50 m and skip aircraft that didn't move); cache markers per hex as `_cache` does; refresh every 2–5 s instead of 1 s.
- **Battery and data on phones:** polling online at 1 request every 5 s is about 1–3 MB an hour. Poll only while the map is on screen, never in the background. iOS keeps the app alive in the background only for `location` / `bluetooth-central`, and ADS-B must not lean on those.
- **iOS local network:** a LAN receiver needs `NSLocalNetworkUsageDescription` in `[tool.flet.ios.info]`, and the iOS prompt.
- **Online terms:** airplanes.live and adsb.fi are non-commercial at 1 request/s; adsb.lol may add keys. The app is free, but it would send many users' traffic to these services with our User-Agent. Use a polite interval and attribution in the UI/help, and maybe ask the services first. Upstream (michalsiman) should be comfortable with that.
- **Scope creep:** the app is an APRS/packet client. ADS-B should stay a clearly labelled, optional overlay.

## 5. Recommendation for v1

Ship **Phase 1 with the local `aircraft.json` source first** (readsb/dump1090-fa/piaware, zero third-party terms). It fits the Pi station server perfectly and works on every platform over the LAN. Add **one online feed (airplanes.live or adsb.lol) as an opt-in** second source in the same PR or a follow-up. Keep aircraft in their own layer and out of the station list, last-heard box, iGate and APRS-IS.

## 6. Questions for you

1. Sources for v1: local receiver only, or local plus one online feed? If online, which one (adsb.lol, airplanes.live, adsb.fi)?
2. Do you have a readsb/dump1090 receiver to test against, and at what URL shape (`/data/aircraft.json`, `/tar1090/data/aircraft.json`, `/skyaware/data/aircraft.json`)?
3. Should aircraft ever appear in the station list or last-heard box, or only on the map (my suggestion: map only in v1)?
4. Duplicates: when an APRS station matches an aircraft, hide the ADS-B marker (my suggestion), or show both linked?
5. Emergency squawks: highlight only, or also a notification/sound?
6. Should we check with upstream (michalsiman) before building? It's a sizeable new feature with third-party online terms.
