#!/usr/bin/env bash
# APRS & Packet as a station server on a Raspberry Pi (Pi 3B or newer, Raspberry Pi OS Bookworm or newer).
#
#   curl -fsSL https://raw.githubusercontent.com/michalsiman/aprs-kiss-app/main/packaging/raspberry/install.sh | bash
#
# Run it as the Pi's normal user (it asks for sudo where needed); run it again to update.
# The Pi's screen shows the whole app on the whole screen, by touch; the web has it too.
#   --dashboard    the screen shows only a dashboard (lamps, counters, last frames) instead of the app
#   --no-display   nothing on a screen (a Pi with no display: only the web)
#   --touch-5inch  the touch of the cheap 5" HDMI displays (Waveshare 5inch HDMI LCD and its clones:
#                  800×480, a resistive XPT2046 touch on the GPIO pins, a stylus)
#   --browser B    the browser that shows the app on the screen: chromium or firefox (default: the one already
#                  installed – Chromium, else Firefox; Chromium is installed only when there is none)
#   --port N       the web port (default 8080)
#   --hotspot      no network for two minutes (out in the field): the Pi makes its own Wi-Fi, "APRS-<hostname>",
#                  and the app is at http://10.42.0.1:8080; a known Wi-Fi in reach again: back to it
#                  (needs NetworkManager, as Raspberry Pi OS Bookworm and newer have)
#   --version vX.Y.Z   a given release instead of the newest
#   --beta         the newest beta too (otherwise the newest stable release)
set -euo pipefail

# all in a function: with `curl … | bash` the whole script is read before anything runs (apt or pip reading
# the standard input cannot eat the rest of it)
main() {

REPO=michalsiman/aprs-kiss-app
PREFIX=/opt/aprs-kiss
PORT=8080
DISPLAY_ON=1
PAGE=""
TOUCH5=0
BETA=0
TAG=""
BROWSER_WANT=""
HOTSPOT=0
while [ $# -gt 0 ]; do
  case "$1" in
    --no-display) DISPLAY_ON=0 ;;
    --dashboard) PAGE="display" ;;
    --touch-5inch) TOUCH5=1 ;;
    --beta) BETA=1 ;;
    --port) PORT="$2"; shift ;;
    --hotspot) HOTSPOT=1 ;;
    --browser) BROWSER_WANT="$2"; shift ;;
    --version) TAG="$2"; shift ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done
[ "$(id -u)" -ne 0 ] || { echo "Run it as your normal user, not as root (it uses sudo itself)." >&2; exit 1; }
USER_NAME=$(id -un)
say() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }

say "System packages"
sudo apt-get update -qq
PKGS="python3-venv python3-pip python3 curl"
if [ "$DISPLAY_ON" = 1 ]; then
  # the browser for the screen: one already there is used; Chromium is added only when there is none (or asked for)
  case "$BROWSER_WANT" in
    ""|chromium|firefox) ;;
    *) echo "--browser: chromium or firefox" >&2; exit 2 ;;
  esac
  HAVE_CHROMIUM=$(command -v chromium || command -v chromium-browser || true)
  HAVE_FIREFOX=$(command -v firefox || command -v firefox-esr || true)
  if [ "$BROWSER_WANT" = firefox ] && [ -z "$HAVE_FIREFOX" ]; then
    if apt-cache show firefox >/dev/null 2>&1; then PKGS="$PKGS firefox"; else PKGS="$PKGS firefox-esr"; fi
  elif [ "$BROWSER_WANT" = chromium ] || { [ -z "$BROWSER_WANT" ] && [ -z "$HAVE_CHROMIUM" ] && [ -z "$HAVE_FIREFOX" ]; }; then
    [ -n "$HAVE_CHROMIUM" ] || {
      if apt-cache show chromium >/dev/null 2>&1; then PKGS="$PKGS chromium"; else PKGS="$PKGS chromium-browser"; fi; }
  fi
  # a keyboard on the screen when a text field is tapped (Wayland: labwc, wayfire)
  apt-cache show squeekboard >/dev/null 2>&1 && PKGS="$PKGS squeekboard"
