"""APRS messages: conversations by callsign, sending with acknowledgement."""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import time
import unicodedata

import flet as ft

from aprs_kiss_core.aprs import MAX_MESSAGE_PARTS, message_parts
from aprs_kiss_core.config import VERSION
from aprs_kiss_core.geotext import find_callsigns, find_positions, position_to_locator, resolve_callsign
from aprs_kiss_core import nets as nets_mod
from aprs_kiss_core import aprsfi, tactical, units, winlink
from aprs_kiss_core import services as services_mod
from aprs_kiss_core.services import Command, Service
from aprs_kiss_core.spotting import CAMILLA, GATEWAY_NAMES, MODES, PROGRAMS, Spot, SpotError, build as build_spot, default_gateway, gateways_for

from .. import theme
from .base import (View, ViaPicker, bearing, clock, stamp, with_days, distance_km, distance_short, insert_text, message_text,
                   position_menu, template_menu)

MAX_TEXT = 67  # APRS message text limit
FORM_WIDTH = 400  # a service command's form (its lists as wide as its fields)
STATE_ICONS = {
    "pending": (ft.Icons.SCHEDULE, ft.Colors.ON_SURFACE_VARIANT),
    "sent": (ft.Icons.DONE, ft.Colors.ON_SURFACE_VARIANT),  # sent, nothing heard back yet
    "digipeated": (ft.Icons.CELL_TOWER, ft.Colors.BLUE),  # a digipeater repeated it: on its way
    "acked": (ft.Icons.DONE_ALL, ft.Colors.GREEN),
    "rejected": (ft.Icons.BLOCK, ft.Colors.RED),
    "failed": (ft.Icons.ERROR_OUTLINE, ft.Colors.RED),
    "cancelled": (ft.Icons.CANCEL_SCHEDULE_SEND, ft.Colors.ON_SURFACE_VARIANT),  # its retries stopped by the user
}
# the colour of a conversation's circle, chosen by its letter (white letter on each)
AVATAR_COLORS = (ft.Colors.RED_700, ft.Colors.INDIGO_500, ft.Colors.GREEN_700, ft.Colors.PURPLE_600,
                 ft.Colors.ORANGE_800, ft.Colors.TEAL_700, ft.Colors.PINK_600, ft.Colors.BLUE_700,
                 ft.Colors.BROWN_500, ft.Colors.DEEP_PURPLE_400, ft.Colors.CYAN_800, ft.Colors.DEEP_ORANGE_700,
                 ft.Colors.LIGHT_GREEN_800, ft.Colors.BLUE_GREY_600)


def avatar_letter(call: str) -> str:
    """The letter in the circle: the suffix's first (OK1VWX → V: the prefix is the same for a whole
    country), the first character for a name without a number (REPEAT → R)."""
    base = call.split("-")[0].upper()
    m = re.search(r"\d([A-Z])[A-Z]*$", base)
    return m.group(1) if m else (base[:1] or "?")


def avatar_color(letter: str) -> str:
    return AVATAR_COLORS[ord(letter[:1] or "?") % len(AVATAR_COLORS)]


