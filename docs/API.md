# The app's API: APRS objects, stations, frames

*Česky: [API.cs.md](API.cs.md)*

Another program can make, change, switch and delete the [APRS objects](../README.md) the app sends: a club's
list of repeaters, a contest or event logger, a script on a timer, a home-automation system. It runs on the same
computer, a Raspberry Pi or a server, and talks to the app over a small **REST API** (JSON over HTTP),
described by **OpenAPI 3.1**.

## Switching it on

**Settings › API for other programs › Allow the API**, then **Save**.

- By default only programs on **the same computer** can reach it (`127.0.0.1`). *Also from other computers in
  the network* opens it to your network (`0.0.0.0`). Do not forward the port to the internet.
- The port is **8765** unless you change it.
- Every call needs the **key** shown there: `Authorization: Bearer <key>`. *New key* makes another one: the
  old key stops working after Save.
- It runs while the app runs: the desktop app, the [station server on a Raspberry Pi](RASPBERRY.md) (best for
  something that runs all the time), or the phone with the app open (or running in the background).

## Calls

The address is `http://<computer>:8765/api/v1`.

| Call | What it does |
|---|---|
| `GET /status` | the app's version, the callsign, whether transmitting is on, how many objects, the TNC and APRS-IS, the counters |
| `GET /objects` | all our objects |
| `GET /objects/{name}` | one object |
| `PUT /objects/{name}` | make it, or replace everything it says (`lat` and `lon` needed) |
| `PATCH /objects/{name}` | change some of it: only the fields sent |
| `DELETE /objects/{name}` | off the maps (sent as killed a few times) and out of the list |
| `GET /stations?seconds=3600` | the stations heard, each with how it reaches us (see below) |
| `GET /network?seconds=3600` | how many stations reach us which way, and through which digipeaters |
| `GET /packets?after=0&wait=0` | the frames heard and sent, numbered (see below) |
| `POST /send` | a message or a query to a station – only when allowed (see below) |
| `POST /emergencies/ack` | acknowledge a station's EMERGENCY (`{"call": "N0CALL-9"}`, or no body: all of them) |
| `GET /openapi.json` | the full description (no key needed) |

A name with a space goes in the address as `%20` (`/objects/FIELD%20DAY`).

### An object

```json
{
  "name": "OK0XYZ",
  "lat": 49.6729,
  "lon": 13.4561,
  "symbol": "/r",
  "comment": "Hill repeater",
  "frequency_mhz": 145.6,
  "tone_hz": 88.5,
  "offset_khz": -600,
  "via": "both",
  "every_minutes": 30,
  "start": "2027-05-10T00:00:00+02:00",
  "until": "2027-10-13T00:00:00+02:00",
  "enabled": true,
  "state": "waiting",
  "sent": 0,
  "last_sent": null,
  "packet": ";OK0XYZ   *101200z4940.37N/01327.37Er145.600MHz T088 -060 Hill repeater"
}
```

| Field | |
|---|---|
| `name` | 1–9 characters, ASCII (accents are dropped); in the address, not in the body (PATCH may send `name` to rename) |
| `lat`, `lon` | the position, degrees |
| `symbol` | the APRS symbol, table and code: `/r` repeater (default), `/E` event, `/;` camp, `/h` hospital… |
| `comment` | up to 43 characters together with the frequency |
| `frequency_mhz`, `tone_hz`, `offset_khz` | optional; sent first as `145.600MHz T088 -060`, which maps and radios read |
| `via` | `radio`, `internet` or `both` |
| `every_minutes` | 5, 10, 15, 30, 60 or 120; 5 only with `via: internet` |
| `start`, `until` | optional, ISO 8601. A date alone (`2027-05-10`) means from the start of that day, or for `until` to its end. A time without a zone is local time. `null` removes it |
| `enabled` | `false` switches it off: sent as killed, kept in the list |
| `state` | read only: `on`, `waiting` (before `start`), `off`, `ended` (after `until`) |
| `sent`, `last_sent`, `packet` | read only: how many copies went out, when the last one, what goes on air |

An object goes out at once, again after 1 and 5 minutes, then every `every_minutes`. Before `start` it waits; at
`until` it switches itself off.

### Answers

`200` done, `201` made, `204` deleted, `400` something is wrong (the reason in `{"error": "…"}`), `401` no key or
a wrong one, `403` sending not allowed, `429` too many messages, `404` no such object, `503` not sent – transmitting is off and the internet is not connected;
nothing changed.

## Your own scripts: stations, the network, frames, sending

Instead of plug-ins inside the app, a script of your own – in any language, on the same computer or a Raspberry Pi
– reads what the app knows. It cannot crash the app, and reading never transmits.

### The station's counters

`GET /status` also says whether the TNC and APRS-IS are connected, how long the app has run (`uptime`, seconds),
how long ago the TNC sent its last frame (`tnc_last_frame`, seconds, `null` never: a port that opens but stays
silent is not the TNC) and for how long it has been connected (`tnc_connected_for`), and what it has counted since it started – for a small display next to the radio, for example:

```json
"counters": {"heard": 412, "decoded": 301, "duplicates": 96, "decode_errors": 3, "own_repeated": 12,
             "digipeated": 57, "sent": 40, "rf_to_is": 250, "is_to_rf": 2, "stations": 64}
```

`heard` is every frame from the radio: `decoded` (new), `duplicates` (heard again through another digipeater),
`decode_errors` (unreadable) and `own_repeated` (our own frames repeated by a digipeater). `digipeated` is what
our digipeater repeated, `sent` what we sent ourselves, `rf_to_is` and `is_to_rf` the iGate, `stations` the
stations heard.