fi
sudo apt-get install -y -qq $PKGS
# a TNC on USB (serial), a sound card for Direwolf
sudo usermod -aG dialout,audio,plugdev "$USER_NAME" || true

say "The app"
sudo mkdir -p "$PREFIX"
sudo chown "$USER_NAME": "$PREFIX"
[ -x "$PREFIX/venv/bin/python" ] || python3 -m venv "$PREFIX/venv"
"$PREFIX/venv/bin/pip" install -q --upgrade pip
# the newest stable release with a wheel (Python package); a beta when no stable one has it yet, or with --beta
WHEEL=$(curl -fsSL "https://api.github.com/repos/$REPO/releases?per_page=30" | python3 -c '
import json, sys
tag, beta = sys.argv[1], sys.argv[2] == "1"
releases = [r for r in json.load(sys.stdin) if not r.get("draft")]
def wheel(r):
    return next((a["browser_download_url"] for a in r.get("assets", []) if a["name"].endswith(".whl")), "")
pick = [r for r in releases if r["tag_name"] == tag] if tag else (
    [r for r in releases if wheel(r) and (beta or not r.get("prerelease"))] or [r for r in releases if wheel(r)])
print(wheel(pick[0]) if pick else "")
' "$TAG" "$BETA")
[ -n "$WHEEL" ] || { echo "No release with the Raspberry Pi package (.whl) found${TAG:+ for $TAG}." >&2; exit 1; }
SRC="aprs-kiss[server] @ $WHEEL"
echo "Installing $SRC"
"$PREFIX/venv/bin/pip" install -q --upgrade "$SRC"
# piwheels (Raspberry Pi OS asks it too) builds flet-web from its source package, which leaves the web app out:
# the server then answers "Internal Server Error" (Web root path not found). The PyPI wheel has it.
WEB_OK='from pathlib import Path; from flet_web import get_package_web_dir as d; raise SystemExit(not (Path(d()) / "index.html").is_file())'
if ! "$PREFIX/venv/bin/python" -c "$WEB_OK" 2>/dev/null; then
  say "The web app from PyPI (the piwheels build has none)"
  FLET_WEB=$("$PREFIX/venv/bin/python" -c 'from importlib.metadata import version; print(version("flet-web"))')
  PIP_CONFIG_FILE=/dev/null "$PREFIX/venv/bin/pip" install -q --index-url https://pypi.org/simple --only-binary=:all: \
    --force-reinstall --no-deps --no-cache-dir "flet-web==$FLET_WEB"
  "$PREFIX/venv/bin/python" -c "$WEB_OK" || { echo "flet-web has no web app: the server cannot work." >&2; exit 1; }
fi

HAS_PW=$("$PREFIX/venv/bin/python" -c "from aprs_kiss_app.server import load_password; from aprs_kiss_core.config import data_dir; print(1 if load_password(data_dir()) else 0)")
if [ "$HAS_PW" = 0 ] && [ -r /dev/tty ]; then
  say "A password for the web (the web can transmit: set one; Enter = none)"
  if [ -r /dev/tty ] && : </dev/tty 2>/dev/null; then "$PREFIX/venv/bin/aprs-kiss-server" --set-password </dev/tty || true
  else echo "No terminal here: set it later with $PREFIX/venv/bin/aprs-kiss-server --set-password"; fi
fi

say "The service (runs at boot, restarts by itself)"
sudo tee /etc/systemd/system/aprs-kiss.service >/dev/null <<UNIT
[Unit]
Description=APRS & Packet station server
After=network-online.target
Wants=network-online.target

[Service]
User=$USER_NAME
ExecStart=$PREFIX/venv/bin/aprs-kiss-server --port $PORT
Restart=always
RestartSec=5
Environment=PYTHONUNBUFFERED=1
Environment=APRS_KISS_WEB_URL=http://$(hostname).local:$PORT
Environment=APRS_KISS_SELF_UPDATE=1

[Install]
WantedBy=multi-user.target
UNIT
# Settings › TNC on a Pi: a USB TNC lost (often after transmitting) gets the USB controllers reset, then the Pi
# restarted; and "Restart the Raspberry Pi now". The app's user may run exactly these two as root, nothing else.
say "Restart and USB reset allowed for the app"
sudo tee "$PREFIX/usb-reset" >/dev/null <<'RESET'
#!/bin/sh
# APRS & Packet: unbind and bind the Raspberry Pi's USB controllers (Pi 5: xhci-hcd, Pi 4: xhci_hcd on PCI)
for drv in /sys/bus/platform/drivers/xhci-hcd /sys/bus/pci/drivers/xhci_hcd; do
  [ -d "$drv" ] || continue
  names=$(for d in "$drv"/*; do [ -L "$d" ] && [ -e "$d/driver" -o -d "$d" ] && basename "$d"; done)
  for n in $names; do
    case "$n" in bind|unbind|module|new_id|remove_id|uevent) continue ;; esac
    echo "$n" > "$drv/unbind" 2>/dev/null || continue
    sleep 1
    echo "$n" > "$drv/bind"
  done
done
RESET
sudo chown root:root "$PREFIX/usb-reset"
sudo chmod 755 "$PREFIX/usb-reset"
SUDOERS=$(mktemp)
printf '%s ALL=(root) NOPASSWD: %s, /usr/bin/systemctl reboot\n' "$USER_NAME" "$PREFIX/usb-reset" > "$SUDOERS"
if sudo visudo -cf "$SUDOERS" >/dev/null; then
  sudo install -m 440 -o root -g root "$SUDOERS" /etc/sudoers.d/aprs-kiss
fi
rm -f "$SUDOERS"
sudo systemctl daemon-reload
sudo systemctl enable aprs-kiss.service >/dev/null
sudo systemctl restart aprs-kiss.service

if [ "$HOTSPOT" = 1 ]; then
  say "The Pi's own Wi-Fi when there is no network (hotspot)"
  if ! command -v nmcli >/dev/null || ! systemctl is-active --quiet NetworkManager; then
    echo "NetworkManager is not running: no hotspot (Raspberry Pi OS Bookworm or newer has it)." >&2
  else
    WIFI_DEV=$(nmcli -t -f DEVICE,TYPE device | awk -F: '$2=="wifi"{print $1; exit}')
    if [ -z "$WIFI_DEV" ]; then
      echo "No Wi-Fi on this Pi: no hotspot." >&2
    else
      SSID="APRS-$(hostname)"
      if ! nmcli -t -f NAME connection show | grep -qx aprs-hotspot; then
        # a random password, kept for root only: sudo cat /etc/aprs-kiss/hotspot
        HS_PASS=$(tr -dc 'A-HJ-NP-Za-km-z2-9' </dev/urandom | head -c 12 || true)
        sudo install -d -m 700 /etc/aprs-kiss
        printf 'Wi-Fi: %s\nPassword: %s\n' "$SSID" "$HS_PASS" | sudo tee /etc/aprs-kiss/hotspot >/dev/null
        sudo chmod 600 /etc/aprs-kiss/hotspot
        sudo nmcli connection add type wifi ifname "$WIFI_DEV" con-name aprs-hotspot autoconnect no ssid "$SSID" \
          802-11-wireless.mode ap 802-11-wireless.band bg ipv4.method shared ipv6.method ignore \
          wifi-sec.key-mgmt wpa-psk wifi-sec.psk "$HS_PASS" >/dev/null
        unset HS_PASS
      fi
      sudo tee "$PREFIX/wifi-fallback" >/dev/null <<'FALLBACK'
#!/bin/bash
# APRS & Packet: no network for two minutes, the Pi's own Wi-Fi (the NetworkManager connection aprs-hotspot);
# every five minutes then a look whether a known Wi-Fi is in reach again, and back to it.
CON=aprs-hotspot
sleep 60
fails=0
while true; do
  if nmcli -t -f NAME connection show --active | grep -qx "$CON"; then
    sleep 300
    in_reach=$(nmcli -t -f SSID device wifi list --rescan yes 2>/dev/null)
    while IFS=: read -r name type; do
      [ "$type" = 802-11-wireless ] && [ "$name" != "$CON" ] || continue
      ssid=$(nmcli -g 802-11-wireless.ssid connection show "$name" 2>/dev/null)
      if [ -n "$ssid" ] && grep -qxF "$ssid" <<<"$in_reach"; then
        echo "$ssid in reach: leaving the hotspot"
        nmcli connection down "$CON"
        nmcli connection up "$name" && break
        nmcli connection up "$CON"  # it did not work: the hotspot again
      fi
    done < <(nmcli -t -f NAME,TYPE connection show)
  else
    # connected: the cable or a Wi-Fi ("connected (externally)" is the loopback)
    if nmcli -t -f STATE device | grep -qx connected; then
      fails=0
    else
      fails=$((fails + 1))
      if [ "$fails" -ge 4 ]; then
        echo "No network for two minutes: the hotspot"
        nmcli connection up "$CON" || true
        fails=0
      fi
    fi
    sleep 30
  fi
done
FALLBACK
      sudo chmod 755 "$PREFIX/wifi-fallback"
      sudo tee /etc/systemd/system/aprs-kiss-hotspot.service >/dev/null <<UNIT
[Unit]
Description=APRS & Packet: the Pi's own Wi-Fi when there is no network
After=NetworkManager.service
Wants=NetworkManager.service

[Service]
ExecStart=$PREFIX/wifi-fallback
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
UNIT
      sudo systemctl daemon-reload
      sudo systemctl enable --now aprs-kiss-hotspot.service >/dev/null
      HOTSPOT_MSG="Without a network the Pi makes the Wi-Fi $SSID: then http://10.42.0.1:$PORT (its password: sudo cat /etc/aprs-kiss/hotspot)"
    fi
  fi
fi

if [ "$TOUCH5" = 1 ]; then
  say "Touch of the 5\" HDMI display (XPT2046 on the GPIO pins)"
  CFG=/boot/firmware/config.txt
  [ -f "$CFG" ] || CFG=/boot/config.txt
  if ! grep -q "aprs-kiss: 5inch HDMI touch" "$CFG"; then
    sudo tee -a "$CFG" >/dev/null <<'TOUCH'

# aprs-kiss: 5inch HDMI touch display (Waveshare 5inch HDMI LCD and clones), 800x480
hdmi_group=2
hdmi_mode=87
hdmi_cvt 800 480 60 6 0 0 0
hdmi_drive=1
dtparam=spi=on
dtoverlay=ads7846,cs=1,penirq=25,penirq_pull=2,speed=50000,keep_vref_on=0,swapxy=0,pmax=255,xohms=150,xmin=200,xmax=3900,ymin=200,ymax=3900
TOUCH
  fi
fi

if [ "$DISPLAY_ON" = 1 ]; then
  say "The display (a kiosk browser after the desktop starts)"
  CHROMIUM=$(command -v chromium || command -v chromium-browser || true)
  FIREFOX=$(command -v firefox || command -v firefox-esr || true)
  case "$BROWSER_WANT" in
    firefox) BROWSER=$FIREFOX ;;
    chromium) BROWSER=$CHROMIUM ;;
    *) BROWSER=${CHROMIUM:-$FIREFOX} ;;
  esac
  [ -n "$BROWSER" ] || { echo "No browser for the screen (chromium or firefox)." >&2; exit 1; }
  echo "The screen shows the app in: $BROWSER"
  cat > "$PREFIX/kiosk.sh" <<KIOSK
#!/bin/sh
# waits for the server, then shows the app (or its dashboard) on the whole screen
until curl -fs -o /dev/null http://127.0.0.1:$PORT/; do sleep 2; done
IME=""
[ -n "\$WAYLAND_DISPLAY" ] && IME="--enable-wayland-ime"  # the on-screen keyboard pops up in text fields
# Raspberry Pi 2, 3 and Zero (VideoCore IV): Chromium cannot draw the app with their GPU – a white screen.
# Drawn by the CPU instead (SwiftShader): slower, but it shows.
GL=""
case "\$(tr -d '\\0' </proc/device-tree/model 2>/dev/null)" in
  *"Pi 2 "*|*"Pi 3 "*|*"Zero"*) GL="--use-gl=angle --use-angle=swiftshader" ;;
esac
case "$BROWSER" in
  *firefox*) exec $BROWSER --kiosk http://127.0.0.1:$PORT/$PAGE ;;
esac
exec $BROWSER \$GL --kiosk --noerrdialogs --disable-infobars --no-first-run --password-store=basic \\
  --disable-translate --disable-pinch --overscroll-history-navigation=0 --check-for-update-interval=31536000 \\
  --ozone-platform-hint=auto \$IME http://127.0.0.1:$PORT/$PAGE
KIOSK
  chmod +x "$PREFIX/kiosk.sh"
  # labwc (Raspberry Pi OS from late 2024), wayfire (2023–2024) and LXDE/X11 (older, XDG autostart)
  mkdir -p "$HOME/.config/labwc" "$HOME/.config/autostart"
  touch "$HOME/.config/labwc/autostart"
  grep -q "aprs-kiss/kiosk.sh" "$HOME/.config/labwc/autostart" || echo "$PREFIX/kiosk.sh &" >> "$HOME/.config/labwc/autostart"
  if [ -f "$HOME/.config/wayfire.ini" ] && ! grep -q "aprs-kiss/kiosk.sh" "$HOME/.config/wayfire.ini"; then
    grep -q "^\[autostart\]" "$HOME/.config/wayfire.ini" || printf '\n[autostart]\n' >> "$HOME/.config/wayfire.ini"
    sed -i "/^\[autostart\]/a aprs_kiss = $PREFIX/kiosk.sh" "$HOME/.config/wayfire.ini"
  fi
  cat > "$HOME/.config/autostart/aprs-kiss-display.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=APRS & Packet display
Exec=$PREFIX/kiosk.sh
X-GNOME-Autostart-enabled=true
DESKTOP
  if command -v raspi-config >/dev/null; then
    sudo raspi-config nonint do_boot_behaviour B4 || true  # the desktop, logged in by itself
    sudo raspi-config nonint do_blanking 1 || true  # the screen never goes dark
  fi
fi

ADDR=$(hostname -I 2>/dev/null | awk '{print $1}')
say "Done"
cat <<END
The station server runs: http://$(hostname).local:$PORT  or  http://${ADDR:-<the Pi address>}:$PORT
(open it on a phone or a computer in the same network and set everything there)
Dashboard: http://${ADDR:-localhost}:$PORT/display
$( [ "$DISPLAY_ON" = 1 ] && echo "The Pi's screen shows the $( [ -n "$PAGE" ] && echo dashboard || echo app ) after a restart: sudo reboot")

${HOTSPOT_MSG:-}
Change the web password: $PREFIX/venv/bin/aprs-kiss-server --set-password && sudo systemctl restart aprs-kiss

The log:      journalctl -u aprs-kiss -f
Update:       run this script again
Stop / start: sudo systemctl stop aprs-kiss / sudo systemctl start aprs-kiss
END
}

main "$@"
