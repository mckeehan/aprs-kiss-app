"""The last station or object heard, in a small box over the map (Settings › App; off by default), as a
Kenwood radio shows it: the callsign and symbol, when, how far and which way, the Mic-E status, the comment and
the way it came – with Details and Message."""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING, Any

import flet as ft

from aprs_kiss_core.aprs import MIC_E_STATUS
from aprs_kiss_core import units

from . import theme
from .legend import symbol_icon
from .symbols import emoji
from .views.base import bearing, bearing_deg, distance_km, distance_short

if TYPE_CHECKING:
    from .app import App


# always this size, whatever the packet says: the box does not jump as stations come; a long comment is cut short
WIDTH, WIDTH_PHONE, HEIGHT = 320, 296, 212
BOTTOM = 40  # bottom left, above the map's scale – where "back to me" is, which then goes up over the box


class LastHeardBox:
    def __init__(self, app: App, on_toggle=None) -> None:
        self.app = app
        self.on_toggle = on_toggle  # called with True / False when the box comes or goes (the map moves its button)
        self.heard: dict[str, Any] = {}  # the engine's "heard" event: call, via, digis, igate, at
        self.closed = False  # closed by hand: hidden until the next station is heard
        compact = app.compact
        self.body = ft.Column(spacing=4, expand=True)
        self.control = ft.Container(
            self.body, visible=False, width=WIDTH_PHONE if compact else WIDTH, height=HEIGHT,
            clip_behavior=ft.ClipBehavior.HARD_EDGE,
            bgcolor=ft.Colors.with_opacity(0.95, ft.Colors.SURFACE), border_radius=theme.RADIUS,
            padding=ft.Padding.only(left=12, right=4, top=6, bottom=4),
            shadow=ft.BoxShadow(blur_radius=6, color=ft.Colors.with_opacity(0.35, ft.Colors.BLACK)),
            left=8, bottom=BOTTOM,
        )

    @property
    def on(self) -> bool:
        return (self.app.engine.config.last_heard_box or "off") != "off"

    def show(self, heard: dict[str, Any]) -> None:
        """A station heard: in the box, open again if it was closed."""
        self.heard, self.closed = dict(heard), False
        self.sync()

    def sync(self) -> None:
        """Drawn anew (a station heard, the setting changed, the units or the station's entry changed)."""
        entry = self.app.engine.station.heard.get(self.heard.get("call", ""))
        visible = self.on and not self.closed and entry is not None
        if visible:
            self.body.controls = self._rows(entry)
        if visible or self.control.visible:
            if visible != self.control.visible and self.on_toggle:
                self.on_toggle(visible)
            self.control.visible = visible
            with contextlib.suppress(Exception):  # not on the page (the map not shown yet)
                self.control.update()

    def _close(self, _e) -> None:
        self.closed = True
        self.sync()

    def _rows(self, entry: dict[str, Any]) -> list[ft.Control]:
        app, t = self.app, self.app.t
        call = entry["call"]
        dim = ft.Colors.ON_SURFACE_VARIANT
        rows: list[ft.Control] = []

        # under the callsign: whose object it is, or the device it sends with ("Kenwood TH-D72"); with a tactical
        # callsign, the tactical is the big name and the real callsign comes first underneath
        under = t("object_of", call=entry["object_of"]) if entry.get("object_of") else str(entry.get("device") or "")
        tac = app.engine.tactical_names.get(call.upper())
        if tac:
            under = " · ".join(x for x in (call, under) if x)
        head = [symbol_icon(app, entry.get("symbol_table"), entry.get("symbol"),
                            emoji(entry.get("symbol_table"), entry.get("symbol")), size=28),
                ft.Column([ft.Text(tac or call, size=17, weight=ft.FontWeight.BOLD, selectable=True,
                                   max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)]
                          + ([ft.Text(under, size=11, color=dim, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)]
                             if under else []), spacing=0, tight=True, expand=True),
                ft.Text(units.current.time_text(self.heard["at"]) if self.heard.get("at") else "", color=dim),
                ft.IconButton(ft.Icons.CLOSE, icon_size=18, tooltip=t("lh_close"), on_click=self._close)]
        rows.append(ft.Row(head, spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER))

        # how far and which way from here; the way it goes, when it moves
        where: list[ft.Control] = []
        here = app.engine.my_position()
        lat, lon = entry.get("latitude"), entry.get("longitude")
        if here and lat is not None and lon is not None:
            deg = bearing_deg(*here, lat, lon)
            where += [ft.Icon(ft.Icons.NAVIGATION, size=16, color=ft.Colors.RED_400,
                              rotate=ft.Rotate(deg / 180 * 3.14159265)),
                      ft.Text(f"{distance_short(distance_km(*here, lat, lon))} {bearing(*here, lat, lon)}",
                              weight=ft.FontWeight.W_500)]
        speed, course = entry.get("speed"), entry.get("course")
        if isinstance(speed, (int, float)) and speed > 0:
            where.append(ft.Text(units.current.speed(speed)
                                 + (f" · {course:.0f}°" if isinstance(course, (int, float)) else ""), color=dim))
        if where:
            rows.append(ft.Row(where, spacing=6, vertical_alignment=ft.CrossAxisAlignment.CENTER))

        middle: list[ft.Control] = []
        weather = entry.get("weather")
        if isinstance(weather, dict) and weather:  # a weather station: its readings, as the radio shows them
            middle.append(self._weather(weather))
        status = {bits: key for key, bits in MIC_E_STATUS.items()}.get(entry.get("mic_e") or "")
        if status:  # a Mic-E position: its status (EMERGENCY in red)
            sos = status == "emergency"
            middle.append(ft.Text(f"{'🆘 ' if sos else ''}[{t('mice_' + status)}]", weight=ft.FontWeight.BOLD,
                                color=ft.Colors.ERROR if sos else None))
        text = entry.get("comment") or entry.get("status") or ""
        if text:
            middle.append(ft.Text(str(text), max_lines=1 if weather else 3 if not status else 2,  # selectable: 3 lines tall
                                  overflow=ft.TextOverflow.ELLIPSIS))
        rows.append(ft.Container(ft.Column(middle, spacing=2, tight=True), expand=True,
                                 clip_behavior=ft.ClipBehavior.HARD_EDGE))
        rows.append(ft.Text(self._way(), size=12, color=dim, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS))

        buttons = [ft.TextButton(t("lh_details"), icon=ft.Icons.INFO_OUTLINE,
                                 on_click=lambda _e, c=call: app.show_station(c))]
        if not entry.get("object_of"):  # an object is a place: nobody reads messages to it
            buttons.append(ft.TextButton(t("lh_message"), icon=ft.Icons.MAIL_OUTLINE,
                                         on_click=lambda _e, c=call: self._message(c)))
        rows.append(ft.Row(buttons, spacing=0, alignment=ft.MainAxisAlignment.END))
        return rows

    def _weather(self, wx: dict[str, Any]) -> ft.Control:
        """Rain, temperature and wind direction over wind speed, pressure and humidity; "---" for what the station
        does not send."""
        t, u = self.app.t, units.current

        def num(key):
            value = wx.get(key)
            return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None

        def cell(icon, color, key, label, fmt, rotate=None):
            value = num(key)
            return ft.Container(
                ft.Row([ft.Icon(icon, size=16, color=color, rotate=rotate),
                        ft.Text("---" if value is None else fmt(value), size=13, weight=ft.FontWeight.W_500,
                                max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)],
                       spacing=4, tight=True, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                expand=True, tooltip=t(label))

        rain = next((k for k in ("rain_1h", "rain_since_midnight", "rain_24h") if num(k) is not None), "rain_1h")
        direction = num("wind_direction")
        # the arrow goes the way the wind blows: from the direction it comes from
        arrow = None if direction is None else ft.Rotate((direction + 180) % 360 / 180 * 3.14159265)
        return ft.Column([
            ft.Row([cell(ft.Icons.UMBRELLA, ft.Colors.LIGHT_BLUE_400, rain, "ch_rain", u.rain),
                    cell(ft.Icons.THERMOSTAT, ft.Colors.RED_400, "temperature", "ch_temp", u.temperature_text),
                    cell(ft.Icons.NAVIGATION, ft.Colors.TEAL_400, "wind_direction", "ch_wind",
                         lambda v: f"{v:.0f}°", arrow)], spacing=4),
            ft.Row([cell(ft.Icons.AIR, ft.Colors.TEAL_400, "wind_speed", "ch_wind", u.wind),
                    cell(ft.Icons.COMPRESS, ft.Colors.PURPLE_300, "pressure", "ch_pres", u.pressure_text),
                    cell(ft.Icons.WATER_DROP, ft.Colors.BLUE_400, "humidity", "ch_hum", lambda v: f"{v:.0f} %")],
                   spacing=4),
        ], spacing=4, tight=True)

    def _way(self) -> str:
        """"via N1CALL-1, N2CALL-1", "direct", "… › iGate N1CALL-10" or "APRS-IS"."""
        t, h = self.app.t, self.heard
        digis, igate = h.get("digis") or [], h.get("igate") or ""
        if h.get("via") == "is" and not igate and not digis:
            return "APRS-IS"
        way = t("lh_via", path=", ".join(digis)) if digis else t("lh_direct")
        if h.get("via") == "is":
            way += f" › iGate {igate}" if igate else " › APRS-IS"
        return way

    def _message(self, call: str) -> None:
        self.app.view("messages").compose_to(call)
        self.app.select("messages")
