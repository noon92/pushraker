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

from . import __version__, lowprio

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
    "docker run -d --name pushraker -p 4665:4665 -v pushraker-data:/data "
    "--restart unless-stopped pushraker")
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


def _key(v: str) -> Tuple[int, ...]:
    return tuple(int(x) for x in v.split("+")[0].split("."))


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
        raise ValueError(f"PyPI gave an odd version: {v!r}")
    return v


async def latest(opener: Any = None) -> str:
    """The newest release on PyPI."""
    return await lowprio.run(_fetch_latest, opener)


def status(latest_version: str = "", error: str = "",
           pkg: Optional[str] = None) -> Dict[str, Any]:
    """What the About tab shows."""
    how = method(pkg)
    return {"version": __version__, "method": how,
            "latest": latest_version,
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
        raise RuntimeError(f"pip couldn't install {version}: {tail}")


async def pip_install(version: str) -> None:
    """pip installs version (into the Python running pushraker)."""
    await lowprio.run(_pip, version)


def _start_installer(version: str, opener: Any = None) -> str:
    folder = installer_dir()
    if not folder:
        raise RuntimeError("The installer's folder isn't here")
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
