# TAK over the radio – specification

**English** · [Česky](TAK.cs.md)

In TAK mode APRS & Packet is a TAK station over the radio: it sends its position and GeoChat to
other stations and shows theirs on its map. While TAK runs, everything else in the app is off
(switching it on takes a typed confirmation); tune the radio to a channel agreed with your team,
never to the APRS frequency.

## On the air

| | |
|---|---|
| Frame | AX.25 UI, destination `TAK`, source the sender's callsign, no digipeater path |
| Control / PID | `0x03` / `0xF0` |
| Information field | one **TAK Protocol version 1** message, mesh-framed: `0xBF 0x01 0xBF` followed by a protobuf `TakMessage` with one `CotEvent` (the `.proto` files of [takproto](https://github.com/snstac/takproto)) |
| Size | at most 256 bytes per frame |
| Encryption | none – amateur radio |

**Position (PLI):** `type` `a-f-G-U-C`, `uid` the callsign with SSID, `how` `m-g`, `lat`/`lon`, `hae`
from the GPS (otherwise 9999999), `ce`/`le` 10, `staleTime` three position intervals later;
`detail.contact.callsign`, `detail.group` (team colour and role, ATAK's names), `detail.track` (speed in
m/s and course). About 150 bytes; sent every *N* minutes (Settings › TAK) and with the button.

**GeoChat:** `type` `b-t-f`, `uid` `GeoChat.<sender uid>.<room>.<id>`, `how` `h-g-i-g-o`, no position,
`detail.xmlDetail`:

```xml
<__chat chatroom="All" senderCallsign="OK1SIM"/><remarks to="All">the text</remarks>
```

The room is `All` for everybody, or the recipient's uid for one station. This is ATAK's GeoChat
without its optional attributes (ATAK's own form is about 500 bytes, too long for one frame); receivers
also read ATAK's full form (`All Chat Rooms`). A longer text is sent as several events, split between
words.

Received events with a position (any `a-…` type, spot markers) are shown on the map, coloured by team
(or by affiliation: friend blue, hostile red, neutral green, unknown yellow) and faded once stale.

## Compatibility

The payload is TAK Protocol v1, so ATAK, WinTAK, iTAK, takproto and PyTAK read and write it. Between
a TAK client and the radio a gateway is needed (TAK over the radio is not bridged to a network); the
compact GeoChat is valid CoT that ATAK displays.

## TAK on the network (ATAK, WinTAK, iTAK)

Independently of TAK mode, APRS & Packet can send **the heard APRS stations to TAK clients on the network** and
show **TAK users from the network on its map** (Settings › TAK › *TAK on the network*). Nothing of it goes over
the radio – only the local network, as the separate [aprscot](https://github.com/snstac/aprscot) gateway does.

| | Computer, Raspberry Pi | Phone (Android) |
|---|---|---|
| Where APRS stations go | multicast `239.2.3.1:6969` – WinTAK, ATAK and iTAK on the network hear it without setup | `127.0.0.1:4242` – ATAK on the same phone |
| Where TAK users come from | multicast `239.2.3.1:6969` | the same over Wi-Fi (the app holds a multicast lock) |

The *Where to* field overrides the usual place: one or more `host:port`, separated by commas (e.g. another
computer with WinTAK `192.168.0.20:4242`, or the multicast group from a phone too).

**APRS stations as CoT:** an XML event (TAK Protocol version 0, read by every TAK client), `uid`
`APRS-<callsign>`, a **neutral** type by the APRS symbol – car `a-n-G-E-V-C`, plane `a-n-A-C-F`, helicopter
`a-n-A-C-H`, ship `a-n-S-X`, weather station `a-n-G-E-S`, digipeater and iGate `a-n-G-U-U-S-R`, house `a-n-G-I`,
anything else `a-n-G`. `detail`: `contact` (callsign, or the station's tactical callsign when it has one), `track` (speed in
m/s, course), `remarks` (the APRS comment and whether it was heard by radio or over APRS-IS; with a tactical callsign
the real one goes first). The `uid` keeps the real callsign, so a new name relabels the same marker. It is valid (`stale`) for 30 minutes after it was last heard –
then TAK greys it out. A station goes out when it is heard again, and all valid ones every 2 minutes (so a TAK
client started later gets them too); stations heard over an hour ago are not sent. *Only those heard by radio*
leaves out internet-only stations.

**Our APRS icons in TAK:** *Save the icon set for TAK* writes `aprs-iconset.zip` – the APRS symbols of our map as
an ATAK / WinTAK icon set (`iconset.xml` with the uid `472864a1-fe9b-45d0-8719-248d52ac0835`, the groups
*Primary* `/`, *Alternate* `\` and *Overlay* for the alternate symbols with an overlay that mean something of
their own, such as `I&` iGate or `L#` LoRa digi; other overlays use the plain alternate symbol). Import it once:
ATAK *Import › Local SD* (or open the file), WinTAK by dragging it onto the map. With *Draw the stations with
our APRS icons* (on by default) each event carries `<usericon iconsetpath="<uid>/Primary/3e.png"/>` (car), and
TAK draws the same symbol as our map. A client without the set draws its usual marker of the CoT type, so it
does no harm to leave it on. The pictures' origin and licences: `COPYRIGHT.md` in the ZIP.

**TAK users on the map:** events with a position (`a-…`) from the multicast group, in XML or in TAK Protocol
version 1 (`0xBF 0x01 0xBF` + protobuf), show as small squares in the team's (or affiliation's) colour with the
callsign; they grey out when stale and go after an hour. Events whose `uid` starts with `APRS-` are skipped (APRS
stations, already on the map). GeoChat and drawings not yet.
