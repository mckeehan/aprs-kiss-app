"""KISS TNC SERVER: the screen while the network KISS server runs alone (Settings › TNC › Network KISS server:
"Only the KISS TNC server"). The app then does nothing of its own: this shows the server, the programs connected
and the frames that went through, and switches it back."""

from __future__ import annotations

import time

import flet as ft

from aprs_kiss_core import units
from aprs_kiss_core.ax25 import Frame
from aprs_kiss_core.config import Config
from aprs_kiss_core.engine import Engine

from .base import MONO, View

ROWS = 200
DIR_COLORS = {"in": ft.Colors.GREEN_400, "out": ft.Colors.RED_400, "drop": ft.Colors.ON_SURFACE_VARIANT}


def address_hint(port: int) -> str:
    from ..display import local_address  # noqa: PLC0415

    return f"{local_address()}:{port}"


def frame_line(raw: bytes) -> str:
    try:
        return Engine._monitor_line(Frame.decode(raw))
    except ValueError:
        return raw.hex()


class KissView(View):
    key = "kiss"
    icon = ft.Icons.SETTINGS_INPUT_ANTENNA

    def build(self) -> ft.Control:
        t = self.t
        self._signature = None
        self.title = ft.Text("KISS TNC SERVER", size=24, weight=ft.FontWeight.BOLD)
        self.state = ft.Text(size=15, weight=ft.FontWeight.W_500)
        self.address = ft.Text(size=14, font_family=MONO, selectable=True)
        self.hint = ft.Text(size=12, color=ft.Colors.ERROR)
        self.mode = ft.Dropdown(label=t("kiss_server"), width=340, value=self.engine.config.kiss_server,
                                options=[ft.DropdownOption(key=k, text=t(f"kiss_server_{k}")) for k in ("off", "rx", "full")],
                                on_select=self._mode_changed)
        self.clients = ft.Column(spacing=2)
        self.log = ft.ListView(expand=True, spacing=0)
        header = ft.Container(
            ft.Column([ft.Row([ft.Icon(ft.Icons.SETTINGS_INPUT_ANTENNA, color=ft.Colors.PRIMARY), self.title]),
                       self.state, self.address, self.hint,
                       ft.Text(t("kiss_full_note"), size=12, color=ft.Colors.ON_SURFACE_VARIANT), self.mode],
                      spacing=6, tight=True),
            padding=12, border_radius=8, bgcolor=ft.Colors.SURFACE_CONTAINER)

        def panel(title: str, body: ft.Control, expand: int | None = None) -> ft.Control:
            return ft.Container(ft.Column([ft.Text(title, weight=ft.FontWeight.BOLD), body], spacing=6,
                                          expand=expand is not None),
                                expand=expand, padding=10, border_radius=8,
                                bgcolor=ft.Colors.SURFACE_CONTAINER_LOWEST)

        return ft.Column([header, panel(t("kiss_clients"), self.clients),
                          panel(t("kiss_frames"), self.log, 1)], expand=True, spacing=8)

    async def _mode_changed(self, e) -> None:
        mode = e.control.value or "off"
        if mode == self.engine.config.kiss_server:
            return
        conf = Config.from_dict({**self.engine.config.to_dict(), "kiss_server": mode}).validate()
        await self.app.apply_config(conf)

    def on_event(self, kind, data) -> None:
        if kind == "update":
            self._signature = None

    def refresh(self) -> None:
        eng, t = self.engine, self.t
        srv = eng.kiss_server
        st = srv.status() if srv else None
        signature = (eng.connection.connected, eng.station.tx_enabled, repr(st), len(srv.log) if srv else 0,
                     srv.log[-1]["time"] if srv and srv.log else 0, int(time.time() // 30))
        if signature == self._signature:
            return
        self._signature = signature
        self.mode.value = eng.config.kiss_server
        if not srv:
            self.state.value, self.state.color = t("kiss_server_off"), None
            self.address.value = ""
        elif st["error"]:
            self.state.value, self.state.color = t("kiss_error", error=st["error"]), ft.Colors.ERROR
            self.address.value = ""
        else:
            tnc = t("connected") if eng.connection.connected else t("disconnected")
            self.state.value = t("kiss_running", n=len(st["clients"]), tnc=tnc)
            self.state.color = ft.Colors.GREEN if eng.connection.connected else ft.Colors.ORANGE
            self.address.value = address_hint(st["port"])
        self.hint.value = t("kiss_tx_off") if srv and not eng.station.tx_enabled else ""
        self.hint.visible = bool(self.hint.value)
        now = time.time()
        self.clients.controls = [
            ft.Text(t("kiss_client", peer=c["peer"], age=t.age(now - c["since"]), rx=c["received"], tx=c["sent"],
                      dropped=c["dropped"]), size=13, font_family=MONO)
            for c in (st["clients"] if st else [])
        ] or [ft.Text(t("kiss_no_clients"), size=13, color=ft.Colors.ON_SURFACE_VARIANT)]
        rows = []
        for e in reversed(list(srv.log)[-ROWS:] if srv else []):
            mark = {"in": "RX", "out": "TX", "drop": "✕"}[e["dir"]]
            who = f" {e['peer'].rsplit(':', 1)[0]}" if e["peer"] else ""
            rows.append(ft.Text(f"{units.current.time_text(e['time'], seconds=True)} {mark}{who}  {frame_line(e['raw'])}",
                                size=12, font_family=MONO, color=DIR_COLORS[e["dir"]], selectable=True))
        self.log.controls = rows or [ft.Text(t("kiss_no_frames"), size=13, color=ft.Colors.ON_SURFACE_VARIANT)]
