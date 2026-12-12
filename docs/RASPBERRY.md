# APRS & Packet on a Raspberry Pi

A Raspberry Pi next to the radio as a station of its own: iGate, digipeater, beacon, messages, packet. It starts
when powered, comes back after a power cut and shows the whole app on a touch screen. It can be set up from a
phone or a computer in a browser too.

**It takes about half an hour, mostly waiting.**

## What you need

- **A Raspberry Pi 3B, 3B+, 4 or 5** and its power supply (Pi 4: USB-C 5 V / 3 A, Pi 3: micro-USB 5 V / 2.5 A).
- **A microSD card**, 16 GB or more.
- **A TNC**: a KISS TNC on USB (a radio with KISS over USB, NinoTNC, Mobilinkd…), a network KISS TNC, or a sound
  card / an AIOC or DigiRig cable with Direwolf.
- **A screen (optional)**: a 5" HDMI touch display (800×480), the official 7" Raspberry Pi display or any
  monitor. Without one it works too – then only over the web.

## 1. Prepare the card

1. Install **Raspberry Pi Imager** on your computer: [raspberrypi.com/software](https://www.raspberrypi.com/software/).
2. Choose the **device** (your Pi), the **operating system**:
   - with a screen: **Raspberry Pi OS (64-bit)** – with the desktop,
   - without one: **Raspberry Pi OS Lite (64-bit)**,

   and the **card**. Click *Next*, and *Edit settings* when asked about customisation:
   - **Hostname**: `aprs` (the Pi is then `aprs.local` in the network),
   - **a username and password** (e.g. `pi` and a password of your own),
   - **Wi-Fi**: the network's name, password and country (not needed with a network cable),
   - on the **Services** tab enable **SSH** (password login).
3. Save, confirm writing and wait for Imager to finish.

## 2. Connect and power on

Put the card in the Pi, connect the screen (a 5" HDMI display sits on the GPIO pins and takes the HDMI
connector from its box), the TNC to USB and the power last. The first start takes a few minutes (the Pi
grows its partition and restarts once).

## 3. Log in to the Pi

From a computer in the same network open a terminal (Windows: *PowerShell*, macOS and Linux: *Terminal*):

```bash
ssh pi@aprs.local
```

(`pi` is your username.) Answer `yes` about the key fingerprint and type the password. With a keyboard and a
screen on the Pi you can open its *Terminal* instead.

## 4. Install the app – one command

Pick the line for your screen and paste it in the terminal:

| Screen | Command |
|---|---|
| 5" HDMI with a stylus touch (Waveshare and clones, 800×480) | `curl -fsSL https://aprs.ok1sim.cz/pi.sh \| bash -s -- --touch-5inch` |
| official 7", another touch screen or a plain monitor | `curl -fsSL https://aprs.ok1sim.cz/pi.sh \| bash` |
| no screen (Raspberry Pi OS Lite) | `curl -fsSL https://aprs.ok1sim.cz/pi.sh \| bash -s -- --no-display` |

The screen shows the app in a browser on the whole screen (kiosk). A browser already in the Pi is used –
Chromium, else Firefox; Chromium is installed only when there is none. `--browser firefox` (or `chromium`)
picks one.

The script installs what is needed and at the end asks for a **web password** – set one, the web can
transmit. About 5 minutes on a Pi 4, up to 15 on a Pi 3. Then restart the Pi:

```bash
sudo reboot
```

## 5. Set up the station

On a phone or a computer in the same network open **http://aprs.local:8080** (or the address the install
printed), log in and fill in **Settings**:

- **TNC connection**: a TNC on USB is *Serial port (USB)* `/dev/ttyACM0` or `/dev/ttyUSB0`; a network TNC *KISS over
  TCP (network)*; a sound card *Sound-card modem (Direwolf)*.
- **Station**: the callsign with its SSID, position, comment, beacon.
- **APRS-IS** (iGate), **Digipeater** as you need.
- **Station telemetry**: packet counts (heard, digipeated, gated) and the farthest station heard as graphs on
  aprs.fi – *Internet* is enough.

Save and switch **TX** on in the top bar. The same works on the Pi's touch screen (the ☰ menu at the top
left). The Pi remembers transmitting over a restart.

Done. From now on the Pi starts by itself – the station, the screen and the web.

**One job after every start:** *Settings › App › After the start* – *Digipeater*, *iGate*, *Digipeater and iGate*,
*Tracker* or *BBS SERVER* (with Transmit on; a receive-only iGate does not transmit). Or for the service alone:
`sudo systemctl edit aprs-kiss`, add

