# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Updating pushraker itself from its settings page.

How it can be updated depends on how it was installed (method()):

  firmware   part of the printer's firmware (the Snapmaker U1's extended
             firmware): updates come with the firmware
  bespok3d   a Bespok3d package: updated in the Bespok3d app
  installer  install/install.py (the one-command installer, e.g. the
             Creality Hi): the installer runs again, detached, with the
             new version; it restarts Moonraker and rolls back if
             pushraker doesn't load
  pip        pip (on a printer, or standalone): pip installs the new
             version, then Moonraker (or standalone pushraker) restarts
  docker     pushraker's Docker image: the commands to run
  source     a checkout of the repository: git

PUSHRAKER_INSTALLED_BY (an environment variable) names the method for an
install this can't tell apart (another firmware's package, say).
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import sys
import urllib.request
from typing import Any, Dict, Optional, Tuple

from . import __version__, i18n, lowprio

PYPI = "https://pypi.org/pypi/pushraker/json"
INSTALLER = ("https://raw.githubusercontent.com/noon92/pushraker/"
             "v{version}/install/install.py")
# The installer's own marker (install/install.py MARKER)
INSTALL_MARKER = ".pushraker-install.json"
# The Snapmaker U1's extended firmware
FIRMWARE_DIRS = ("/usr/local/share/firmware-config/extended",)
TIMEOUT = 20.
# Where a newer release on PyPI is one the user can install now
CHECKABLE = ("pip", "installer", "docker", "bespok3d")
METHODS = ("firmware", "bespok3d", "installer", "pip", "docker", "source")
DOCKER_COMMANDS = (
    "docker rm -f pushraker\n"
    "docker build -t pushraker https://github.com/noon92/pushraker.git\n"
    "docker run -d --name pushraker --network host -v pushraker-data:/data "
    "--restart unless-stopped pushraker")
# A release whose GitHub title says "(security)" is a security update
GITHUB_RELEASE = ("https://api.github.com/repos/noon92/pushraker/releases/"
                  "tags/v{version}")
# Check for updates automatically (About): at start, then once a day
AUTO_EVERY = 24 * 3600.
AUTO_FIRST = 120.       # after start: not while the printer is starting up
# How to update, for the notification (by install method)
# (its text by key: i18n.py)
HOW = {"pip": "srv.upd.how.pip", "installer": "srv.upd.how.pip",
       "docker": "srv.upd.how.docker", "bespok3d": "srv.upd.how.bespok3d",
       "source": "srv.upd.how.git"}
RX_VERSION = re.compile(r"^\d+(\.\d+){1,3}$")

log = logging.getLogger(__name__)


def package_dir() -> str:
    return os.path.dirname(os.path.abspath(__file__))


def installer_dir(pkg: Optional[str] = None) -> str:
    """The installer's folder (pushraker-install/), when this package is
    one it unpacked (<folder>/lib/pushraker): else ""."""
    pkg = pkg or package_dir()
    lib = os.path.dirname(pkg)
    folder = os.path.dirname(lib)
    if os.path.basename(lib) == "lib" and \
            os.path.isfile(os.path.join(folder, INSTALL_MARKER)):
        return folder
    return ""


def method(pkg: Optional[str] = None,
           env: Optional[Dict[str, str]] = None,
           firmware_dirs: Tuple[str, ...] = FIRMWARE_DIRS) -> str:
    """How this pushraker was installed (one of METHODS)."""
    env = os.environ if env is None else env
    pkg = pkg or package_dir()
    named = str(env.get("PUSHRAKER_INSTALLED_BY") or "").strip().lower()
    if named in METHODS:
        return named
    if env.get("PUSHRAKER_DOCKER") == "1":
        return "docker"
    if installer_dir(pkg):
        return "installer"
    # Bespok3d links the package from its own files/site-packages
    real = os.path.realpath(pkg).replace(os.sep, "/")
    if "/files/site-packages/" in real:
        return "bespok3d"
    if os.path.isdir(os.path.join(os.path.dirname(os.path.dirname(pkg)),
                                  ".git")):
        return "source"
    if any(os.path.isdir(d) for d in firmware_dirs):
        return "firmware"
    return "pip"


