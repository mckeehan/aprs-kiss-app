"""Settings › SmartBeaconing: the values of each travel type (on foot, by bike, by car, and the user's own).

Part of the settings form: nothing applies before Save. Speeds are typed and shown in the user's units and
stored in km/h (aprs_kiss_core.tracker)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import TYPE_CHECKING

import flet as ft

from aprs_kiss_core import tracker, units

if TYPE_CHECKING:
    from .app import App

FIELD_WIDTH = 330  # two beside each other in a window, one on a phone
# the order in the form: the two speeds, how often at each, the turns
FIELDS = ("slow_speed", "slow_rate", "fast_speed", "fast_rate", "turn_min", "turn_slope", "turn_time")


def shown(key: str, value: float) -> str:
    """A stored value as the form shows it (speeds in the user's units, to a tenth)."""
    if key not in tracker.SPEEDS:
        return f"{value:g}"
    text = f"{units.current.from_km(value):.1f}".removesuffix(".0")
    return text.replace(".", ",") if units.current.comma else text


def typed(key: str, text: str | None) -> float | None:
    """What was typed, as stored; None when it is not a number."""
    try:
        value = float((text or "").replace(",", ".").strip())
    except ValueError:
        return None
    if value != value:
        return None
    if key not in tracker.SPEEDS:
        return value
    for limit in tracker.LIMITS[key]:  # "0.6" mph, as the limit is shown, is that limit (1 km/h)
        if value == round(units.current.from_km(limit), 1):
            return limit
    return round(units.current.to_km(value), 3)


def unit(key: str) -> str:
    speed = "mph" if units.current.miles else "km/h"
    return {"slow_speed": speed, "fast_speed": speed, "turn_min": "°", "turn_slope": f"° × {speed}"}.get(key, "s")


class TravelSection:
    def __init__(self, app: App, compact: Callable[[ft.Control], None],
                 changed: Callable[[], None], removed: Callable[[str, str, str], None]) -> None:
        """compact: the form's smaller fields; changed: a type added, renamed or removed (the "I travel" lists);
        removed: a type of the user's removed (its id, its name, the type its profiles fall back to)."""
        self.app, self.t = app, app.t
        self._compact, self._changed, self._removed = compact, changed, removed
        self.list = ft.Column(spacing=8, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
        self.rows: list[dict] = []
        for key, p in tracker.load_types(app.engine.config.tracker_types).items():
            self._add(key, p)

    def controls(self) -> list[ft.Control]:
        return [ft.Text(self.t("sb_hint"), size=12, color=ft.Colors.ON_SURFACE_VARIANT), self.list]

    def _add(self, key: str, p: tracker.Profile, expanded: bool = False) -> None:
        t = self.t
        # `values`: what the fields were filled with. A field left as shown keeps exactly that (8 km/h shows as
        # 5 mph, and 5 mph would come back as 8.047)
        row: dict = {"key": key, "base": p.base, "values": p, "fields": {}}
        change = lambda _e: self._refresh(row)  # noqa: E731
        blocks = []
        for name in FIELDS:
            box = row["fields"][name] = ft.TextField(
                label=t(f"sb_{name}"), value=shown(name, getattr(p, name)), width=FIELD_WIDTH, suffix=unit(name),
                keyboard_type=ft.KeyboardType.NUMBER, error_max_lines=3, on_change=change)
            blocks.append(ft.Column([box, ft.Text(t(f"sb_{name}_hint"), size=12, width=FIELD_WIDTH,
                                                  color=ft.Colors.ON_SURFACE_VARIANT)], spacing=2, tight=True))
        row["title"] = ft.Text(weight=ft.FontWeight.BOLD, size=14)
        row["sub"] = ft.Text(size=12, color=ft.Colors.ON_SURFACE_VARIANT)
        row["reset"] = ft.TextButton(t("sb_reset"), icon=ft.Icons.RESTART_ALT, on_click=lambda _e: self._reset(row))
        buttons = [row["reset"], *self._own_controls(row, p)]
        body = ft.Column([*([row["name"]] if key not in tracker.PROFILES else []),
                          # in pairs: each speed with its interval, the two angles of a turn
                          *[ft.Row(blocks[i:i + 2], wrap=True, vertical_alignment=ft.CrossAxisAlignment.START,
                                   run_spacing=12) for i in range(0, len(blocks), 2)],
                          ft.Row(buttons, wrap=True)], spacing=12, tight=True)
        self._compact(body)
        shape = ft.RoundedRectangleBorder(radius=10)
        tint = ft.Colors.with_opacity(0.05, ft.Colors.ON_SURFACE)
        row["tile"] = ft.ExpansionTile(
            title=row["title"], subtitle=row["sub"], expanded=expanded, maintain_state=True, dense=True,
            shape=shape, collapsed_shape=shape, bgcolor=tint, collapsed_bgcolor=tint,
            expanded_cross_axis_alignment=ft.CrossAxisAlignment.START, expanded_alignment=ft.Alignment.TOP_LEFT,
            controls=[ft.Container(body, padding=ft.Padding.only(left=12, right=12, top=8, bottom=8))])
        self.rows.append(row)
        self.list.controls.append(row["tile"])
        self._refresh(row, update=False)

    def _read(self, row: dict) -> dict[str, float | None]:
        out: dict[str, float | None] = {}
        for name, box in row["fields"].items():
            kept = getattr(row["values"], name)
            out[name] = kept if (box.value or "").strip() == shown(name, kept) else typed(name, box.value)
        return out

    def _wrong(self, row: dict) -> tuple[str, str] | None:
        """(the field, why) of the first thing wrong in a type, or None."""
        values = self._read(row)
        bad = next((k for k in FIELDS if values[k] is None), None)
        found = (bad, "range") if bad else tracker.problem(tracker.Profile(**values))
        if not found:
            return None
        key, why = found
        if why == "range":
            low, high = (shown(key, v) for v in tracker.LIMITS[key])
            return key, self.t("sb_range", low=low, high=high)
        return key, self.t(f"sb_err_{why}")

    def _refresh(self, row: dict, update: bool = True) -> None:
        """After typing: what is wrong said under its field, the title and its summary."""
        wrong = self._wrong(row)
        for name, box in row["fields"].items():
            box.error = wrong[1] if wrong and wrong[0] == name else None
        row["title"].value = self.label(row)
        builtin = tracker.PROFILES.get(row["key"])
        changed = builtin is not None and self._read(row) != {k: getattr(builtin, k) for k in FIELDS}
        row["reset"].visible = changed
        f = {k: (box.value or "").strip() for k, box in row["fields"].items()}
        row["sub"].value = (f"{f['slow_speed']}–{f['fast_speed']} {unit('fast_speed')} · "
                            f"{f['slow_rate']}–{f['fast_rate']} s · {f['turn_min']}°"
                            + (f" · {self.t('sb_changed')}" if changed else ""))
        if update:
            self.app.update_shown()

    def _reset(self, row: dict) -> None:
        row["values"] = tracker.PROFILES[row["key"]]
        for name, box in row["fields"].items():
            box.value = shown(name, getattr(row["values"], name))
        self._refresh(row)

    def problem(self, show: bool = True) -> str | None:
        """What is wrong in the section, for the form's message; the type it is in is opened (show)."""
        for row in self.rows:
            wrong = self._wrong(row)
            text = f"{self.t('sb_' + wrong[0])}: {wrong[1]}" if wrong else self._name_wrong(row)
            if text:
                row["tile"].expanded = row["tile"].expanded or show
                return f"{self.label(row)} – {text}"
        return None

    def value(self) -> str:
        """As stored in Config.tracker_types (a type with something wrong in it: as it was)."""
        types = {}
        for row in self.rows:
            p = row["values"]
            if not self._wrong(row):
                p = replace(p, **self._read(row))
            types[row["key"]] = p if row["key"] in tracker.PROFILES else replace(p, name=self.label(row))
        return tracker.dump_types(types)

    def label(self, row: dict) -> str:
        if row["key"] in tracker.PROFILES:
            return self.t(f"trk_{row['key']}")
        return (row["name"].value or "").strip() or self.t("sb_name")

    def choices(self) -> list[ft.DropdownOption]:
        """For the profiles' "I travel" lists."""
        return [ft.DropdownOption(key=row["key"], text=self.label(row)) for row in self.rows]

    # ─── the user's own travel types ─────

    def _own_controls(self, row: dict, p: tracker.Profile) -> list[ft.Control]:
        """The name of an own type (row["name"]); the buttons to copy a type and to remove an own one."""
        out = [ft.TextButton(self.t("sb_copy"), icon=ft.Icons.CONTENT_COPY, on_click=lambda _e: self._copy(row))]
        if row["key"] not in tracker.PROFILES:
            row["name"] = ft.TextField(label=self.t("sb_name"), value=p.name, width=FIELD_WIDTH,
                                       max_length=tracker.TYPE_NAME_MAX, on_change=lambda _e: self._renamed(row))
            out.append(ft.TextButton(self.t("profile_remove"), icon=ft.Icons.DELETE_OUTLINE,
                                     style=ft.ButtonStyle(color=ft.Colors.ERROR),
                                     on_click=lambda _e: self._remove(row)))
        return out

    def _name_wrong(self, row: dict) -> str | None:
        """An own type's name: there, and not another one's."""
        if row["key"] in tracker.PROFILES:
            return None
        name = (row["name"].value or "").strip()
        others = {self.label(r).casefold() for r in self.rows if r is not row}
        return None if name and name.casefold() not in others else self.t("sb_err_name")

    def _renamed(self, row: dict) -> None:
        row["name"].error = self._name_wrong(row)
        self._changed()
        self._refresh(row)

    def _copy(self, src: dict) -> None:
        """A new type with the values of this one, open for its name."""
        p = src["values"] if self._wrong(src) else replace(src["values"], **self._read(src))
        taken = {self.label(r).casefold() for r in self.rows}
        for n in range(2, 1000):
            end = f" {n}"
            name = self.label(src)[:tracker.TYPE_NAME_MAX - len(end)].rstrip() + end
            if name.casefold() not in taken:
                break
        # an id not used now nor in the saved settings (a type removed and not saved yet)
        ids = {r["key"] for r in self.rows} | set(tracker.load_types(self.app.engine.config.tracker_types))
        key = next(f"own{n}" for n in range(1, 100000) if f"own{n}" not in ids)
        for row in self.rows:
            row["tile"].expanded = False
        self._add(key, replace(p, name=name, base=src["base"] or src["key"]), expanded=True)
        self._changed()
        self.app.update_shown()

    def _remove(self, row: dict) -> None:
        self.rows.remove(row)
        self.list.controls.remove(row["tile"])
        self._removed(row["key"], self.label(row), row["base"])
        self._changed()
        self.app.update_shown()
