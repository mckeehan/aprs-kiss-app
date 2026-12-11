"""The phone's own location (Android, iOS) as "my position", through Flet's Geolocator.

Settings › GPS › "The phone's GPS". The app asks for the location permission, then follows the
position stream and hands every fix to the engine (aprs_kiss_core.gps.PushedGps), which uses it
for the map and the beacon just like a USB GPS module.

With another position source, "Keep running in the background" still needs the location stream: its
foreground service keeps the app alive. That stream is then passive and its fixes are not used.

To spare the battery, the service holds its Wi-Fi lock only for connections inside the local network,
and asks for fixes less often while neither the tracker nor navigation runs. Without background running,
a stream nothing needs is stopped while the app is off screen.

iOS has no such service: it keeps an app running off screen only while it follows the location (the
"location" background mode, with the blue indicator). The stream asks for as little as it can (see
ios_settings): GPS-class fixes only while the tracker or navigation runs.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from typing import TYPE_CHECKING

from aprs_kiss_core import takgate
from aprs_kiss_core.gps import PushedGps

if TYPE_CHECKING:
    from .app import App

_LOGGER = logging.getLogger(__name__)
RETRY_SECONDS = 15  # location switched off or permission refused: look again this often
# iOS (no interval there, only how exact and how far apart): fixes for the map and a beacon, and the least
# that keeps the app running
IOS_CALM_METERS = 25
IOS_IDLE_METERS = 1000
IDLE_SECONDS = 600  # a stream that only holds the background service: how rarely it may report
GUIDING_SECONDS = 10  # in the background service, the tracker or navigation running: a fix this often
CALM_SECONDS = 20  # …neither of them: often enough for the map and to notice that you drive


def _on_this_phone(host: str) -> bool:
    host = (host or "").strip().lower()
    return host in ("", "localhost", "::1") or host.startswith("127.")


def needs_wifi_lock(config) -> bool:
    """Something talks inside the local network and must answer promptly with the screen off: a network
    TNC, TAK users or clients on other devices, the API for other computers. Internet connections
    (APRS-IS) do without: they put up with Wi-Fi's power saving."""
    if config.tnc_enabled and config.connection == "tcp" and not _on_this_phone(config.host):
        return True
    if config.tak_net_in or (config.api_enabled and config.api_lan):
        return True
    return bool(config.tak_net_out) and any(
        not _on_this_phone(host) for host, _port in takgate.targets(config.tak_net_targets, True))