class MessagesView(View):
    key = "messages"
    icon = ft.Icons.MAIL_OUTLINE
    selected_icon = ft.Icons.MAIL

    def build(self) -> ft.Control:
        self.selected: str | None = None
        self._group_names: set[str] = set()  # message groups with messages kept (CQ, QST…)
        self.unread: dict[str, int] = self._load_unread()  # callsign → how many messages unread
        self._signature = None
        self.conversations = ft.ListView(expand=True, spacing=2)
        self.thread = ft.ListView(expand=True, spacing=8, auto_scroll=True, auto_scroll_animation=0, padding=ft.Padding.all(12))
        self.title = ft.Text(self.t("pick_conversation"), size=16, weight=ft.FontWeight.BOLD)
        compact = self.app.compact
        # Writing: who to (a new message only), the text, then the way, the characters left and Send -
        # each on its own line, wide enough to read on a phone.
        self.to = ft.TextField(label=self.t("to"), dense=True, visible=False,
                               capitalization=ft.TextCapitalization.CHARACTERS)
        # …or to one of the message groups monitored (Settings › Messaging): a tap opens its conversation
        self.group_row = ft.Row(wrap=True, spacing=6, run_spacing=6, visible=False,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER)
        # in a conversation with a service (FIND, REPEAT…): its commands, a tap puts one in the text
        self.svc_bar = ft.Row(wrap=True, spacing=6, run_spacing=6, visible=False)
        self.text = ft.TextField(hint_text=self.t("text"), dense=True, on_submit=self._send,
                                 multiline=True, min_lines=1, max_lines=3, shift_enter=True,
                                 on_change=self._count)
        self.count = ft.Text(f"0/{MAX_TEXT}", size=12, color=ft.Colors.ON_SURFACE_VARIANT)
        # How a message goes: the radio and/or the internet, two icons, remembered
        self.via_picker = ViaPicker(self.app, "message_via",
                                    lambda: "both" if self.engine.config.beacon_is else "radio")
        self.via = self.via_picker.control
        # On a phone one side at a time: the conversations, or one conversation with a back button.
        self.back = ft.IconButton(ft.Icons.ARROW_BACK, tooltip=self.t("back"), on_click=self._back, visible=False)
        # where the other station is: how far from us, and a button to see it on the map
        self.where = ft.Text(size=12, color=ft.Colors.ON_SURFACE_VARIANT, no_wrap=True,
                             overflow=ft.TextOverflow.ELLIPSIS)
        self.on_map = ft.IconButton(ft.Icons.MAP_OUTLINED, tooltip=self.t("show_on_map"), on_click=self._show_on_map,
                                    visible=False)
        # our messages to this station still repeated, waiting for an ack: stop them all at once
        self.cancel_pending = ft.OutlinedButton(icon=ft.Icons.CANCEL_SCHEDULE_SEND, visible=False,
                                                tooltip=self.t("msg_cancel_pending_tip"),
                                                on_click=lambda _e: self._cancel_pending())
        # Winlink (WLNK-1): log in, then the commands as buttons; L, /EX, P and ? go at once, the others are put
        # into the text for the number or address
        self.wl_state = ft.Text(size=12, color=ft.Colors.ON_SURFACE_VARIANT)
        self.wl_login = ft.FilledTonalButton(self.t("wl_login"), icon=ft.Icons.LOGIN,
                                             on_click=lambda _e: self._wl_login())
        chips = [(cmd, self.t(f"wl_{key}"), now) for cmd, key, now in (
            ("L", "list", True), ("R", "read", False), ("Y", "reply", False), ("F", "forward", False),
            ("K", "kill", False), ("SP ", "new", False), ("SMS ", "sms", False), ("/EX", "send", True),
            ("P", "playback", True), ("?", "help", True))]
        self.wl_bar = ft.Container(ft.Column([
            ft.Row([self.wl_login, self.wl_state], spacing=10, wrap=True,
                   vertical_alignment=ft.CrossAxisAlignment.CENTER),
            ft.Row([ft.OutlinedButton(label, tooltip=cmd.strip(),
                                      style=ft.ButtonStyle(padding=ft.Padding.symmetric(horizontal=10)),
                                      on_click=lambda _e, c=cmd, n=now: self.app.page.run_task(self._wl_command, c, n))
                    for cmd, label, now in chips], spacing=6, run_spacing=6, wrap=True),
        ], spacing=6, tight=True), visible=False, padding=ft.Padding.only(bottom=4))
        self.left = left = ft.Column(
            [
                ft.Row([ft.Row([
                        ft.IconButton(ft.Icons.ADD, tooltip=self.t("new_message"), on_click=self._new,
                                      style=ft.ButtonStyle(bgcolor=ft.Colors.PRIMARY, color=ft.Colors.ON_PRIMARY,
                                                           shape=ft.RoundedRectangleBorder(radius=theme.RADIUS))),
                        ft.OutlinedButton(self.t("spot_button"), icon=ft.Icons.TERRAIN, on_click=self._spot,
                                          tooltip=self.t("spot_title")),
                        ft.OutlinedButton(self.t("services_button"), icon=ft.Icons.MISCELLANEOUS_SERVICES,
                                          on_click=self._services, tooltip=self.t("services_title"))],
                        wrap=True, spacing=6, expand=True),
                        ft.PopupMenuButton(icon=ft.Icons.MORE_VERT, tooltip=self.t("more"), items=[
                            ft.PopupMenuItem(self.t("mark_all_read"), icon=ft.Icons.MARK_EMAIL_READ,
                                             on_click=self._mark_all_read),
                            ft.PopupMenuItem(self.t("aprsfi_sync"), icon=ft.Icons.CLOUD_DOWNLOAD_OUTLINED,
                                             on_click=self._aprsfi_sync)])],
                       spacing=0),  # one line: + for a new message, Spot, Services; ⋮ at the right end
                self._filter_row(),
                self.conversations,
                self._aprsfi_credit(),
            ],
            width=None if compact else 330,
            expand=compact,
        )
        self.right = right = ft.Column(
            [
                ft.Row([self.back, ft.Column([self.title, self.where], spacing=0, tight=True, expand=True),
                        self.cancel_pending, self.on_map], spacing=4, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                self.wl_bar,
                ft.Container(ft.SelectionArea(self.thread), expand=True, border_radius=8,
                             bgcolor=ft.Colors.SURFACE_CONTAINER_LOWEST),
                self.to,
                self.group_row,
                self.svc_bar,
                self.text,
                ft.Row([self.via, position_menu(self.app, self._insert_position),
                        template_menu(self.app, self._insert_position,
                                      call=lambda: self.selected or (self.to.value or "").strip().upper() or None),
                        ft.Container(expand=True), self.count,
                        ft.IconButton(ft.Icons.SEND, tooltip=self.t("send"), on_click=self._send,
                                      style=ft.ButtonStyle(bgcolor=ft.Colors.PRIMARY, color=ft.Colors.ON_PRIMARY))],
                       vertical_alignment=ft.CrossAxisAlignment.CENTER),
            ],
            expand=True,
            horizontal_alignment=ft.CrossAxisAlignment.STRETCH,  # "to" and the text as wide as the screen
        )
        if compact:
            return ft.Row([left, right], expand=True, vertical_alignment=ft.CrossAxisAlignment.STRETCH)
        return ft.Row([left, ft.VerticalDivider(width=1), right], expand=True,
                      vertical_alignment=ft.CrossAxisAlignment.STRETCH)

    MAX_LONG = MAX_MESSAGE_PARTS * (MAX_TEXT - 4)  # up to five messages, each with its " 2/5"

    def _count(self, _e=None) -> None:
        """Characters used of one APRS message; longer text goes as several, the count says how many."""
        text = self.text.value or ""
        if len(text) > self.MAX_LONG:
            self.text.value = text = text[:self.MAX_LONG]
        n = len(message_parts(text))
        if n <= 1:
            self.count.value = f"{len(text)}/{MAX_TEXT}"
            self.count.color = ft.Colors.ON_SURFACE_VARIANT
        else:  # several messages, numbered 1/n … n/n
            self.count.value = self.t("msg_parts", n=n, chars=len(text))
            self.count.color = ft.Colors.PRIMARY
        self.count.weight = ft.FontWeight.BOLD if n > 1 else None
        self.app.update_shown()

    # ─── data ─────────────────────────────────────────────────────────────

    def _party(self, m: dict) -> str:
        return self.engine.party(m)  # the other station, or the message group (CQ, QST…)

    def _grouped(self) -> dict[str, list[dict]]:
        groups: dict[str, list[dict]] = {}
        for m in self.engine.messages:
            groups.setdefault(self._party(m), []).append(m)
        return dict(sorted(groups.items(), key=lambda kv: -kv[1][-1]["time"]))

    # ─── unread conversations (kept in a file: a restart or an update keeps them unread) ───

    def _unread_file(self):
        return self.app.folder / "unread.json"

    def _load_unread(self) -> dict[str, int]:
        try:
            data = json.loads(self._unread_file().read_text(encoding="utf-8"))
        except (OSError, ValueError, AttributeError):
            return {}
        if isinstance(data, list):  # the first form: only the callsigns
            return {str(c).upper(): 1 for c in data}
        if isinstance(data, dict):
            return {str(c).upper(): max(1, int(n)) for c, n in data.items() if isinstance(n, int)}
        return {}

    @property
    def unread_total(self) -> int:
        """All unread messages together."""
        return sum(self.unread.values())

    def _save_unread(self) -> None:
        with contextlib.suppress(Exception):
            self.app.unread_changed()  # the phone's notification goes when all is read
        try:
            path = self._unread_file()
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(dict(sorted(self.unread.items()))), encoding="utf-8")
            tmp.replace(path)
        except (OSError, AttributeError):
            pass

    def _set_unread(self, call: str, unread: bool) -> None:
        """One more unread message from the station, or its conversation read."""
        if unread:
            self.unread[call] = self.unread.get(call, 0) + 1
        elif self.unread.pop(call, None) is None:
            return
        self._save_unread()

    def _mark_all_read(self, _e=None) -> None:
        if self.unread:
            self.unread.clear()
            self._save_unread()
        self._signature = None
        self.refresh()
        self.app.update_shown()

    # ─── message history from aprs.fi ─────────────────────────────────────

    def _aprsfi_credit(self) -> ft.Control:
        """aprs.fi asks to be named, with a link, where its data is shown."""
        self.aprsfi_credit = ft.TextButton(self.t("aprsfi_credit"), url=aprsfi.SITE, visible=self.engine.aprsfi_on)
        # the last automatic fetch failed: said quietly here (aprs.fi asks that errors reach the user too)
        self.aprsfi_problem = ft.Text(size=11, color=ft.Colors.ERROR, visible=False)
        self._aprsfi_problem()
        return ft.Column([self.aprsfi_credit, self.aprsfi_problem], spacing=0, tight=True)

    def _aprsfi_problem(self) -> None:
        error = self.engine.aprsfi_error if self.engine.aprsfi_on else ""
        self.aprsfi_problem.value = self.t("aprsfi_error", error=error) if error else ""
        self.aprsfi_problem.visible = bool(error)

    async def _aprsfi_sync(self, _e=None) -> None:
        if not self.engine.aprsfi_on:
            self.app.toast(self.t("aprsfi_no_key"), error=True)
            return
        try:
            n = await self.engine.sync_aprsfi(self.selected or "")
        except aprsfi.AprsFiError as err:
            self.app.toast(self.t("aprsfi_error", error=str(err)), error=True)
            return
        self.app.toast(self.t("aprsfi_done", n=n))

    def shown(self) -> None:
        super().shown()
        self.engine.aprsfi_wanted()

    def resumed(self) -> None:
        if self.app.current_key == self.key:  # back on screen with the messages in front: what came meanwhile
            self.engine.aprsfi_wanted()

    # ─── events ───────────────────────────────────────────────────────────

    def on_event(self, kind, data) -> None:
        if kind == "aprsfi_state" and self.built:
            self._aprsfi_problem()
        if kind == "messages_synced":
            self._signature = None  # with a full history the number of messages stays the same
            if not data.get("first"):  # the first fetch is old history: not shouted about
                for m in data["new"]:
                    if m["direction"] == "in" and not self._reading(m["from"].upper()):
                        self._set_unread(m["from"].upper(), True)
        elif kind == "message":
            sender = (data.get("group") or data["from"]).upper()  # a group message counts in the group's conversation
            if not self._reading(sender):
                self._set_unread(sender, True)

    def _reading(self, call: str) -> bool:
        """The conversation is on screen and somebody looks (not in the background, not minimised)."""
        away = getattr(self.app, "_away", None)
        return self.app.current_key == self.key and self.selected == call and not (away and away())

    def open_conversation(self, call: str) -> None:
        self.selected = call.upper()
        self.to.visible = False
        self._set_unread(self.selected, False)
        self._signature = None
        self.refresh()
        self.app.update_shown()
        self.engine.aprsfi_wanted(self.selected)

    def refresh(self) -> None:
        if self.selected and self._reading(self.selected):
            self._set_unread(self.selected, False)
            self.app.message_read(self.selected)
        groups = self._grouped()
        self._group_names = {m["group"].upper() for m in self.engine.messages if m.get("group")}
        if self.to.visible:
            self._group_choice()
        else:
            self.group_row.visible = False
        self.text.hint_text = (self.t("msg_to_group_hint", group=self.selected) if self._is_group(self.selected)
                               else self.t("text"))
        self._svc_show()
        if getattr(self.engine, "_loaded", False) and self.unread.keys() - groups.keys():  # conversations gone
            self.unread = {c: n for c, n in self.unread.items() if c in groups}
            self._save_unread()
        states = tuple((self.engine.message_state(m.get("msg_no")), bool(m.get("failed")))
                       for m in self.engine.messages if m["direction"] == "out")
        signature = (len(self.engine.messages), self.selected, states, tuple(sorted(self.unread.items())), self.only_unread, self._needle(),
                     self.engine.aprsis is not None, self.engine.config.beacon_is,
                     tuple(sorted(self.engine.tactical_names.items())))
        if signature == self._signature:
            return
        self._signature = signature
        self.aprsfi_credit.visible = self.engine.aprsfi_on
        self._aprsfi_problem()
        self.via_picker.sync()  # not chosen yet: follows the APRS-IS switch in Settings
        self._show_filter(groups)
        shown = {c: m for c, m in groups.items() if c in self.unread} if self.only_unread else groups
        needle, hits = self._needle(), {}
        if needle:  # only conversations whose callsign or some message has the text; that message shown
            for call, msgs in shown.items():
                hit = next((m for m in reversed(msgs) if needle in self._fold(m["text"])), None)
                if hit or needle in self._fold(call) or needle in self._fold(
                        self.engine.tactical_names.get(call, "")):  # or the station's tactical callsign
                    hits[call] = hit
            shown = {c: m for c, m in shown.items() if c in hits}
        self.conversations.controls = [self._conversation_tile(call, msgs, hits.get(call))
                                       for call, msgs in shown.items()]
        if groups and not shown:
            empty = "no_found" if needle else "no_unread"
            self.conversations.controls = [ft.Text(self.t(empty), color=ft.Colors.ON_SURFACE_VARIANT)]
        if not groups:
            self.conversations.controls = [ft.Text(self.t("no_messages"), color=ft.Colors.ON_SURFACE_VARIANT)]
        self._where()
        self._wl_show()
        waiting = self.engine.pending_count(self.selected) if self.selected else 0
        self.cancel_pending.visible = waiting > 0
        self.cancel_pending.content = self.t("msg_cancel_pending", n=waiting)
        if self.selected:
            self.title.value = tactical.both(self.selected, self.engine.tactical_names)  # "MEDIC1 · N0CALL-9"
            self.thread.controls = with_days(self.t, groups.get(self.selected, []), self._bubble)
        elif self.to.visible:
            self.title.value = self.t("new_message")
            self.thread.controls = []
        else:
            self.title.value = self.t("pick_conversation")
            self.thread.controls = []
        self._sides()

    def _sides(self) -> None:
        if not self.app.compact:
            return
        open_ = bool(self.selected or self.to.visible)
        self.left.visible, self.right.visible, self.back.visible = not open_, open_, open_
        self.app._update_back()  # the back gesture closes the conversation first

    def can_back(self) -> bool:
        return self.app.compact and bool(self.selected or self.to.visible)

    def go_back(self) -> None:
        self._back(None)

    def _back(self, _e) -> None:
        self.selected = None
        self.to.visible = False
        self._signature = None
        self.refresh()
        self.app.update_shown()

    # ─── the filter: all conversations, or only the unread ones; each with its count of conversations ───

    only_unread = False

    def _filter_row(self) -> ft.Control:
        self.filter_pills = {
            False: self._pill(self.t("filter_all_msgs"), lambda _e: self._set_only_unread(False)),
            True: self._pill(self.t("filter_unread"), lambda _e: self._set_only_unread(True)),
        }
        # full text: callsigns and message texts, without regard to case and accents
        self.search = ft.TextField(hint_text=self.t("msg_search"), prefix_icon=ft.Icons.SEARCH, dense=True,
                                   expand=True, height=36, content_padding=ft.Padding.symmetric(horizontal=8),
                                   text_size=13, on_change=lambda _e: self._search_changed())
        return ft.Row([self.filter_pills[False][0], self.filter_pills[True][0], self.search], spacing=8,
                      vertical_alignment=ft.CrossAxisAlignment.CENTER)

    @staticmethod
    def _fold(text: str) -> str:
        """For searching: lower case, no accents (žluť = zlut)."""
        return "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c))

    def _needle(self) -> str:
        return self._fold((getattr(self, "search", None) and self.search.value or "").strip())

    def _search_changed(self) -> None:
        self._signature = None
        self.refresh()
        self.app.update_shown()

    @staticmethod
    def _pill(text: str, on_click) -> tuple[ft.Container, ft.Text, ft.Container]:
        label = ft.Text(text, size=13, weight=ft.FontWeight.W_500)
        count = ft.Text("0", size=11, weight=ft.FontWeight.BOLD)
        circle = ft.Container(count, border_radius=10, padding=ft.Padding.symmetric(horizontal=6, vertical=1),
                              alignment=ft.Alignment.CENTER)
        pill = ft.Container(ft.Row([label, circle], spacing=6, tight=True), on_click=on_click, border_radius=theme.RADIUS,
                            padding=ft.Padding.only(left=14, right=8, top=6, bottom=6), ink=True)
        return pill, count, circle

    def _show_filter(self, groups: dict | None = None) -> None:
        """The pills count the lines of the list: all conversations, and those with unread messages."""
        groups = self._grouped() if groups is None else groups
        counts = {False: len(groups), True: sum(1 for c in self.unread if c in groups)}
        for which, (pill, count, circle) in self.filter_pills.items():
            on = which == self.only_unread
            count.value = str(counts[which]) if counts[which] < 1000 else "999+"
            pill.bgcolor = ft.Colors.with_opacity(0.18, ft.Colors.PRIMARY) if on else None
            pill.border = ft.Border.all(1, ft.Colors.PRIMARY if on else ft.Colors.OUTLINE_VARIANT)
            red = which and counts[which]  # unread messages: the count in red, as on the circles below
            lit = on and counts[which]  # 0 stays quiet even on the chosen pill: nothing to look at there
            circle.bgcolor = (ft.Colors.RED if red else ft.Colors.PRIMARY if lit
                              else ft.Colors.SURFACE_CONTAINER_HIGHEST)
            count.color = ft.Colors.WHITE if red else ft.Colors.ON_PRIMARY if lit else ft.Colors.ON_SURFACE_VARIANT

    def _set_only_unread(self, value: bool) -> None:
        self.only_unread = value
        self._signature = None
        self.refresh()
        self.app.update_shown()

    def _conversation_tile(self, call: str, msgs: list[dict], hit: dict | None = None) -> ft.Control:
        last = hit or msgs[-1]  # when searching: the message with the text found
        unread = self.unread.get(call, 0)
        letter = avatar_letter(call)
        group = self._is_group(call)
        tacs = self.engine.tactical_names
        said = (f"{tactical.label(last['from'], tacs)}: {last['text']}" if group and last["direction"] == "in"
                else last["text"])
        return ft.ListTile(
            # a coloured circle with the letter (a group: the group icon); unread: a red count on it, bold text
            leading=ft.CircleAvatar(
                content=(ft.Icon(ft.Icons.GROUPS, color=ft.Colors.WHITE, size=22) if group else
                         ft.Text(letter, size=18, weight=ft.FontWeight.BOLD, color=ft.Colors.WHITE)),
                bgcolor=ft.Colors.TEAL_700 if group else avatar_color(letter), radius=20,
                badge=ft.Badge(label=str(unread) if unread < 100 else "99+", bgcolor=ft.Colors.RED,
                               text_color=ft.Colors.WHITE) if unread else None),
            title=ft.Text(tactical.both(call, tacs), weight=ft.FontWeight.BOLD if unread else None, no_wrap=True,
                          overflow=ft.TextOverflow.ELLIPSIS),
            subtitle=ft.Text(said, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS,
                             weight=ft.FontWeight.W_600 if unread else None,
                             color=None if unread else ft.Colors.ON_SURFACE_VARIANT),
            trailing=ft.Row([
                *([ft.Icon(ft.Icons.ERROR_OUTLINE, size=16, color=ft.Colors.ERROR, tooltip=self.t("msg_not_acked"))]
                  if any(self.engine.message_failed(m) for m in msgs) else []),
                ft.Text(clock(last["time"]), size=11, color=ft.Colors.ON_SURFACE_VARIANT),
                ft.PopupMenuButton(icon=ft.Icons.MORE_VERT, tooltip=self.t("more"), items=[
                    ft.PopupMenuItem(self.t("conv_delete"), icon=ft.Icons.DELETE_OUTLINE,
                                     on_click=lambda _e, c=call: self._ask_delete(c))]),
            ], tight=True, spacing=0, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            selected=call == self.selected,
            content_padding=ft.Padding.only(left=12, right=0),  # the ⋮ at the right end of the line
            on_click=lambda _e, c=call: self.open_conversation(c),
        )

    def _ask_delete(self, call: str) -> None:
        def yes(_e) -> None:
            self.app.pop_dialog()
            self.engine.delete_conversation(call)
            self._set_unread(call, False)
            if self.selected == call:
                self.selected = None
            self._signature = None
            self.refresh()
            self.app.update_shown()

        self.app.show_dialog(ft.AlertDialog(
            title=ft.Text(self.t("conv_delete_title", call=call)),
            content=ft.Text(self.t("conv_delete_ask")),
            actions=[ft.TextButton(self.t("cancel"), on_click=lambda _e: self.app.pop_dialog()),
                     ft.FilledButton(self.t("conv_delete"), icon=ft.Icons.DELETE_OUTLINE, on_click=yes)],
        ))

    def _station(self) -> dict | None:
        heard = self.engine.station.heard
        entry = heard.get(self.selected) if self.selected else None
        return entry if entry and entry.get("latitude") is not None else None

    def _where(self) -> None:
        """The station's distance and direction from us now, and how old its position is; for a message group,
        that it is one and a reply goes to the whole group."""
        if self._is_group(self.selected):
            self.on_map.visible = False
            self.where.visible = True
            self.where.value = self.t("msg_group_where", group=self.selected)
            return
        entry = self._station()
        here = self.engine.my_position()
        self.on_map.visible = entry is not None
        self.where.visible = bool(entry and here)
        if entry and here:
            km = distance_km(*here, entry["latitude"], entry["longitude"])
            dist = distance_short(km)
            self.where.value = self.t("msg_where", d=dist, dir=bearing(*here, entry["latitude"], entry["longitude"]),
                                      age=self.t.age(time.time() - entry["last_heard"]))

    async def _show_on_map(self, _e) -> None:
        entry = self._station()
        if entry:
            self.app.select("map")
            await self.app.view("map").show_here(entry["latitude"], entry["longitude"])

    def _bubble(self, m: dict) -> ft.Control:
        out = m["direction"] == "out"
        meta: list[ft.Control] = [ft.Text(stamp(m["time"]), size=11, color=ft.Colors.ON_SURFACE_VARIANT)]
        if m.get("km") is not None:  # how far the sender was when the message came
            km = m["km"]
            dirs = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
            dist = distance_short(km)
            meta.append(ft.Text(f"📍 {dist} {dirs[round(m.get('bearing', 0) / 45) % 8]}", size=11,
                                color=ft.Colors.ON_SURFACE_VARIANT, tooltip=self.t("msg_distance_then")))
        if m.get("via"):
            meta.append(ft.Text(self.t(f"via_{m['via']}") if m["via"] in ("radio", "internet", "both") else m["via"],
                                size=11, color=ft.Colors.ON_SURFACE_VARIANT))
        failed = self.engine.message_failed(m)
        if out:
            info = self.engine.message_info(m.get("msg_no"))
            state = info["shown"] if info else self.engine.message_state(m.get("msg_no"))
            if state is None and failed:  # saved as failed before a restart
                state = "failed"
            if state in STATE_ICONS:
                icon, color = STATE_ICONS[state]
                tip = self.t(f"state_{state}")
                if info and info.get("digipeated_by"):
                    tip += " · " + self.t("state_digi_by", digi=info["digipeated_by"])
                if info and info.get("tries", 0) > 1:
                    tip += " · " + self.t("state_tries", n=info["tries"])
                meta.append(ft.Icon(icon, size=14, color=color, tooltip=tip))
        for p in find_positions(m["text"])[:1]:  # a position in the text: see it on the map
            who = m["from"] if not out else m["to"]
            meta.append(ft.IconButton(ft.Icons.MAP_OUTLINED, icon_size=16, tooltip=self.t("pos_on_map"),
                                      style=ft.ButtonStyle(padding=0), width=24, height=24,
                                      on_click=lambda _e, p=p, who=who: self.app.page.run_task(self.app.show_point, *p, who)))
        mentioned = self._mentioned(m)
        if mentioned:
            meta.append(mentioned)
        meta.append(self._message_menu(m, out))
        lines: list[ft.Control] = [message_text(self.app, m["text"]),
                                   ft.Row(meta, spacing=6, tight=True, vertical_alignment=ft.CrossAxisAlignment.CENTER)]
        if failed:  # never acknowledged: said in red, Re-TX right there (the same message number again)
            lines.append(ft.Row([
                ft.Icon(ft.Icons.ERROR_OUTLINE, size=14, color=ft.Colors.ERROR),
                ft.Text(self.t("msg_not_acked"), size=12, color=ft.Colors.ERROR, expand=True),
                ft.TextButton(self.t("msg_resend"), icon=ft.Icons.REPLAY,
                              style=ft.ButtonStyle(padding=ft.Padding.symmetric(horizontal=8)),
                              on_click=lambda _e: self.app.page.run_task(self._resend, m))],
                spacing=6, tight=True, vertical_alignment=ft.CrossAxisAlignment.CENTER))
        bubble = ft.Container(
            ft.Column([*([self._sender(m)] if m.get("group") and not out else []), *lines],  # a group: who wrote it
                      spacing=2, tight=True),
            padding=ft.Padding.symmetric(horizontal=12, vertical=8),
            border_radius=12,
            border=ft.Border.all(2, ft.Colors.ERROR) if failed else None,
            bgcolor=ft.Colors.PRIMARY_CONTAINER if out else ft.Colors.SURFACE_CONTAINER_HIGH,
            # as wide as the text, at most the row: a long message wraps instead of running off the screen
            expand=True, expand_loose=True,
        )
        gap = ft.Container(width=40)  # the other side stays a little free, like in any messenger
        return ft.Row([gap, bubble] if out else [bubble, gap],
                      alignment=ft.MainAxisAlignment.END if out else ft.MainAxisAlignment.START)

    def _sender(self, m: dict) -> ft.Control:
        """Who wrote a group message: a tap opens its station panel (as from the list of stations)."""
        return ft.TextButton(
            m["from"], icon=ft.Icons.PERSON_PIN_CIRCLE_OUTLINED, tooltip=self.t("msg_group_from", group=m["group"]),
            style=ft.ButtonStyle(padding=ft.Padding.symmetric(horizontal=4), visual_density=ft.VisualDensity.COMPACT,
                                 text_style=ft.TextStyle(size=12, weight=ft.FontWeight.BOLD)),
            on_click=lambda _e, c=m["from"]: self._open_station(c))

    def _open_station(self, call: str) -> None:
        if self.engine.station.heard.get(call):
            self.app.show_station(call)
        else:  # only its message came (over the internet, say): nothing to show yet
            self.app.toast(self.t("msg_station_unknown", call=call))

    def _mentioned(self, m: dict) -> ft.Control | None:
        """Stations the text speaks about (OK2DE-6 in a WXNOW answer, "say hi to OK1ABC"), those heard with a
        position: a small button with a menu, each with how far and which way from us; a tap shows it on the map."""
        heard = self.engine.station.heard
        me = (self.engine.config.callsign or "").upper().split("-")[0]
        skip = {m.get("from", "").upper(), m.get("to", "").upper()}
        here = self.engine.my_position()
        items = []
        for said in find_callsigns(m["text"]):
            if said in skip or said.split("-")[0] == me:
                continue
            call = resolve_callsign(said, heard)
            if not call or any(i.data == call for i in items):
                continue
            entry = heard[call]
            lat, lon = entry["latitude"], entry["longitude"]
            label = call
            if here:
                label += f" · {distance_short(distance_km(*here, lat, lon))} {bearing(*here, lat, lon)}"
            items.append(ft.PopupMenuItem(label, icon=ft.Icons.MAP_OUTLINED, data=call,
                                          on_click=lambda _e, lat=lat, lon=lon, call=call:
                                          self.app.page.run_task(self.app.show_point, lat, lon, call)))
        if not items:
            return None
        return ft.PopupMenuButton(
            content=ft.Icon(ft.Icons.PERSON_PIN_CIRCLE_OUTLINED, size=16, color=ft.Colors.PRIMARY),
            tooltip=self.t("msg_mentioned"), items=items, padding=0, width=24, height=24)

    def _message_menu(self, m: dict, out: bool) -> ft.Control:
        """A message's own actions: re-TX (ours), edit (its text into the message being written), cancel sending
        (ours, while it is still repeated)."""
        items = []
        if out:
            items.append(ft.PopupMenuItem(self.t("msg_resend"), icon=ft.Icons.REPLAY,
                                          on_click=lambda _e: self.app.page.run_task(self._resend, m)))
        items.append(ft.PopupMenuItem(self.t("msg_edit"), icon=ft.Icons.EDIT_NOTE, on_click=lambda _e: self._edit(m)))
        info = self.engine.message_info(m.get("msg_no")) if out else None
        if info and info["state"] == "pending":
            items.append(ft.PopupMenuItem(self.t("msg_cancel_one"), icon=ft.Icons.CANCEL_SCHEDULE_SEND,
                                          on_click=lambda _e: self._cancel_one(m)))
        return ft.PopupMenuButton(
            content=ft.Icon(ft.Icons.MORE_HORIZ, size=16, color=ft.Colors.ON_SURFACE_VARIANT),
            tooltip=self.t("msg_actions"), items=items, padding=0, width=24, height=24)

    async def _resend(self, m: dict) -> None:
        """Re-TX: the same text again, as a new message (the old one stops repeating)."""
        if await self.app.guard(self.engine.resend_message(m)):
            self.app.toast(self.t("msg_resent", call=m["to"]))
        self._signature = None
        self.refresh()
        self.app.update_shown()

    def _edit(self, m: dict) -> None:
        """A new message with this one's text, to change and send (to the conversation open)."""
        self.text.value = m["text"]
        self._count()
        self.app.update_shown()
        self.app.page.run_task(self.text.focus)

    def _cancel_one(self, m: dict) -> None:
        if self.engine.cancel_message(m.get("msg_no")):
            self.app.toast(self.t("msg_cancelled_one", call=m["to"]))
        self._signature = None
        self.refresh()
        self.app.update_shown()

    def _cancel_pending(self) -> None:
        """Cancel pending: all our messages to this station stop repeating."""
        if not self.selected:
            return
        n = self.engine.cancel_pending(self.selected)
        self.app.toast(self.t("msg_cancelled_n", n=n, call=self.selected))
        self._signature = None
        self.refresh()
        self.app.update_shown()

    # ─── actions ──────────────────────────────────────────────────────────

    def _insert_position(self, text: str) -> None:
        self.insert_text(text)
        self.app.update_shown()

    def insert_text(self, text: str) -> None:
        """Put a text (a position) into the message being written; a new message when no conversation is open."""
        if not self.selected and not self.to.visible:
            self.to.visible = True
            self.to.value = ""
            self._signature = None
            self.refresh()
        old = (self.text.value or "").rstrip()
        self.text.value = f"{old} {text}".strip()
        self._count()

    def _via_value(self) -> str:
        return self.via_picker.value()

    async def _new(self, _e) -> None:
        # Show the empty form at once (only what changes on screen), then put the cursor in "to"; the list of
        # conversations is rebuilt by the next refresh, unseen. Before, the whole list was rebuilt first and
        # the screen changed only after the keyboard came up: a tap looked missed.
        self.selected = None
        self.to.visible = True
        self.to.value = ""
        self.title.value = self.t("new_message")
        self.thread.controls = []
        self.where.visible = self.on_map.visible = False
        self._group_choice()
        self.text.hint_text = self.t("text")
        self._sides()
        self.app.update_shown()
        await self.to.focus()

    def _group_choice(self) -> None:
        """Under "to" of a new message: the message groups monitored, one tap each."""
        groups = self.engine.config.groups()
        self.group_row.controls = [
            ft.Text(self.t("msg_to_group"), size=12, color=ft.Colors.ON_SURFACE_VARIANT),
            *[ft.OutlinedButton(g, icon=ft.Icons.GROUPS_OUTLINED, tooltip=self.t("msg_group_title", group=g),
                                on_click=lambda _e, g=g: self.open_conversation(g)) for g in groups]]
        self.group_row.visible = self.to.visible and bool(groups)

    def _is_group(self, call: str | None) -> bool:
        """A message group's conversation (one monitored now, or one with group messages kept)."""
        return bool(call) and (call in self._group_names or self.engine.is_group(call))

    # ─── self-spotting an activation (SOTA, POTA, WWFF, SIOTA) ─────────────

    def _spot(self, _e=None) -> None:
        """A dialog for a self-spot; it goes as an APRS message to the gateway, whose answer then shows in
        that conversation."""
        t = self.t
        try:
            last = json.loads(self.engine.config.spot_last or "{}")
        except ValueError:
            last = {}
        program = ft.Dropdown(label=t("spot_program"), value=last.get("program", "SOTA"), dense=True, width=130,
                              options=[ft.DropdownOption(key=p, text=t("spot_lighthouse") if p == "LH" else p)
                                       for p in PROGRAMS])
        gateway = ft.Dropdown(label=t("spot_gateway"), dense=True, width=180)
        ref = ft.TextField(label=t("spot_ref"), value=last.get("reference", ""), dense=True, width=150,
                           capitalization=ft.TextCapitalization.CHARACTERS)
        freq = ft.TextField(label=t("spot_freq"), value=last.get("frequency", ""), dense=True, width=170,
                            keyboard_type=ft.KeyboardType.NUMBER)
        mode = ft.Dropdown(label=t("spot_mode"), dense=True, width=120)
        comment = ft.TextField(label=t("spot_comment"), value="", dense=True)
        test = ft.Checkbox(label=t("spot_test"), value=False)
        hint = ft.Text(size=12, color=ft.Colors.ON_SURFACE_VARIANT)
        error = ft.Text(size=12, color=ft.Colors.ERROR, visible=False)
        preview = ft.Text(size=12, font_family="monospace", selectable=True)

        def current() -> Spot:
            return Spot(program.value or "SOTA", ref.value or "", freq.value or "", mode.value or "",
                        comment.value or "", gateway.value or "", bool(test.value))

        def update_preview() -> None:
            try:
                to, text = build_spot(current(), str(self.engine.me))
                preview.value, error.visible = f"→ {to}: {text}", False
            except SpotError as err:
                preview.value = ""
                error.value, error.visible = t(err.code, example=err.example), bool(ref.value or freq.value)

        def program_changed(_e=None, keep_gateway: str = "") -> None:
            p = program.value or "SOTA"
            choices = gateways_for(p)
            gateway.options = [ft.DropdownOption(key=g, text=GATEWAY_NAMES[g]) for g in choices]
            gateway.value = keep_gateway if keep_gateway in choices else default_gateway(p)
            gateway_changed(keep_mode=mode.value or last.get("mode", "SSB"))

        def gateway_changed(_e=None, keep_mode: str = "") -> None:
            g = gateway.value or "APRS2SOTA"
            mode.options = [ft.DropdownOption(key=m, text=m) for m in MODES[g]]
            wanted = keep_mode or mode.value
            mode.value = wanted if wanted in MODES[g] else "SSB"
            hint.value = t({"APRS2SOTA": "spot_hint_aprs2sota", CAMILLA: "spot_hint_camilla"}.get(g, "spot_hint_apspot"))
            update_preview()
            if _e is not None:
                self.app.update_shown()

        program.on_select = lambda e: (program_changed(), self.app.update_shown())
        gateway.on_select = gateway_changed
        mode.on_select = lambda _e: (update_preview(), self.app.update_shown())
        for field in (ref, freq, comment):
            field.on_change = lambda _e: (update_preview(), self.app.update_shown())
        test.on_change = lambda _e: (update_preview(), self.app.update_shown())
        program_changed(keep_gateway=last.get("gateway", ""))

        async def send(_e) -> None:
            spot = current()
            try:
                to, text = build_spot(spot, str(self.engine.me))
            except SpotError as err:
                error.value, error.visible = t(err.code, example=err.example), True
                self.app.update_shown()
                return
            # by radio over APRS (an iGate in range takes it to the gateway); internet too only when chosen
            via = self._via_value()
            if not await self.app.guard(self.engine.send_aprs_message(to, text, via)):
                return
            self.engine.config.spot_last = json.dumps({
                "program": spot.program, "reference": ref.value or "", "frequency": freq.value or "",
                "mode": mode.value or "", "gateway": gateway.value or ""})
            self.app.save_config_soon()
            self.app.pop_dialog()
            self.open_conversation(to)

        self.app.show_dialog(ft.AlertDialog(
            title=ft.Text(t("spot_title")),
            content=ft.Container(ft.Column([
                ft.Row([program, gateway], wrap=True, spacing=8),
                ft.Row([ref, freq, mode], wrap=True, spacing=8),
                ft.Row([ft.Container(comment, expand=True),
                        template_menu(self.app, lambda text: (insert_text(self.app, comment, text), update_preview(),
                                                              self.app.update_shown()))],
                       vertical_alignment=ft.CrossAxisAlignment.CENTER),
                test, hint, preview, error,
            ], tight=True, spacing=10, horizontal_alignment=ft.CrossAxisAlignment.STRETCH), width=480),
            scrollable=True,
            actions=[ft.TextButton(t("cancel"), on_click=lambda _e: self.app.pop_dialog()),
                     ft.FilledButton(t("spot_send"), icon=ft.Icons.SEND, on_click=send)],
        ))

    # ─── services that answer a message (FIND, REPEAT, WXNOW, UTC, satellites, e-mail) ─────

    def _services(self, _e=None) -> None:
        """The services in groups (folded: a phone shows them all at once); each with its line, its details under
        (i), and its commands. A plain command opens the conversation with it in the message field, ready to send;
        one with arguments (a place, a day, a callsign…) opens a small form first."""
        t = self.t

        def use(call: str):
            async def put(text: str) -> None:
                self.compose_to(call)
                await self._put_command(text)
            return put

        def row(svc: Service) -> ft.Control:
            details = ft.Text(t(svc.key), size=12, color=ft.Colors.ON_SURFACE_VARIANT, visible=False, selectable=True)

            def toggle(_e) -> None:
                details.visible = not details.visible
                self.app.update_shown()

            return ft.Column([
                ft.Row([ft.Text(svc.call, weight=ft.FontWeight.BOLD, font_family="monospace", selectable=True),
                        ft.Text(t(svc.key + "_s"), size=12, color=ft.Colors.ON_SURFACE_VARIANT, expand=True),
                        ft.IconButton(ft.Icons.INFO_OUTLINE, icon_size=18, tooltip=t("svc_details"), on_click=toggle,
                                      style=ft.ButtonStyle(padding=ft.Padding.all(4)))],
                       spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                details,
                ft.Row(self._command_buttons(svc, use(svc.call), close=True), wrap=True, spacing=6, run_spacing=4),
            ], tight=True, spacing=2)

        sections: list[ft.Control] = []
        for group, members in services_mod.grouped():
            controls: list[ft.Control] = [row(s) for s in members]
            if group == "groups":  # the nets of aprsnets.com: a screen of their own, first among the groups
                controls.insert(0, ft.FilledTonalButton(
                    t("nets_open"), icon=ft.Icons.GROUPS,
                    on_click=lambda _e: (self.app.pop_dialog(), self.app.page.run_task(self._nets))))
            sections.append(ft.ExpansionTile(
                title=ft.Text(t(f"svc_g_{group}"), weight=ft.FontWeight.BOLD),
                subtitle=ft.Text(" · ".join(s.call for s in members), size=12, font_family="monospace",
                                 color=ft.Colors.ON_SURFACE_VARIANT),
                controls=[ft.Column(controls, tight=True, spacing=12)],
                controls_padding=ft.Padding.only(left=12, right=4, bottom=10),
                tile_padding=ft.Padding.symmetric(horizontal=4), dense=True,
                expanded_cross_axis_alignment=ft.CrossAxisAlignment.STRETCH))
        self.app.show_dialog(ft.AlertDialog(
            title=ft.Text(t("services_title")),
            content=ft.Container(ft.Column([ft.Text(t("services_hint"), size=12), *sections], tight=True, spacing=4),
                                 width=480),
            scrollable=True,
            actions=[ft.TextButton(t("close"), on_click=lambda _e: self.app.pop_dialog())],
        ))

    def _command_label(self, command: Command) -> str:
        """A command's button: its label (translated when a key), its word, or its first argument's name; "…" when
        it has arguments to fill in."""
        if command.label:
            label = self.t(command.label) if command.label.startswith("svc_") else command.label
        elif command.text.strip():
            label = command.text.strip()
        else:
            label = self.t(f"svc_p_{command.slots[0].name}")
        return label + "…" if command.slots else label

    def _command_buttons(self, svc: Service, put, close: bool = False) -> list[ft.Control]:
        """A service's commands as buttons, and for FIND and WHOIS the stations messaged lately. put(text) is awaited
        with the message to put in the field; close: the Services dialog is closed first."""
        style = ft.ButtonStyle(padding=ft.Padding.symmetric(horizontal=10))
        commands = list(svc.commands)
        if svc.recent:
            commands += [Command(call) for call in services_mod.recent_partners(self._partners())]

        def handler(command: Command):
            async def go(_e) -> None:
                if close:
                    self.app.pop_dialog()
                if command.slots:
                    self._command_form(svc, command, put)
                else:
                    await put(command.build())
            return go

        return [ft.OutlinedButton(self._command_label(command), on_click=handler(command), style=style,
                                  tooltip=command.build() if command.label and not command.slots else None)
                for command in commands]

    def _command_form(self, svc: Service, command: Command, put) -> None:
        """A command's arguments: a list of the words the service knows, or a field to type; the message as it will
        go below, with its length. Use puts it into the message field."""
        t = self.t
        values: dict[str, str] = {s.name: s.default for s in command.slots}
        preview = ft.Text(font_family="monospace", selectable=True)
        length = ft.Text(size=12)
        use_btn = ft.FilledButton(t("svc_use"), icon=ft.Icons.EDIT_NOTE)

        def changed(_e=None) -> None:
            text = command.build(values)
            preview.value = f"{svc.call}: {text}"
            length.value = f"{len(text)}/{services_mod.MAX_TEXT}"
            too_long = len(text) > services_mod.MAX_TEXT
            length.color = ft.Colors.ERROR if too_long else ft.Colors.ON_SURFACE_VARIANT
            use_btn.disabled = bool(command.missing(values)) or not text or too_long
            self.app.update_shown()

        def setter(name: str):
            def set_(e) -> None:
                values[name] = e.control.value or ""
                changed()
            return set_

        fields: list[ft.Control] = []
        first_text: ft.TextField | None = None
        for slot in command.slots:
            label = t(f"svc_p_{slot.name}") + ("" if slot.required else f" ({t('svc_optional')})")
            if slot.multi:  # several at once: a chip each
                def flip(name: str, word: str):
                    def go(e) -> None:
                        words = values.get(name, "").split()
                        words = [w for w in words if w != word] if word in words else [*words, word]
                        values[name] = " ".join(words)
                        e.control.selected = word in words
                        changed()
                    return go
                fields.append(ft.Column([ft.Text(label, size=12, color=ft.Colors.ON_SURFACE_VARIANT),
                                         ft.Row([ft.Chip(label=ft.Text(slot.prefix + w), on_select=flip(slot.name, w))
                                                 for w in slot.choices], wrap=True, spacing=4, run_spacing=4)],
                                        tight=True, spacing=4))
            elif slot.choices:
                options = ([] if slot.required else [ft.DropdownOption(key="", text="—")]) + \
                          [ft.DropdownOption(key=w, text=w) for w in slot.choices]
                fields.append(ft.Dropdown(label=label, options=options, value=slot.default or "", dense=True,
                                          width=FORM_WIDTH, on_select=setter(slot.name)))
            else:
                field = ft.TextField(label=label, hint_text=slot.hint, dense=True, on_change=setter(slot.name),
                                     capitalization=ft.TextCapitalization.CHARACTERS if slot.upper else None)
                first_text = first_text or field
                fields.append(field)
                if slot.name == "call":  # a callsign: the stations messaged lately, a tap each
                    calls = services_mod.recent_partners(self._partners())
                    if calls:
                        def pick(f: ft.TextField, name: str, call: str):
                            def go(_e) -> None:
                                f.value = values[name] = call
                                changed()
                            return go
                        fields.append(ft.Row([ft.TextButton(c, on_click=pick(field, slot.name, c)) for c in calls],
                                             wrap=True, spacing=2, run_spacing=0))

        async def use(_e) -> None:
            text = command.build(values)
            self.app.pop_dialog()
            await put(text)

        use_btn.on_click = use
        changed()
        self.app.show_dialog(ft.AlertDialog(
            title=ft.Text(f"{svc.call} · {self._command_label(command).rstrip('…')}"),
            content=ft.Container(ft.Column([*fields, ft.Divider(height=8), preview, length], tight=True, spacing=10,
                                           horizontal_alignment=ft.CrossAxisAlignment.STRETCH), width=FORM_WIDTH),
            scrollable=True,
            actions=[ft.TextButton(t("cancel"), on_click=lambda _e: self.app.pop_dialog()), use_btn],
        ))
        if first_text is not None:
            async def focus() -> None:
                await asyncio.sleep(0.3)
                with contextlib.suppress(Exception):
                    await first_text.focus()
            self.app.page.run_task(focus)

    def _partners(self) -> list[str]:
        """The stations messaged lately, newest first (not the message groups)."""
        return [call for call in self._grouped() if not self._is_group(call)]

    async def _put_command(self, text: str) -> None:
        """A service's command into the message field, ready to send."""
        self.text.value = text
        self._count()
        # a moment for the dialog to close and (on a phone) the conversation to come up: a field not on screen
        # yet never answers focus (Flet waits 10 s and fails); the command is in the field either way
        await asyncio.sleep(0.3)
        with contextlib.suppress(Exception):
            await self.text.focus()

    def _svc_show(self) -> None:
        """In a conversation with a service (not Winlink: it has its own bar), its commands as buttons above the
        message field, and its line as the field's hint."""
        party = self.selected or ((self.to.value or "") if self.to.visible else "")
        svc = services_mod.find(party)
        if svc is None or winlink.is_gateway(svc.call):
            self.svc_bar.visible = False
            return
        key = (svc.call, tuple(self._partners()[:8]) if svc.recent else ())
        if self.svc_bar.data != key:  # built again only for another service (or other stations messaged lately)
            self.svc_bar.data = key
            self.svc_bar.controls = self._command_buttons(svc, self._put_command)
        self.svc_bar.visible = True
        self.text.hint_text = self.t(svc.key + "_s")

    async def _nets(self) -> None:
        """The APRS nets of aprsnets.com: which are on now, how many checked in; check in with one message."""
        t = self.t
        body = ft.Column([ft.Row([ft.ProgressRing(width=18, height=18), ft.Text(t("nets_loading"))])], tight=True,
                         spacing=10, scroll=ft.ScrollMode.AUTO)
        self.app.show_dialog(ft.AlertDialog(
            title=ft.Text(t("nets_title")), content=ft.Container(body, width=520, height=460),
            actions=[ft.TextButton("aprsnets.com", icon=ft.Icons.OPEN_IN_NEW, url=nets_mod.URL),
                     ft.TextButton(t("close"), on_click=lambda _e: self.app.pop_dialog())]))
        agent = f"aprs-kiss/{VERSION} (+https://github.com/michalsiman/aprs-kiss-app)"
        try:
            items = await asyncio.to_thread(nets_mod.fetch, agent)
        except (OSError, ValueError) as err:
            body.controls = [ft.Text(t("nets_error", error=str(err)), color=ft.Colors.ERROR)]
            self.app.update_shown()
            return
        here = self.engine.my_position()
        place = position_to_locator(*here)[:6] if here else ""

        def checkin(net):
            async def go(_e) -> None:
                if not net.to:
                    try:
                        await asyncio.to_thread(nets_mod.fetch_checkin, net, agent)
                    except OSError as err:
                        self.app.toast(str(err), error=True)
                        return
                if not net.to:
                    self.app.toast(t("nets_no_checkin"), error=True)
                    return
                self.app.pop_dialog()
                self.compose_to(net.to)
                self.text.value = nets_mod.checkin_text(net, place)
                self._count()
                self.app.update_shown()
                await self.text.focus()
            return go

        rows: list[ft.Control] = []
        for net in items:
            tag = ft.Container(ft.Text(t("nets_on") if net.on else t("nets_later"), size=11,
                                       color=ft.Colors.WHITE if net.on else None),
                               bgcolor=ft.Colors.GREEN_700 if net.on else ft.Colors.SURFACE_CONTAINER_HIGHEST,
                               padding=ft.Padding.symmetric(horizontal=6, vertical=1), border_radius=6)
            info = [x for x in (t("nets_count", n=net.count) if net.count is not None else "", net.when) if x]
            rows.append(ft.Column([
                ft.Row([ft.Text(net.name, weight=ft.FontWeight.BOLD, expand=True), tag]),
                *([ft.Text(net.about, size=12)] if net.about else []),
                ft.Text(" · ".join(info), size=12, color=ft.Colors.ON_SURFACE_VARIANT),
                *([ft.Text(f"{net.to}: {net.text}", size=12, font_family="monospace", selectable=True)]
                  if net.to else []),
                ft.Row([ft.OutlinedButton(t("nets_checkin"), icon=ft.Icons.HOW_TO_REG, on_click=checkin(net)),
                        ft.TextButton(t("nets_page"), icon=ft.Icons.OPEN_IN_NEW, url=net.url)], wrap=True),
            ], tight=True, spacing=3))
        body.controls = [ft.Text(t("nets_hint"), size=12, color=ft.Colors.ON_SURFACE_VARIANT), *rows]
        self.app.update_shown()

    def compose_to(self, call: str) -> None:
        if any(self._party(m) == call.upper() for m in self.engine.messages):
            self.open_conversation(call)
            return
        self.selected = None
        self.to.visible = True
        self.to.value = call.upper()
        self._signature = None
        self.refresh()

    # ─── Winlink ─────

    def _wl_show(self) -> None:
        on = winlink.is_gateway(self.selected or "")
        self.wl_bar.visible = on
        if not on:
            return
        now = time.time()
        session = self.app.winlink_session
        if session.logged_in(now):
            self.wl_state.value = self.t("wl_logged", until=units.current.time_text(session.logged_until))
        elif session.waiting(now):
            self.wl_state.value = self.t("wl_waiting")
        else:
            self.wl_state.value = self.t("wl_not_logged")

    def _wl_login(self) -> None:
        self.app.winlink_login(self._via_value())
        self._wl_show()
        self.app.update_shown()

    async def _wl_command(self, command: str, at_once: bool) -> None:
        if at_once:
            await self.app.guard(self.engine.send_aprs_message(winlink.GATEWAY, command, self._via_value()))
            return
        self.text.value = command
        self._count()
        await self.text.focus()

    _sending = False  # a message is on its way

    async def _send(self, _e) -> None:
        to = (self.to.value if self.to.visible else self.selected or "").strip().upper()
        text = (self.text.value or "").strip()
        if not to or not text:
            return
        if self._sending:  # the last tap's message is still on its way: no second copy
            return
        via = self._via_value()
        sent = True
        # cleared at once, so the tap is seen to have worked (radio and internet take a moment); back if not sent
        self.text.value = ""
        self.count.value, self.count.color = f"0/{MAX_TEXT}", ft.Colors.ON_SURFACE_VARIANT
        self.app.update_shown()
        self._sending = True
        try:
            # one, or several numbered "1/3", "2/3", "3/3"; to Winlink each line a message, not numbered (e-mail lines)
            for part in (winlink.body_lines(text) if winlink.is_gateway(to) else message_parts(text)):
                if not await self.app.guard(self.engine.send_aprs_message(to, part, via,
                                                                          want_ack=not self._is_group(to))):
                    sent = False
                    break
        finally:
            self._sending = False
        if sent:
            self.open_conversation(to)
        else:
            self.text.value = text
            self._count()
        await self.text.focus()
