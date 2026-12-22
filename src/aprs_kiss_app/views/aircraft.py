"""The ADS-B aircraft around, as a list like the stations' (More › Aircraft). Shown only: never transmitted."""

from __future__ import annotations

import math
import time

import flet as ft

from aprs_kiss_core import adsb

from .base import View, bearing, distance_short, toggle


def describe(app, ac: dict) -> str:
    """One line about an aircraft: distance and bearing, altitude, speed, heading, registration, model, squawk."""
    here = app.engine.my_position()
    parts = []
    if here:
        d = adsb.distance_km(here[0], here[1], ac["lat"], ac["lon"])
        parts.append(f"{distance_short(d)} {bearing(here[0], here[1], ac['lat'], ac['lon'])}")
    parts.append(adsb.tag(ac, {"altitude", "speed", "track", "reg", "squawk"}))
    model = ac.get("model") or ac.get("type")
    if model:
        parts.append(model)
    return " · ".join(p for p in parts if p)


def search_text(ac: dict) -> str:
    return " ".join(str(ac.get(k) or "") for k in ("flight", "reg", "hex", "type", "model", "squawk")).upper()


def aircraft_picture(ac_kind: str, color, size: float, heading: float | None = None) -> ft.Control:
    """An aircraft of a kind (adsb.kind) in its colour, turned the way it flies (a balloon drifts: never turned).
    The same on the map, in the list and in what a tap on it shows."""
    turn = ft.Rotate(math.radians(heading)) if heading is not None and ac_kind != "balloon" else None
    if ac_kind == "plane":
        return ft.Icon(ft.Icons.FLIGHT, size=size, color=color, rotate=turn)
    # Material has no helicopter, glider or balloon: our drawings, tinted like the icon
    return ft.Image(src=f"aircraft_{ac_kind}.svg", width=size, height=size, color=color,
                    color_blend_mode=ft.BlendMode.SRC_IN, rotate=turn)


def adsb_waiting(t, st: dict) -> str:
    """The aircraft source not connected, in words: "connecting…" while it is asked, then how that ended and when
    the next try comes ("not connected – Connection refused · again in 16 s")."""
    if st["connecting"]:
        return t("tnc_connecting")
    again = t("tnc_retry_in", s=st["retry_in"]) if st["retry_in"] is not None else ""
    return f"{t('disconnected')} – {st['error']}" + (f" · {again}" if again else "")


