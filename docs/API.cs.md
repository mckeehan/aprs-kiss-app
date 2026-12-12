# API aplikace: APRS objekty, stanice, rámce

*English: [API.md](API.md)*

Jiný program může zakládat, měnit, zapínat a mazat [APRS objekty](../README.cs.md), které aplikace vysílá:
seznam převaděčů klubu, deník závodu nebo akce, skript spouštěný v daný čas, domácí automatizace. Běží na
stejném počítači, na Raspberry Pi nebo na serveru a s aplikací mluví přes malé **REST API** (JSON přes HTTP),
popsané standardem **OpenAPI 3.1**.

## Zapnutí

**Nastavení › API pro jiné programy › Povolit API**, pak **Uložit**.

- Výchozí stav: dostanou se k němu jen programy na **stejném počítači** (`127.0.0.1`). *Povolit i z jiných
  počítačů v síti* ho otevře do tvé sítě (`0.0.0.0`). Port nepřesměrovávej do internetu.
- Port je **8765**, pokud ho nezměníš.
- Každé volání potřebuje **klíč**, který tam vidíš: `Authorization: Bearer <klíč>`. *Nový klíč* vytvoří jiný;
  starý po uložení přestane platit.
- Běží, dokud běží aplikace: na počítači, na [stanici s Raspberry Pi](RASPBERRY.cs.md) (nejlepší pro něco, co
  má běžet pořád), nebo na telefonu s otevřenou aplikací (či během na pozadí).

## Volání

Adresa je `http://<počítač>:8765/api/v1`.

| Volání | Co dělá |
|---|---|
| `GET /status` | verze aplikace, značka, jestli je zapnuté vysílání, kolik je objektů, TNC a APRS-IS, počítadla |
| `GET /objects` | všechny naše objekty |
| `GET /objects/{jméno}` | jeden objekt |
| `PUT /objects/{jméno}` | založí ho, nebo nahradí všechno, co říká (`lat` a `lon` jsou povinné) |
| `PATCH /objects/{jméno}` | změní jen poslaná pole |
| `DELETE /objects/{jméno}` | zmizí z map (několikrát se odešle jako zrušený) a ze seznamu |
| `GET /stations?seconds=3600` | slyšené stanice, u každé kudy k nám dochází (viz níže) |
| `GET /network?seconds=3600` | kolik stanic dochází kterou cestou a přes které digipeatery |
| `GET /packets?after=0&wait=0` | přijaté a odeslané rámce, očíslované (viz níže) |
| `POST /send` | zpráva nebo dotaz stanici – jen když je to povolené (viz níže) |
| `POST /emergencies/ack` | potvrdit EMERGENCY stanice (`{"call": "N0CALL-9"}`, nebo bez těla: všechny) |
| `GET /openapi.json` | celý popis (bez klíče) |

Jméno s mezerou se v adrese píše jako `%20` (`/objects/FIELD%20DAY`).

### Objekt

