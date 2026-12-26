# TAK přes rádio – specifikace

[English](TAK.md) · **Česky**

V režimu TAK je APRS & Packet TAK stanicí přes rádio: posílá svoji polohu a GeoChat ostatním
stanicím a jejich polohy ukazuje na své mapě. Dokud TAK běží, je všechno ostatní v aplikaci vypnuté
(zapnutí vyžaduje napsat potvrzovací větu); rádio nalaďte na kanál domluvený s týmem, nikdy ne na
kmitočet APRS.

## Ve vzduchu

| | |
|---|---|
| Rámec | AX.25 UI, cíl `TAK`, zdroj značka odesílatele, bez cesty přes digipeatery |
| Control / PID | `0x03` / `0xF0` |
| Informační pole | jedna zpráva **TAK Protocol version 1** s mesh hlavičkou: `0xBF 0x01 0xBF` a za ní protobuf `TakMessage` s jedním `CotEvent` (soubory `.proto` z [takproto](https://github.com/snstac/takproto)) |
| Velikost | nejvýš 256 bajtů na rámec |
| Šifrování | žádné – radioamatérský provoz |

**Poloha (PLI):** `type` `a-f-G-U-C`, `uid` značka se SSID, `how` `m-g`, `lat`/`lon`, `hae` z GPS
(jinak 9999999), `ce`/`le` 10, `staleTime` za tři intervaly polohy; `detail.contact.callsign`,
`detail.group` (barva týmu a role, názvy jako v ATAK), `detail.track` (rychlost v m/s a kurz).
Zhruba 150 bajtů; posílá se každých *N* minut (Nastavení › TAK) a tlačítkem.

**GeoChat:** `type` `b-t-f`, `uid` `GeoChat.<uid odesílatele>.<místnost>.<id>`, `how` `h-g-i-g-o`,
bez polohy, `detail.xmlDetail`:

```xml
<__chat chatroom="All" senderCallsign="OK1SIM"/><remarks to="All">text zprávy</remarks>
```

Místnost je `All` pro všechny, nebo uid příjemce pro jednu stanici. Je to GeoChat z ATAK bez
nepovinných atributů (vlastní tvar ATAK má kolem 500 bajtů, na jeden rámec moc); přijímač čte
i plný tvar z ATAK (`All Chat Rooms`). Delší text se pošle jako několik událostí, rozdělený mezi slovy.

Přijaté události s polohou (jakýkoliv typ `a-…`, značky) se ukážou na mapě, barevně podle týmu
(nebo příslušnosti: přítel modrá, nepřítel červená, neutrální zelená, neznámý žlutá) a po vypršení
platnosti zešednou.

## Kompatibilita

Obsah je TAK Protocol v1, takže ho čte i zapisuje ATAK, WinTAK, iTAK, takproto a PyTAK. Mezi TAK
klientem a rádiem je potřeba brána (TAK přes rádio APRS & Packet do sítě nepřeposílá); kompaktní GeoChat je
platné CoT, které ATAK zobrazí.

## TAK v síti (ATAK, WinTAK, iTAK)

Nezávisle na režimu TAK umí APRS & Packet posílat **slyšené APRS stanice do TAK klientů v síti** a ukazovat
**uživatele TAK ze sítě na své mapě** (Nastavení › TAK › *TAK v síti*). Do rádia z toho nejde nic – je to jen
místní síť, stejně jako to dělá samostatná brána [aprscot](https://github.com/snstac/aprscot).

| | Počítač, Raspberry Pi | Telefon (Android) |
|---|---|---|
| Kam jdou APRS stanice | multicast `239.2.3.1:6969` – WinTAK, ATAK i iTAK v síti je slyší bez nastavování | `127.0.0.1:4242` – ATAK na stejném telefonu |
| Odkud jsou uživatelé TAK | multicast `239.2.3.1:6969` | totéž přes Wi-Fi (aplikace si drží „multicast lock“) |

Pole *Kam* přepíše obvyklé místo: jedna nebo víc adres `adresa:port` oddělených čárkou (např. jiný počítač
s WinTAK `192.168.0.20:4242`, nebo multicast i z telefonu).

**APRS stanice jako CoT:** XML událost (TAK Protocol version 0, čte ji každý TAK klient), `uid` `APRS-<značka>`,
typ **neutrální** podle APRS symbolu – auto `a-n-G-E-V-C`, letadlo `a-n-A-C-F`, vrtulník `a-n-A-C-H`, loď
`a-n-S-X`, meteostanice `a-n-G-E-S`, digipeater a iGate `a-n-G-U-U-S-R`, dům `a-n-G-I`, ostatní `a-n-G`.
`detail`: `contact` (značka, nebo taktická značka, když ji stanice má), `track` (rychlost v m/s a kurz),
`remarks` (APRS komentář a jestli byla stanice slyšet rádiem, nebo přes APRS-IS; s taktickou značkou je skutečná značka
na začátku). V `uid` zůstává skutečná značka, takže nové jméno jen přejmenuje tutéž ikonu. Platnost (`stale`) je 30 minut od posledního slyšení – pak ji TAK zašedí.
Posílá se, jakmile je stanice slyšet znovu, a všechny platné každé 2 minuty (TAK klient spuštěný později je
dostane také); stanice slyšené před víc než hodinou se neposílají. Volba *Jen ty slyšené rádiem* vynechá
stanice jen z internetu.

**Naše APRS ikony v TAK:** *Uložit balíček ikon pro TAK* uloží `aprs-iconset.zip` – APRS symboly naší mapy jako
sadu ikon pro ATAK / WinTAK (`iconset.xml` s uid `472864a1-fe9b-45d0-8719-248d52ac0835`, skupiny *Primary* `/`,
*Alternate* `\` a *Overlay* pro alternativní symboly s překryvným znakem, které mají vlastní význam, např.
`I&` iGate nebo `L#` LoRa digi; ostatní překryvy dostanou obyčejný alternativní symbol). Stačí ho jednou
naimportovat: v ATAK *Import › Local SD* (nebo soubor otevřít), ve WinTAK přetažením na mapu. S volbou *Kreslit
stanice našimi ikonami APRS* (zapnutá ve výchozím stavu) nese každá událost `<usericon
iconsetpath="<uid>/Primary/3e.png"/>` (auto) a TAK nakreslí stejný symbol jako naše mapa. Klient bez balíčku
nakreslí svou obvyklou značku podle typu CoT, takže zapnutá volba nevadí. Původ obrázků a licence:
`COPYRIGHT.md` v ZIPu.

**Uživatelé TAK na mapě:** události s polohou (`a-…`) z multicastu, v XML i v TAK Protocol version 1
(`0xBF 0x01 0xBF` + protobuf), se ukážou jako čtverečky v barvě týmu (nebo příslušnosti) se značkou; po
vypršení zešednou a po hodině zmizí. Události s `uid` začínajícím `APRS-` se přeskakují (jsou to APRS stanice,
které už na mapě jsou). GeoChat a kresby zatím ne.
