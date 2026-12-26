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
             version, then Moonraker (or standalone pushraker) restarts.
             One that can't be loaded, or with which standalone doesn't
             start, is taken back (putback.py)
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
import shutil
import subprocess
import sys
import urllib.request
from typing import Any, Dict, Optional, Tuple

from . import __version__, bootguard, i18n, lowprio, putback

PYPI = "https://pypi.org/pypi/pushraker/json"
INSTALLER = ("https://raw.githubusercontent.com/noon92/pushraker/"
             "v{version}/install/install.py")
# The installer's own marker (install/install.py MARKER)
INSTALL_MARKER = ".pushraker-install.json"
# What its updates are at, in its folder: a word (install.py's LOADER),
# then the update's version and why it didn't work, a line each
UPDATE_STATE = "update-state"
# The Snapmaker U1's extended firmware
FIRMWARE_DIRS = ("/usr/local/share/firmware-config/extended",)
TIMEOUT = 20.
# A new version that takes longer than this to load, tried before it is
# used, doesn't work (a small printer needs about 25 s)
LOAD_WAIT = 180.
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


# What the FLSUN T1's printer plugin leaves behind (platform/flsun/sync.sh)
FLSUN_STAMP = "/home/pi/printer_data/.pushraker_plugin_code"


def brings_macros(pkg: Optional[str] = None,
                  env: Optional[Dict[str, str]] = None,
                  firmware_dirs: Tuple[str, ...] = FIRMWARE_DIRS,
                  flsun: str = FLSUN_STAMP) -> bool:
    """Whether the way this pushraker came to the printer has Klipper load
    the macros from there: a firmware, Bespok3d, or a printer plugin
    (Zmod's, Kiln OS's: pushraker_extensions beside the package, which
    their Klipper files include). Not FLSUN's: it is laid out the same, but
    writes pushraker.cfg into the config folder, as the page does."""
    pkg = pkg or package_dir()
    return method(pkg, env, firmware_dirs) in ("firmware", "bespok3d") or \
        (not os.path.exists(flsun) and os.path.isfile(os.path.join(
            os.path.dirname(pkg), "pushraker_extensions", "moonraker",
            "pushraker.cfg")))


# Check for updates automatically: on unless this file exists (Pushraker ›
# About; load_auto points it at the data folder); what the last check found
auto = True
auto_file = ""
notified_file = ""
last: Dict[str, Any] = {}
# Why the last update didn't work: its version and the reason
failed: Tuple[str, str] = ("", "")
# The update that a restart is to bring in, and whether it is a security
# one: kept in the data folder, for the start that finds it taken back
tried_file = ""
tried: Tuple[str, bool] = ("", False)
# ...taken back by the installer's loader: its reason is in update.log
_undone = ""
# Whether it is time to say an update that was taken back (a while after
# the start: the installer has written why by then), and whether it was
# said. Until it is, each printer asks at its first ready: one whose
# settings weren't read yet couldn't say it
back_due = False
_back_said = False


def load_auto(folder: str) -> None:
    """Where the choice and the last version notified are kept."""
    global auto, auto_file, notified_file
    auto_file = os.path.join(folder, "no_update_check")
    notified_file = os.path.join(folder, "update_notified")
    auto = not os.path.exists(auto_file)
    global closed, closed_file, failed, tried_file, tried, _undone
    global back_due, _back_said
    back_due = _back_said = False
    tried_file = os.path.join(folder, "update_tried")
    tried, _undone = _read_tried(), ""
    told = os.environ.pop(putback.TOLD, "")
    if told:
        # (standalone, started again after an update that didn't start)
        failed = (told.partition("\n")[0], told.partition("\n")[2])
        log.warning("[pushraker] update to %s: it didn't start, so the "
                    "version before is back: %s", *failed)
    elif tried[0] and tried[0] != __version__:
        if _update_state()[0] == "failed":
            _undone = tried[0]
        else:
            forget_tried()      # (it never got as far as a start)
    closed_file = os.path.join(folder, "update_closed")
    try:
        with open(closed_file) as f:
            closed = f.read().strip()[:40]
    except OSError:
        closed = ""


