"""Stations heard on the radio or seen on APRS-IS, newest first."""

from __future__ import annotations

import time

import flet as ft

from aprs_kiss_core import tactical, units

from .. import tactical_ui
from ..legend import show_legend, station_color, visible
from ..symbols import symbol_info
from .base import View, bearing, distance_km, distance_short, menu_line, toggle
from .stationfilter import FilterMenu, hidden_names, passes


def describe(app, entry: dict) -> str:
    """One line about a heard station: distance, how it was heard, symbol, comment."""
    here = app.engine.my_position()
    parts = []
    if here and entry.get("latitude") is not None:
        d = distance_km(*here, entry["latitude"], entry["longitude"])
        parts.append(f"{distance_short(d)} {bearing(*here, entry['latitude'], entry['longitude'])}")
    parts.append(app.t("via_heard_rf") if entry.get("last_rf") else app.t("via_heard_is"))
    if entry.get("gated_by"):
        parts.append(f"iGate {entry['gated_by']}")
    if entry.get("object_of"):
        parts.append(app.t("object_of", call=entry["object_of"]))  # an APRS object, not a station
    _, name, known = symbol_info(entry.get("symbol_table"), entry.get("symbol"), app.t.language)
    if known:
        parts.append(name)
    if entry.get("device"):
        parts.append(entry["device"])
    text = entry.get("comment") or entry.get("status") or ""
    if text:
        parts.append(str(text))
    return " · ".join(parts)


TAK_GONE = 3600  # a TAK user stale for this long is no longer listed (nor on the map)


def tak_users(engine, now: float) -> list[dict]:
    """TAK users heard (ATAK, WinTAK, iTAK on the network; TAK and UV-CORE over the radio) as station list rows."""
    return [{"call": st["callsign"], "latitude": st["lat"], "longitude": st["lon"], "last_heard": st["received"],
             "tak": st} for st in engine.tak_stations.values()
            if not (st.get("stale") and now - st["stale"] > TAK_GONE)]


def describe_tak(app, st: dict) -> str:
    """One line about a TAK user: distance, how it was heard, team, role, speed, battery."""
    here = app.engine.my_position()
    parts = ["TAK"]
    if here:
        d = distance_km(*here, st["lat"], st["lon"])
        parts.append(f"{distance_short(d)} {bearing(*here, st['lat'], st['lon'])}")
    parts.append(app.t("via_heard_net") if st.get("net") else app.t("via_heard_rf"))
    parts += [x for x in (st.get("team"), st.get("role")) if x]
    if st.get("speed"):
        parts.append(units.current.speed(st["speed"] * 3.6))
    if st.get("battery"):  # 0: not sent (TAK's protobuf has no "unknown")
        parts.append(f"{st['battery']} %")
    return " · ".join(parts)


