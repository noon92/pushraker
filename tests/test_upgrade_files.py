#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""An earlier version's settings files under this one: nothing new goes to a
webhook unasked, a power cut in the middle of the first save loses nothing,
every file has a copy to go back with, and an update that is taken back
leaves the settings the version before can read. No printer, no network.

  python3 tests/test_upgrade_files.py
"""

import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", "src"),
                os.path.join(HERE, "..", "install")]
import install as inst  # noqa: E402
from pushraker import compat, settings as st, start  # noqa: E402,F401

failures = 0
WORK = tempfile.mkdtemp(prefix="pushraker_files_")
HOOK = "https://hook.example.com/x"
# As 0.4.8 wrote them (the settings that matter here)
OLD = f"""[pushraker]
format: 1
enabled: true
push_enabled: true
email_enabled: false
webhook_enabled: true
provider: discord
server: 
topic: printer
name: Printer
# <notification>: on|off (push), <priority>, email|no_email
started: on, default, no_email
"""
OLD_SECRETS = f"""[pushraker]
secret = https://discord.com/api/webhooks/1/made-up
webhook_url = {HOOK}
secret_for = discord|

"""
# As 0.5's betas wrote destinations
DESTS = """
[pushraker destination d1]
type: ntfy
name: Phone
enabled: true
server: https://ntfy.example.com