def _read_tried() -> Tuple[str, bool]:
    try:
        with open(tried_file, encoding="utf-8") as f:
            version, _, kind = f.read(80).strip().partition(" ")
        return version, kind == "security"
    except (OSError, ValueError):
        return "", False


def _keep_tried(version: str) -> None:
    """Written before the restart that brings an update in."""
    if not tried_file:
        return
    security = last.get("latest") == version and last.get("security")
    try:
        with open(tried_file, "w", encoding="utf-8") as f:
            f.write(version + (" security" if security else "") + "\n")
    except OSError as e:
        log.warning("[pushraker] update: %s", i18n.in_english(e))


def forget_tried() -> None:
    global tried
    if tried[0] == __version__:
        return                  # (it runs, and can still be taken back)
    tried = ("", False)
    try:
        os.remove(tried_file)
    except OSError:
        pass


def back_said() -> None:
    """The update that was taken back has been said (or there is none, or
    the printer asked has Pushraker errors off): not again."""
    global _back_said
    _back_said = True
    forget_tried()


def taken_back() -> Tuple[str, str]:
    """An update that was in place and that this start found taken back:
    what to say of it in a Pushraker error, and why it was. Two empty
    texts: none, or said already."""
    version, why = _not_updated()
    if _back_said or not version or _installer is not None or \
            newer(__version__, version) or version == __version__:
        return "", ""
    key = "srv.upd.back.security" if tried == (version, True) \
        else "srv.upd.back"
    return i18n.t(key, version=version,
                  current=__version__.split("+")[0]), why.rstrip(".")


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
    no, why = _not_updated()
    waits = ""
    if not no and not installer_running():
        # (Moonraker started again since, or never did: _installer is gone,
        # or ended well)
        state, was, reason = _update_state(pkg)
        if state == "failed":
            no, why = was, reason
        elif state == "staged":
            waits = was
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
            # The last update, when it didn't work: why; or that it waits
            "failed": i18n.t("srv.upd.failed", version=no, why=why)
            if no else i18n.t("srv.upd.staged", version=waits)
            if waits else "",
            "error": error}


# Standalone: the copy of the version before, and the version it was made
# for (restart_self)
_kept: Tuple[str, str] = ("", "")


def _keep() -> str:
    """This version copied beside itself ("": nothing of pip's to keep, or
    a folder only another user can write to, where pip puts the new one
    elsewhere)."""
    if method() != "pip":
        return ""
    try:
        return putback.keep(os.path.dirname(package_dir()))
    except PermissionError:
        return ""


class _Refused(Exception):
    """An update that didn't go in: (its text's key, why). Worded once the
    version before is back, with its texts."""


def _loads(standalone: bool) -> None:
    """The version pip installed can be loaded, tried in a Python of its
    own; _Refused: it can't. Not where memory is short."""
    if 0 <= bootguard.free_mb() < bootguard.MIN_FREE_MB:
        return
    # (names that every later version has to keep)
    code = "import pushraker.standalone.host" if standalone else \
        "import pushraker.component as c; c.load_component"
    try:
        r = subprocess.run([sys.executable, "-c", code],
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                           universal_newlines=True, timeout=LOAD_WAIT,
                           **lowprio.started())
    except subprocess.TimeoutExpired as e:
        raise _Refused("srv.upd.failed", str(e))
    if r.returncode != 0:
        said = r.stderr.strip().splitlines()
        raise _Refused("srv.upd.failed",
                       said[-1] if said else f"exit {r.returncode}")


