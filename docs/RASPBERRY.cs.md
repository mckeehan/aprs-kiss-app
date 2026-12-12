# APRS & Packet na Raspberry Pi

Raspberry Pi vedle rádia jako samostatná APRS stanice: iGate, digipeater, maják, zprávy, packet. Běží samo od
zapnutí, po výpadku proudu naběhne znovu a na dotykovém displeji ukazuje celou aplikaci. Nastavovat se dá
i z telefonu nebo počítače přes prohlížeč.

**Celé to zabere asi půl hodiny, většinou čekáním.**

## Co potřebuješ

- **Raspberry Pi 3B, 3B+, 4 nebo 5** a jeho zdroj (Pi 4: USB-C 5 V / 3 A, Pi 3: micro-USB 5 V / 2,5 A).
- **microSD kartu** 16 GB nebo větší.
- **TNC**: KISS TNC na USB (rádio s KISS přes USB, NinoTNC, Mobilinkd…), síťové KISS TNC, nebo zvukovou
  kartu / kabel AIOC či DigiRig s Direwolfem.
- **Displej (nepovinně)**: 5" HDMI dotykový 800×480, oficiální 7" displej Raspberry Pi nebo jakýkoli monitor.
  Bez displeje to jde také – ovládá se pak jen přes web.

## 1. Připrav kartu