[pushraker destination d2]
type: webhook
name: Hook
enabled: true
"""
DESTS_SECRETS = f"[pushraker]\nd2.webhook_url = {HOOK}\n\n"
# The notifications 0.5.0b2 had that are off by default. Never added to: one
# that came later goes into settings.OPT_IN_ROWS
OFF_THEN = {
    "resumed", "layer_started", "first_layer", "progress", "status_report",
    "filament_change", "mmu_change", "printer_on", "klipper_restart",
    "updates", "dryer_done", "dryer_fault", "dryer_lost", "dryer_humid",
    "reconnected"}


def check(name, ok, detail=""):
    global failures
    failures += not ok
    print(f"  {'ok   ' if ok else 'FAIL '} {name}"
          + ("" if ok else f": {str(detail)[:1500]}"))


def put(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def printer(conf, secrets):
    d = tempfile.mkdtemp(dir=WORK)
    put(f"{d}/config/pushraker.conf", conf)
    put(f"{d}/pushraker.secrets", secrets)
    return d, st.Store(f"{d}/config", d)


def run_new_notifications():
    print("a notification the earlier version didn't have")
    rows = "".join(f"{r}: off, default, no_email, to=\n" for r in sorted(
        OFF_THEN)) + "complete: on, default, no_email, to=d1+d2\n" \
        "error: on, max, no_email, to=d1+d2\n"
    d, store = printer("[pushraker]\nformat: 1\nenabled: true\n" + rows
                       + DESTS, DESTS_SECRETS)
    for when in ("loaded", "saved and loaded again"):
        s = store.load()
        got = [r for r, to in st.all_to(s) if "d2" in to]
        # (Software updates: the only one that those versions didn't give a
        # webhook by default, so nobody had turned it off there)
        chosen = [r for r in OFF_THEN if r in got and r != "updates"]
        check(f"{when}: what was turned off for the webhook stays off, the "
              "ones that came since go to it (its default is every one)",
              not chosen and {"complete", "error", "mmu_humid"} <= set(got),
              (chosen, got))
        store.save(s)


def run_power_cut():
    print("the power goes in the first save after 0.4.8, between the secrets "
          "and the settings")
    d, store = printer(OLD, OLD_SECRETS)
    before = store.load()
    store.save(before)
    put(f"{d}/config/pushraker.conf", OLD)

    def dests(s):
        return [{k: x[k] for k in ("id", "type", "enabled", "secret",
                                   "webhook_url")} for x in s["destinations"]]
    after = store.load()
    check("both destinations are there, with their secrets",
          len(dests(before)) == 2 and dests(after) == dests(before)
          and dests(after)[1]["webhook_url"] == HOOK,
          (dests(before), dests(after)))
    store.save(after)
    check("...and after the next save", dests(store.load())
          == dests(before), dests(store.load()))
    for one in ("push.secret", "webhook.webhook_url"):
        check(f"{one} is in the secrets file", one in text(
            f"{d}/pushraker.secrets"))


def run_backup():
    print("a beta's full backup with one Pushraker notification changed")
    new = st.template_default("pushraker_update")
    was = {"title": "A title that was the default", "contents": "Old text",
           "limit": 5}
    real = st.old_defaults.OLD_TEXTS
    st.old_defaults.OLD_TEXTS = dict(real, pushraker_update={
        f: (st.old_defaults.old_text(was[f]),) for f in ("title",
                                                         "contents")})
    data = {"pushraker_backup": 2, "version": "0.5.0b2",
            "created": "2026-12-20", "from": {"pushraker": "0.5.0b2"},
            "printers": [], "destinations": [
                {"id": "n1", "type": "ntfy", "name": "P", "enabled": True}]}

    def read(t, **more):
        got = st.backup_read(dict(data, pushraker={"system": dict({
            "rows": {}, "templates": {"pushraker_update": t}}, **more)}))
        return got["pushraker"]["system"]["templates"]["pushraker_update"]
    try:
        t = read(was)
        check("its limit is kept, its old default texts follow today's",
              st.clean_templates({"pushraker_update": {
                  k: v for k, v in t.items() if v is not None}}, True)
              == {"pushraker_update": {"limit": 5}}
              and t.get("title", 1) is None and t.get("contents", 1) is None
              and new["title"] != was["title"], t)
        t = read(dict(was, contents="My own"))
        check("a text of the user's own stays", t["contents"] == "My own", t)
        t = read(was, knows=["title", "contents", "limit"])
        check("a later backup says itself what was changed",
              t["title"] == was["title"], t)
    finally:
        st.old_defaults.OLD_TEXTS = real


def run_copies():
    print("standalone: the files every printer shares")
    d = tempfile.mkdtemp(dir=WORK)
    put(f"{d}/destinations.conf", "# pushraker\n" + DESTS)
    put(f"{d}/destinations.secrets", DESTS_SECRETS)
    put(f"{d}/p/config/pushraker.conf", "[pushraker]\nformat: 1\n")
    shared = st.DestinationStore(d)
    store = st.Store(f"{d}/p/config", f"{d}/p", "Alpha", shared)
    s = store.load()
    s["destinations"] = s["destinations"][:1]
    store.save(s)
    for f, had in (("destinations.conf", "# pushraker\n" + DESTS),
                   ("destinations.secrets", DESTS_SECRETS)):
        copy = f"{d}/{f}.before-upgrade"
        check(f"{f} has a copy from before the first save",
              os.path.exists(copy) and text(copy) == had, copy)
    check("the copy of the secrets is for its owner only", os.path.exists(
        f"{d}/destinations.secrets.before-upgrade") and os.stat(
        f"{d}/destinations.secrets.before-upgrade").st_mode & 0o777 == 0o600)
    check("a reset finds them", len([c for c in shared.copies()
                                     if c.endswith(st.BEFORE_UPGRADE)]) == 2,
          shared.copies())
    new = tempfile.mkdtemp(dir=WORK)
    fresh = st.DestinationStore(new)
    fresh.save(s["destinations"])
    fresh.save([])
    check("a new install has none", not [
        c for c in fresh.copies() if c.endswith(st.BEFORE_UPGRADE)],
        fresh.copies())


def run_taken_back():
    print("an update taken back after a save of the settings")

    def start(copy=False, cut=0):
        d, store = printer(OLD, OLD_SECRETS)
        if copy:
            put(f"{d}/config/pushraker.conf.before-upgrade", "an older one")
        put(f"{d}/config/moonraker.conf", "")
        names = inst.loader({"install_dir": f"{d}/i", "data_path": d,
                             "conf": f"{d}/config/moonraker.conf"})[1]
        for lib in ("lib", "lib.new"):
            put(f"{d}/i/{lib}/pushraker/__init__.py",
                f'__version__ = "{lib}"\n')
        names["put_state"]("staged\n2.0")
        names["settle"]()
        store.save(store.load())
        real, left = os.replace, [cut]

        def replace(*a):
            left[0] -= 1
            if not left[0]:
                raise KeyboardInterrupt     # (the power)
            return real(*a)
        os.replace = replace
        try:
            names["settle"]()
        except KeyboardInterrupt:
            os.replace = real
            names["settle"]()
        finally:
            os.replace = real
        return d
    for cut in (0, 1, 2, 3):
        d = start(cut=cut)
        check("the version before has its own settings and secrets again"
              + (f", the power gone at replacement {cut}" if cut else ""),
              text(f"{d}/config/pushraker.conf") == OLD
              and text(f"{d}/pushraker.secrets") == OLD_SECRETS
              and '"lib"' in text(f"{d}/i/lib/pushraker/__init__.py")
              and not os.path.exists(
                  f"{d}/config/pushraker.conf.before-upgrade"),
              (os.listdir(d), text(f"{d}/config/pushraker.conf")[:200]))
    d = start()
    check("Pushraker's page is told", "The settings are as they were before "
          "the update." in text(f"{d}/i/update-state"),
          text(f"{d}/i/update-state"))
    d = start(copy=True)
    check("a copy from an earlier upgrade is never put back",
          "an older one" not in text(f"{d}/config/pushraker.conf")
          and text(f"{d}/config/pushraker.conf.before-upgrade")
          == "an older one")
    for conf, want in (("/usr/share/moonraker/moonraker.conf",
                        "/data/config/pushraker.conf"),
                       ("/data/cfg/moonraker.conf",
                        "/data/cfg/pushraker.conf")):
        got = inst.settings_files({"conf": conf, "data_path": "/data"})
        check(f"where the settings are, with {conf}", got == [
            "/data/pushraker.secrets", want] and os.path.dirname(want)
            == compat.config_dir({"config_file": conf}, "/data"), got)


if __name__ == "__main__":
    try:
        for run in (run_new_notifications, run_power_cut, run_backup,
                    run_copies, run_taken_back):
            try:
                run()
            except Exception as e:
                check(run.__name__, False, repr(e))
    finally:
        shutil.rmtree(WORK, ignore_errors=True)
    print(f"\n{failures} failed")
    sys.exit(1 if failures else 0)
