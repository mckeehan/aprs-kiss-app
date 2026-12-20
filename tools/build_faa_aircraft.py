"""Build the table of US aircraft (make, model, kind by ICAO address) from the FAA's Releasable Aircraft Database.

    python3 tools/build_faa_aircraft.py <ReleasableAircraft.zip or the folder it was unpacked into> [<out>]

<out> defaults to src/aprs_kiss_core/faa_aircraft.bin.gz – the copy that comes with the app, read by
aprs_kiss_core/faa.py (its docstring has the layout). Rebuild it now and then (the registry changes daily; a
release or two a year keeps it close enough).

The database (US government data, public domain) is the ZIP on
https://www.faa.gov/licenses_certificates/aircraft_certification/aircraft_registry/releasable_aircraft_download
(about 70 MB). Only MASTER.txt (each aircraft: its N-number, Mode S address, model code, kind) and ACFTREF.txt
(each model code: make and model) are read, and only those fields: nothing about the owners goes into the table.
"""

from __future__ import annotations

import csv
import datetime
import gzip
import io
import json
import pathlib
import sys
import zipfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
from aprs_kiss_core import faa  # noqa: E402

OUT = pathlib.Path(__file__).resolve().parents[1] / "src/aprs_kiss_core/faa_aircraft.bin.gz"
TRIM = (" INC", " CO", " CORP", " CORPORATION", " LLC", " LTD", " COMPANY")  # "ROBINSON HELICOPTER CO" → "…HELICOPTER"


def _rows(source: pathlib.Path, name: str):
    """The rows of one of the database's files, as dicts with their headers trimmed."""
    if source.is_dir():
        handle = (source / name).open(encoding="utf-8-sig", newline="")
    else:
        with zipfile.ZipFile(source) as z:
            handle = io.TextIOWrapper(io.BytesIO(z.read(name)), encoding="utf-8-sig", newline="")
    with handle:
        reader = csv.reader(handle)
        head = [h.strip() for h in next(reader)]
        for row in reader:
            yield {h: (row[i].strip() if i < len(row) else "") for i, h in enumerate(head) if h}


def _make(text: str) -> str:
    text = " ".join(text.split())
    for end in TRIM:
        if text.endswith(end) and len(text) > len(end) + 2:
            text = text[: -len(end)].rstrip(" ,.")
    return text


def build(source: pathlib.Path) -> tuple[bytes, dict]:
    refs = {r["CODE"]: (_make(r["MFR"]), " ".join(r["MODEL"].split())) for r in _rows(source, "ACFTREF.txt")}
    models: dict[tuple[str, str, str], int] = {}
    index = bytearray(3 * faa.COUNT)
    count = 0
    for r in _rows(source, "MASTER.txt"):
        try:
            i = int(r["MODE S CODE HEX"], 16) - faa.FIRST
        except ValueError:
            continue
        if not 0 <= i < faa.COUNT:
            continue
        make, model = refs.get(r["MFR MDL CODE"], ("", ""))
        if r.get("KIT MFR") and r.get("KIT MODEL") and not model:  # an amateur-built: the kit's
            make, model = _make(r["KIT MFR"]), " ".join(r["KIT MODEL"].split())
        key = (make, model, r["TYPE AIRCRAFT"])
        if not any(key):
            continue
        n = models.setdefault(key, len(models) + 1)
        index[3 * i:3 * i + 3] = n.to_bytes(3, "big")
        count += 1
    info = {"date": datetime.date.today().isoformat(), "aircraft": count,
            "models": [list(k) for k in sorted(models, key=models.get)]}
    head = json.dumps(info, ensure_ascii=False, separators=(",", ":")).encode()
    return gzip.compress(faa.MAGIC + b"\n" + head + b"\n" + bytes(index), 9, mtime=0), info


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    out = pathlib.Path(sys.argv[2]) if len(sys.argv) > 2 else OUT
    data, info = build(pathlib.Path(sys.argv[1]))
    out.write_bytes(data)
    print(f"{out}: {info['aircraft']} aircraft, {len(info['models'])} models, {len(data) / 1e6:.2f} MB")


if __name__ == "__main__":
    main()
