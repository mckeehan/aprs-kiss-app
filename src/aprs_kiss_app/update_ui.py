"""Android: "Update" downloads the new .apk in the app and installs it over itself (one tap in Android's dialog).

The dialog shows the download, then – the first time – asks to allow "Install unknown apps" for us, then hands
the package to Android's installer. Anything going wrong offers the old way: the download in the browser.
"""

from __future__ import annotations

import asyncio
import contextlib
import subprocess
from typing import TYPE_CHECKING

import flet as ft

from . import android_update

if TYPE_CHECKING:
    from .app import App

_running: dict = {}  # the one download going on: {"cancel": bool}


async def run(app: App) -> None:
    t = app.t
    st = app.update_state
    if _running:
        return  # a second tap while it downloads
    _running["cancel"] = False
    state = {"done": 0, "total": st.apk_size}
    bar = ft.ProgressBar(value=0, width=420)
    text = ft.Text(t("upd_downloading", done=0, total=_mb(st.apk_size) or "…"))
    note = ft.Text(t("upd_note"), size=12, color=ft.Colors.ON_SURFACE_VARIANT)
    cancel = ft.TextButton(t("cancel"))
    action = ft.FilledButton(t("upd_install"), icon=ft.Icons.SYSTEM_UPDATE, visible=False)
    browser = ft.TextButton(t("upd_browser"), icon=ft.Icons.OPEN_IN_BROWSER, visible=False)
    closed = False

    def close(_e=None) -> None:
        nonlocal closed
        _running["cancel"] = True
        if not closed:
            closed = True
            with contextlib.suppress(Exception):
                app.pop_dialog()

    def dismissed(_e=None) -> None:
        nonlocal closed
        closed = True
        _running["cancel"] = True

    async def in_browser(_e=None) -> None:
        close()
        await ft.UrlLauncher().launch_url(st.apk_url)
        app.toast(t("update_apk_hint"), seconds=10)

    cancel.on_click = close
    browser.on_click = in_browser
    dialog = ft.AlertDialog(title=ft.Text(t("upd_title", version=st.latest)),
                            content=ft.Column([text, bar, note], tight=True, spacing=10, width=420),
                            actions=[browser, cancel, action], on_dismiss=dismissed, modal=True)
    app.show_dialog(dialog)

    def show(message: str, error: bool = False) -> None:
        text.value = message
        text.color = ft.Colors.ERROR if error else None
        if not closed:
            with contextlib.suppress(RuntimeError):
                dialog.update()

    def progress(done: int, total: int) -> None:
        state["done"], state["total"] = done, total

    async def watch() -> None:  # the bar follows the download (the thread only writes the numbers)
        while not task.done():
            total = state["total"]
            bar.value = state["done"] / total if total else None
            show(t("upd_downloading", done=_mb(state["done"]), total=_mb(total) or "…"))
            await asyncio.sleep(0.5)

    try:
        folder = await asyncio.to_thread(android_update.cache_folder)
        task = asyncio.ensure_future(asyncio.to_thread(
            android_update.download, st.apk_url, folder, st.apk_sha256, st.apk_size, progress,
            lambda: _running.get("cancel", False)))
        await asyncio.gather(task, watch())
        path = task.result()
    except android_update.UpdateError as err:
        _running.clear()
        if err.code == "upd_cancelled" or closed:
            return
        bar.value = 0
        show(t(err.code, error=err.detail, mb=err.detail), error=True)
        browser.visible = True
        cancel.content = t("close")
        with contextlib.suppress(RuntimeError):
            dialog.update()
        return
    except Exception as err:  # noqa: BLE001 - not Android after all, or the bridge failed: the browser then
        _running.clear()
        show(t("upd_failed", error=str(err) or type(err).__name__), error=True)
        browser.visible = True
        with contextlib.suppress(RuntimeError):
            dialog.update()
        return
    _running.clear()
    if closed:
        return
    bar.value = 1

    async def install(_e=None) -> None:
        try:
            if not await asyncio.to_thread(android_update.can_install):
                show(t("upd_permission"))
                action.content = t("upd_install")
                await asyncio.to_thread(android_update.open_permission)
                return  # back from the settings, the same button installs
            await asyncio.to_thread(android_update.install, path)
            show(t("upd_confirm"))
        except Exception as err:  # noqa: BLE001
            show(t("upd_failed", error=str(err) or type(err).__name__), error=True)
            browser.visible = True
            with contextlib.suppress(RuntimeError):
                dialog.update()

    action.on_click = install
    action.visible = True
    cancel.content = t("close")
    show(t("upd_ready"))
    await install()


