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
             One that can't be loaded, or with which standalone or
             Moonraker doesn't start, is taken back (putback.py)
  docker     pushraker's Docker image: the commands to run
  source     a checkout of the repository: git

PUSHRAKER_INSTALLED_BY (an environment variable) names the method for an
install this can't tell apart (another firmware's package, say).
"""

from __future__ import annotations

import ast
import asyncio
import hashlib
import json
import logging
import os
import re
import subprocess
import sys
import time
import urllib.request
from typing import (Any, Awaitable, Callable, Dict, List, Optional, Sequence,
                    Set, Tuple)

from . import (__version__, bootguard, diskroom, i18n, lowprio, putback,
               versions)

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
# (each only when the one before worked: the old container stays while the new
# image isn't there)
DOCKER_COMMANDS = (
    "docker pull {image} &&\n"
    "docker rm -f pushraker &&\n"
    "docker run -d --name pushraker --network host -v pushraker-data:/data "
    "--restart unless-stopped {image}")
# The ready-made image (.github/workflows/docker.yml): without a version, the
# newest finished one
DOCKER_IMAGE = "ghcr.io/noon92/pushraker"
# A release whose GitHub title says "(security)" is a security update
GITHUB_RELEASE = ("https://api.github.com/repos/noon92/pushraker/releases/"
                  "tags/v{version}")
# Check for updates automatically (About): at start, then once a day
AUTO_EVERY = 24 * 3600.
HELD_EVERY = 600.       # is Do not disturb over that held one back?
AUTO_FIRST = 120.       # after start: not while the printer is starting up
# How to update, for the notification (by install method)
# (its text by key: i18n.py)
HOW = {"pip": "srv.upd.how.pip", "installer": "srv.upd.how.pip",
       "docker": "srv.upd.how.docker", "bespok3d": "srv.upd.how.bespok3d",
       "source": "srv.upd.how.git"}
# Why an update by pip was taken back on a printer (putback.py)
WHY = {"srv.upd.why.cut", "srv.upd.why.early", "srv.upd.why.hung"}
RX_VERSION = re.compile(r"^\d+(\.\d+){1,3}((b|rc)\d+)?$")
RX_BETA = re.compile(r"(b|rc)\d+$")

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
# (a printer, pip: what putback.py wrote about an update it took back)
told_file = ""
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
    global told_file
    global back_due, _back_said
    back_due = _back_said = False
    tried_file = os.path.join(folder, "update_tried")
    tried, _undone = _read_tried(), ""
    if method() == "pip":
        # (done before an update can be asked for)
        putback.tidy(os.path.dirname(package_dir()))
    told_file = os.path.join(folder, putback.TOLD_FILE)
    told = os.environ.pop(putback.TOLD, "") or _read_told()
    if told:
        # (started again after an update by pip that didn't start)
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


def _read_told() -> str:
    try:
        with open(told_file, encoding="utf-8", errors="replace") as f:
            return f.read(1000).strip()
    except (OSError, ValueError):
        return ""


def _forget_told() -> None:
    try:
        if told_file:
            os.remove(told_file)
    except OSError:
        pass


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
    _forget_told()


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


def notified(security: bool = False) -> str:
    """The last version a notification went out for; security: the last
    one it was called a security update for (in a file of its own: an
    earlier Pushraker reads the first whole)."""
    try:
        with open(notified_file + (".security" if security else ""),
                  encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def mark_notified(version: str, security: bool = False) -> None:
    try:
        os.makedirs(os.path.dirname(notified_file), exist_ok=True)
        for end in ("", ".security") if security else ("",):
            with open(notified_file + end, "w", encoding="utf-8") as f:
                f.write(version + "\n")
    except OSError as e:
        log.warning("[pushraker] update check: %s", i18n.in_english(e))


def checks_itself(how: str = "") -> bool:
    """Where Pushraker checks for its own updates (not where the firmware
    brings it)."""
    return (how or method()) in CHECKABLE


def newer(latest: str, current: str = __version__) -> bool:
    return versions.newer(latest, current)


def _newest(d: Dict[str, Any], current: str = "") -> str:
    """The newest release, from PyPI's answer: the newest finished one;
    whoever has a beta is told of a newer beta too (a security update can
    be one)."""
    v = str(d["info"]["version"])
    if RX_BETA.search((current or __version__).split("+")[0]):
        for x, files in (d.get("releases") or {}).items():
            if RX_VERSION.match(str(x)) and files and not all(
                    f.get("yanked") for f in files) and newer(x, v):
                v = str(x)
    return v


def _fetch_latest(opener: Any = None) -> str:
    opener = opener or urllib.request.urlopen
    with opener(PYPI, timeout=TIMEOUT) as r:
        v = _newest(json.loads(r.read().decode("utf-8")))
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
    v = _newest(d)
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


async def day(tell: Callable[[bool], Awaitable[None]],
              held: Callable[[], Set[Any]]) -> None:
    """The automatic check, then a day's wait. tell(True) looks and notifies;
    tell(False) only notifies of what was found, once a destination's Do not
    disturb (held: whose holds now) is over: a check that is always at the
    same time of the night would never get through."""
    if auto:
        await tell(True)
    was, end = held(), time.monotonic() + AUTO_EVERY
    while time.monotonic() < end:
        left = end - time.monotonic()
        await asyncio.sleep(min(left, HELD_EVERY) if was else left)
        now = held() if was else was
        if was - now and auto:
            await tell(False)
        was = now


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
            "commands": DOCKER_COMMANDS.format(
                image=DOCKER_IMAGE + (f":{latest_version}" if RX_BETA.search(
                    latest_version) else ""))
            if how == "docker" else "",
            # The last update, when it didn't work: why; or that it waits
            "failed": i18n.t("srv.upd.failed", version=no, why=why)
            if no else i18n.t("srv.upd.staged", version=waits)
            if waits else "",
            "error": error}


# Standalone: the copy of the version before, and the version it was made
# for (restart_self)
_kept: Tuple[str, str] = ("", "")


def _keep(version: str = "", also: Sequence[str] = ()) -> str:
    """This version kept beside itself ("": nothing of pip's to keep, or
    a folder only another user can write to, where pip puts the new one
    elsewhere). version: the update's, where Moonraker's file for Pushraker
    puts this one back (_moonrakers_file). also: the packages kept with
    it."""
    if method() != "pip":
        return ""
    try:
        return putback.keep(os.path.dirname(package_dir()), version, also)
    except PermissionError:
        return ""


_RX_PATHS = re.compile(r"^for _p in (\[.*\]):$", re.M)
_RX_BEFORE = re.compile(r"^BEFORE = .*$", re.M)
# The file's text up to 0.5.0b2, without its paths (sha256)
_FILE_BEFORE = ("e1ff391802aa190982c8f0d4db1b6d5a"
                "315a02f1493f89b8bef2c742caa756f0")


def _file_paths(there: str) -> Optional[List[str]]:
    """The paths in Moonraker's file for Pushraker. None: somebody changed
    it, or it is a firmware's: it stays."""
    from .__main__ import shim_text
    paths = _RX_PATHS.search(there)
    if paths is None:
        return None

    def bare(text: str) -> str:
        return _RX_BEFORE.sub("", _RX_PATHS.sub("", text))
    if bare(there) != bare(shim_text([])) and hashlib.sha256(
            bare(there).encode("utf-8")).hexdigest() != _FILE_BEFORE:
        return None
    return list(ast.literal_eval(paths.group(1)))


