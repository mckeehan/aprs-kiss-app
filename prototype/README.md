# Navit maps: prototype

A throwaway branch to find out whether offline street maps can be drawn from Navit's `.bin` files without holding up the
radio. Not meant to be merged: the reader and the drawing will come as separate pull requests, with tests.

- `src/aprs_kiss_core/navitmap.py`: reads the file (written from the documented format, standard library only)
- `src/aprs_kiss_core/navitdraw.py`: the table of colours, widths and zooms, and the drawing (Pillow)
- `src/aprs_kiss_core/tilemaps.py`: a few lines that open such a file like any other imported map
- `src/aprs_kiss_app/navit_probe.py`, `prototype/`: the measurements only

## Looking at it

Run the app as usual and import a `.bin` file with the offline maps. Nothing else changes.

## The radio test

Do this with a separate data folder (`APRS_KISS_DATA`). In it, set the callsign N0CALL-7, a network TNC at
127.0.0.1:8971, the fill-in digipeater (not viscous) and transmitting on, and import one Navit map and one MBTiles map.
Nothing goes on the air: the TNC is simulated.

    python prototype/simulated_tnc.py events.jsonl
    NAVIT_PROBE="300 screens=1" python src/main.py
    python prototype/report.py <data folder>/navit-probe.json events.jsonl

The app pans the map by itself, 300 seconds each with the map still, the MBTiles map and the Navit map. `place=lat,lon`
after the 300 says where, and both maps have to cover it; without it, the middle of the Navit map. On a phone, copy the maps and a `probe.txt` with the
same words (and `host=` the computer's address) to the app's own folder; without that file the app starts as always.
