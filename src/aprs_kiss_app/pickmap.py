"""A place picked on a map: our position in Settings › Station and in the first start's assistant.

A dialog with the map (the same tiles as the map screen, the zoom buttons): zoom and move it, tap (click) the place,
OK hands its coordinates back. It opens where the station is, or over the country when nothing is known yet.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Callable

import flet as ft
import flet_map as fm

from aprs_kiss_core.geotext import position_to_locator

from .offline_map import MIN_ZOOM, BaseMap, gestures

if TYPE_CHECKING:
    from .app import App


def show(app: App, start: tuple[float, float] | None, on_pick: Callable[[float, float], None],
         title: str | None = None) -> None:
    from .views.map import MapControls  # noqa: PLC0415 - the map screen's module is big; only when needed

    t = app.t
    start = start or app.engine.my_position()
    if start:
        center, zoom = start, 13
    else:  # nothing known: where the map screen was left, else over the device's country
        from .views.map import opening_view  # noqa: PLC0415

        center, zoom = opening_view(app.engine.config, None)
    picked: list[tuple[float, float]] = [start] if start else []
    pin = fm.Marker(content=ft.Icon(ft.Icons.LOCATION_ON, size=40, color=ft.Colors.RED_600),
                    coordinates=fm.MapLatitudeLongitude(*center), width=40, height=40,
                    alignment=ft.Alignment.TOP_CENTER)  # the pin's point on the place
    markers = fm.MarkerLayer(markers=[pin] if start else [])
    base = BaseMap(markers, center, zoom)
    where = ft.Text(weight=ft.FontWeight.BOLD)
    ok = ft.FilledButton("OK", icon=ft.Icons.CHECK, disabled=not start)

    def show_where() -> None:
        if picked:
            lat, lon = picked[0]
            where.value = f"{lat:.5f}, {lon:.5f} ({position_to_locator(lat, lon)})"
        else:
            where.value = t("pick_tap")

    def tapped(e) -> None:
        lon = (e.coordinates.longitude + 180) % 360 - 180  # the map wraps around the world
        lat = round(e.coordinates.latitude, 5)
        picked[:] = [(lat, round(lon, 5))]
        pin.coordinates = fm.MapLatitudeLongitude(*picked[0])
        markers.markers = [pin]
        ok.disabled = False
        show_where()
        app.page.update()

    layers = base.layers(app.offline_map(), False, app.engine.config.map_online, False, app.night_map())
    the_map = fm.Map(expand=True, bgcolor=base.land, initial_center=fm.MapLatitudeLongitude(*center),
                     initial_zoom=zoom, min_zoom=MIN_ZOOM, on_tap=tapped, on_secondary_tap=tapped,
                     interaction_configuration=gestures(),
                     layers=layers)
    controls = MapControls(the_map, t, lambda: None)

    def done(_e) -> None:
        app.pop_dialog()
        app.page.update()
        if picked:
            on_pick(*picked[0])

    def cancel(_e) -> None:
        app.pop_dialog()
        app.page.update()

    show_where()
    width = min(900, (app.page.width or 900) - (24 if app.compact else 120))
    # room left for the title, the hint and the row with the buttons under the map (they must not cover it)
    height = max(220, min(600, (app.page.height or 700) - (340 if app.compact else 330)))
    ok.on_click = done
    buttons = [ft.TextButton(t("cancel"), on_click=cancel), ok]
    if app.compact:  # a phone: the coordinates, the buttons under them
        bottom = ft.Column([where, ft.Row(buttons, alignment=ft.MainAxisAlignment.END)], spacing=4, tight=True)
    else:
        bottom = ft.Row([ft.Container(where, expand=True), *buttons],
                        vertical_alignment=ft.CrossAxisAlignment.CENTER)
    app.page.show_dialog(ft.AlertDialog(
        modal=True,
        title=ft.Text(title or t("pick_title")),
        inset_padding=ft.Padding.all(12 if app.compact else 32),
        content=ft.Column([
            ft.Text(t("pick_hint"), size=13, color=ft.Colors.ON_SURFACE_VARIANT),
            ft.Container(ft.Stack([the_map, controls.control, base.credit], expand=True),
                         width=width, height=height, border_radius=8, clip_behavior=ft.ClipBehavior.HARD_EDGE),
            ft.Container(bottom, padding=ft.Padding.only(top=6)),
        ], tight=True, spacing=8),
    ))