def _moonrakers_file() -> bool:
    """Moonraker's file for Pushraker, as `python -m pushraker install` of
    an earlier version wrote it, brought up to this one's, which knows the
    way back (putback.load): on the disk, for the next time the printer is
    switched on, and in this process, which Moonraker's restart keeps.
    Whether it is this one's now."""
    if method() != "pip":
        return False
    try:
        from .__main__ import shim_text, write
        mod = next((m for n, m in list(sys.modules.items())
                    if n.split(".")[-2:] == ["components", "pushraker"]),
                   None)
        path = str(getattr(mod, "__file__", None) or "")
        if mod is None or not os.path.isfile(path) or os.path.islink(path):
            return False
        with open(path, encoding="utf-8") as f:
            there = f.read()
        paths = _file_paths(there)
        if paths is None:
            return False
        text = shim_text(paths)
        code = compile(text, path, "exec")
        write(path, text)
        exec(code, mod.__dict__)
        return True
    except Exception as e:
        log.warning("[pushraker] update: no way back for Moonraker: %s",
                    i18n.in_english(e))
        return False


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
    # (Python's packages, and the version before kept beside the data)
    diskroom.need(package_dir())
    diskroom.need()
    if not standalone and method() == "pip" and not putback.before_another(
            os.path.join(os.path.dirname(package_dir()), putback.FOLDER)):
        raise RuntimeError(i18n.t("srv.cmp.upd.running"))
    failed, _kept = ("", ""), ("", "")
    _forget_told()
    # On a printer Moonraker's file for Pushraker puts this version back,
    # whatever happens from here on (putback.load)
    guarded = not standalone and _moonrakers_file()
    # Standalone's Tornado comes up to the newest with it, and goes back with
    # it. On a printer it is Moonraker's: never touched
    also = ALSO if standalone else ()
    was = [f"{p}=={v}" for p, v in ((p, _installed(p)) for p in also) if v]
    kept, done = _keep(version if guarded else "", also), False
    guarded = guarded and bool(kept)
    held = putback.hold(kept) if guarded else None
    # (with what standalone needs: a version can need more than the one
    # before)
    extra = "[standalone]" if standalone else ""
    try:
        if guarded:
            _keep_tried(version)
        _pip_run(version, extra, held, also)
        done = True
        _loads(standalone)
        if guarded:
            putback.written(os.path.dirname(kept))
            putback.now_at(kept, "new")
    except BaseException as e:
        if kept:
            putback.put_back(kept)
        elif done and method() == "pip":
            # (it went into this user's own folder, over the shared one)
            try:
                _pip_run(__version__, extra, also=was)
            except _Refused as no:
                log.warning("[pushraker] %s not put back: %s", __version__,
                            no.args[1])
        if isinstance(e, _Refused):
            key, why = e.args
            raise RuntimeError(i18n.t(key, version=version, why=why))
        raise
    finally:
        if held is not None:
            held.close()
    if standalone:
        _kept = (kept, version)
    elif kept and not guarded:
        putback.discard(kept)


ALSO = ("tornado",)


def _installed(package: str) -> str:
    """The version of a package that is installed ("": none)."""
    from importlib import metadata
    try:
        return metadata.version(package)
    except metadata.PackageNotFoundError:
        return ""


def _pip_run(version: str, extra: str, held: Any = None,
             also: Sequence[str] = ()) -> None:
    """also: other packages brought to the newest finished version (pip by
    itself only updates what has to be), or to the one named. held: the copy's lock (putback.hold), which pip has too, with its
    process number in it: a start after Moonraker was killed ends a pip
    that is still at work."""
    how: Dict[str, Any] = dict(**lowprio.started())
    if held is not None:
        def first() -> None:
            lowprio.preexec()
            os.write(held.fileno(), b"%d\n" % os.getpid())
        how.update(preexec_fn=first, start_new_session=True,
                   pass_fds=(held.fileno(),))
    r = subprocess.run(
        [sys.executable, "-m", "pip", "install", "--upgrade",
         "--disable-pip-version-check", f"pushraker{extra}=={version}",
         *also],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        universal_newlines=True, timeout=900, **how)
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
    if failed[1] in WHY:
        return failed[0], i18n.t(failed[1])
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
    diskroom.need(folder)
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