def _mb(n: int) -> str:
    return f"{n / (1024 * 1024):.0f}" if n else ""


async def run_windows(app: App) -> None:
    """Windows: the installer downloaded and checked, then installed only when the user chooses Install."""
    from . import desktop_update  # noqa: PLC0415

    t = app.t
    st = app.update_state
    if _running:
        return
    _running["cancel"] = False
    state = {"done": 0, "total": st.win_size}
    bar = ft.ProgressBar(value=0, width=420)
    text = ft.Text(t("upd_downloading", done=0, total=_mb(st.win_size) or "…"))
    note = ft.Text(t("upd_note_win"), size=12, color=ft.Colors.ON_SURFACE_VARIANT)
    cancel = ft.TextButton(t("cancel"))
    action = ft.FilledButton(t("upd_install"), icon=ft.Icons.SYSTEM_UPDATE, visible=False)
    page_btn = ft.TextButton(t("update_show"), icon=ft.Icons.OPEN_IN_BROWSER, visible=False)
    closed = False

    def close(_e=None) -> None:
        nonlocal closed
        _running["cancel"] = True
        if not closed:
            closed = True
            with contextlib.suppress(Exception):
                app.pop_dialog()

    def dismissed(_e=None) -> None:
        nonlocal closed
        closed = True
        _running["cancel"] = True

    async def release_page(_e=None) -> None:
        close()
        await ft.UrlLauncher().launch_url(st.url)

    cancel.on_click = close
    page_btn.on_click = release_page
    dialog = ft.AlertDialog(title=ft.Text(t("upd_title", version=st.latest)),
                            content=ft.Column([text, bar, note], tight=True, spacing=10, width=420),
                            actions=[page_btn, cancel, action], on_dismiss=dismissed, modal=True)
    app.show_dialog(dialog)

    def show(message: str, error: bool = False) -> None:
        text.value = message
        text.color = ft.Colors.ERROR if error else None
        if not closed:
            with contextlib.suppress(RuntimeError):
                dialog.update()

    def failed(message: str) -> None:
        _running.clear()
        bar.value = 0
        page_btn.visible = True
        cancel.content = t("close")
        show(message, error=True)

    def progress(done: int, total: int) -> None:
        state["done"], state["total"] = done, total

    async def watch() -> None:
        while not task.done():
            total = state["total"]
            bar.value = state["done"] / total if total else None
            show(t("upd_downloading", done=_mb(state["done"]), total=_mb(total) or "…"))
            await asyncio.sleep(0.5)

    try:
        folder = desktop_update.cache_folder()
        task = asyncio.ensure_future(asyncio.to_thread(
            android_update.download, st.win_url, folder, st.win_sha256, st.win_size, progress,
            lambda: _running.get("cancel", False), desktop_update.SUFFIX))
        await asyncio.gather(task, watch())
        path = task.result()
    except android_update.UpdateError as err:
        if err.code == "upd_cancelled" or closed:
            _running.clear()
            return
        failed(t(err.code, error=err.detail, mb=err.detail))
        return
    except Exception as err:  # noqa: BLE001
        failed(t("upd_failed", error=str(err) or type(err).__name__))
        return
    _running.clear()
    if closed:
        return
    bar.value = 1

    async def install(_e=None) -> None:
        target = desktop_update.app_folder()
        if target is None:
            failed(t("upd_failed", error="app folder"))
            return
        try:
            await asyncio.to_thread(desktop_update.start_installer, path, target)
        except OSError as err:
            failed(t("upd_failed", error=str(err) or type(err).__name__))
            return
        close()
        await app.shutdown()  # the installer replaces the files once the app is gone, then starts it again
        app.exit_soon()
        await app.page.window.destroy()

    action.on_click = install
    action.visible = True
    page_btn.visible = True
    cancel.content = t("upd_later")  # the installer stays downloaded: the next Update offers it at once
    show(t("upd_ready_win"))


