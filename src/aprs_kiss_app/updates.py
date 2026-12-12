"""Is there a newer release on GitHub? Asked at most once a day, standard library only.

Only the public "latest release" of the repository is fetched; nothing about the user is sent.
"""

from __future__ import annotations

import json
import logging
import math
import re
import ssl
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from aprs_kiss_core.config import VERSION

_LOGGER = logging.getLogger(__name__)

LATEST_URL = "https://api.github.com/repos/michalsiman/aprs-kiss-app/releases/latest"
ALL_URL = "https://api.github.com/repos/michalsiman/aprs-kiss-app/releases?per_page=20"  # with the betas
RELEASES_URL = "https://github.com/michalsiman/aprs-kiss-app/releases/latest"
CHECK_EVERY = 24 * 3600
RECHECK_NO_APK = 600  # seconds: a release seen without its .apk is checked again soon
WAKE_EVERY = 3600  # seconds: while the app runs, it looks this often whether a day has passed since the last check
TIMEOUT = 10


def parse_version(text: str) -> tuple[int, ...]:
    """'v0.1.10' → (0, 1, 10); anything after the numbers (-beta) is ignored."""
    m = re.match(r"v?(\d+(?:\.\d+)*)", (text or "").strip(), re.I)
    return tuple(int(p) for p in m.group(1).split(".")) if m else ()


def is_newer(candidate: str, current: str = VERSION) -> bool:
    a, b = parse_version(candidate), parse_version(current)
    return bool(a) and a > b


@dataclass
class UpdateState:
    last_check: float = 0.0
    latest: str = ""  # newest version seen on GitHub
    url: str = RELEASES_URL
    notified: str = ""  # version the user was already told about
    error: str = ""
    apk_url: str = ""  # the Android package of the latest release, downloaded straight away on a phone
    apk_sha256: str = ""  # its SHA-256 as GitHub publishes it ("sha256:…"); the download is checked against it
    apk_size: int = 0
    win_url: str = ""  # the Windows installer of the latest release (…-windows-x64-setup.exe), for desktop_update
    win_sha256: str = ""
    win_size: int = 0
    whl_url: str = ""  # the Python package of the latest release (…-py3-none-any.whl), for pi_update
    whl_sha256: str = ""
    whl_size: int = 0

    @property
    def available(self) -> bool:
        return is_newer(self.latest)


def _path(folder: Path) -> Path:
    return folder / "update.json"


def load(folder: Path) -> UpdateState:
    try:
        data = json.loads(_path(folder).read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return UpdateState()
        state = UpdateState(**{k: v for k, v in data.items() if k in UpdateState.__dataclass_fields__})
        if (
            not isinstance(state.last_check, (int, float))
            or isinstance(state.last_check, bool)
            or not math.isfinite(state.last_check)
        ):
            state.last_check = 0.0
        return state
    except (OSError, ValueError, TypeError, AttributeError):
        return UpdateState()


def save(folder: Path, state: UpdateState) -> None:
    try:
        folder.mkdir(parents=True, exist_ok=True)
        path = _path(folder)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state.__dict__), encoding="utf-8")
        tmp.replace(path)
    except OSError as err:
        _LOGGER.debug("Could not save the update state: %s", err)


def _tls() -> ssl.SSLContext:
    """Certificate checking that also works on Android and iOS, where Python finds no system CA list."""
    try:
        import certifi  # noqa: PLC0415

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def _get(url: str):
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json",
                                               "User-Agent": f"aprs-kiss/{VERSION}"})
    with urllib.request.urlopen(req, timeout=TIMEOUT, context=_tls()) as resp:  # noqa: S310 - fixed https URL
        return json.loads(resp.read().decode("utf-8"))


def newest(releases: list) -> dict:
    """The highest version among the published releases, betas (pre-releases) included."""
    if not isinstance(releases, list):
        raise ValueError("no releases")
    found = [r for r in releases if isinstance(r, dict) and not r.get("draft") and parse_version(r.get("tag_name", ""))]
    if not found:
        raise ValueError("no releases")
    return max(found, key=lambda r: parse_version(r["tag_name"]))


def _asset(assets, suffix: str) -> tuple[str, str, int]:
    """(download url, "sha256:…" or "", size) of the release asset whose name ends with `suffix`."""
    found = next((a for a in (assets if isinstance(assets, list) else [])
                  if isinstance(a, dict) and str(a.get("name", "")).endswith(suffix)), {})
    sha = str(found.get("digest") or "")
    size = found.get("size") if isinstance(found.get("size"), int) else 0
    return str(found.get("browser_download_url") or ""), sha if sha.startswith("sha256:") else "", size


def fetch_latest(beta: bool = False) -> tuple[str, str, str, str, int, str, str, int, str, str, int]:
    """(version, page url, Android package url, its SHA-256, its size, Windows installer url, its SHA-256, its
    size, Python package url, its SHA-256, its size) of the latest release (with `beta`, of the newest one including betas). Raises OSError/ValueError."""
    data = newest(_get(ALL_URL)) if beta else _get(LATEST_URL)
    if not isinstance(data, dict):
        raise ValueError("unexpected response")
    apk, sha, size = _asset(data.get("assets"), "-android.apk")
    win = _asset(data.get("assets"), "-windows-x64-setup.exe")
    whl = _asset(data.get("assets"), "-py3-none-any.whl")
    tag = str(data.get("tag_name") or "").strip().lstrip("vV")
    parts = parse_version(tag)
    if not parts:
        raise ValueError("no release version")
    version = ".".join(str(n) for n in parts) + (" beta" if "beta" in tag else "")
    return version, str(data.get("html_url") or RELEASES_URL), apk, sha, size, *win, *whl


def check(folder: Path, force: bool = False, now: float | None = None, beta: bool = False) -> UpdateState:
    """Ask GitHub if the last check is older than a day (or `force`). Blocking: run it in a thread."""
    state = load(folder)
    now = time.time() if now is None else now
    if not force and state.last_check and 0 <= now - state.last_check < CHECK_EVERY:
        return state
    try:
        found = fetch_latest(beta)
        state.latest, state.url, state.apk_url = found[:3]
        state.apk_sha256, state.apk_size = (found[3], found[4]) if len(found) > 4 else ("", 0)
        state.win_url, state.win_sha256, state.win_size = found[5:8] if len(found) > 7 else ("", "", 0)
        state.whl_url, state.whl_sha256, state.whl_size = found[8:11] if len(found) > 10 else ("", "", 0)
        state.error = ""
    except (OSError, ValueError) as err:
        state.error = str(err) or type(err).__name__
        _LOGGER.debug("Update check failed: %s", state.error)
    state.last_check = now
    if not state.error and state.available and not state.apk_url:
        # a new release without its Android package yet (the release job uploads it a moment later, or the
        # Android build failed and runs again): looked at again in 10 minutes, not in a day
        state.last_check = now - CHECK_EVERY + RECHECK_NO_APK
    save(folder, state)
    return state