class PhoneGps:
    def __init__(self, app: App) -> None:
        self.app = app
        self.geo = None
        self.running = False
        self.last: dict | None = None  # the last fix, handed again to a rebuilt engine
        self._task: asyncio.Task | None = None
        self._mode_on: tuple[bool, ...] | None = None  # the mode the stream's settings were made for

    @property
    def background(self) -> bool:
        """Keep running when the app is not on screen: Android with a foreground service and its notification,
        iOS by following the location in the background (the blue indicator)."""
        return (self.app.android or self.app.ios) and self.app.engine.config.run_background

    @property
    def following(self) -> bool:
        """The phone's own GPS is "my position": its fixes are wanted."""
        return self.app.engine.config.gps_source == "phone"

    @property
    def guiding(self) -> bool:
        """The tracker or navigation runs: they want fixes close together."""
        conf = self.app.engine.config
        return bool(conf.tracker_on or conf.nav_target)

    @property
    def idle_off_screen(self) -> bool:
        """Without background running: nothing would use a position while the app is off screen."""
        conf = self.app.engine.config
        return not (self.background or self.guiding or conf.beacon_minutes or conf.tak_enabled)

    @property
    def wanted(self) -> bool:
        return (not self.app._closing and self.app.mobile and not self.app.engine.bbs_mode
                and (self.following or self.background))

    def _mode(self) -> tuple[bool, ...]:
        """What the stream's settings depend on."""
        background = bool(self.background)
        return (background, self.following, background and self.following and self.guiding,
                background and needs_wifi_lock(self.app.engine.config))

    def _settings(self):
        import flet as ft  # noqa: PLC0415
        import flet_geolocator as fg  # noqa: PLC0415

        if self.app.ios:
            return ios_settings(fg, bool(self.background), self.following, self.guiding)
        if not self.background:
            return fg.GeolocatorConfiguration(accuracy=fg.GeolocatorPositionAccuracy.HIGH, distance_filter=0)
        t = self.app.t
        # not following: only the service is wanted, so passive (Android powers up no GPS for us) and rare
        accuracy = fg.GeolocatorPositionAccuracy.HIGH if self.following else fg.GeolocatorPositionAccuracy.LOWEST
        seconds = IDLE_SECONDS if not self.following else GUIDING_SECONDS if self.guiding else CALM_SECONDS
        return background_settings(ft, fg)(
            accuracy=accuracy, distance_filter=0,
            interval_duration=ft.Duration(seconds=seconds),
            foreground_notification_title="APRS & Packet",
            foreground_notification_text=t("bg_notification"),
            foreground_notification_channel_name=t("bg_channel"),
            foreground_notification_enable_wake_lock=True,  # the CPU keeps running: receiving, beacons, TAK
            foreground_notification_enable_wifi_lock=needs_wifi_lock(self.app.engine.config),
            foreground_notification_set_ongoing=True,
        )

    def _target(self) -> PushedGps | None:
        gps = self.app.engine.gps
        return gps if isinstance(gps, PushedGps) else None

    def sync(self, delay: float = 0) -> None:
        """After the start and after the settings change: start or stop following the location."""
        if not self.following:
            self.last = None  # another position source: an old phone fix must not come back later
        if self.wanted:
            self._apply_mode()
            target = self._target()
            if target and self.last and self.running:
                target.push(**self.last)  # the engine was rebuilt: it gets the last fix at once
            if not self._task or self._task.done():
                self._task = self.app.page.run_task(self._start, delay)
        elif self.running or (self._task and not self._task.done()):
            if self._task:
                self._task.cancel()
            self._stop()

    def _apply_mode(self) -> None:
        """A running stream started again when what its settings depend on has changed."""
        if not (self.running and self.geo is not None) or self._mode_on == self._mode():
            return
        was_following = bool(self._mode_on and self._mode_on[1])
        self._configure()
        self.geo.update()  # the stream starts again, with the new settings and with or without the service
        self._restyle_soon()
        if self.following and not was_following:
            self.app.page.run_task(self._fix_now)

    def check(self) -> None:
        """Now and then: the tracker or navigation started or stopped meanwhile. Only while on screen:
        Android may refuse to start the foreground service again from the background."""
        if self.wanted and not self.app.screen_hidden():
            self._apply_mode()

    def screen_changed(self) -> None:
        """The app left the screen or came back."""
        if self.app.screen_hidden():
            if self.running and self.idle_off_screen:  # not while still asking for the permission
                self.stop()
        elif self.running:
            self.check()
        else:
            self.sync()

    def _state(self, ok: bool, error: str = "") -> None:
        target = self._target()
        if target:
            target.set_state(ok, error)

    async def _start(self, delay: float = 0) -> None:
        import flet as ft  # noqa: PLC0415
        import flet_geolocator as fg  # noqa: PLC0415 - only on phones

        await asyncio.sleep(delay)
        t = self.app.t
        if self.geo is None:
            self._mode_on = self._mode()
            self.geo = fg.Geolocator(configuration=self._settings())
        while self.wanted and not self.running:
            try:
                status = await self.geo.request_permission()
                if status in (fg.GeolocatorPermissionStatus.DENIED, fg.GeolocatorPermissionStatus.DENIED_FOREVER):
                    self._state(False, t("gps_phone_denied"))
                elif not await self.geo.is_location_service_enabled():
                    self._state(False, t("gps_phone_off"))
                else:
                    self.running = True
                    if self._mode_on != self._mode():  # the settings changed while it was stopped
                        self._configure()
                    self.geo.on_position_change = self._position
                    self.geo.on_error = self._error
                    self.geo.update()  # with a handler set, the phone starts sending positions
                    self._restyle_soon()
                    self._state(True)
                    first = await self._first_fix(ft, fg) if self.following else None
                    if not self.running:
                        # _error() fired while waiting for the first fix: stay in the retry loop
                        await asyncio.sleep(RETRY_SECONDS)
                        continue
                    if first:
                        self._push(first)
                    return
            except Exception as err:  # noqa: BLE001 - shown to the user, then tried again
                _LOGGER.info("Phone location: %s", err)
                self._state(False, str(err) or type(err).__name__)
            await asyncio.sleep(RETRY_SECONDS)

    def _configure(self) -> None:
        self._mode_on = self._mode()
        self.geo.configuration = self._settings()

    async def _fix_now(self) -> None:
        """The phone's GPS just chosen while the stream was running: a position at once."""
        import flet as ft  # noqa: PLC0415
        import flet_geolocator as fg  # noqa: PLC0415

        first = await self._first_fix(ft, fg)
        if first and self.running:
            self._push(first)

    def _restyle_soon(self) -> None:
        if self.background and self.app.android:
            self.app.page.run_task(self._restyle)

    async def _restyle(self) -> None:
        """The service's notification with our icon, once the service has posted it."""
        from .android_notify import restyle_service_notification  # noqa: PLC0415

        for wait in (1, 2, 3, 5, 10):
            await asyncio.sleep(wait)
            if restyle_service_notification():
                return

    async def _first_fix(self, ft, fg):
        """A position at once (the phone's last known one), before the stream sends its first."""
        for ask in (self.geo.get_last_known_position,
                    lambda: self.geo.get_current_position(fg.GeolocatorConfiguration(
                        accuracy=fg.GeolocatorPositionAccuracy.HIGH, time_limit=ft.Duration(seconds=20)))):
            try:
                found = await ask()
            except Exception as err:  # noqa: BLE001 - the stream will bring one
                _LOGGER.info("Phone location, first fix: %s", err)
                continue
            if found and found.latitude is not None:
                return found
        return None

    def stop(self) -> None:
        """On app shutdown, or to rest off screen: cancel any retry task and detach geolocator handlers."""
        if self._task and not self._task.done():
            self._task.cancel()
        self._task = None
        self._stop()

    def _stop(self) -> None:
        self.running = False
        if self.geo is not None:
            self.geo.on_position_change = None
            self.geo.on_error = None
            with contextlib.suppress(Exception):
                self.geo.update()  # no handlers: the phone stops sending

    def _position(self, e) -> None:
        self._push(e.position)

    def _push(self, p) -> None:
        if not self.following or p is None or p.latitude is None or p.longitude is None:
            return
        self.last = {"latitude": float(p.latitude), "longitude": float(p.longitude), "altitude_m": p.altitude,
                     "speed_ms": p.speed, "course": p.heading, "accuracy_m": p.accuracy}
        target = self._target()
        if target:
            target.push(**self.last)

    def _error(self, e) -> None:
        _LOGGER.info("Phone location error: %s", e.data)
        self._state(False, str(e.data or ""))
        # e.g. location switched off: wait for it to come back
        self.running = False
        self._stop()
        self.sync(delay=RETRY_SECONDS)


