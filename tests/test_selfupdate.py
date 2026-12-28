#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Updating pushraker from its page (selfupdate.py): how it was installed,
whether a release is newer, what the page is told.

  python3 tests/test_selfupdate.py
"""

import asyncio
import io
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
from pushraker import selfupdate as su  # noqa: E402

_passes = 0
_failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name} {detail}")


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def main():
    tmp = tempfile.mkdtemp()
    none = (os.path.join(tmp, "no-such"),)

    def pkg(*parts):
        d = os.path.join(tmp, *parts, "pushraker")
        os.makedirs(d, exist_ok=True)
        return d

    plain = pkg("venv", "site-packages")
    check("pip by default",
          su.method(plain, {}, none) == "pip")
    fw = os.path.join(tmp, "fw")
    os.makedirs(fw)
    check("the U1's extended firmware",
          su.method(plain, {}, (fw,)) == "firmware")
    check("Docker", su.method(plain, {"PUSHRAKER_DOCKER": "1"}, none)
          == "docker")
    check("named by the environment",
          su.method(plain, {"PUSHRAKER_INSTALLED_BY": "Bespok3d"}, none)
          == "bespok3d")
    check("...only a known method",
          su.method(plain, {"PUSHRAKER_INSTALLED_BY": "zz"}, none) == "pip")

    inst = pkg("pushraker-install", "lib")
    check("unpacked by the installer, without its marker: pip",
          su.method(inst, {}, none) == "pip")
    with open(os.path.join(tmp, "pushraker-install", su.INSTALL_MARKER),
              "w") as f:
        f.write("{}")
    check("...with it: the installer",
          su.method(inst, {}, (fw,)) == "installer"
          and su.installer_dir(inst)
          == os.path.join(tmp, "pushraker-install"))

    real = pkg("b3", "plugins", "pushraker", "files", "site-packages")
    linked = os.path.join(tmp, "py", "site-packages")
    os.makedirs(linked)
    os.symlink(real, os.path.join(linked, "pushraker"))
    check("linked from a Bespok3d package",
          su.method(os.path.join(linked, "pushraker"), {}, (fw,))
          == "bespok3d")

    src = pkg("checkout", "src")
    os.makedirs(os.path.join(tmp, "checkout", ".git"))
    check("a checkout of the repository",
          su.method(src, {}, none) == "source")

    check("newer: a beta is newer than the last release, older than its "
          "own release and the next beta",
          su.newer("0.5.0b1", "0.4.8") and su.newer("0.5.0", "0.5.0b1")
          and su.newer("0.5.0b2", "0.5.0b1")
          and not su.newer("0.4.8", "0.5.0b1")
          and not su.newer("0.5.0b1", "0.5.0"))
    check("newer", su.newer("0.5.1", "0.5.0")
          and su.newer("0.5.0", "0.4.4.1")
          and not su.newer("0.5.0", "0.5.0")
          and not su.newer("0.4.6", "0.5.0+test1")
          and su.newer("0.5.1", "0.5.0+test1")
          and not su.newer("x", "0.5.0"))

    st = su.status("99.0.0", "", plain)
    check("status: pip can update, and sees the newer release",
          st["can_update"] and st["newer"] and st["latest"] == "99.0.0"
          and st["version"] == su.__version__)
    check("...and is checkable; a checkout isn't",
          st["checkable"] and not su.status("", "", src)["checkable"])
    os.environ["PUSHRAKER_DOCKER"] = "1"
    try:
        st = su.status("99.0.0", "", plain)
    finally:
        del os.environ["PUSHRAKER_DOCKER"]
    check("...Docker: the commands, no button",
          not st["can_update"] and "docker pull ghcr.io/noon92/pushraker &&\n"
          in st["commands"] and "{" not in st["commands"], st["commands"])

    got = asyncio.run(su.latest(
        lambda url, timeout=None: Resp(json.dumps(
            {"info": {"version": "0.5.2"}}).encode())))
    check("latest from PyPI", got == "0.5.2")
    try:
        asyncio.run(su.latest(lambda url, timeout=None: Resp(json.dumps(
            {"info": {"version": "<script>"}}).encode())))
        check("...an odd version refused", False)
    except ValueError:
        check("...an odd version refused", True)

    # Whoever has a beta is told of a newer beta, nobody else
    d = {"info": {"version": "0.4.8"}, "releases": {
        "0.4.8": [{}], "0.5.0b2": [{}], "0.5.0b10": [{}],
        "0.5.0b11": [{"yanked": True}], "0.5.0b12": [], "0.6.0.dev1": [{}]}}
    check("a beta: the newest beta, not one taken back or a dev build",
          su._newest(d, "0.5.0b2") == "0.5.0b10", su._newest(d, "0.5.0b2"))
    check("a finished version: only finished ones",
          su._newest(d, "0.4.6") == "0.4.8")
    check("a beta once the finished version is out: that one", su._newest(
        dict(d, info={"version": "0.5.0"}), "0.5.0b2") == "0.5.0")
    os.environ["PUSHRAKER_DOCKER"] = "1"
    try:
        beta, done = (su.status(v, "", plain)["commands"]
                      for v in ("99.0.0b3", "99.0.0"))
    finally:
        del os.environ["PUSHRAKER_DOCKER"]
    check("...Docker gets the beta itself, not the newest finished one",
          beta.count("ghcr.io/noon92/pushraker:99.0.0b3") == 2
          and done.count("ghcr.io/noon92/pushraker") == 2
          and "pushraker:" not in done, beta)

    # The automatic check: the release's date, and "(security)" in its
    # GitHub title
    def opener(url, timeout=None):
        if "pypi" in url:
            return Resp(json.dumps({"info": {"version": "0.5.3"},
                                    "releases": {"0.5.3": [{
                                        "upload_time": "2026-12-20T10:00"}]}
                                    }).encode())
        return Resp(json.dumps({"name": "0.5.3 (Security)"}).encode())
    info = asyncio.run(su.check(opener))
    check("a check: version, date, and a security release by its title",
          info == {"latest": "0.5.3", "date": "2026-12-20",
                   "security": True}, info)
    st = su.status("", "", plain)
    check("...kept for the banner: the page is told without a new check",
          st["latest"] == "0.5.3" and st["date"] == "2026-12-20"
          and st["security"] and st["newer"], st)

    def no_github(url, timeout=None):
        if "pypi" in url:
            return opener(url)
        raise OSError("offline")
    info = asyncio.run(su.check(no_github))
    check("...GitHub not answering: still found, not a security update",
          info["latest"] == "0.5.3" and not info["security"], info)
    folder = os.path.join(tmp, "auto")
    su.load_auto(folder)
    check("check automatically: on by default", su.auto)
    su.set_auto(False)
    su.load_auto(folder)
    check("...off, kept across a restart", su.auto is False)
    su.set_auto(True)
    su.load_auto(folder)
    check("...on again", su.auto)
    su.mark_notified("0.5.3")
    check("the version last notified, kept", su.notified() == "0.5.3")
    check("offered where Pushraker updates itself, not with the firmware",
          su.checks_itself("pip") and su.checks_itself("bespok3d")
          and su.checks_itself("docker") and not su.checks_itself("firmware"))
    check("Docker's commands use the host's network",
          "--network host" in su.DOCKER_COMMANDS
          and "-p 4665" not in su.DOCKER_COMMANDS)

    # The banner closed: that version skipped, kept across a restart;
    # forgotten again when asked (Check for updates)
    su.close_banner("9.9.9")
    check("the banner closed for a version",
          su.status()["closed"] == "9.9.9")
    su.closed = ""
    su.load_auto(folder)
    check("...still closed after a restart", su.status()["closed"] == "9.9.9")
    su.close_banner("")
    su.load_auto(folder)
    check("...forgotten: shown again, after a restart too",
          su.status()["closed"] == "")

    code = open(su.__file__).read()
    check("programs it starts run at low priority",
          code.count("**lowprio.started()") == 3)


if __name__ == "__main__":
    main()
    print(f"{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
