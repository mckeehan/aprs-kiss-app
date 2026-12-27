# Missing APRS features

Gaps between the APRS Protocol Reference 1.2 (APRS12c) and this app: found on 2026-12-10 by checking each
feature page of an APRS wiki built from that spec against the code, and updated on 2026-12-26 for version
2.16.0. Packet parsing is done by aprslib; [`parser.py`](https://github.com/michalsiman/aprs-kiss-app/blob/main/src/aprs_kiss_core/parser.py) keeps only the fields
in `KEEP`.

## Received data that is ignored or not shown

| Feature | Spec | What is missing |
|---|---|---|
| PHG / RNG range circles | ch. 7 | aprslib decodes `phg`, but `parser.py` drops it. No range circle is drawn from `PHGphgd`, `RNGrrrr` or the compressed range byte. PHGR (`PHGphgdN/`, beacons per hour) and the directivity offset (circle shifted ⅓ radius toward the favoured direction) are also missing. |
| Position ambiguity circles | ch. 6 | Received ambiguous positions are drawn as an exact symbol. The spec asks for a circle of 0.1, 1, 10 or 60 nm, with the symbol hidden once the circle is larger than it. The app only *sends* ambiguity. |
| Signposts (`\m` + `{55}`) | ch. 11 | The 1–3 character overlay text is not shown on the symbol. |
| Storm data (`/ST/www^GGG/pppp>RRR&rrr%ggg`) | ch. 12 | Not decoded. Hurricane/storm objects show only the raw comment: no sustained wind/gust, pressure or wind radii. |
| Direction finding (`/BRG/NRQ`, `DFSshgd`, Agrelo `%nnn/n`) | ch. 7, 8, App. 1 | Not decoded. No bearing lines (length 2^R miles, accuracy from Q) and no omni-DF signal-strength circles. |
| Mic-E custom statuses | ch. 10 | The standard statuses (Off Duty … Priority, Emergency) are shown in the station details; custom C0–C6 are not. |
| Beam heading / ERP (`^HP`) | ch. 16 | Not decoded from status reports. |
| Maidenhead grid status (`>IO91SX/-`) | ch. 16 | A station that sends only a grid locator is not placed on the map. |
| Station capabilities (`<IGATE,MSG_CNT=n,LOC_CNT=n`) | ch. 15 | The app answers `?IGATE?`, but replies from other IGates are not parsed or shown. |
| Raw NMEA positions (`$GPRMC`, `$GPGGA`, …) | ch. 5 | Fall to "unknown format". Discouraged on air, but receivers should still understand them. |
| Raw weather (Ultimeter `$ULTW`/`!`, Peet Bros `#`/`*`) | ch. 12 | Not decoded. |
| Telemetry `BITS.` from other stations | ch. 13 | Received `T#` with PARM/UNIT/EQNS works; the bit-sense/project-title message is not applied. |
| User-defined (`{` / `{{`) | ch. 19 | Shown as unknown. The spec allows ignoring them; the Direwolf (`{D`) and SARTrack (`{S`) types could be named. |

## Things the app does not send

| Feature | Spec | Notes |
|---|---|---|
| `!DAO!` extra precision | ch. 5 | Plain positions go out at 0.01′ (≈ 18 m); base-91 DAO gives ≈ 1 ft. Compressed ones are already exact to about 1 m. |
| Items (`)`) | ch. 11 | Only objects are sent. Minor: items are not recommended on RF. |
| Weather reports of its own position | ch. 12 | Weather goes out only as a weather object (read from a WXNOW.TXT file); `?WX?` is answered with that object. |
| NTS radiogram helpers (`N#\`, `NA\`, `N1\`…`N6\`, `NS\`) | ch. 14 | They read fine as plain messages; a form to compose and display them is missing. |
| Auto-answer / away reply | App. 7 | If added: text starts `AA:`, no message number, one reply per incoming message, off at start-up, cancelled when the operator returns. |
| Frequency in messages (`QSY FFF.FFFMHz!`) | ch. 18 | Optional; the spec calls it premature. |

## Not applicable

- **APRS Voice Alert** (CTCSS 100 Hz on the data radio) is a radio setting, not something the app does.
- **`!x!` no-archive** is honoured by archives such as aprs.fi.
- **ALTNET** is marked unclear by the spec's editor.
- **Range-scale wording** is a convention for describing map views.

## Already covered

Plain, compressed and Mic-E positions (received and sent) with the standard Mic-E statuses, symbols and overlays,
objects (including kill and replace), area objects (received, drawn and sent, line corridors too), weather objects,
messaging with Reply-ACK and message groups, bulletins, announcements and NWS alerts, telemetry (sent; received
`T#` with PARM/UNIT/EQNS), general and directed queries, repeater and frequency objects, digipeating (WIDEn-N,
duplicate suppression), third-party/APRS-IS, device IDs (tocalls), dead reckoning, and CSMA settings.

## Suggested order

1. PHG / RNG range circles
2. Ambiguity circles
3. Signposts
4. Storm data
5. DF bearings