class AircraftView(View):
    key = "aircraft"
    lazy = True
    icon = ft.Icons.FLIGHT
    selected_icon = ft.Icons.FLIGHT

    def build(self) -> ft.Control:
        self._signature = None
        self.filter = ft.TextField(hint_text=self.t("filter"), prefix_icon=ft.Icons.SEARCH, dense=True, expand=True,
                                   autofocus=True, on_change=lambda _e: self.force())
        self.search_btn = toggle(ft.Icons.SEARCH, ft.Icons.SEARCH, False, self.t("filter"), self._search_open)
        self.search_row = ft.Row([self.filter, ft.IconButton(ft.Icons.CLOSE, tooltip=self.t("close"),
                                                             on_click=self._search_close)],
                                 spacing=4, visible=False, vertical_alignment=ft.CrossAxisAlignment.CENTER)
        self.count = ft.Text(color=ft.Colors.ON_SURFACE_VARIANT)
        # how the source answers (as in Settings): the dot's colour, and the error in full
        self.state_icon = ft.Icon(ft.Icons.CIRCLE, size=12)
        self.state = ft.Text(size=12, color=ft.Colors.ON_SURFACE_VARIANT, expand=True, max_lines=2,
                             overflow=ft.TextOverflow.ELLIPSIS)
        self.sort_items = {key: ft.PopupMenuItem(self.t(f"sort_{key}"), icon=icon, data=key,
                                                 on_click=lambda e: self._sort(e.control.data))
                           for key, icon in (("time", ft.Icons.SCHEDULE), ("distance", ft.Icons.NEAR_ME),
                                             ("call", ft.Icons.SORT_BY_ALPHA))}
        self.sort_btn = ft.PopupMenuButton(icon=ft.Icons.SORT, tooltip=self.t("sort"),
                                           items=list(self.sort_items.values()))
        self._show_sort()
        self.list = ft.ListView(expand=True, spacing=0)
        return ft.Column([
            ft.Row([self.search_btn, ft.Container(self.count, padding=ft.Padding.symmetric(horizontal=4)),
                    self.state_icon, self.state, self.sort_btn],
                   vertical_alignment=ft.CrossAxisAlignment.CENTER, spacing=6),
            self.search_row,
            self.list,
        ], expand=True)

    def _search_open(self, _e=None) -> None:
        self.search_row.visible = True
        self.search_btn.selected = True
        self.app.update_shown()
        self.filter.focus()

    def _search_close(self, _e=None) -> None:
        self.search_row.visible = False
        self.search_btn.selected = False
        self.filter.value = ""
        self.force()

    def can_back(self) -> bool:
        return self.search_row.visible

    def go_back(self) -> None:
        self._search_close()

    def _show_sort(self) -> None:
        chosen = self.engine.config.aircraft_sort
        for key, item in self.sort_items.items():
            item.checked = key == chosen
        self.sort_btn.tooltip = f"{self.t('sort')}: {self.t('sort_' + chosen)}"

    def _sort(self, key: str) -> None:
        self.engine.config.aircraft_sort = key
        self.app.save_config_soon()
        self._show_sort()
        self.force()
        self.app.update_shown()

    def force(self) -> None:
        self._signature = None
        self.refresh()

    def _show_state(self) -> None:
        st = self.engine.adsb_status()
        if st is None:
            self.state.value, self.state_icon.color = "", ft.Colors.OUTLINE
        elif st["connected"]:
            self.state.value, self.state_icon.color = st["where"], ft.Colors.GREEN
        else:
            self.state.value, self.state_icon.color = adsb_waiting(self.t, st), ft.Colors.ORANGE

    def refresh(self) -> None:
        if not self.built:
            return
        if self.app.current_key == self.key and not self.app.screen_hidden():
            self.engine.adsb_check()  # asked for while the list is looked at, as on the map
        self._show_state()
        store = self.engine.adsb
        now = time.time()
        order = self.engine.config.aircraft_sort
        here = self.engine.my_position()
        needle = (self.filter.value or "").strip().upper() if self.search_row.visible else ""
        signature = (store.updated, len(store.aircraft), int(now // 10), order, needle,
                     here if order == "distance" else None)
        if signature == self._signature:
            return
        self._signature = signature
        planes = [ac for ac in store.aircraft.values() if now - ac["time"] <= adsb.DROP_SECONDS]
        shown = [ac for ac in planes if not needle or needle in search_text(ac)]
        if order == "call":
            shown.sort(key=lambda a: adsb.name(a))
        elif order == "distance" and here:
            shown.sort(key=lambda a: adsb.distance_km(here[0], here[1], a["lat"], a["lon"]))
        else:
            shown.sort(key=lambda a: -a["time"])
        shown.sort(key=lambda a: not adsb.emergency(a))  # an emergency always on top
        self.count.value = (str(len(planes)) if len(shown) == len(planes)
                            else self.t("stations_of", n=len(shown), total=len(planes)))
        if not shown:
            why = self.t("no_stations_filter") if planes else self.t("no_aircraft")
            self.list.controls = [ft.Text(why, color=ft.Colors.ON_SURFACE_VARIANT)]
            return
        index = adsb.aprs_index(self.engine.station.heard.values(), now)
        self.list.controls = [self._tile(ac, now, adsb.aprs_match(ac, index)) for ac in shown[:300]]

    def _tile(self, ac: dict, now: float, station: str | None) -> ft.ListTile:
        """An aircraft: its picture turned the way it flies and coloured by altitude, as on the map; a tap shows it
        there with what is known of it."""
        picture = aircraft_picture(adsb.kind(ac), adsb.color(ac), 24, ac.get("track"))
        alarm = adsb.emergency(ac)
        title = adsb.name(ac) + (f"  ⚠ {ac.get('squawk') or alarm.upper()}" if alarm else "")
        line = describe(self.app, ac)
        if station:  # also heard as an APRS station: the map shows that station instead
            line = f"APRS {station} · {line}"
        faded = now - ac["time"] > adsb.FADE_SECONDS
        return ft.ListTile(
            leading=ft.Container(picture, width=28, height=28, alignment=ft.Alignment.CENTER,
                                 opacity=0.45 if faded else 1.0),
            title=ft.Text(title, weight=ft.FontWeight.BOLD, color=adsb.EMERGENCY_COLOR if alarm else None),
            subtitle=ft.Text(line, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
            trailing=ft.Text(self.t.age(now - ac["time"]), size=12),
            dense=True,
            on_click=lambda _e, h=ac["hex"]: self.app.page.run_task(self._on_map, h),
        )

    async def _on_map(self, hexid: str) -> None:
        ac = self.engine.adsb.aircraft.get(hexid)
        if ac is None:
            return
        self.app.select("map")
        view = self.app.view("map")
        # the map's zoom kept (an aircraft moves fast: a close zoom loses it at once), only zoomed in from far out
        await view.show_here(ac["lat"], ac["lon"], zoom=max(view.base.zoom or 9, 9))
        view._aircraft_tapped(hexid)
        self.app.page.update()