1. Do počítače nainstaluj **Raspberry Pi Imager** z [raspberrypi.com/software](https://www.raspberrypi.com/software/).
2. Vyber **zařízení** (tvoje Pi), **operační systém**:
   - s displejem: **Raspberry Pi OS (64-bit)** – s plochou,
   - bez displeje: **Raspberry Pi OS Lite (64-bit)**,

   a **kartu**. Klikni na *Další* a na otázku o úpravě nastavení *Upravit nastavení*:
   - **Hostname**: `aprs` (pak bude Pi v síti jako `aprs.local`),
   - **uživatelské jméno a heslo** (třeba `pi` a vlastní heslo),
   - **Wi-Fi**: název sítě, heslo a země **CZ** (s kabelem do sítě není potřeba),
   - na kartě **Služby** zapni **SSH** (přihlášení heslem).
3. Ulož, potvrď zápis a počkej, až Imager skončí.

## 2. Zapoj a zapni

Kartu dej do Pi, připoj displej (5" HDMI displej se nasadí na piny GPIO a propojí HDMI spojkou z balení),
TNC do USB a nakonec zdroj. První start trvá pár minut (Pi si zvětší oddíl na kartě a jednou se restartuje).

## 3. Připoj se k Pi

Z počítače ve stejné síti otevři terminál (Windows: *PowerShell*, macOS a Linux: *Terminál*) a napiš:

```bash
ssh pi@aprs.local
```

(`pi` nahraď svým uživatelským jménem.) Na otázku o otisku klíče odpověz `yes` a zadej heslo.
Máš-li u Pi klávesnici a displej, můžeš místo toho otevřít *Terminál* přímo na Pi.

## 4. Nainstaluj aplikaci – jeden příkaz

Vyber řádek podle svého displeje a vlož ho do terminálu:

| Displej | Příkaz |
|---|---|
| 5" HDMI s dotykem na stylus (Waveshare a klony, 800×480) | `curl -fsSL https://aprs.ok1sim.cz/pi.sh \| bash -s -- --touch-5inch` |
| oficiální 7", jiný dotykový nebo obyčejný monitor | `curl -fsSL https://aprs.ok1sim.cz/pi.sh \| bash` |
| bez displeje (Raspberry Pi OS Lite) | `curl -fsSL https://aprs.ok1sim.cz/pi.sh \| bash -s -- --no-display` |

Displej ukazuje aplikaci v prohlížeči přes celou obrazovku (kiosk). Použije se prohlížeč, který už v Pi je –
Chromium, jinak Firefox; Chromium se instaluje, jen když žádný není. `--browser firefox` (nebo `chromium`)
vybere konkrétní.

Skript sám nainstaluje, co je potřeba, a na konci se zeptá na **heslo k webu** – nastav ho, přes web se dá
vysílat. Na Pi 4 to trvá kolem 5 minut, na Pi 3 až 15. Pak Pi restartuj:

```bash
sudo reboot
```

## 5. Nastav stanici

Na telefonu nebo počítači ve stejné síti otevři **http://aprs.local:8080** (nebo adresu, kterou ukazuje konec
instalace), přihlas se heslem a v **Nastavení** vyplň:

- **Připojení k TNC**: TNC na USB je *Sériový port (USB)* `/dev/ttyACM0` nebo `/dev/ttyUSB0`; síťové TNC
  *KISS přes TCP (síť)*; zvuková karta *Zvukový modem (Direwolf)*.
- **Stanice**: značka se SSID, poloha, komentář, maják.
- podle potřeby **APRS-IS** (iGate), **Digipeater**.
- **Telemetrie stanice**: počty paketů (přijaté, přeposlané, přes iGate) a nejvzdálenější slyšená stanice
  jako grafy na aprs.fi – stačí *Internetem*.

Ulož a zapni **TX** v horní liště. Totéž můžeš udělat přímo na dotykovém displeji Pi (menu ☰ vlevo nahoře).
Zapnuté vysílání si Pi pamatuje i po restartu.

Hotovo. Pi teď po každém zapnutí naběhne samo – stanice, displej i web.

**Jedna úloha po každém startu:** *Nastavení › Aplikace › Po spuštění* – *Digipeater*, *iGate*, *Digipeater a
iGate*, *Tracker* nebo *BBS SERVER* (se zapnutým vysíláním; iGate jen pro příjem nevysílá). Nebo jen pro službu:
`sudo systemctl edit aprs-kiss`, doplň

```
[Service]
ExecStart=
ExecStart=/opt/aprs-kiss/venv/bin/aprs-kiss-server --port 8080 --start digigate
```

a `sudo systemctl restart aprs-kiss`. Režim zadaný takhle uložené nastavení nezmění.

## Aktualizace

**Z webu** (od 2.11.8): když vyjde nová verze, v horní liště webu se objeví její tlačítko. Klepni na něj a Pi novou
verzi stáhne, ověří proti SHA-256, který zveřejňuje GitHub, a po *Instalovat* ji nainstaluje a restartuje se – asi
minutu bez stanice, pak se stránka znovu připojí. I bety, když je v *Nastavení › Aplikace* zaškrtnuté *Nabízet i
beta verze*.

**Nebo** spusť znovu instalační příkaz z kroku 4. Nastavení, zprávy i heslo zůstanou v obou případech.

## Síťový KISS TNC server

Pi s rádiem může být TNC pro jiné programy v síti – YAAC, Xastir, APRSIS32, Pat – stejně jako KISS port Direwolfu
(*Nastavení › TNC › Síťový KISS TNC server*, výchozí TCP port 8001; pustí se jen programy z místní sítě):

- **Zapnuto – jen přijaté rámce**: každý rámec, který rádio uslyší, dostanou programy; co pošlou, se zahodí.
  Aplikace běží dál jako obvykle (maják, iGate, digipeater…) a vysílá jen ona.
- **Jen KISS TNC server**: programy přes Pi přijímají i vysílají (vypínač TX platí dál) a aplikace nedělá nic
  jiného – žádné APRS, APRS-IS, maják ani digipeater – dokud se nepřepne zpět. Web, displej Pi i e-ink displej
  ukazují **KISS TNC SERVER**, připojené programy a poslední rámce.

V programu nastav KISS TCP TNC na adresu Pi (`192.168.x.x`, port 8001).

## USB TNC, které po vysílání odpadne

Vf z antény se může dostat do USB kabelu a shodit TNC z USB; to pak zůstane pryč, dokud se Pi nerestartuje.
Nejvíc pomůže kratší kabel, ferity na obou koncích a anténa dál. Kromě toho má Nastavení › TNC (sériové nebo USB
TNC, jen na Pi) volbu **Obnovit TNC po výpadku USB**: 30 s poté, co TNC zmizí, se resetují USB řadiče Pi; když
ani o minutu později není zpět, Pi se restartuje – nejvýš jednou za 30 minut a jen když TNC od spuštění aplikace
už fungovalo (prostě odpojené TNC Pi pořád dokola nerestartuje). **Restartovat Raspberry Pi teď** na stejném
místě ho restartuje odkudkoli, přes web.

Obojí potřebuje práva roota: instalátor dovolí uživateli aplikace spustit přesně `/opt/aprs-kiss/usb-reset` a
`systemctl reboot` (`/etc/sudoers.d/aprs-kiss`). Instalace starší než 2.9 je dostane novým spuštěním
instalátoru.

## V terénu: vlastní Wi-Fi z Pi

Nainstaluj s `--hotspot` (dá se přidat ke kterémukoli příkazu výše, i k už hotové instalaci): když Pi asi dvě
minuty nemá síť – žádný kabel ani známou Wi-Fi – vytvoří si vlastní Wi-Fi **APRS-&lt;jméno Pi&gt;**. Připoj se
k ní telefonem nebo notebookem a otevři **http://10.42.0.1:8080**. Každých pět minut zkusí, jestli není
v dosahu známá Wi-Fi, a vrátí se k ní (některé Wi-Fi čipy se během hotspotu neumí rozhlédnout: pak Pi domů vrátí
restart).

Heslo hotspotu se při instalaci náhodně vymyslí; zobrazí ho `sudo cat /etc/aprs-kiss/hotspot` (změna:
`sudo nmcli connection modify aprs-hotspot wifi-sec.psk NOVÉ-HESLO`). Potřebuje NetworkManager, který má
Raspberry Pi OS Bookworm a novější.

## Stavový e-ink displej (volitelně)

Malý e-ink displej na Pi ukazuje stanici na první pohled i s vypnutým monitorem: značku, kontrolky TNC /
APRS-IS / TX, počítadla, posledních 12 stanic slyšených z rádia a adresu webu. Stanice, která vyšle **Mic-E
EMERGENCY**, ho překryje černým rámečkem, dokud ji v aplikaci někdo nepotvrdí; rámeček ukáže i odpojené nebo
mlčící TNC. Překresluje se bez blikání (plné překreslení jednou za hodinu smaže stíny).

| Běžně | EMERGENCY | TNC chybí |
|---|---|---|
| ![](../assets/cs/epaper-normal.png) | ![](../assets/cs/epaper-sos.png) | ![](../assets/cs/epaper-tnc.png) |

Když běží jen [síťový KISS TNC server](#síťový-kiss-tnc-server), ukazuje místo toho **KISS TNC SERVER**: adresu a
port, kontrolky TNC a TX, přijaté, odeslané a zahozené rámce, připojené programy a posledních 10 rámců.

![](../assets/cs/epaper-kiss.png)

Dělané pro **Waveshare 3.7" e-Paper HAT** (480×280, nasazuje se na GPIO). Skript je
[packaging/raspberry/epaper/aprs_display.py](../packaging/raspberry/epaper/aprs_display.py); čte místní REST API
aplikace, takže nejdřív zapni **Nastavení › API pro jiné programy › Povolit API** (klíč si vezme z config.json aplikace, nic se
nepřepisuje).

```bash
sudo raspi-config nonint do_spi 0            # zapne SPI (pak restart)
sudo apt install -y python3-pil python3-spidev python3-gpiozero python3-lgpio fonts-dejavu-core git
mkdir -p ~/epaper && cd ~/epaper
curl -fsSLO https://raw.githubusercontent.com/michalsiman/aprs-kiss-app/main/packaging/raspberry/epaper/aprs_display.py
curl -fsSLO https://raw.githubusercontent.com/michalsiman/aprs-kiss-app/main/packaging/raspberry/epaper/epaper-status.service
git clone --depth 1 --filter=blob:none --sparse https://github.com/waveshareteam/e-Paper /tmp/e-Paper
git -C /tmp/e-Paper sparse-checkout set RaspberryPi_JetsonNano/python/lib/waveshare_epd
mkdir -p waveshare_epd && cp /tmp/e-Paper/RaspberryPi_JetsonNano/python/lib/waveshare_epd/{__init__,epdconfig,epd3in7}.py waveshare_epd/
python3 aprs_display.py --once --full        # zkouška: displej by měl ukázat stanici
sed -i "s/USER/$USER/g; s/EPAPER_LANG=en/EPAPER_LANG=cs/" epaper-status.service
sudo cp epaper-status.service /etc/systemd/system/ && sudo systemctl enable --now epaper-status
```

- **Jazyk**: `Environment=EPAPER_LANG=cs` ve službě (zatím čeština a angličtina).
- **Venkovní teplota z Home Assistantu** (volitelně): odkomentuj ve službě `EPAPER_HA_URL` a `EPAPER_HA_ENTITY`
  a dlouhodobý token z HA ulož do `~/.config/ha-token` (`chmod 600`).
- `python3 aprs_display.py --png out.png` místo displeje nakreslí obrázek.
- Jiná velikost od Waveshare potřebuje jiný ovladač a rozvržení (`W`, `H`, `epd3in7` ve skriptu).

## Když něco nejde

- **V prohlížeči „Internal Server Error“** (instalace před 1.11.1, 32bitový Raspberry Pi OS): piwheels dodal
  flet-web bez webové aplikace. Spusť instalační skript znovu, nebo:
  `PIP_CONFIG_FILE=/dev/null /opt/aprs-kiss/venv/bin/pip install --index-url https://pypi.org/simple --only-binary=:all: --force-reinstall --no-deps "flet-web==$(/opt/aprs-kiss/venv/bin/python -c 'from importlib.metadata import version; print(version("flet-web"))')" && sudo systemctl restart aprs-kiss`
- **Displej je bílý** (Raspberry Pi 2, 3 nebo Zero): Chromium neumí aplikaci vykreslit jejich grafickým čipem.
  Instalační skript (od 1.11.1) na těchto modelech kreslí softwarově; u starší instalace v
  `/opt/aprs-kiss/kiosk.sh` přidej před `--kiosk` přepínače `--use-gl=angle --use-angle=swiftshader` a restartuj.
- **Displej je černý nebo ukazuje jen plochu**: po startu počkej 1–2 minuty. Stav služby ukáže
  `systemctl status aprs-kiss`, její výpis `journalctl -u aprs-kiss -f`.
- **Dotyk nereaguje nebo jde jinam, než ťukáš**: instalovals s `--touch-5inch`? V souboru
  `/boot/firmware/config.txt` na řádku `dtoverlay=ads7846,…` změň `swapxy=0` na `swapxy=1` (prohozené osy) nebo
  prohoď hodnoty `xmin` a `xmax` (převrácená osa) a restartuj.
- **`aprs.local` nejde otevřít**: použij IP adresu Pi – ukazuje ji konec instalace, router, nebo příkaz
  `hostname -I`.
- **TNC na USB není vidět**: `ls /dev/ttyACM* /dev/ttyUSB*` ukáže, jestli ho Pi zná. Přístup k portu má
  uživatel ve skupině `dialout` – skript ho tam přidá, platí to po restartu.
- **Port 8080 je obsazený**: instaluj s `--port 8081` (a otevírej `http://aprs.local:8081`).
- **Zapomenuté heslo k webu**:
  `/opt/aprs-kiss/venv/bin/aprs-kiss-server --set-password && sudo systemctl restart aprs-kiss`
- **Jen přehled místo celé aplikace na displeji** (kontrolky, počítadla, poslední rámce): instaluj
  s `--dashboard`.

## Odinstalace

```bash
sudo systemctl disable --now aprs-kiss aprs-kiss-hotspot epaper-status 2>/dev/null
sudo nmcli connection delete aprs-hotspot 2>/dev/null
sudo rm -rf /opt/aprs-kiss /etc/systemd/system/aprs-kiss.service /etc/systemd/system/aprs-kiss-hotspot.service \
  /etc/sudoers.d/aprs-kiss /etc/aprs-kiss
rm -f ~/.config/autostart/aprs-kiss-display.desktop
sed -i '/aprs-kiss/d' ~/.config/labwc/autostart
```

Nastavení a zprávy jsou v `~/.local/share/aprs-kiss` – smaž je, pokud je už nechceš.
