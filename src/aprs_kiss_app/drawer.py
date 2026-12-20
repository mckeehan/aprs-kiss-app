"""The phone's menu (the ☰ drawer), drawn by the app: flat rows, the chosen one with a coloured bar at the left
edge, a faint tint of the whole row and its icon and text in the accent colour (like Slack, Discord, VS Code),
small grey section headings, an unread count as a pill at the right."""

from __future__ import annotations

import flet as ft

from . import theme

ROW_HEIGHT = 48

# Each screen's icon in a colour of its own (one colour each, calm shades that read on light and dark),
# in the phone's menu and on the computer's rail alike.
COLORS = {
    "map": ft.Colors.GREEN_600, "messages": ft.Colors.BLUE_600, "bulletins": ft.Colors.ORANGE_700, "wxalerts": ft.Colors.RED_600,
    "thursday": ft.Colors.PURPLE_400, "ota": ft.Colors.GREEN_700, "stations": ft.Colors.TEAL_600, "aircraft": ft.Colors.LIGHT_BLUE_600, "terminal": ft.Colors.BLUE_GREY_500,
    "chat": ft.Colors.INDIGO_400, "mesnet": ft.Colors.DEEP_PURPLE_300, "files": ft.Colors.AMBER_700, "monitor": ft.Colors.CYAN_700,
    "winlink": ft.Colors.LIGHT_BLUE_700, "bbs": ft.Colors.BROWN_400, "tak": ft.Colors.RED_400, "kiss": ft.Colors.TEAL_400, "settings": ft.Colors.GREY_600, "about": ft.Colors.GREY_500,
}


def color(key: str):
    return COLORS.get(key, ft.Colors.ON_SURFACE_VARIANT)


class MenuRow:
    def __init__(self, icon, selected_icon, label: str, on_click, tint=None) -> None:
        self.plain, self.chosen_icon = icon, selected_icon or icon
        self.tint = tint  # the icon's own colour (None: grey, the accent colour when chosen)
        self.icon = ft.Icon(icon, size=22)
        self.text = ft.Text(label, size=15, no_wrap=True, overflow=ft.TextOverflow.ELLIPSIS, expand=True)
        self.badge_text = ft.Text("", size=11, weight=ft.FontWeight.BOLD, color=ft.Colors.WHITE)
        self.badge = ft.Container(self.badge_text, bgcolor=ft.Colors.RED_600, border_radius=10, visible=False,
                                  padding=ft.Padding.symmetric(horizontal=7, vertical=1))
        self.bar = ft.Container(width=4, height=28, border_radius=ft.BorderRadius.only(top_right=3, bottom_right=3))
        self.control = ft.Container(
            ft.Row([self.bar, ft.Container(width=16), self.icon, ft.Container(width=16), self.text, self.badge,
                    ft.Container(width=16)], spacing=0, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            height=ROW_HEIGHT, on_click=on_click, ink=True)
        self.set_selected(False)

    def set_selected(self, on: bool) -> None:
        self.bar.bgcolor = ft.Colors.PRIMARY if on else ft.Colors.TRANSPARENT
        self.control.bgcolor = ft.Colors.with_opacity(0.10, ft.Colors.PRIMARY) if on else None
        self.icon.icon = self.chosen_icon if on else self.plain
        self.icon.color = self.tint or (ft.Colors.PRIMARY if on else ft.Colors.ON_SURFACE_VARIANT)
        self.text.color = ft.Colors.PRIMARY if on else ft.Colors.ON_SURFACE
        self.text.weight = ft.FontWeight.W_600 if on else ft.FontWeight.NORMAL

    def set_badge(self, text: str | None) -> None:
        self.badge.visible = bool(text)
        self.badge_text.value = text or ""


def heading(text: str) -> ft.Control:
    """A section's name: small, grey, spaced capitals."""
    return ft.Container(ft.Text(text.upper(), size=11, weight=ft.FontWeight.W_600, color=ft.Colors.ON_SURFACE_VARIANT,
                                style=ft.TextStyle(letter_spacing=1.2)),
                        padding=ft.Padding.only(left=20, top=18, bottom=6))


def header(title: str, subtitle: str) -> ft.Control:
    return ft.Container(ft.Column([ft.Text(title, size=19, weight=ft.FontWeight.BOLD),
                                   ft.Text(subtitle, size=12, color=ft.Colors.ON_SURFACE_VARIANT)], spacing=2),
                        padding=ft.Padding.only(left=20, top=22, bottom=6))


def gap() -> ft.Control:
    """Room between the tinted sections and Settings, About: no line, the tint parts them."""
    return ft.Container(height=8)


# ─── the sections: a faint tint each (the same on the computer's rail and in the phone's menu) ───

SECTION_TINTS = {"aprs": ft.Colors.with_opacity(0.09, ft.Colors.TEAL),
                 "packet": ft.Colors.with_opacity(0.09, ft.Colors.INDIGO)}
RAIL_WIDTH = 112


def section_block(controls: list[ft.Control], section: str | None, heading_text: str = "",
                  rail: bool = False) -> ft.Control:
    """A section's screens on a faint tint of their own, with its name on top (small capitals)."""
    tint = SECTION_TINTS.get(section or "")
    if heading_text:
        title = ft.Text(heading_text.upper(), size=9 if rail else 11, weight=ft.FontWeight.W_600,
                        color=ft.Colors.ON_SURFACE_VARIANT, style=ft.TextStyle(letter_spacing=0.8 if rail else 1.2),
                        no_wrap=True, max_lines=1)
        controls = [ft.Container(title, padding=ft.Padding.only(top=6, bottom=2) if rail
                                 else ft.Padding.only(left=20, top=12, bottom=4)), *controls]
    return ft.Container(
        ft.Column(controls, spacing=0, tight=True,
                  horizontal_alignment=ft.CrossAxisAlignment.CENTER if rail else ft.CrossAxisAlignment.STRETCH),
        bgcolor=tint, border_radius=12 if tint else None,
        padding=ft.Padding.only(bottom=4) if tint else None,
        margin=ft.Margin.symmetric(horizontal=6 if rail else 8, vertical=3))


class RailItem:
    """A screen on the computer's rail: its coloured icon in a pill (filled when chosen) over its name."""

    def __init__(self, icon, selected_icon, label: str, on_click, tint=None) -> None:
        self.plain, self.chosen_icon = icon, selected_icon or icon
        self.icon = ft.Icon(icon, color=tint)
        self.pill = ft.Container(self.icon, width=56, height=32, border_radius=theme.RADIUS, alignment=ft.Alignment.CENTER)
        self.text = ft.Text(label, size=12, text_align=ft.TextAlign.CENTER, max_lines=2,
                            overflow=ft.TextOverflow.ELLIPSIS)
        self.control = ft.Container(
            ft.Column([self.pill, self.text], spacing=4, tight=True,
                      horizontal_alignment=ft.CrossAxisAlignment.CENTER),
            width=RAIL_WIDTH - 12, padding=ft.Padding.symmetric(vertical=6), on_click=on_click,
            border_radius=12, tooltip=label)
        self.set_selected(False)

    def set_selected(self, on: bool) -> None:
        self.pill.bgcolor = ft.Colors.SECONDARY_CONTAINER if on else None
        self.icon.icon = self.chosen_icon if on else self.plain
        self.text.weight = ft.FontWeight.BOLD if on else ft.FontWeight.W_500

    def set_badge(self, text: str | None) -> None:
        self.icon.badge = text