def _pip(version: str, standalone: bool = False) -> None:
    global _kept, failed
    failed, _kept = ("", ""), ("", "")
    kept, done = _keep(), False
    # (with what standalone needs: a version can need more than the one
    # before)
    extra = "[standalone]" if standalone else ""
    try:
        _pip_run(version, extra)
        done = True
        _loads(standalone)
    except BaseException as e:
        if kept:
            putback.put_back(kept)
        elif done and method() == "pip":
            # (it went into this user's own folder, over the shared one)
            try:
                _pip_run(__version__, extra)
            except _Refused as no:
                log.warning("[pushraker] %s not put back: %s", __version__,
                            no.args[1])
        if isinstance(e, _Refused):
            key, why = e.args
            raise RuntimeError(i18n.t(key, version=version, why=why))
        raise
    if standalone:
        _kept = (kept, version)
    elif kept:
        shutil.rmtree(kept, ignore_errors=True)


def _pip_run(version: str, extra: str) -> None:
    r = subprocess.run(
        [sys.executable, "-m", "pip", "install", "--upgrade",
         "--disable-pip-version-check", f"pushraker{extra}=={version}"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        universal_newlines=True, timeout=900, **lowprio.started())
    if r.returncode != 0:
        tail = " ".join(r.stdout.strip().splitlines()[-3:])
        raise _Refused("srv.upd.pip", tail)


async def pip_install(version: str, standalone: bool = False) -> None:
    """pip installs version (into the Python running pushraker). When that
    fails, or the version can't be loaded, the one before is back."""
    await lowprio.run(_pip, version, standalone)


# The installer started from here, its version and its log
_installer: Optional["subprocess.Popen[bytes]"] = None
_installing: Tuple[str, str] = ("", "")


def installer_running() -> bool:
    return _installer is not None and _installer.poll() is None


def _not_updated() -> Tuple[str, str]:
    """The version the last update was to and why it didn't work, or two
    empty texts."""
    if _installer is None and _undone:
        _word, _version, why = _update_state()
        if why:
            return _undone, why
        version, out = _undone, os.path.join(installer_dir(), "update.log")
        code = 1
    elif _installer is None or not _installer.poll():
        return failed
    else:
        (version, out), code = _installing, _installer.returncode
    try:
        with open(out, encoding="utf-8", errors="replace") as f:
            said = f.read()[-4000:]
    except OSError:
        said = ""
    # (install.py ends with its reason, after a ⚠️)
    why = " ".join(said.rpartition("⚠️")[2].split())
    return version, why[-500:] or f"exit {code}"


def _update_state(pkg: Optional[str] = None) -> Tuple[str, str, str]:
    """What install.py and its loader wrote about the last update: a word
    ("failed", "staged"...), the update's version and why it failed."""
    folder = installer_dir(pkg)
    if not folder:
        return "", "", ""
    try:
        with open(os.path.join(folder, UPDATE_STATE), encoding="utf-8",
                  errors="replace") as f:
            said = f.read(2000).split("\n")
    except OSError:
        said = []
    word, version, why = (said + ["", "", ""])[:3]
    return word.strip(), version.strip(), why.strip()


def _start_installer(version: str, opener: Any = None) -> str:
    global _installer, _installing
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
    _keep_tried(version)
    # Its own session: it outlives the Moonraker it restarts
    with open(out, "w") as f:
        _installer = subprocess.Popen(
            [sys.executable, script, "--version", version,
             "--install-dir", folder],
            stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT,
            cwd=folder, start_new_session=True,
            close_fds=True, **lowprio.started())
    _installing = (version, out)
    return out


async def start_installer(version: str, opener: Any = None) -> str:
    """The installer (from the release's tag on GitHub) runs again with
    version: it restarts Moonraker itself. Returns its log's path."""
    return await lowprio.run(_start_installer, version, opener)


def restart_self() -> None:
    """Standalone: this process starts again as itself (after pip), by way
    of the version before, which comes back when the new one doesn't start
    (putback.py)."""
    kept, version = _kept
    way = os.path.join(kept, "pushraker", "putback.py")
    args = [sys.executable] + (
        [way, version] if kept and os.path.isfile(way)
        else ["-m", "pushraker"]) + sys.argv[1:]
    if version:
        _keep_tried(version)
    log.info("restarting: %s", " ".join(args))
    os.execv(sys.executable, args)