```
[Service]
ExecStart=
ExecStart=/opt/aprs-kiss/venv/bin/aprs-kiss-server --port 8080 --start digigate
```

and `sudo systemctl restart aprs-kiss`. A mode given this way leaves the saved settings as they were.

## Updating

**From the web** (2.11.8 and newer): when a new version is out, its button shows in the web's top bar. Tap it and
the Pi downloads the new version, checks it against the SHA-256 GitHub publishes and, after *Install*, installs it
and restarts – about a minute without the station, then the page connects again. Betas too, when *Also offer beta
versions* is ticked in *Settings › App*.

**Or** run the install command from step 4 again. Settings, messages and the password stay either way.

## A network KISS TNC server

The Pi with its radio can be the TNC for other programs in your network – YAAC, Xastir, APRSIS32, Pat – as
Direwolf's KISS port is (*Settings › TNC › Network KISS TNC server*, TCP port 8001 by default; only programs in
the local network are let in):

- **On – frames heard only**: every frame the radio hears goes to the programs; what they send is dropped. The
  app goes on as usual (beacon, iGate, digipeater…) and is the only one that transmits.
- **Only the KISS TNC server**: the programs receive and transmit through the Pi (the TX switch still rules) and
  the app does nothing else – no APRS, APRS-IS, beacon or digipeater – until it is switched back. The web, the
  Pi's screen and the e-paper display show **KISS TNC SERVER**, the programs connected and the last frames.

In the program, set a KISS TCP TNC at the Pi's address (`192.168.x.x`, port 8001).

## A USB TNC that drops off after transmitting

RF from the antenna can get into the USB cable and knock the TNC off USB; it then stays gone until the Pi
restarts. A shorter cable, ferrites on both ends and the antenna further away help most. Besides that, Settings ›
TNC (a serial or USB TNC, on a Pi only) has **Recover the TNC after a USB dropout**: 30 s after the TNC is gone
the Pi's USB controllers are reset; if it is still gone a minute later, the Pi restarts – at most once in 30
minutes, and only after the TNC has worked since the app started (a TNC simply unplugged does not restart the Pi
again and again). **Restart the Raspberry Pi now** in the same place restarts it from anywhere, over the web.

Both need root: the installer lets the app's user run exactly `/opt/aprs-kiss/usb-reset` and
`systemctl reboot` (`/etc/sudoers.d/aprs-kiss`). An install from before 2.9 gets them by running the installer
again.

## In the field: the Pi's own Wi-Fi

Install with `--hotspot` (it can be added to any of the commands above, also to an install already there):
when the Pi has no network for about two minutes – no cable, no known Wi-Fi – it makes its own Wi-Fi,
**APRS-&lt;the Pi's name&gt;**. Join it with a phone or a laptop and open **http://10.42.0.1:8080**. Every five
minutes it looks whether a known Wi-Fi is in reach again and goes back to it (some Wi-Fi chips cannot look
around while they are the hotspot: then a restart of the Pi brings it back home).

The hotspot's password is made up at random when it is installed; see it with `sudo cat /etc/aprs-kiss/hotspot`
(or change it: `sudo nmcli connection modify aprs-hotspot wifi-sec.psk NEW-PASSWORD`). It needs
NetworkManager, as Raspberry Pi OS Bookworm and newer have.

## A status e-paper display (optional)

A small e-ink display on the Pi shows the station at a glance even with the monitor off: the callsign, TNC /
APRS-IS / TX lamps, counters, the last 12 stations heard on the radio, and the web address. A station that
sends **Mic-E EMERGENCY** covers it in a black box until someone acknowledges it in the app; an unplugged or
silent TNC shows a box too. It redraws without flashing (a full refresh once an hour clears ghosting).

| Normal | EMERGENCY | TNC gone |
|---|---|---|
| ![](../assets/epaper-normal.png) | ![](../assets/epaper-sos.png) | ![](../assets/epaper-tnc.png) |