# Check for updates automatically: on unless this file exists (Pushraker ›
# About; load_auto points it at the data folder); what the last check found
auto = True
auto_file = ""
notified_file = ""
last: Dict[str, Any] = {}


def load_auto(folder: str) -> None:
    """Where the choice and the last version notified are kept."""
    global auto, auto_file, notified_file
    auto_file = os.path.join(folder, "no_update_check")
    notified_file = os.path.join(folder, "update_notified")
    auto = not os.path.exists(auto_file)
    global closed, closed_file
    closed_file = os.path.join(folder, "update_closed")
    try:
        with open(closed_file) as f:
            closed = f.read().strip()[:40]
    except OSError:
        closed = ""


def set_auto(on: bool) -> None:
    global auto
    auto = bool(on)
    if not auto_file:
        return
    try:
        if auto:
            if os.path.exists(auto_file):
                os.remove(auto_file)
        else:
            os.makedirs(os.path.dirname(auto_file), exist_ok=True)
            with open(auto_file, "w") as f:
                f.write("Check for updates automatically: off\n")
    except OSError as e:
        log.warning("[pushraker] update check setting: %s", i18n.in_english(e))


def notified() -> str:
    """The last version a notification went out for."""
    try:
        with open(notified_file, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def mark_notified(version: str) -> None:
    try:
        os.makedirs(os.path.dirname(notified_file), exist_ok=True)
        with open(notified_file, "w", encoding="utf-8") as f:
            f.write(version + "\n")
    except OSError as e:
        log.warning("[pushraker] update check: %s", i18n.in_english(e))


def checks_itself(how: str = "") -> bool:
    """Where Pushraker checks for its own updates (not where the firmware
    brings it)."""
    return (how or method()) in CHECKABLE


_RX_KEY = re.compile(r"^(\d+(?:\.\d+){0,3})(?:(a|b|rc)(\d+))?$")
_PRE = {"a": 0, "b": 1, "rc": 2}


def _key(v: str) -> Tuple[int, ...]:
    """A version for comparing: its numbers (up to four), then where it
    stands before its release: a beta (0.5.0b1) is older than 0.5.0 and
    newer than 0.4.8. Anything else: ValueError."""
    m = _RX_KEY.match(v.split("+")[0])
    if not m:
        raise ValueError(v)
    rel = [int(x) for x in m.group(1).split(".")]
    rel += [0] * (4 - len(rel))
    pre = (_PRE[m.group(2)], int(m.group(3))) if m.group(2) else (3, 0)
    return tuple(rel) + pre


def newer(latest: str, current: str = __version__) -> bool:
    try:
        return _key(latest) > _key(current)
    except ValueError:
        return False


def _fetch_latest(opener: Any = None) -> str:
    opener = opener or urllib.request.urlopen
    with opener(PYPI, timeout=TIMEOUT) as r:
        v = str(json.loads(r.read().decode("utf-8"))["info"]["version"])
    if not RX_VERSION.match(v):
        raise ValueError(i18n.t("srv.upd.odd", version=f'{v!r}'))
    return v


async def latest(opener: Any = None) -> str:
    """The newest release on PyPI."""
    return await lowprio.run(_fetch_latest, opener)


def _fetch_info(opener: Any = None) -> Dict[str, Any]:
    """The newest release: its version, its date (PyPI) and whether it is
    a security update (its GitHub release's title says "(security)")."""
    opener = opener or urllib.request.urlopen
    with opener(PYPI, timeout=TIMEOUT) as r:
        d = json.loads(r.read().decode("utf-8"))
    v = str(d["info"]["version"])
    if not RX_VERSION.match(v):
        raise ValueError(i18n.t("srv.upd.odd", version=f'{v!r}'))
    files = (d.get("releases") or {}).get(v) or d.get("urls") or []
    date = str((files[0] if files else {}).get("upload_time") or "")[:10]
    security = False
    try:
        with opener(GITHUB_RELEASE.format(version=v), timeout=TIMEOUT) as r:
            title = str(json.loads(r.read().decode("utf-8")).get("name")
                        or "")
        security = "(security)" in title.lower()
    except Exception as e:
        log.info("[pushraker] update check: release title: %s", i18n.in_english(e))
    return {"latest": v, "date": date, "security": security}


async def check(opener: Any = None) -> Dict[str, Any]:
    """Asks PyPI (and GitHub) now; kept as `last` for the page."""
    import time
    info = await lowprio.run(_fetch_info, opener)
    last.clear()
    last.update(info, checked=time.time())
    return info


# The banner closed for this version ("skip this version"): kept, so it
# stays closed after a restart; a newer version shows the banner again,
# and so does Check for updates ("": forgotten)
closed = ""
closed_file = ""


def close_banner(version: str) -> None:
    global closed
    closed = str(version or "")[:40]
    if not closed_file:
        return
    try:
        if closed:
            with open(closed_file, "w") as f:
                f.write(closed)
        elif os.path.exists(closed_file):
            os.remove(closed_file)
    except OSError:
        pass


def status(latest_version: str = "", error: str = "",
           pkg: Optional[str] = None) -> Dict[str, Any]:
    """What the About tab shows. Without latest_version: what the last
    automatic check found (the banner)."""
    how = method(pkg)
    latest_version = latest_version or str(last.get("latest") or "")
    return {"version": __version__, "method": how,
            "latest": latest_version,
            "date": str(last.get("date") or "")
            if latest_version == last.get("latest") else "",
            "security": bool(last.get("security"))
            if latest_version == last.get("latest") else False,
            "auto": auto, "auto_offered": checks_itself(how),
            "closed": closed,
            "newer": bool(latest_version) and newer(latest_version),
            "can_update": how in ("pip", "installer"),
            # Check for updates: only where the user can get the new
            # version now (not a firmware that may not have it yet)
            "checkable": how in CHECKABLE,
            "commands": DOCKER_COMMANDS if how == "docker" else "",
            "error": error}


def _pip(version: str) -> None:
    r = subprocess.run(
        [sys.executable, "-m", "pip", "install", "--upgrade",
         "--disable-pip-version-check", f"pushraker=={version}"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        universal_newlines=True, preexec_fn=lowprio.preexec, timeout=900)
    if r.returncode != 0:
        tail = " ".join(r.stdout.strip().splitlines()[-3:])
        raise RuntimeError(i18n.t("srv.upd.pip", version=version, why=tail))


async def pip_install(version: str) -> None:
    """pip installs version (into the Python running pushraker)."""
    await lowprio.run(_pip, version)


def _start_installer(version: str, opener: Any = None) -> str:
    folder = installer_dir()
    if not folder:
        raise RuntimeError(i18n.t("srv.upd.folder"))
    opener = opener or urllib.request.urlopen
    with opener(INSTALLER.format(version=version), timeout=TIMEOUT) as r:
        code = r.read()
    script = os.path.join(folder, "install-update.py")
    with open(script, "wb") as f:
        f.write(code)
    out = os.path.join(folder, "update.log")
    # Its own session: it outlives the Moonraker it restarts
    with open(out, "w") as f:
        subprocess.Popen(
            [sys.executable, script, "--version", version],
            stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT,
            cwd=folder, start_new_session=True,
            preexec_fn=lowprio.preexec, close_fds=True)
    return out


async def start_installer(version: str, opener: Any = None) -> str:
    """The installer (from the release's tag on GitHub) runs again with
    version: it restarts Moonraker itself. Returns its log's path."""
    return await lowprio.run(_start_installer, version, opener)


def restart_self() -> None:
    """Standalone: this process starts again as itself (after pip)."""
    args = [sys.executable, "-m", "pushraker"] + sys.argv[1:]
    log.info("restarting: %s", " ".join(args))
    os.execv(sys.executable, args)
