"""The top bar's TNC / IS / GPS lamps: a tap opens the state of all three links, each with a switch (it takes effect
at once and is saved; the other links run on) and a cog to its block in Settings.

Switched on before it is set up (no licence sentence for APRS-IS, no port for the TNC or the GPS): nothing is
started; its settings open instead, with the switch there on and the reason said, to be filled in and saved.
"""

from __future__ import annotations

import flet as ft
from aprs_kiss_core import profiles
from aprs_kiss_core.config import Config

KINDS = ("is", "gps", "tnc")
OK, WAIT, BAD, OFF = ft.Colors.GREEN, ft.Colors.ORANGE, ft.Colors.ERROR, ft.Colors.OUTLINE


def is_on(conf: Config, kind: str) -> bool:
    """Wanted (switched on), whether it works right now or not."""
    return (conf.tnc_enabled if kind == "tnc" else conf.aprsis_on if kind == "is"
            else conf.gps_source in profiles.GPS_TYPES)


def gps_kind(conf: Config, mobile: bool) -> str:
    """The GPS that comes on: the one used before; a phone has only its own."""
    return "phone" if mobile else conf.gps_type if conf.gps_type in ("usb", "gpsd") else "usb"


def missing(conf: Config, kind: str, mobile: bool) -> str | None:
    """What must be filled in before it can be switched on (the text's key), None when it can."""
    if kind == "is":
        return None if conf.licence_confirmed else "licence_required"
    if kind == "gps":
        if gps_kind(conf, mobile) != "usb":
            return None
        if not conf.gps_device:
            return "links_setup"
        return "gps_same_port" if conf.connection == "serial" and conf.gps_device == conf.device else None
    ready = conf.host if conf.connection == "tcp" else conf.device if conf.connection != "direwolf" else True
    return None if ready else "links_setup"


def switched(conf: Config, kind: str, on: bool, mobile: bool) -> Config:
    """A copy of the settings with one link switched. The GPS is the active profile's: off, the position typed in is
    used, and which GPS it was is kept (gps_type)."""
    data = conf.to_dict()
    if kind == "tnc":
        data["tnc_enabled"] = on
    elif kind == "is":
        data["aprsis_enabled"] = on
    else:
        data = profiles.set_active(data, gps_source=gps_kind(conf, mobile) if on else "manual")
        data["gps_off"] = not on
    return Config.from_dict(data).validate()


class LinksDialog:
    def __init__(self, app) -> None:
        self.app = app
        self.busy = False
        t = app.t
        names = {"is": "APRS-IS", "gps": "GPS", "tnc": "TNC"}
        icons = {"is": ft.Icons.PUBLIC, "gps": ft.Icons.SATELLITE_ALT, "tnc": ft.Icons.CABLE}
        engine = app.engine
        # an exclusive mode (BBS SERVER, TAK, the KISS server) runs without them
        shown = [k for k in KINDS if not (k == "is" and engine.exclusive_mode or k == "gps" and engine.bbs_mode)]
        self.icons, self.states, self.switches, rows = {}, {}, {}, []
        for kind in shown:
            self.icons[kind] = ft.Icon(icons[kind])
            self.states[kind] = ft.Text(size=12, color=ft.Colors.ON_SURFACE_VARIANT)
            self.switches[kind] = ft.Switch(tooltip=names[kind], on_change=lambda e, k=kind: app.page.run_task(
                self._switch, k, bool(e.control.value)))
            rows.append(ft.Row([
                self.icons[kind],
                ft.Column([ft.Text(names[kind], weight=ft.FontWeight.BOLD), self.states[kind]], spacing=0, tight=True,
                          expand=True),
                self.switches[kind],
                ft.IconButton(ft.Icons.SETTINGS, tooltip=f"{t('settings')} › {names[kind]}",
                              on_click=lambda _e, k=kind: app.page.run_task(self._settings, k)),
            ], spacing=10, vertical_alignment=ft.CrossAxisAlignment.CENTER))
        self.dialog = ft.AlertDialog(
            title=ft.Text(t("links_title")), content=ft.Column(rows, tight=True, width=380, spacing=10),
            actions=[ft.TextButton(t("close"), on_click=lambda _e: self.close())],
            on_dismiss=lambda _e: self._gone())
        self.refresh()

    def close(self) -> None:
        self.app.close_dialog(self.dialog)
        self._gone()

    def _gone(self) -> None:
        if self.app.links_dialog is self:
            self.app.links_dialog = None

    # ─── the state, live ─────

    def refresh(self) -> None:
        """With the top bar: the switches as saved, the states as they are now."""
        conf = self.app.engine.config
        for kind, switch in self.switches.items():
            switch.value, switch.disabled = is_on(conf, kind), self.busy
            self.states[kind].value, self.icons[kind].color = self.state(kind)

    def state(self, kind: str) -> tuple[str, str]:
        """(text, colour)"""
        app, t = self.app, self.app.t
        conf, st = app.engine.config, app.engine.status()
        on = is_on(conf, kind)
        if kind == "gps":
            if not on:  # what is used instead
                return t("links_gps_fixed" if conf.has_position else "links_gps_none"), OFF
            gps = st.get("gps") or {}
            source = t(f"gps_{conf.gps_source}").split(" (")[0]
            text = app.gps_text.value or ""
            if gps.get("fix"):
                return source if text == source else f"{source}: {text}", OK
            if gps.get("error"):
                return t.error(gps["error"]), BAD
            return f"{source}: {t('gps_nofix' if gps.get('connected') else 'tnc_connecting')}", WAIT
        if not on:
            return t("tnc_off_state" if kind == "tnc" else "tel_off"), OFF
        if kind == "tnc":
            if st["tnc_connected"]:
                return t("connected"), OK
            why = app._tnc_why(st)  # noqa: SLF001
        else:
            s = st.get("aprsis") or {}
            if s.get("verified"):
                return f"{t('verified')} ({s['server']})" if s.get("server") else t("verified"), OK
            if s.get("connected") and s.get("server"):  # its name comes with the login's answer: before, logging in
                return t("unverified"), WAIT
            why = t.error(s.get("error"))
        return (f"{t('tnc_connecting')} – {why}", BAD) if why else (t("tnc_connecting"), WAIT)

    # ─── the switches and the cogs ─────

    async def _switch(self, kind: str, on: bool) -> None:
        app = self.app
        conf = app.engine.config
        if self.busy:
            return
        if on and not conf.configured:  # no callsign: nothing works without it
            self.close()
            app.select("settings")
            app.toast(app.t("call_required"), error=True)
            await app.view("settings").require_call()
            return
        why = missing(conf, kind, app.mobile) if on else None
        if why:
            await self._settings(kind, turn_on=True)
            app.toast(app.t(why), error=True, seconds=8)
            return
        self.busy = True  # one at a time
        self.refresh()
        app.update_shown()
        try:
            await app.apply_config(switched(conf, kind, on, app.mobile), link=kind)
            if app.has_view("settings"):  # an open form: this switch as it is now, its other changes stay
                app.view("settings").show_link(kind, on)
        except ValueError as err:
            app.toast(f"{app.t('invalid')}: {err}", error=True, seconds=8)
        finally:
            self.busy = False
            app.refresh_now()

    async def _settings(self, kind: str, turn_on: bool = False) -> None:
        """Settings, at this link's block; turn_on: with its switch on in the form, to be completed and saved."""
        self.close()
        self.app.select("settings")
        if self.app.current_key == "settings":
            await self.app.view("settings").open_link(kind, turn_on)
