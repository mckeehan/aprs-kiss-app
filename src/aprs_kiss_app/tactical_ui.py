"""Tactical callsigns on screen (aprs_kiss_core/tactical.py): the line in a station's details, its editor, the list of
all of them (with the switch that lets others' assignments in) and the sending to TACTICAL – always the user's own
tap, after seeing the very text that goes."""

from __future__ import annotations

from typing import TYPE_CHECKING

import flet as ft

from aprs_kiss_core import tactical

from .views.base import ViaPicker

if TYPE_CHECKING:
    from .app import App


def details_row(app: App, call: str) -> ft.Control:
    """In a station's details: its tactical callsign (and who set it, when received) with Set / Change."""
    t = app.t
    item = app.engine.tacticals.get(call.upper())
    dim = ft.Colors.ON_SURFACE_VARIANT
    if item:
        text = ft.Text(spans=[ft.TextSpan(f"{t('tactical')}: "),
                              ft.TextSpan(item["tac"], ft.TextStyle(weight=ft.FontWeight.BOLD)),
                              *([ft.TextSpan(f" ({t('tactical_from', call=item['from'])})", ft.TextStyle(color=dim))]
                                if item.get("from") else [])],
                       expand=True, selectable=True)
    else:
        text = ft.Text(t("tactical_none"), color=dim, expand=True)
    return ft.Row([ft.Icon(ft.Icons.BADGE_OUTLINED, size=18, color=dim), text,
                   ft.TextButton(t("tactical_change") if item else t("tactical_set"),
                                 on_click=lambda _e: open_editor(app, call, after=lambda: reopen(app, call)))],
                  spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER)


def reopen(app: App, call: str) -> None:
    """The station's details shown again, with the new tactical."""
    app.pop_dialog()
    app.show_station(call)


def open_editor(app: App, call: str, after=None) -> None:
    """Set, change or clear one station's tactical callsign; it may also be sent to others (asked first).
    `after`: called once it changed (the list or the details shown again)."""
    t = app.t
    old = app.engine.tacticals.get(call.upper())
    field = ft.TextField(label=t("tactical"), value=old["tac"] if old else "", autofocus=True,
                         max_length=tactical.MAX_LEN, helper=t("tactical_hint"), helper_max_lines=4,
                         on_submit=lambda _e: save(None))
    send_too = ft.Checkbox(label=t("tactical_send_too"), value=False)
    way = app.engine.clear_sends(call)  # ours went to TACTICAL: Clear sends the clearing the same way
    notes = [ft.Text(t("tactical_clear_sends", way=t(f"via_{way}")), size=12, color=ft.Colors.ON_SURFACE_VARIANT)] \
        if way else []

    def done(tac: str) -> None:
        if not app.engine.set_tactical(call, tac):
            field.error = t("tactical_bad", chars=" ".join(sorted(tactical.FORBIDDEN)))
            app.page.update()
            return
        app.pop_dialog()
        tactical_changed(app)
        if after:
            after()
        if send_too.value:
            confirm_send(app, [(call.upper(), tac)])

    async def clear(_e) -> None:
        if not way:
            done("")
            return
        app.pop_dialog()
        sent = await app.guard(app.engine.clear_tactical(call))  # cleared here even when it could not go
        tactical_changed(app)
        if after:
            after()
        if sent:
            app.toast(t("tactical_sent", n=1))

    def save(_e) -> None:
        tac = tactical.clean(field.value)
        if tac is None:
            field.error = t("tactical_bad", chars=" ".join(sorted(tactical.FORBIDDEN)))
            app.page.update()
            return
        done(tac)

    app.show_dialog(ft.AlertDialog(
        title=ft.Text(call),
        content=ft.Column([field, send_too, *notes], tight=True, width=380, spacing=8),
        actions=[*([ft.TextButton(t("clear"), on_click=clear)] if old else []),
                 ft.TextButton(t("cancel"), on_click=lambda _e: app.pop_dialog()),
                 ft.FilledButton(t("save"), on_click=save)],
    ))


