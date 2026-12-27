# The Mac app freezes while its window is hidden

Looked into on 27 December 2026 with 2.16.1 beta plus open branches. Nothing has been changed yet. The cause below is
likely, not proven: a full freeze was not reproduced in the app itself.

## Short answer

The app goes on redrawing its window when nobody can see it, and macOS runs a hidden app at its lowest priority. A
redraw that is short in front can then take 10 seconds or more. Drawing and the radio share one thread, so meanwhile
the app cannot digipeat, acknowledge packets or answer messages.

## What the log shows

`app.log` has nine "The app is stuck for … s", from 23 to 27 December.

- All nine came with the window hidden (8) or not in front (1).
- In eight the main thread was in Flet's comparison of the screen (`refresh_now` → `update_shown` → `page.update` →
  `object_patch.py`), started by `_flush` or `_tick`. The ninth was reading from a socket.
- "The app runs again" followed 5 to 7 seconds after each.
- Older builds had them too; the map list fix (#135) is not the cause.

## Why

**It draws while hidden.** `App.screen_hidden()` is true for phones only: "A computer's window behind others goes on
drawing." So `refresh_now()` runs at least every 5 s (`TICK_SECONDS`), and 0.25 s after new packets, on a hidden Mac
window too. Flet goes through every control it is given each time.

**macOS slows it down.** The running app had priority 4, the lowest, with its window hidden. That fits App Nap. A small
Python test of the same work on an M3 Max, started with `taskpolicy -b` (not App Nap itself, but the same priority):

| | Median | Worst |
|---|---|---|
| normal | 35 ms | 37 ms |
| lowest priority | 85 ms | 193 ms |
| lowest priority, eight other background programs busy | 465 ms | 524 ms |

**Backups may add to it.** Time Machine was running in six of the nine freezes. Backups ran 39 % of the time, so that
can partly be chance.

## Proposed fix

1. **No drawing while the window is hidden, on computers too.** Flutter sends the lifecycle state *hide* when a Mac
   window is minimized, hidden or fully covered, and *show* when it can be seen again (seen in the log: *hide* is
   always followed by *show*). `_lifecycle` keeps this in `_foreground` already and redraws at once on *show*. A partly
   covered window (*inactive*) goes on drawing.
2. **Ask macOS not to nap the app:** `NSProcessInfo beginActivityWithOptions:reason:` through `ctypes`, as
   `ios_notify.py` does for notifications, or a key in `Info.plist` through `[tool.flet.macos.info]`. To be tried which
   of them works. The Mac may still go to sleep as a whole.

## To look at when doing it

- `screen_hidden()` is also used by `phone_gps.py`, `ios_notify.py`, `views/map.py`, `views/monitor.py` and
  `views/aircraft.py`. The first two are for phones and must not change.
- What must go on unseen: notifications, sounds, navigation (`refresh_hidden`), the station server in a browser.
- Windows and Linux: when *hide* comes there has not been checked.
- Drawing on in the background is the project's choice (Russell Thomas's change for phones, 5b26b095), so the pull
  request has to say why.
- Tests: `test_background_screen.py`. Then a Mac build with its window hidden, a separate data folder and nothing on the
  air: look at the priority (`ps -o pri= -p <pid>`), the processor time used, and the log for "stuck".

Also seen, not looked into: the app held about 800 MB of memory after an hour, 1.4 GB at its peak.
