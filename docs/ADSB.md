# ADS-B aircraft – guide

**English** · [Česky](ADSB.cs.md)

APRS & Packet can show the aircraft around you: on the map, in a list and in the Monitor. They come from your
own ADS-B receiver or from a service on the internet.

**Aircraft are only shown.** They are never transmitted, never sent to APRS-IS and never mixed into the station
list. ADS-B is off until you choose a source, and nothing is asked for while no screen needs it.

## Quick start

1. Open **Settings › ADS-B aircraft**.
2. In **Aircraft from**, choose a source.
3. Fill in the receiver's address, or your API key for an internet service, and press **Save**.
4. Watch the line under *Aircraft from*. It says *connecting…*, then how it ended (see
   [Status and problems](#status-and-problems)).
5. Open the map. **More › Aircraft** appears in the menu too.

## Sources

| Source | What you need | Asked every | Aircraft shown |
|---|---|---|---|
| **My own receiver** | a program that decodes ADS-B, reachable over HTTP | 2 s | all it hears |
| **airplanes.live** | internet, your own API key | 5 s | within the chosen distance of the map's middle |
| **ADS-B Exchange** | internet, your own RapidAPI key (paid) | 10 s | within the chosen distance of the map's middle |

Both internet services are for personal, non-commercial use; see their terms. ADS-B Exchange costs about $10 a
month for 10,000 requests, which last about 28 hours of aircraft on screen. A key stays on your device and goes only
to its own service.

The OpenSky Network is not offered: its terms ask for a written licence to use its API in an app.

## Your own receiver

Any of the usual programs for an RTL-SDR stick works: readsb, dump1090-fa, tar1090, PiAware or a feeder image, and
the original dump1090. Type its address in one of these ways:

| Address | What the app asks |
|---|---|
| `raspberrypi.local` or `192.168.1.20:8080` | the usual places on that computer, until one answers |
| `http://raspberrypi.local/tar1090` | that folder's `data/aircraft.json` first, then the usual places |
| `http://192.168.1.20/data/aircraft.json` | exactly that file |

The usual places are `/tar1090/data/aircraft.json`, `/skyaware/data/aircraft.json`,
`/dump1090-fa/data/aircraft.json`, `/dump1090/data/aircraft.json`, `/data/aircraft.json` and `/data.json`.

On the [Raspberry Pi station server](RASPBERRY.md) with the stick in the same Pi, use `localhost`.

### The original dump1090 (EmComm Tools)

antirez's dump1090 serves `/data.json` on its HTTP port. Give the computer and the port, for example
`etc-laptop.local:1090`; EmComm Tools starts it with `--net-http-port 1090`.

It sends less than the newer programs: no squawk, so **emergencies cannot be highlighted**, and no registration, type
or category. For US aircraft the app fills in the last three itself (see [US aircraft](#us-aircraft)).

### From outside your network

Put a web server with HTTPS in front of the receiver and protect it with a password. Do not forward the receiver's own
port to the internet. With Apache (modules `proxy`, `proxy_http` and `ssl`), create the password file:

```
sudo htpasswd -c -B /etc/apache2/adsb.htpasswd user
```

Then, in the HTTPS virtual host:

```apache
<Location "/adsb/data.json">
    AuthType Basic
    AuthName "ADS-B receiver"
    AuthUserFile /etc/apache2/adsb.htpasswd
    Require valid-user

    ProxyPass        http://192.168.1.50:1090/data.json
    ProxyPassReverse http://192.168.1.50:1090/data.json
</Location>
```

For a newer program, use its `aircraft.json` in both places instead of `data.json`. In the app, the user name and
password go into the address:

```
https://user:password@adsb.example.org/adsb/data.json
```

Some characters in a password have to be written as codes. Others, such as `&` and `@`, can stay as they are.

| Character | Write |
|---|---|
| `%` | `%25` |
| `/` | `%2F` |
| `#` | `%23` |
| `?` | `%3F` |

The password can be read in the address field in Settings, but the status line, the errors and the log leave it out. It
is sent only to that address, not along a redirect to another one. Over `http://` it crosses the internet readable, so
use `https://`.

## On the map

- **Picture:** a plane, helicopter or glider turned the way it flies, or a balloon.
- **Colour:** the altitude, from orange (low) through yellow, green, cyan and blue to violet and pink (high); grey on the
  ground. The bar at the bottom of the map is the key.
- **Tag:** the flight, or the registration when there is none, and a line with the altitude and speed (↑ climbing,
  ↓ descending). **Aircraft tags** in Settings choose what that line says: altitude, speed, course, registration, type or
  model, squawk, how long ago heard.
- **Trail:** the last 5 minutes, coloured by the altitude flown there.
- **Age:** faded after 30 seconds without a position, gone after 2 minutes.
- **Emergency:** an aircraft squawking **7500** (hijack), **7600** (radio failure) or **7700** (emergency) is red and
  never fades.

Tap an aircraft for its details and a link to it on the web: on ADS-B Exchange when that is the source, otherwise on
airplanes.live. The map menu's **Aircraft (ADS-B)** and
**Aircraft trails** show or hide them.

At most 200 aircraft are drawn, 60 on a phone: the nearest to the map's middle, and emergencies always.

### Aircraft that also send APRS

An aircraft heard on APRS too is drawn once, as its APRS station. The app takes them for the same one when

- the station's callsign is an OGN/FLARM one (`FLR…`, `ICA…`, `OGN…`) with the aircraft's ICAO address, or
- the callsign equals the flight or registration, and the station has an aircraft or balloon symbol, has SSID -11, or is
  within 20 km of the aircraft.

### US aircraft

The app works out the registration (N-number) of a US aircraft from its ICAO address. The make, model and kind come from
a copy of the FAA's aircraft registry inside the app, so nothing is downloaded. The copy holds only aircraft and models,
nothing about owners. Aircraft from elsewhere show what their source sends.

## In the list: More › Aircraft

Each aircraft with its distance and bearing, altitude, speed, course, registration, squawk and model, and how long ago it
was heard. Sort by time, distance or name; search by flight, registration, ICAO address, type or squawk. Emergencies are
always on top. Tap one to see it on the map.

The entry is in the menu only while a source is chosen.

## In the Monitor

```
12:34:56 << [ADS-B] 4B1234 SWR123 · HB-JXA · A320 · FL350 · 450 kt · 270° · 47.12345,8.12345 · 1000
```

That is the ICAO address, flight, registration, type, altitude, speed, course, position and squawk; what the source does
not send is left out. An aircraft gets a line when it is first heard, then at most one every 30 seconds, or every 5
seconds while it squawks an emergency.

The plane button hides these lines. They are kept apart from the radio frames, so a busy sky never pushes frames out of
the Monitor.

## When the source is asked

Only while one of these is on screen: the map (with *Aircraft (ADS-B)* on), More › Aircraft, Settings, or the Monitor
with the plane button on. About 20 seconds after you leave them, the asking stops.

After a failure the app waits longer and longer between tries. When a service says there were too many requests, the app
waits as long as it asks, at most an hour.

## Status and problems

The line under *Aircraft from* shows the source **as saved**. Saving another source, address or key asks again at once.

| It says | What it means |
|---|---|
| connecting… | the source has been asked and has not answered yet |
| connected · 12 aircraft · … | it answers; the address or service it comes from is at the end |
| not connected – … · again in 16 s | the last try failed, why, and when the next one comes |

| Reason | What to check |
|---|---|
| timed out | the computer is off, on another network, or a firewall is in the way |
| Connection refused | the computer is there, but nothing listens on that port: is the program running, is the port right? |
| 404 Not Found | the web server answers, but the file is not there: check the path |
| username or password refused | the user name and password in the address, and the codes for special characters |
| the receiver asks for a username and password | put them into the address: `https://user:password@…` |
| the receiver's address can't be read | often a `/`, `#` or `?` in the password that is not written as its code |
| API key refused | the key, and whether your subscription is active |

**Connected, but no aircraft?** Only aircraft that send a position are shown. With an internet service, choose a larger
distance or move the map.

## For developers

- `src/aprs_kiss_core/adsb.py`: the sources, reading their answers, the aircraft store, tags and colours.
- `src/aprs_kiss_core/faa.py`: registrations and models of US aircraft. The table is rebuilt from the FAA's public
  database with `python3 tools/build_faa_aircraft.py <ReleasableAircraft.zip>`.
- `tests/test_adsb.py`: the tests.