def confirm_send(app: App, pairs: list[tuple[str, str]]) -> None:
    """The messages to TACTICAL, as they will go, with the way (radio / internet) and Send: nothing goes
    before that tap."""
    t = app.t
    texts = tactical.message_texts(pairs)
    if not texts:
        return
    via = ViaPicker(app, "message_via", lambda: "both" if app.engine.config.beacon_is else "radio")
    lines = [ft.Text(f":{tactical.ADDRESSEE:<9}:{text}", font_family="monospace", size=12, selectable=True)
             for text in texts]

    async def send(_e) -> None:
        app.pop_dialog()
        if await app.guard(app.engine.send_tacticals(pairs, via=via.value())):
            app.toast(t("tactical_sent", n=len(texts)))

    app.show_dialog(ft.AlertDialog(
        title=ft.Text(t("tactical_send_title")),
        content=ft.Column([ft.Text(t("tactical_send_body"), size=13), *lines, via.control],
                          tight=True, width=440, spacing=6),
        actions=[ft.TextButton(t("cancel"), on_click=lambda _e: app.pop_dialog()),
                 ft.FilledButton(t("send"), icon=ft.Icons.SEND, on_click=send)],
    ))


def open_list(app: App) -> None:
    """All tactical callsigns: tap one to change it; send the ones set here; let others' in (or not)."""
    t = app.t
    dim = ft.Colors.ON_SURFACE_VARIANT
    column = ft.Column(tight=True, spacing=0, width=420)
    send_btn = ft.FilledButton(t("tactical_send"), icon=ft.Icons.SEND)

    def fill() -> None:
        tacs = app.engine.tacticals
        rows: list[ft.Control] = []
        for call, item in sorted(tacs.items(), key=lambda kv: kv[1]["tac"].upper()):
            rows.append(ft.ListTile(
                leading=ft.Icon(ft.Icons.BADGE if not item.get("from") else ft.Icons.BADGE_OUTLINED),
                title=ft.Text(item["tac"], weight=ft.FontWeight.BOLD),
                subtitle=ft.Text(call + (f" · {t('tactical_from', call=item['from'])}" if item.get("from") else ""),
                                 color=dim),
                dense=True,
                on_click=lambda _e, c=call: (app.pop_dialog(), open_editor(app, c, after=lambda: open_list(app)))))
        if not rows:
            rows.append(ft.Text(t("tactical_list_empty"), color=dim))
        receive = ft.Switch(label=t("tactical_receive"), value=app.engine.config.tactical_receive,
                            on_change=lambda e: set_receive(bool(e.control.value)))
        rows += [ft.Divider(), receive, ft.Text(t("tactical_receive_hint"), size=12, color=dim)]
        column.controls = rows
        column.scroll = ft.ScrollMode.AUTO if len(tacs) > 8 else None  # scrolled, the dialog takes the full height
        mine = [(c, i["tac"]) for c, i in sorted(tacs.items()) if not i.get("from")]
        send_btn.disabled = not mine
        send_btn.on_click = lambda _e: (app.pop_dialog(), confirm_send(app, mine))

    def set_receive(on: bool) -> None:
        app.engine.config.tactical_receive = on
        app.save_config_soon()

    fill()
    app.show_dialog(ft.AlertDialog(
        title=ft.Row([ft.Icon(ft.Icons.BADGE_OUTLINED), ft.Text(t("tactical_list"))], spacing=10),
        content=column,
        actions=[send_btn, ft.TextButton(t("close"), on_click=lambda _e: app.pop_dialog())],
    ))


def tactical_changed(app: App) -> None:
    """The screens that show tactical callsigns drawn again (the messages see the change by themselves)."""
    for key in ("map", "stations"):
        if app.has_view(key) and app.view(key).built:
            view = app.view(key)
            view.force()
            if key == "map":
                view.last_box.sync()
    app.update_shown()