async def run_pi(app: App) -> None:
    """The Raspberry Pi station server: the package downloaded and checked, installed with pip when the user
    chooses Install, then the server restarts into the new version (every browser connects again)."""
    from . import pi_update, shared  # noqa: PLC0415

    t = app.t
    st = app.update_state
    if _running:
        app.toast(t("upd_busy_pi"))
        return
    _running["cancel"] = False
    state = {"done": 0, "total": st.whl_size}
    bar = ft.ProgressBar(value=0, width=420)
    text = ft.Text(t("upd_downloading", done=0, total=_mb(st.whl_size) or "…"))
    note = ft.Text(t("upd_note_pi"), size=12, color=ft.Colors.ON_SURFACE_VARIANT)
    cancel = ft.TextButton(t("cancel"))
    action = ft.FilledButton(t("upd_install"), icon=ft.Icons.SYSTEM_UPDATE, visible=False)
    page_btn = ft.TextButton(t("update_show"), icon=ft.Icons.OPEN_IN_BROWSER, visible=False)
    closed = False

    def close(_e=None) -> None:
        nonlocal closed
        if not _running.get("installing"):
            _running["cancel"] = True
        if not closed:
            closed = True
            with contextlib.suppress(Exception):
                app.pop_dialog()

    def dismissed(_e=None) -> None:
        nonlocal closed
        closed = True
        if not _running.get("installing"):
            _running["cancel"] = True

    async def release_page(_e=None) -> None:
        close()
        await ft.UrlLauncher().launch_url(st.url)

    cancel.on_click = close
    page_btn.on_click = release_page
    dialog = ft.AlertDialog(title=ft.Text(t("upd_title", version=st.latest)),
                            content=ft.Column([text, bar, note], tight=True, spacing=10, width=420),
                            actions=[page_btn, cancel, action], on_dismiss=dismissed, modal=True)
    app.show_dialog(dialog)

    def show(message: str, error: bool = False) -> None:
        text.value = message
        text.color = ft.Colors.ERROR if error else None
        if not closed:
            with contextlib.suppress(RuntimeError):
                dialog.update()

    def failed(message: str) -> None:
        _running.clear()
        bar.value = 0
        page_btn.visible = True
        action.visible = False
        cancel.visible = True
        cancel.content = t("close")
        show(message, error=True)

    def progress(done: int, total: int) -> None:
        state["done"], state["total"] = done, total

    async def watch() -> None:
        while not task.done():
            total = state["total"]
            bar.value = state["done"] / total if total else None
            show(t("upd_downloading", done=_mb(state["done"]), total=_mb(total) or "…"))
            await asyncio.sleep(0.5)

    try:
        folder = pi_update.cache_folder()
        task = asyncio.ensure_future(asyncio.to_thread(
            android_update.download, st.whl_url, folder, st.whl_sha256, st.whl_size, progress,
            lambda: _running.get("cancel", False), pi_update.SUFFIX))
        await asyncio.gather(task, watch())
        path = task.result()
    except android_update.UpdateError as err:
        if err.code == "upd_cancelled" or closed:
            _running.clear()
            return
        failed(t(err.code, error=err.detail, mb=err.detail))
        return
    except Exception as err:  # noqa: BLE001
        failed(t("upd_failed", error=str(err) or type(err).__name__))
        return
    _running.clear()
    if closed:
        return
    bar.value = 1

    async def install(_e=None) -> None:
        if _running:
            return
        _running["installing"] = True
        action.visible = cancel.visible = page_btn.visible = False
        bar.value = None
        show(t("upd_installing_pi"))
        try:
            await asyncio.to_thread(pi_update.install, path)
        except (OSError, subprocess.SubprocessError) as err:
            failed(t("upd_failed", error=str(err) or type(err).__name__))
            return
        show(t("upd_restarting_pi"))
        await pi_update.restart(shared.engine())

    action.on_click = install
    action.visible = True
    page_btn.visible = True
    cancel.content = t("upd_later")
    show(t("upd_ready_pi"))
