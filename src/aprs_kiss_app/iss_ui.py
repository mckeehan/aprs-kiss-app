"""ISS passes over the station (map menu): when, how high, from where to where; send our position through the ISS's
digipeater (145.825 MHz, path ARISS) and tune a radio that takes the KISS frequency command."""

from __future__ import annotations

import asyncio
import time
from typing import TYPE_CHECKING

import flet as ft

from aprs_kiss_core import iss, units
from aprs_kiss_core.config import VERSION

from .views.thursday import duration

if TYPE_CHECKING:
    from .app import App

AGENT = f"aprs-kiss/{VERSION} (+https://github.com/michalsiman/aprs-kiss-app)"


def _when(ts: float) -> str:
    return units.current.date_time_text(ts)



async def show(app: App) -> None:
    t = app.t
    body = ft.Column([ft.Row([ft.ProgressRing(width=18, height=18), ft.Text(t("iss_loading"))])], tight=True,
                     spacing=8, scroll=ft.ScrollMode.AUTO)
    app.show_dialog(ft.AlertDialog(title=ft.Text(t("iss_title")), content=ft.Container(body, width=520),
                                   actions=[ft.TextButton(t("close"), on_click=lambda _e: app.pop_dialog())]))
    here = app.engine.my_position()
    if here is None:
        body.controls = [ft.Text(t("iss_no_position"), color=ft.Colors.ERROR)]
        app.page.update()
        return
    try:
        line1, line2 = await asyncio.to_thread(iss.load_tle, app.folder, AGENT)
        el = iss.parse_tle(line1, line2)
        now = time.time()
        found = await asyncio.to_thread(iss.passes, el, here[0], here[1], now, 48)
        elevation, azimuth = iss.look(el, now, here[0], here[1])
    except (OSError, ValueError) as err:
        body.controls = [ft.Text(t("iss_error", error=str(err)), color=ft.Colors.ERROR)]
        app.page.update()
        return
    if elevation > 0:
        state = ft.Text(t("iss_now", el=f"{elevation:.0f}", dir=iss.compass(azimuth)), weight=ft.FontWeight.BOLD,
                        color=ft.Colors.GREEN)
    elif found:
        state = ft.Text(t("iss_next", t=duration(found[0].aos - now)), weight=ft.FontWeight.BOLD)  # "14 h 5 min"
    else:
        state = ft.Text(t("iss_none"))
    start_w = 110 if app.compact else 150  # a phone: "11.12. 07:25" fits in 110, so the last column does too
    rows = [ft.Row([
        ft.Text(_when(p.aos), width=start_w, size=13),
        ft.Text(f"{p.minutes:.0f} min", width=55, size=13),
        ft.Text(f"{p.max_elevation:.0f}°", width=40, size=13,
                weight=ft.FontWeight.BOLD if p.max_elevation >= 40 else None,
                color=ft.Colors.GREEN if p.max_elevation >= 40 else None),
        ft.Text(f"{iss.compass(p.aos_azimuth)} → {iss.compass(p.los_azimuth)}", size=13, no_wrap=True),
    ]) for p in found]
    header = ft.Row([ft.Text(t("iss_col_start"), width=start_w, size=12), ft.Text(t("iss_col_long"), width=55, size=12),
                     ft.Text(t("iss_col_high"), width=40, size=12),
                     ft.Text(t("iss_col_way"), size=12, expand=True, max_lines=2)])

    async def send(_e) -> None:
        if await app.guard(app.engine.send_via_iss()):
            app.toast(t("iss_sent"))

    async def tune(_e) -> None:
        if await app.guard(app.engine.set_radio_frequency(iss.FREQUENCY_HZ / 1e6)):
            app.toast(t("iss_tuned"))

    body.controls = [
        state,
        ft.Text(t("iss_hint"), size=12, color=ft.Colors.ON_SURFACE_VARIANT),
        header, ft.Divider(height=4), *rows,
        ft.Row([ft.FilledButton(t("iss_send"), icon=ft.Icons.SATELLITE_ALT, on_click=send,
                                disabled=not app.engine.station.tx_enabled),
                ft.OutlinedButton(t("iss_tune"), icon=ft.Icons.RADIO, on_click=tune)], wrap=True),
        ft.Text(t("iss_tx_needed"), size=12, color=ft.Colors.ERROR, visible=not app.engine.station.tx_enabled),
    ]
    app.page.update()
