"""Raspberry Pi station server: "Update" in the web installs the new version itself.

The release's Python package (aprs_kiss-X.Y.Z-py3-none-any.whl) is downloaded, checked against the SHA-256
GitHub publishes, and installed with pip into the server's own virtual environment (/opt/aprs-kiss/venv, owned
by the Pi's user, as packaging/raspberry/install.sh makes it: no root needed). Then the server ends and systemd
starts it again (Restart=always) – the new version. Settings and data are elsewhere and stay.

Only a server installed by the Raspberry Pi installer and run by systemd updates itself; elsewhere the release
page opens as before.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from . import updates

_LOGGER = logging.getLogger(__name__)

SUFFIX = "-py3-none-any.whl"
FOLDER = "aprs-kiss-updates"
PIP_TIMEOUT = 20 * 60  # seconds: a Pi 3 building nothing still takes a few minutes
# piwheels builds flet-web from its source package, which leaves the web app out (the installer says more)
WEB_OK = ("from pathlib import Path; from flet_web import get_package_web_dir as d; "
          "raise SystemExit(not (Path(d()) / 'index.html').is_file())")


def installed_by_pi_installer() -> bool:
    """The server runs from the installer's virtual environment, under systemd, and may write there."""
    if sys.platform != "linux" or sys.prefix == sys.base_prefix:
        return False
    prefix = Path(sys.prefix)
    marked = os.environ.get("APRS_KISS_SELF_UPDATE") == "1" or (prefix.parent / "usb-reset").is_file()
    return bool(marked and os.environ.get("INVOCATION_ID") and os.access(prefix, os.W_OK))


def available(state: updates.UpdateState) -> bool:
    """Can this server install the update itself (a release with the .whl and its SHA-256)?"""
    return bool(state.available and state.whl_url and state.whl_sha256.startswith("sha256:")
                and installed_by_pi_installer())


def cache_folder() -> Path:
    return Path(tempfile.gettempdir()) / FOLDER


def clean(folder: Path | None = None) -> None:
    """Remove packages that are not newer than this version (the update went in)."""
    try:
        folder = folder or cache_folder()
        if not folder.is_dir():
            return
        for path in folder.glob(f"*{SUFFIX}*"):
            m = re.search(r"-(\d+(?:\.\d+)+)" + re.escape(SUFFIX) + "$", path.name)
            if path.name.endswith(".part") or not m or not updates.is_newer(m.group(1)):
                path.unlink(missing_ok=True)
    except OSError as err:
        _LOGGER.debug("Update cache: %s", err)


def _run(args: list[str], env: dict | None = None) -> None:
    done = subprocess.run(args, capture_output=True, text=True, timeout=PIP_TIMEOUT, check=False,  # noqa: S603
                          env={**os.environ, **(env or {})})
    if done.returncode:
        lines = [ln for ln in (done.stderr or done.stdout or "").splitlines() if ln.strip()]
        raise OSError(lines[-1] if lines else f"exit {done.returncode}")


def install(path: Path) -> None:
    """pip installs the checked package into this virtual environment (blocking: run it in a thread)."""
    py = sys.executable
    _LOGGER.info("Installing %s", path.name)
    _run([py, "-m", "pip", "install", "-q", "--disable-pip-version-check", "--upgrade",
          f"aprs-kiss[server] @ {path.resolve().as_uri()}"])
    if subprocess.run([py, "-c", WEB_OK], capture_output=True, timeout=60, check=False).returncode:  # noqa: S603
        version = subprocess.run([py, "-c", "from importlib.metadata import version; print(version('flet-web'))"],
                                 capture_output=True, text=True, timeout=60, check=False).stdout.strip()  # noqa: S603
        _run([py, "-m", "pip", "install", "-q", "--disable-pip-version-check", "--index-url",
              "https://pypi.org/simple", "--only-binary=:all:", "--force-reinstall", "--no-deps",
              "--no-cache-dir", f"flet-web=={version}" if version else "flet-web"], env={"PIP_CONFIG_FILE": os.devnull})
        if subprocess.run([py, "-c", WEB_OK], capture_output=True, timeout=60, check=False).returncode:  # noqa: S603
            raise OSError("flet-web has no web app")


async def restart(engine=None, delay: float = 2.0) -> None:
    """The engine stopped (everything saved), then the process ends: systemd starts the new version."""
    await asyncio.sleep(delay)  # the browsers see the last message
    if engine is not None:
        with contextlib.suppress(Exception):
            await asyncio.wait_for(engine.stop(), 15)
    _LOGGER.info("Restarting into the new version")
    logging.shutdown()
    os._exit(0)
