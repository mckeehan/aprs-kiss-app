# Letadla ADS-B – návod

[English](ADSB.md) · **Česky**

APRS & Packet umí ukázat letadla kolem vás: na mapě, v seznamu a v Monitoru. Bere je z vašeho vlastního přijímače
ADS-B, nebo ze služby na internetu.

**Letadla se jen zobrazují.** Nikdy se nevysílají, neposílají do APRS-IS a nemíchají se do seznamu stanic. Dokud
nevyberete zdroj, je ADS-B vypnuté, a dokud letadla nepotřebuje žádná obrazovka, na nic se neptá.

## Rychlý začátek

1. Otevřete **Nastavení › Letadla ADS-B**.
2. V **Letadla z** vyberte zdroj.
3. Vyplňte adresu přijímače, nebo svůj API klíč ke službě na internetu, a stiskněte **Uložit**.
4. Sledujte řádek pod *Letadla z*. Ukáže *připojuji…* a pak, jak to dopadlo (viz [Stav a potíže](#stav-a-potíže)).
5. Otevřete mapu. V menu přibude i **Ostatní › Letadla**.

## Zdroje

| Zdroj | Co je potřeba | Ptá se každých | Která letadla ukáže |
|---|---|---|---|
| **Vlastní přijímač** | program, který dekóduje ADS-B, dostupný přes HTTP | 2 s | všechna, která slyší |
| **airplanes.live** | internet, vlastní API klíč | 5 s | do zvolené vzdálenosti od středu mapy |
| **ADS-B Exchange** | internet, vlastní klíč RapidAPI (placený) | 10 s | do zvolené vzdálenosti od středu mapy |

Obě služby na internetu jsou pro osobní, nekomerční použití; viz jejich podmínky. ADS-B Exchange stojí asi 10 $ měsíčně
za 10 000 dotazů, což vydrží asi 28 hodin letadel na obrazovce. Klíč zůstává ve vašem zařízení a posílá se jen své službě.

OpenSky Network v nabídce není: jejich podmínky chtějí pro použití API v aplikaci písemnou licenci.

## Vlastní přijímač

Funguje kterýkoli obvyklý program pro RTL-SDR: readsb, dump1090-fa, tar1090, PiAware nebo obraz pro feedery, a také
původní dump1090. Adresu napište některým z těchto způsobů:

| Adresa | Na co se aplikace ptá |
|---|---|
| `raspberrypi.local` nebo `192.168.1.20:8080` | na obvyklá místa na tom počítači, dokud některé neodpoví |
| `http://raspberrypi.local/tar1090` | nejdřív na `data/aircraft.json` v té složce, pak na obvyklá místa |
| `http://192.168.1.20/data/aircraft.json` | přesně na ten soubor |

Obvyklá místa jsou `/tar1090/data/aircraft.json`, `/skyaware/data/aircraft.json`,
`/dump1090-fa/data/aircraft.json`, `/dump1090/data/aircraft.json`, `/data/aircraft.json` a `/data.json`.

Na [stanici s Raspberry Pi](RASPBERRY.cs.md) se stickem ve stejném Pi použijte `localhost`.

### Původní dump1090 (EmComm Tools)

dump1090 od antireze posílá `/data.json` na svém portu HTTP. Zadejte počítač a port, třeba `etc-laptop.local:1090`;
EmComm Tools ho spouští s `--net-http-port 1090`.

Posílá toho méně než novější programy: žádný squawk, takže **nouzi zvýraznit nejde**, a žádnou registraci, typ ani
kategorii. U letadel z USA si poslední tři aplikace doplní sama (viz [Letadla z USA](#letadla-z-usa)).

### Zvenku, mimo vaši síť

Dejte před přijímač webový server s HTTPS a chraňte ho heslem. Port samotného přijímače do internetu nepřesměrovávejte.
V Apachi (moduly `proxy`, `proxy_http` a `ssl`) vytvořte soubor s heslem:

```
sudo htpasswd -c -B /etc/apache2/adsb.htpasswd user
```

A do virtuálního serveru s HTTPS přidejte:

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

U novějšího programu použijte na obou místech jeho `aircraft.json` místo `data.json`. V aplikaci patří jméno a heslo do
adresy:

```
https://user:password@adsb.example.org/adsb/data.json
```

Některé znaky se v hesle musí psát jako kódy. Jiné, třeba `&` a `@`, mohou zůstat, jak jsou.

| Znak | Napište |
|---|---|
| `%` | `%25` |
| `/` | `%2F` |
| `#` | `%23` |
| `?` | `%3F` |

Heslo je v Nastavení v poli s adresou čitelné, ale stavový řádek, chyby ani log ho neukazují. Posílá se jen na tu adresu,
ne při přesměrování jinam. Přes `http://` jde po internetu čitelně, použijte proto `https://`.

## Na mapě

- **Obrázek:** letadlo, vrtulník nebo kluzák natočený ve směru letu, nebo balon.
- **Barva:** výška, od oranžové (nízko) přes žlutou, zelenou, tyrkysovou a modrou po fialovou a růžovou (vysoko); na zemi
  šedá. Vysvětlivkou je pruh dole na mapě.
- **Popisek:** číslo letu, nebo registrace, když chybí, a řádek s výškou a rychlostí (↑ stoupá, ↓ klesá). Co na něm bude,
  vyberete v Nastavení v **Popiscích letadel**: výška, rychlost, kurz, registrace, typ nebo model, squawk, před jakou
  dobou slyšeno.
- **Stopa:** posledních 5 minut, obarvená podle výšky, ve které tudy letělo.
- **Stáří:** po 30 sekundách bez polohy vybledne, po 2 minutách zmizí.
- **Nouze:** letadlo se squawkem **7500** (únos), **7600** (porucha rádia) nebo **7700** (nouze) je červené a nikdy
  nevybledne.

Klepnutím na letadlo se ukážou podrobnosti a odkaz na web: na ADS-B Exchange, když je zdrojem, jinak na airplanes.live. V menu mapy je ukážou nebo skryjí **Letadla
(ADS-B)** a **Ocásky letadel**.

Kreslí se nejvýš 200 letadel, na telefonu 60: ta nejbližší středu mapy, a letadla v nouzi vždy.

### Letadla, která vysílají i APRS

Letadlo slyšené i na APRS se nakreslí jednou, jako jeho stanice APRS. Aplikace je bere za totéž, když

- má stanice značku OGN/FLARM (`FLR…`, `ICA…`, `OGN…`) s adresou ICAO toho letadla, nebo
- se značka rovná číslu letu či registraci a stanice má symbol letadla nebo balonu, má SSID -11, nebo je do 20 km od
  letadla.

### Letadla z USA

Registraci (N-číslo) letadla z USA aplikace dopočítá z jeho adresy ICAO. Výrobce, model a druh bere z kopie leteckého
rejstříku FAA, která je součástí aplikace, takže se nic nestahuje. Jsou v ní jen letadla a modely, nic o majitelích.
Letadla odjinud ukazují, co pošle jejich zdroj.

## V seznamu: Ostatní › Letadla

U každého letadla vzdálenost a směr, výška, rychlost, kurz, registrace, squawk a model a před jakou dobou bylo slyšeno.
Řadit lze podle času, vzdálenosti nebo jména, hledat podle čísla letu, registrace, adresy ICAO, typu nebo squawku. Nouze
je vždy nahoře. Klepnutím se letadlo ukáže na mapě.

Položka je v menu, jen když je zvolený zdroj.

## V Monitoru

```
12:34:56 << [ADS-B] 4B1234 SWR123 · HB-JXA · A320 · FL350 · 450 kt · 270° · 47.12345,8.12345 · 1000
```

To je adresa ICAO, let, registrace, typ, výška, rychlost, kurz, poloha a squawk; co zdroj neposílá, chybí. Letadlo dostane
řádek, když se poprvé ozve, a pak nejvýš jeden za 30 sekund, s nouzovým squawkem každých 5 sekund.

Tlačítko s letadlem tyto řádky skryje. Jsou uložené zvlášť od rámců z rádia, takže ani plná obloha rámce z Monitoru
nevytlačí.

## Kdy se zdroje ptá

Jen když je na obrazovce mapa (se zapnutými *Letadly (ADS-B)*), Ostatní › Letadla, Nastavení, nebo Monitor se zapnutým
tlačítkem letadla. Asi 20 sekund po jejich opuštění se přestane ptát.

Po chybě čeká mezi pokusy čím dál déle. Když služba řekne, že dotazů bylo moc, počká, jak dlouho chce, nejvýš hodinu.

## Stav a potíže

Řádek pod *Letadla z* ukazuje zdroj, **jak je uložený**. Po uložení jiného zdroje, adresy nebo klíče se hned zeptá znovu.

| Ukazuje | Co to znamená |
|---|---|
| připojuji… | zdroj dostal dotaz a ještě neodpověděl |
| připojeno · letadel: 12 · … | odpovídá; na konci je adresa nebo služba, odkud letadla jsou |
| nepřipojeno – … · znovu za 16 s | poslední pokus se nepovedl, proč, a kdy přijde další |

Důvody jsou anglicky:

| Důvod | Co zkontrolovat |
|---|---|
| timed out | počítač je vypnutý, v jiné síti, nebo je v cestě firewall |
| Connection refused | počítač tam je, ale na tom portu nic neposlouchá: běží program, sedí port? |
| 404 Not Found | webový server odpovídá, ale soubor tam není: zkontrolujte cestu |
| username or password refused | jméno a heslo v adrese a kódy zvláštních znaků |
| the receiver asks for a username and password | doplňte je do adresy: `https://user:password@…` |
| the receiver's address can't be read | v hesle bývá `/`, `#` nebo `?`, které není napsané jako kód |
| API key refused | klíč, a jestli je předplatné aktivní |

**Připojeno, ale žádná letadla?** Ukazují se jen letadla, která posílají polohu. U služby na internetu zvolte větší
vzdálenost, nebo posuňte mapu.

## Pro vývojáře

- `src/aprs_kiss_core/adsb.py`: zdroje, čtení jejich odpovědí, uložená letadla, popisky a barvy.
- `src/aprs_kiss_core/faa.py`: registrace a modely letadel z USA. Tabulka se sestaví z veřejné databáze FAA příkazem
  `python3 tools/build_faa_aircraft.py <ReleasableAircraft.zip>`.
- `tests/test_adsb.py`: testy.