### Stations in EMERGENCY

`GET /status` lists the stations sending a Mic-E EMERGENCY, from the first such packet until they send another
kind of position: `"emergencies": [{"call": "N0CALL-9", "since": 240, "last": 30, "latitude": 49.6,
"longitude": 13.1, "acknowledged": false}]` (`since` and `last`: seconds ago). The app shows each in a red bar
until it is acknowledged – there, or with `POST /emergencies/ack`.

### The app's mode

`GET /status` says what the app is doing: `"mode": "aprs"` (as usual), or one of the exclusive modes – `"kiss"`
(only the network KISS TNC server), `"bbs"`, `"tak"`. With the network KISS TNC server on, `"kiss_server"` tells its
state: `{"mode": "rx" | "full", "port": 8001, "running": true, "error": "", "clients": [{"peer": "192.168.0.38:51234",
"since": …, "received": 40, "sent": 17, "dropped": 1}], "refused": 0}` (else `null`). In the `"kiss"` mode the API
runs too, but only reads: every call but GET answers 409.

### How the stations reach us

`GET /stations?seconds=3600` (the default: the last hour) lists the stations heard, objects left out:

```json
{"call": "N0CALL-9", "category": "digi", "hops": 2, "digis": ["DIGI2", "DIGI1"], "reply_path": "DIGI1,DIGI2",
 "igate": null, "also_internet": true, "last_rf": "2027-05-10T18:02:11", "last_is": "2027-05-10T18:02:12",
 "lat": 49.75, "lon": 13.38, "path": "DIGI2*,DIGI1*,WIDE2*", "symbol": "/>", "comment": "…", "packets": 14}
```

| `category` | |
|---|---|
| `direct` | our radio heard it with no digipeater |
| `digi` | our radio heard it through digipeaters (`digis`, in order) |
| `rf_igate` | our radio heard it, but sent out by an iGate from the internet: the internet was on the way |
| `gated` | only from the internet, put there by an iGate (`igate`) that heard it by radio |
| `internet` | only from the internet, never on the air |

`direct` and `digi` are the stations still heard with the internet down. `reply_path` is the way back to the
station: its digipeaters the other way round. It is always from your own station's point of view.

`GET /network?seconds=3600` gives the counts: `{"total", "rf_only", "counts": {category: n}, "digipeaters":
[{"call", "stations"}]}`. The app shows the same under *More › Network analysis*, with a CSV export.

### The frames on the air

`GET /packets?after=0` gives the last frames heard and sent: `{"next": 1234, "packets": [{"seq", "time", "out",
"tnc2", "hex"}]}`. Ask again with `after` = the `next` you got to get only the new ones; `wait=20` holds the
answer up to 20 s until one comes (long polling), so a loop follows the frequency without asking all the time.

### Sending a message or a query

`POST /send {"to": "N0CALL-9", "text": "?APRSP", "via": "radio", "path": "DIGI1,DIGI2", "ack": false}`

Off unless **Settings › API › Also send messages and queries** is ticked (`403` otherwise). At most 10 messages
in 10 minutes through the API (`429`), and the app's own transmit limits apply. `via`: `radio`, `internet` or
`both`; `path` (radio only) instead of the configured one; `ack: true` (the default) repeats it until it is
acknowledged. The queries a station answers: `?APRSP` position, `?APRSS` status, `?APRSD` the stations it hears
directly, `?APRST` the route. The APRS frequency is shared: ask slowly, a few stations at a time.

[examples/network_report.py](examples/network_report.py) prints the radio/internet analysis and, with `--ask`,
queries the stations heard by radio alone, one every 30 s.

## Examples

```sh
KEY=…   # from Settings › API
API=http://127.0.0.1:8765/api/v1

# a repeater, on the air from 10 May to 12 October
curl -X PUT "$API/objects/OK0XYZ" -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
  -d '{"lat": 49.6729, "lon": 13.4561, "frequency_mhz": 145.6, "tone_hz": 88.5, "offset_khz": -600,
       "comment": "Hill repeater", "start": "2027-05-10", "until": "2027-10-12"}'

# a new comment
curl -X PATCH "$API/objects/OK0XYZ" -H "Authorization: Bearer $KEY" -d '{"comment": "QRT for maintenance"}'

# off for now, on again later
curl -X PATCH "$API/objects/OK0XYZ" -H "Authorization: Bearer $KEY" -d '{"enabled": false}'
curl -X PATCH "$API/objects/OK0XYZ" -H "Authorization: Bearer $KEY" -d '{"enabled": true}'

# all of them, then one away
curl "$API/objects" -H "Authorization: Bearer $KEY"
curl -X DELETE "$API/objects/OK0XYZ" -H "Authorization: Bearer $KEY"
```

Python, with nothing but the standard library:

```python
import json, urllib.request

API, KEY = "http://127.0.0.1:8765/api/v1", "…"

def call(method, path, body=None):
    req = urllib.request.Request(API + path, method=method, data=json.dumps(body).encode() if body else None,
                                 headers={"Authorization": f"Bearer {KEY}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req) as r:
        return json.load(r) if r.status != 204 else None

call("PUT", "/objects/MEET", {"lat": 49.75, "lon": 13.38, "symbol": "/E", "comment": "Club meeting 18:00",
                             "until": "2027-06-01"})
```

The OpenAPI description (`GET /api/v1/openapi.json`) can be opened in Swagger UI or Postman, or used to generate
a client.
