#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What is restored, imported, exported or typed by hand and doesn't fit
here: kept where it can be, and said. And the buttons and times of a
notification that depend on the moment it is sent. Nothing leaves this
computer.

  python3 tests/test_restores.py
"""

import asyncio
import datetime
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_core_fixes as F  # noqa: E402

pn, st, tp, Request, check = F.pn, F.st, F.tp, F.Request, F.check
PHONE = {"id": "d1", "type": "ntfy", "name": "Phone",
         "server": "https://ntfy.example.com", "topic": "mine"}
U1_CODES = {"example": "0002-0532-0000-0002", "pattern": r"\d{16}|\d{12}"}


async def install(change=None, **env):
    """A printer's Pushraker, new or with its settings changed."""
    d = tempfile.mkdtemp(prefix="res_", dir=tp.WORK)
    c = pn.PushNotifications(tp.Config(tp.Server(), dict(
        name="Printer", config_dir=d, data_dir=d)))
    here = st.Env(cameras={}, printer_host="10.0.0.5", **env)

    async def same(self=None):
        return here
    c._env, c.env = same, here
    c.printer.model = lambda *a: "Snapmaker U1"
    await c._ep_config(Request("GET"))
    if change:
        await c._save(change)
    return c


def ask(c, **args):
    return c._ep_backup(Request("POST", args))


def file_of(s, model="Snapmaker U1", parts=("general",)):
    return {"pushraker_backup": 2, "version": "0.5", "printers": [
        json.loads(json.dumps(st.backup_printer(s, "0.5", model,
                                                list(parts))))]}


async def test_mute_codes():
    print("Muted error codes of another make")
    s = dict(st.defaults("Lab"), console="failures",
             mute_codes="0500-0300-0001-000C, 0002-0532-0000-0002")
    c = await install({"mute_codes": "0532-0000-0001"},
                      fault_codes=U1_CODES)
    rd = await ask(c, how="read", backup=file_of(s, "Bambu Lab P1S"))
    r = await ask(c, how="apply", printer=rd["printers"][0],
                  parts=["general"])
    got = c.store.now()
    check("the rest of the backup is restored, and the codes that are "
          "codes here", got["console"] == "failures"
          and got["mute_codes"] == "0002-0532-0000-0002",
          (got["console"], got["mute_codes"]))
    check("...the other one is named", len(r["notes"]) == 1
          and "0500-0300-0001-000C" in r["notes"][0]
          and "0532" not in r["notes"][0], r["notes"])
    s["mute_codes"] = "0500-0300-0001-000C"
    c = await install({"mute_codes": "0532-0000-0001"},
                      fault_codes=U1_CODES)
    await ask(c, how="apply", printer=file_of(s)["printers"][0],
              parts=["general"])
    check("none of them is one: the ones muted here stay",
          c.store.now()["mute_codes"] == "0532-0000-0001",
          c.store.now()["mute_codes"])
    r = await ask(c, how="restore", backup={
        "pushraker_backup": 1, "version": "0.5", "settings": s})
    check("the older way to restore, onto the page: the same",
          r["view"]["mute_codes"] == "0532-0000-0001", r["view"].get(
              "mute_codes"))


def test_numbers():
    print("A number too large to read")
    check("Repeat until dealt with: not one of its numbers",
          [st.clean_remind(x) for x in (float("inf"), float("nan"), 7, 5)]
          == [None, None, None, 5])


async def test_dnd():
    print("A Do not disturb rule typed by hand with a mistake")
    bad, good = "mon-fri 22-7 off", "sat 00:00-24:00 off"
    c = await install({"destinations": [dict(PHONE)]})
    path = c.store.settings_path
    with open(path, encoding="utf-8") as f:
        text = f.read()
    assert "# do_not_disturb:\n" in text
    with open(path, "w", encoding="utf-8") as f:
        f.write(text.replace("# do_not_disturb:\n",
                             f"do_not_disturb: {bad}; {good}\n"))
    c.store.look_again()
    view = await c._ep_config(Request("GET"))
    meta = view["meta"]
    check("the page names the destination and the rule",
          "Phone" in meta["stored_error"] and bad in meta["stored_error"]
          and meta["sending"] == "repaired", meta["stored_error"])
    d = c.settings["destinations"][0]
    check("...the other rule applies, and the destination is sent to",
          [r["off"] for r in st.dnd_rules(d["do_not_disturb"])] == [True]
          and not d.get("problem"), d)
    await c._save({"driver_temp": 77})
    with open(path, encoding="utf-8") as f:
        text = f.read()
    check("another setting saved: the rule is still in the file",
          f"do_not_disturb: {good}; {bad}\n" in text, text[-500:])
    await c._save({"destinations": [dict(PHONE, do_not_disturb=good)]})
    view = await c._ep_config(Request("GET"))
    check("the rules changed on the page: gone, and nothing to say",
          c.store.now()["destinations"][0]["do_not_disturb"] == good
          and not view["meta"]["stored_error"], view["meta"]["stored_error"])
    check("a word that is none of its words: said too",
          st.dnd_unread("mon 22:00-07:00 of; tue 10:00-11:00")
          == ["mon 22:00-07:00 of"])
    check("a line break can't be brought into the file",
          "\n" not in st.dnd_kept("x\n[pushraker]\nenabled: false; "
                                  + good))







async def main():
    tp.reset_world()
    try:
        test_numbers()
        await test_mute_codes()
        await test_dnd()
    finally:
        shutil.rmtree(tp.WORK, ignore_errors=True)


if __name__ == "__main__":
    asyncio.run(main())
    print(f"\n{F._passes} passed, {F._failures} failed")
    sys.exit(1 if F._failures else 0)