With only the [network KISS TNC server](#a-network-kiss-tnc-server) running it shows **KISS TNC SERVER** instead:
the address and port, the TNC and TX lamps, frames received, sent and dropped, the programs connected and the
last 10 frames.

![](../assets/epaper-kiss.png)

Made for the **Waveshare 3.7" e-Paper HAT** (480×280, plugged onto the GPIO header). The script is
[packaging/raspberry/epaper/aprs_display.py](../packaging/raspberry/epaper/aprs_display.py); it reads the app's
local REST API, so turn on **Settings › API for other programs › Allow the API** first (the key is read from the app's config.json, nothing
to copy).

```bash
sudo raspi-config nonint do_spi 0            # SPI on (restart afterwards)
sudo apt install -y python3-pil python3-spidev python3-gpiozero python3-lgpio fonts-dejavu-core git
mkdir -p ~/epaper && cd ~/epaper
curl -fsSLO https://raw.githubusercontent.com/michalsiman/aprs-kiss-app/main/packaging/raspberry/epaper/aprs_display.py
curl -fsSLO https://raw.githubusercontent.com/michalsiman/aprs-kiss-app/main/packaging/raspberry/epaper/epaper-status.service
git clone --depth 1 --filter=blob:none --sparse https://github.com/waveshareteam/e-Paper /tmp/e-Paper
git -C /tmp/e-Paper sparse-checkout set RaspberryPi_JetsonNano/python/lib/waveshare_epd
mkdir -p waveshare_epd && cp /tmp/e-Paper/RaspberryPi_JetsonNano/python/lib/waveshare_epd/{__init__,epdconfig,epd3in7}.py waveshare_epd/
python3 aprs_display.py --once --full        # one try: the display should show the station
sed -i "s/USER/$USER/g" epaper-status.service
sudo cp epaper-status.service /etc/systemd/system/ && sudo systemctl enable --now epaper-status
```

- **Language**: `Environment=EPAPER_LANG=cs` in the service (English and Czech so far).
- **Outdoor temperature from Home Assistant** (optional): uncomment `EPAPER_HA_URL` and `EPAPER_HA_ENTITY` in
  the service and put a long-lived HA token in `~/.config/ha-token` (`chmod 600`).
- `python3 aprs_display.py --png out.png` draws a picture instead, without the display.
- Another Waveshare size needs a different driver and layout (`W`, `H`, `epd3in7` in the script).

## When something does not work

- **"Internal Server Error" in the browser** (an install before 1.11.1, 32-bit Raspberry Pi OS): piwheels gave
  a flet-web without its web app. Run the installer again, or:
  `PIP_CONFIG_FILE=/dev/null /opt/aprs-kiss/venv/bin/pip install --index-url https://pypi.org/simple --only-binary=:all: --force-reinstall --no-deps "flet-web==$(/opt/aprs-kiss/venv/bin/python -c 'from importlib.metadata import version; print(version("flet-web"))')" && sudo systemctl restart aprs-kiss`
- **The screen is white** (a Raspberry Pi 2, 3 or Zero): Chromium cannot draw the app with their graphics chip.
  The installer (from 1.11.1) draws it in software on these models; an older install: in
  `/opt/aprs-kiss/kiosk.sh` add `--use-gl=angle --use-angle=swiftshader` before `--kiosk` and restart.
- **The screen stays black or shows only the desktop**: give it 1–2 minutes after starting. `systemctl status
  aprs-kiss` shows the service, `journalctl -u aprs-kiss -f` its log.
- **Touch does nothing or lands elsewhere**: installed with `--touch-5inch`? In `/boot/firmware/config.txt`, on
  the line `dtoverlay=ads7846,…`, change `swapxy=0` to `swapxy=1` (axes swapped) or swap the `xmin` and `xmax`
  values (an axis reversed) and restart.
- **`aprs.local` does not open**: use the Pi's IP address – the install prints it, so does your router or
  `hostname -I`.
- **The USB TNC is not there**: `ls /dev/ttyACM* /dev/ttyUSB*` shows whether the Pi sees it. The port needs
  the user in the `dialout` group – the script adds it, it applies after a restart.
- **Port 8080 is taken**: install with `--port 8081` (and open `http://aprs.local:8081`).
- **Forgotten web password**:
  `/opt/aprs-kiss/venv/bin/aprs-kiss-server --set-password && sudo systemctl restart aprs-kiss`
- **Only a dashboard on the screen** instead of the app (lamps, counters, last frames): install with
  `--dashboard`.

## Uninstalling

```bash
sudo systemctl disable --now aprs-kiss aprs-kiss-hotspot epaper-status 2>/dev/null
sudo nmcli connection delete aprs-hotspot 2>/dev/null
sudo rm -rf /opt/aprs-kiss /etc/systemd/system/aprs-kiss.service /etc/systemd/system/aprs-kiss-hotspot.service \
  /etc/sudoers.d/aprs-kiss /etc/aprs-kiss
rm -f ~/.config/autostart/aprs-kiss-display.desktop
sed -i '/aprs-kiss/d' ~/.config/labwc/autostart
```

Settings and messages are in `~/.local/share/aprs-kiss` – delete them if you no longer want them.