Pole jsou stejná jako v anglickém návodu ([API.md](API.md#an-object)):

| Pole | |
|---|---|
| `name` | 1–9 znaků ASCII (diakritika se odstraní); v adrese, ne v těle (PATCH může poslat `name` a objekt přejmenovat) |
| `lat`, `lon` | poloha ve stupních |
| `symbol` | APRS symbol, tabulka a kód: `/r` převaděč (výchozí), `/E` akce, `/;` kemp, `/h` nemocnice… |
| `comment` | nejvýš 43 znaků i s kmitočtem |
| `frequency_mhz`, `tone_hz`, `offset_khz` | nepovinné; vysílají se na začátku jako `145.600MHz T088 -060`, což mapy i rádia umí přečíst |
| `via` | `radio`, `internet` nebo `both` |
| `every_minutes` | 5, 10, 15, 30, 60 nebo 120; 5 jen s `via: internet` |
| `start`, `until` | nepovinné, ISO 8601. Samotné datum (`2027-05-10`) znamená od začátku toho dne, u `until` do jeho konce. Čas bez časové zóny je místní čas. `null` ho zruší |
| `enabled` | `false` objekt vypne: odešle se jako zrušený a zůstane v seznamu |
| `state` | jen pro čtení: `on`, `waiting` (před `start`), `off`, `ended` (po `until`) |
| `sent`, `last_sent`, `packet` | jen pro čtení: kolikrát odešel, kdy naposledy, co jde do éteru |

Objekt odejde hned, znovu po 1 a 5 minutách, pak každých `every_minutes`. Před `start` čeká, v `until` se sám
vypne.

### Odpovědi

`200` hotovo, `201` založeno, `204` smazáno, `400` něco je špatně (důvod v `{"error": "…"}`), `401` chybí klíč
nebo je špatný, `403` odesílání není povolené, `429` příliš mnoho zpráv, `404` takový objekt není, `503` neodesláno – vysílání je vypnuté a internet nepřipojený; nic se
nezměnilo.

## Vlastní skripty: stanice, síť, rámce, odesílání

Místo zásuvných modulů uvnitř aplikace si vlastní skript – v jakémkoli jazyce, na stejném počítači nebo na
Raspberry Pi – přečte, co aplikace ví. Aplikaci nemůže shodit a čtení nikdy nic nevysílá.

### Počítadla stanice

`GET /status` řekne také, jestli je připojené TNC a APRS-IS, jak dlouho aplikace běží (`uptime`, v sekundách),
před kolika sekundami poslalo TNC poslední rámec (`tnc_last_frame`, `null` = nikdy: port, který se otevře, ale
mlčí, TNC není) a jak dlouho je připojené (`tnc_connected_for`), a co od spuštění napočítala – třeba pro malý displej vedle rádia:

```json
"counters": {"heard": 412, "decoded": 301, "duplicates": 96, "decode_errors": 3, "own_repeated": 12,
             "digipeated": 57, "sent": 40, "rf_to_is": 250, "is_to_rf": 2, "stations": 64}
```

`heard` jsou všechny rámce z rádia: `decoded` (nové), `duplicates` (znovu přes jiný digipeater),
`decode_errors` (nečitelné) a `own_repeated` (naše vlastní, zopakované digipeaterem). `digipeated` je, co
zopakoval náš digipeater, `sent` co jsme sami odeslali, `rf_to_is` a `is_to_rf` iGate, `stations` slyšené
stanice.

### Stanice v tísni (EMERGENCY)

`GET /status` vypíše stanice, které vysílají Mic-E EMERGENCY, od prvního takového paketu, dokud nepošlou jiný druh
polohy: `"emergencies": [{"call": "N0CALL-9", "since": 240, "last": 30, "latitude": 49.6, "longitude": 13.1,
"acknowledged": false}]` (`since` a `last`: před kolika sekundami). Aplikace každou ukáže v červeném pruhu, dokud
ji někdo nepotvrdí – v aplikaci, nebo `POST /emergencies/ack`.

### Režim aplikace

`GET /status` řekne, co aplikace dělá: `"mode": "aprs"` (jako obvykle), nebo jeden z výhradních režimů – `"kiss"`
(jen síťový KISS TNC server), `"bbs"`, `"tak"`. Se zapnutým síťovým KISS TNC serverem `"kiss_server"` popíše jeho
stav: `{"mode": "rx" | "full", "port": 8001, "running": true, "error": "", "clients": [{"peer": "192.168.0.38:51234",
"since": …, "received": 40, "sent": 17, "dropped": 1}], "refused": 0}` (jinak `null`). V režimu `"kiss"` API běží
také, ale jen čte: na všechno kromě GET odpoví 409.

### Kudy k nám stanice docházejí

`GET /stations?seconds=3600` (výchozí: poslední hodina) vrátí slyšené stanice, bez objektů:

```json
{"call": "N0CALL-9", "category": "digi", "hops": 2, "digis": ["DIGI2", "DIGI1"], "reply_path": "DIGI1,DIGI2",
 "igate": null, "also_internet": true, "last_rf": "2027-05-10T18:02:11", "last_is": "2027-05-10T18:02:12",
 "lat": 49.75, "lon": 13.38, "path": "DIGI2*,DIGI1*,WIDE2*", "symbol": "/>", "comment": "…", "packets": 14}
```

| `category` | |
|---|---|
| `direct` | slyšelo ji naše rádio, bez digipeateru |
| `digi` | slyšelo ji naše rádio přes digipeatery (`digis`, v pořadí) |
| `rf_igate` | slyšelo ji naše rádio, ale vyslal ji iGate z internetu: po cestě byl internet |
| `gated` | jen z internetu, kam ji dal iGate (`igate`), který ji slyšel rádiem |
| `internet` | jen z internetu, nikdy ve vzduchu |

`direct` a `digi` jsou stanice, které uslyšíme i bez internetu. `reply_path` je cesta zpět ke stanici: její
digipeatery obráceně. Vždy jde o pohled z tvé vlastní stanice.

`GET /network?seconds=3600` vrátí počty: `{"total", "rf_only", "counts": {kategorie: n}, "digipeaters":
[{"call", "stations"}]}`. Totéž ukazuje aplikace v *Ostatní › Analýza sítě*, i s exportem do CSV.

### Rámce z éteru

`GET /packets?after=0` vrátí poslední přijaté a odeslané rámce: `{"next": 1234, "packets": [{"seq", "time",
"out", "tnc2", "hex"}]}`. Další dotaz s `after` = obdržené `next` vrátí jen nové; `wait=20` podrží odpověď až
20 s, dokud nějaký nepřijde (long polling), takže smyčka sleduje kmitočet, aniž by se ptala pořád dokola.

### Odeslání zprávy nebo dotazu

`POST /send {"to": "N0CALL-9", "text": "?APRSP", "via": "radio", "path": "DIGI1,DIGI2", "ack": false}`

Vypnuté, dokud není zaškrtnuto **Nastavení › API › Také posílat zprávy a dotazy** (jinak `403`). Přes API
nejvýš 10 zpráv za 10 minut (`429`) a platí i limity vysílání aplikace. `via`: `radio`, `internet` nebo `both`;
`path` (jen rádio) místo nastavené cesty; `ack: true` (výchozí) opakuje zprávu do potvrzení. Na dotazy stanice
odpovídají: `?APRSP` poloha, `?APRSS` status, `?APRSD` stanice, které slyší přímo, `?APRST` trasa. APRS kmitočet
je sdílený: ptej se pomalu a po pár stanicích.

[examples/network_report.py](examples/network_report.py) vypíše rozbor rádio/internet a s `--ask` se zeptá
stanic slyšených jen rádiem, jedné za 30 s.

## Příklady

```sh
KEY=…   # z Nastavení › API
API=http://127.0.0.1:8765/api/v1

# převaděč, vysílaný od 10. května do 12. října
curl -X PUT "$API/objects/OK0XYZ" -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
  -d '{"lat": 49.6729, "lon": 13.4561, "frequency_mhz": 145.6, "tone_hz": 88.5, "offset_khz": -600,
       "comment": "Hill repeater", "start": "2027-05-10", "until": "2027-10-12"}'

# nový komentář
curl -X PATCH "$API/objects/OK0XYZ" -H "Authorization: Bearer $KEY" -d '{"comment": "QRT - udrzba"}'

# na chvíli vypnout, později zapnout
curl -X PATCH "$API/objects/OK0XYZ" -H "Authorization: Bearer $KEY" -d '{"enabled": false}'
curl -X PATCH "$API/objects/OK0XYZ" -H "Authorization: Bearer $KEY" -d '{"enabled": true}'

# všechny, pak jeden smazat
curl "$API/objects" -H "Authorization: Bearer $KEY"
curl -X DELETE "$API/objects/OK0XYZ" -H "Authorization: Bearer $KEY"
```

Příklad v Pythonu je v [anglickém návodu](API.md#examples). Popis OpenAPI (`GET /api/v1/openapi.json`) jde
otevřít ve Swagger UI nebo Postmanu, nebo z něj vygenerovat klienta.