def ios_settings(fg, background: bool, following: bool, guiding: bool):
    """iOS position-stream settings. iOS keeps the app running off screen while this stream runs with
    background updates allowed, so it costs battery all that time: it asks for GPS-class fixes only while the
    tracker or navigation needs them. Otherwise:

    - following (the phone's GPS is "my position"): about 100 m, mostly from Wi-Fi and the mobile network,
      a fix every 25 m moved – enough for the map and a fixed or slow station's beacon;
    - not following (another position source; the stream only keeps the app running): about 3 km and a fix
      every kilometre, the cheapest iOS has.

    Never paused by iOS when standing still: a paused app is suspended and comes back only when opened.
    Without background running no background updates, so iOS stops the stream when the app leaves the
    screen, as before."""
    if not background:
        return fg.GeolocatorIosConfiguration(accuracy=fg.GeolocatorPositionAccuracy.HIGH, distance_filter=0,
                                             allow_background_location_updates=False)
    if following and guiding:
        accuracy, meters = fg.GeolocatorPositionAccuracy.HIGH, 0
    elif following:
        accuracy, meters = fg.GeolocatorPositionAccuracy.MEDIUM, IOS_CALM_METERS
    else:
        accuracy, meters = fg.GeolocatorPositionAccuracy.LOWEST, IOS_IDLE_METERS
    return fg.GeolocatorIosConfiguration(
        accuracy=accuracy, distance_filter=meters,
        activity_type=fg.GeolocatorIosActivityType.OTHER,
        pause_location_updates_automatically=False,
        show_background_location_indicator=True,
        allow_background_location_updates=True,
    )


_BACKGROUND_SETTINGS = None


def background_settings(ft, fg):
    """Android position-stream settings that start the geolocator's foreground service.

    flet-geolocator 1.1.2 sends ForegroundNotificationConfiguration as a nested object, but its Dart side
    reads flat "foreground_notification_*" keys, so the service never started. These flat fields are what
    it reads. The service (with its notification and a wake lock) keeps the app, and so the radio link,
    running while it is not on screen.
    """
    global _BACKGROUND_SETTINGS
    if _BACKGROUND_SETTINGS is None:
        @ft.value
        class BackgroundSettings(fg.GeolocatorAndroidConfiguration):
            # None by default: Flet sends only values that differ from the default, so every value
            # given here goes out
            foreground_notification_title: str | None = None
            foreground_notification_text: str | None = None
            foreground_notification_channel_name: str | None = None
            foreground_notification_enable_wake_lock: bool | None = None
            foreground_notification_enable_wifi_lock: bool | None = None
            foreground_notification_set_ongoing: bool | None = None

        _BACKGROUND_SETTINGS = BackgroundSettings
    return _BACKGROUND_SETTINGS