class StationsView(View):
    key = "stations"
    lazy = True
    icon = ft.Icons.CELL_TOWER_OUTLINED
    selected_icon = ft.Icons.CELL_TOWER

    def build(self) -> ft.Control:
        self._signature = None
        # searching: the magnifier opens a field; it closes only with its ✕ (or the back gesture), not by a tap
        # elsewhere, and then everything is shown again
        self.filter = ft.TextField(hint_text=self.t("filter"), prefix_icon=ft.Icons.SEARCH, dense=True, expand=True,
                                   autofocus=True, on_change=lambda _e: self.force())
        self.search_btn = toggle(ft.Icons.SEARCH, ft.Icons.SEARCH, False, self.t("filter"), self._search_open)
        self.search_row = ft.Row([self.filter, ft.IconButton(ft.Icons.CLOSE, tooltip=self.t("close"),
                                                             on_click=self._search_close)],
                                 spacing=4, visible=False, vertical_alignment=ft.CrossAxisAlignment.CENTER)
        # the filter shared with the map: sources (radio, iGate, APRS-IS, TAK, ADS-B), types, objects, how far
        self.filters = FilterMenu(self.app)
        # "151 of 371": a tap says why the rest is hidden (the phone has no tooltips)
        self.count = ft.Text(color=ft.Colors.ON_SURFACE_VARIANT)
        self.count_box = ft.Container(self.count, padding=ft.Padding.symmetric(horizontal=4, vertical=8),
                                      on_click=self._count_info, tooltip=self.t("stations_count"))
        self._counts = (0, 0)
        # the order: last heard first, nearest first, by callsign (remembered)
        self.sort_items = {key: ft.PopupMenuItem(self.t(f"sort_{key}"), icon=icon, data=key,
                                                 on_click=lambda e: self._sort(e.control.data))
                           for key, icon in (("time", ft.Icons.SCHEDULE), ("distance", ft.Icons.NEAR_ME),
                                             ("call", ft.Icons.SORT_BY_ALPHA))}
        self.sort_btn = ft.PopupMenuButton(icon=ft.Icons.SORT, tooltip=self.t("sort"), items=list(self.sort_items.values()))
        self._show_sort()
        self.list = ft.ListView(expand=True, spacing=0)
        # general queries by radio: the stations or iGates around answer (APRS 1.01 ch. 15)
        ask = ft.PopupMenuButton(icon=ft.Icons.CAMPAIGN_OUTLINED, tooltip=self.t("q_menu"), items=[
            ft.PopupMenuItem(content=menu_line(ft.Icons.RADAR, self.t("q_aprs")),
                             on_click=lambda _e: self._ask("?APRS?")),
            ft.PopupMenuItem(content=menu_line(ft.Icons.CELL_TOWER, self.t("q_igate")),
                             on_click=lambda _e: self._ask("?IGATE?")),
            ft.PopupMenuItem(content=menu_line(ft.Icons.THERMOSTAT, self.t("q_wx")),
                             on_click=lambda _e: self._ask("?WX?"))])  # long lines wrap inside the menu
        # all heard stations forgotten at once (a new place, a test): asked first
        forget = ft.IconButton(ft.Icons.DELETE_SWEEP_OUTLINED, tooltip=self.t("forget_heard"),
                               on_click=self._forget)
        # the tactical callsigns (an event's MEDIC1, AID3…): all of them, sending them, others' let in or not
        tactical_btn = ft.IconButton(ft.Icons.BADGE_OUTLINED, tooltip=self.t("tactical_list"),
                                     on_click=lambda _e: tactical_ui.open_list(self.app))
        return ft.Column(
            [
                ft.Row([self.search_btn, self.count_box, ft.Container(expand=True), self.sort_btn, ask, tactical_btn, forget,
                        self.filters.button,
                        ft.IconButton(ft.Icons.HELP_OUTLINE, tooltip=self.t("legend"),
                                      on_click=lambda _e: show_legend(self.app))],
                       vertical_alignment=ft.CrossAxisAlignment.CENTER, spacing=4),
                self.search_row,
                self.list,
            ],
            expand=True,
        )

    def _ask(self, query: str) -> None:
        async def go() -> None:
            if await self.app.guard(self.engine.send_query(query)):
                self.app.toast(self.t("q_sent"), seconds=6)
        self.app.page.run_task(go)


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
    def _forget(self, _e=None) -> None:
        app = self.app

        def go(_e) -> None:
            app.pop_dialog()
            n = self.engine.forget_heard()
            self.refresh()
            app.toast(self.t("forget_heard_done", n=n))
            app.page.update()

        app.show_dialog(ft.AlertDialog(
            modal=True,
            title=ft.Text(self.t("forget_heard")),
            content=ft.Text(self.t("forget_heard_ask", n=len(self.engine.station.heard)), width=420),
            actions=[ft.TextButton(self.t("cancel"), on_click=lambda _e: app.pop_dialog()),
                     ft.FilledButton(self.t("forget_heard_go"), icon=ft.Icons.DELETE_SWEEP, on_click=go,
                                     style=ft.ButtonStyle(bgcolor=ft.Colors.ERROR, color=ft.Colors.ON_ERROR))],
        ))

    def _show_sort(self) -> None:
        chosen = self.engine.config.stations_sort
        for key, item in self.sort_items.items():
            item.checked = key == chosen
        self.sort_btn.tooltip = f"{self.t('sort')}: {self.t('sort_' + chosen)}"

    def _sort(self, key: str) -> None:
        self.engine.config.stations_sort = key
        self.app.save_config_soon()
        self._show_sort()
        self.force()
        self.app.update_shown()

    def on_event(self, kind, data) -> None:
        if kind == "stations_cleared" and self.built:
            self.force()

    def force(self) -> None:
        self._signature = None
        self.filters.show()
        self.refresh()

    def _count_info(self, _e=None) -> None:
        shown, total = self._counts
        if shown == total:
            self.app.toast(self.t("stations_count_all", n=total))
        else:
            self.app.toast(self.t("stations_count_why", n=shown, total=total), seconds=8)

    def refresh(self) -> None:
        heard = self.engine.station.heard
        now = time.time()
        # Ages are shown rounded, so a refresh every 30 s is enough when nothing new was heard.
        order = self.engine.config.stations_sort
        here = self.engine.my_position()
        tak = tak_users(self.engine, now)
        signature = (len(heard), next(reversed(heard), None), heard[next(reversed(heard))]["count"] if heard else 0,
                     tuple((e["tak"]["uid"], e["last_heard"]) for e in tak),
                     int(now // 30), order, here if order == "distance" else None,
                     tuple(sorted(self.engine.tactical_names.items())))
        if signature == self._signature:
            return
        self._signature = signature
        needle = (self.filter.value or "").strip().upper() if self.search_row.visible else ""
        max_age = int(self.engine.config.map_max_age_min or 0) * 60  # as on the map (its clock button)
        hidden_is = not self.engine.config.show_internet
        conf = self.engine.config
        tacs = self.engine.tactical_names  # tactical callsigns: shown as the name, found by the search
        entries = [({**e, "last_heard": e.get("last_rf") or 0} if hidden_is else e) for e in reversed(heard.values())
                   if (not needle or tactical.matches(e["call"], tacs, needle))
                   and visible(self.app, e)]  # internet hidden: by radio
        entries += [e for e in tak if not needle or needle in e["call"].upper()]  # TAK users, on radio or network
        entries = [e for e in entries if passes(e, conf, now, here, tacs)]  # the filter shared with the map
        entries = [e for e in entries if not max_age or now - (e.get("last_heard") or 0) <= max_age]
        if order == "time":
            entries.sort(key=lambda e: e.get("last_heard") or 0, reverse=True)
        elif order == "call":  # by the name shown: the tactical where there is one
            entries.sort(key=lambda e: tactical.label(e["call"], tacs).upper())
        elif order == "distance":
            def far(e: dict) -> float:  # those with no position (or ours unknown) at the end, newest first there
                if here and e.get("latitude") is not None and e.get("longitude") is not None:
                    return distance_km(*here, e["latitude"], e["longitude"])
                return float("inf")
            entries.sort(key=lambda e: (far(e), -(e.get("last_heard") or 0)))
        total = len(heard) + len(tak)
        self._counts = (len(entries), total)
        self.count.value = str(total) if len(entries) == total else self.t("stations_of", n=len(entries), total=total)
        if not entries:
            # say why the list is empty: nothing heard, the filter, or only stations from the internet (hidden)
            if not heard and not tak:
                why = self.t("no_stations")
            elif needle:
                why = self.t("no_stations_filter")
            elif max_age and (tak or any(visible(self.app, e) for e in heard.values())):
                why = self.t("no_stations_age", age=f"{max_age // 60} min" if max_age < 3600 else f"{max_age // 3600} h")
            elif [n for n in hidden_names(self.t, conf) if n not in ("APRS-IS", self.t("adsb_menu"))]:
                why = self.t("no_stations_filter")  # not only internet stations (aircraft: never here)
            else:
                why = self.t("no_stations_internet", n=len(heard))
            self.list.controls = [ft.Text(why, color=ft.Colors.ON_SURFACE_VARIANT)]
            return
        lang = self.t.language
        self.list.controls = []
        for e in entries[:300]:
            if "tak" in e:
                self.list.controls.append(self._tak_tile(e["tak"], now))
                continue
            pic, name, _known = symbol_info(e.get("symbol_table"), e.get("symbol"), lang)
            tac = tacs.get(e["call"].upper())
            title = ft.Text(e["call"], weight=ft.FontWeight.BOLD, color=station_color(self.app, e))
            if tac:  # the tactical callsign first, the real one beside it
                title = ft.Text(spans=[ft.TextSpan(tac + "  "),
                                       ft.TextSpan(e["call"], ft.TextStyle(weight=ft.FontWeight.NORMAL, size=12,
                                                                           color=ft.Colors.ON_SURFACE_VARIANT))],
                                weight=ft.FontWeight.BOLD, color=station_color(self.app, e),
                                max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)
            self.list.controls.append(ft.ListTile(
                leading=ft.Text(pic, size=24, tooltip=name or None),
                title=title,
                subtitle=ft.Text(describe(self.app, e), max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                trailing=ft.Text(self.t.age(now - e["last_heard"]), size=12),
                dense=True,
                on_click=lambda _e, c=e["call"]: self.app.show_station(c),
            ))

    def _tak_tile(self, st: dict, now: float) -> ft.ListTile:
        """A TAK user: a square in its team's colour (as on the map), a tap shows it on the map."""
        from .tak import tak_color  # noqa: PLC0415

        old = bool(st.get("stale") and now > st["stale"])

        async def on_map(_e) -> None:
            self.app.select("map")
            await self.app.view("map").show_here(st["lat"], st["lon"])

        return ft.ListTile(
            leading=ft.Container(width=18, height=18, border_radius=3, bgcolor=tak_color(st),
                                 opacity=0.45 if old else 1.0, border=ft.Border.all(2, ft.Colors.BLACK),
                                 tooltip="TAK"),
            title=ft.Text(st["callsign"], weight=ft.FontWeight.BOLD),
            subtitle=ft.Text(describe_tak(self.app, st), max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
            trailing=ft.Text(self.t.age(now - st["received"]), size=12),
            dense=True,
            on_click=on_map,
        )
