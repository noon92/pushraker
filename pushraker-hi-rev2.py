#!/usr/bin/env python3
"""Keeps Pushraker on the Creality Hi at the newest test build.

Every minute it asks GitHub for the branch's newest commit. When there's a
new one, and the printer isn't printing, it downloads the code, packs it
and installs it. If the new build doesn't start, install.py puts the one
before back, and this waits for the next commit. Nothing else is needed:
no other computer, no pip.

  python3 pushraker-hi-rev2.py start    run it now and after every reboot
  python3 pushraker-hi-rev2.py stop     stop it, also after a reboot
  python3 pushraker-hi-rev2.py log      the last lines of its log
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.request
import zipfile

REPO = "noon92/pushraker"
# The first of these that exists is followed
BRANCHES = ("no-apprise", "architecture")
PRINTER = os.environ.get("HI_PRINTER", "http://127.0.0.1:7125")
DIR = os.environ.get("HI_DIR", "/mnt/UDISK/pushraker-loop")
SERVICE = os.environ.get("HI_SERVICE", "/etc/init.d/pushraker-loop")
LOG = os.path.join(DIR, "loop.log")
DONE = os.path.join(DIR, "done")
INIT = """#!/bin/sh /etc/rc.common
# Pushraker test builds (pushraker-hi-rev2.py). Remove it with:
#   python3 %s stop
START=99
USE_PROCD=1
start_service() {
    procd_open_instance
    procd_set_param command python3 %s run
    procd_set_param respawn 3600 30 0
    procd_close_instance
}
"""
said = None


def log(text, once=False):
    global said
    if once and text == said:
        return
    said = text
    if os.path.exists(LOG) and os.path.getsize(LOG) > 500000:
        os.replace(LOG, LOG + ".1")
    with open(LOG, "a") as f:
        f.write(time.strftime("%F %T ") + text + "\n")


def get(url):
    with urllib.request.urlopen(url, timeout=20) as r:
        return r.read()


def state():
    """What the printer does, or "" when that can't be told."""
    try:
        reply = json.loads(get(
            PRINTER + "/printer/objects/query?print_stats=state"))
        return reply["result"]["status"]["print_stats"]["state"]
    except Exception:
        return ""


def done():
    try:
        with open(DONE) as f:
            return f.read().strip()
    except OSError:
        return ""


def newest():
    """(branch, commit), as git itself asks for them."""
    refs = get("https://github.com/%s.git/info/refs?service=git-upload-pack"
               % REPO).decode("utf-8", "replace")
    for branch in BRANCHES:
        found = re.search(r"([0-9a-f]{40}) refs/heads/%s\n"
                          % re.escape(branch), refs)
        if found:
            return branch, found.group(1)
    raise LookupError("none of the branches exists")


def pack(commit):
    """The commit's code as an installable package, its version with the
    commit added, and its install.py: (version, package, installer)."""
    tgz = os.path.join(DIR, "code.tgz")
    url = "https://codeload.github.com/%s/tar.gz/%s" % (REPO, commit)
    with urllib.request.urlopen(url, timeout=60) as r, open(tgz, "wb") as f:
        shutil.copyfileobj(r, f)
    # As in pyproject.toml ([tool.setuptools.package-dir])
    places = (("src/pushraker/", "pushraker/"),
              ("harnesses/moonraker/", "pushraker/connectors/moonraker/"))
    installer, version = os.path.join(DIR, "install.py"), ""
    part = os.path.join(DIR, "package.part")
    with tarfile.open(tgz) as tar, \
            zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as out:
        for member in tar:
            if not member.isfile():
                continue
            name = member.name.split("/", 1)[1]
            if name == "install/install.py":
                with open(installer, "wb") as f:
                    f.write(tar.extractfile(member).read())
            for place, target in places:
                if not name.startswith(place):
                    continue
                data = tar.extractfile(member).read()
                if name == "src/pushraker/__init__.py":
                    text = data.decode("utf-8")
                    old = re.search(r'__version__ = "([^"]+)"', text).group(1)
                    version = "%s%sg%s" % (old, "." if "+" in old else "+",
                                           commit[:7])
                    data = text.replace('"%s"' % old,
                                        '"%s"' % version).encode("utf-8")
                out.writestr(target + name[len(place):], data)
        info = "pushraker-%s.dist-info/" % version
        out.writestr(info + "METADATA", "Metadata-Version: 2.1\n"
                     "Name: pushraker\nVersion: %s\n" % version)
        out.writestr(info + "WHEEL", "Wheel-Version: 1.0\n"
                     "Root-Is-Purelib: true\nTag: py3-none-any\n")
    os.remove(tgz)
    if not version:
        raise LookupError("no version in the code")
    package = os.path.join(DIR, "pushraker-%s-py3-none-any.whl" % version)
    os.replace(part, package)
    return version, package, installer


def look():
    try:
        branch, commit = newest()
    except Exception as e:
        log("GitHub doesn't answer (%s)" % e, once=True)
        return
    if commit == done():
        return
    what = "%s at %s" % (branch, commit[:7])
    now = state()
    if now not in ("standby", "complete", "cancelled", "error"):
        log("%s waits: the printer is %s" % (what, now or "not answering"),
            once=True)
        return
    for name in os.listdir(DIR):
        if name.endswith((".whl", ".part", ".tgz")) \
                or name.startswith("install"):
            os.remove(os.path.join(DIR, name))
    try:
        version, package, installer = pack(commit)
    except Exception as e:
        log("Couldn't get %s (%r)" % (what, e), once=True)
        return
    log("Installing %s (%s)" % (version, what))
    with open(LOG, "a") as out:
        code = subprocess.call(
            [sys.executable, installer, "--wheel", package],
            stdin=subprocess.DEVNULL, stdout=out, stderr=out, cwd=DIR)
    if code and state() in ("printing", "paused"):
        log("%s waits: a print started" % what, once=True)
        return
    with open(DONE, "w") as f:
        f.write(commit)
    log("Running " + version if not code else
        "!! %s didn't install (above); waiting for the next commit" % version)


def main():
    os.makedirs(DIR, exist_ok=True)
    word = sys.argv[1] if len(sys.argv) > 1 else ""
    me = os.path.abspath(__file__)
    if word == "run":
        log("Started")
        while True:
            try:
                look()
            except Exception as e:
                log("!! %r" % e, once=True)
            if os.environ.get("HI_ONCE"):
                return
            time.sleep(60)
    elif word == "start":
        with open(SERVICE, "w") as f:
            f.write(INIT % (me, me))
        os.chmod(SERVICE, 0o755)
        subprocess.call([SERVICE, "enable"])
        # (Stopping one that isn't running says "Command failed": no matter)
        subprocess.call([SERVICE, "stop"], stderr=subprocess.DEVNULL)
        subprocess.call([SERVICE, "start"])
        print("Started. It also starts by itself after a reboot.")
    elif word == "stop":
        if os.path.exists(SERVICE):
            subprocess.call([SERVICE, "stop"])
            subprocess.call([SERVICE, "disable"])
            os.remove(SERVICE)
        print("Stopped.")
    elif word == "log":
        subprocess.call(["tail", "-n", "40", LOG])
    else:
        print(__doc__)


main()
