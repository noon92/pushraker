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


async def test_two_steps():
    print("Destinations restored, then a printer with its topic")
    topic = {"dest_channels": {"d1": "tank-topic"}}
    old = await install({"enabled": True, "destinations": [
        dict(PHONE, topic="")], **topic})
    data = (await ask(old, how="export", parts=["general", "stock"],
                      destinations=True))
    dests, printer = data["destinations"], data["printer"]

    async def both(printer, **kw):
        c = await install()
        await c._save({"enabled": True, "destinations": [
            dict(PHONE, id="x", name="Other")]})
        a = await ask(c, how="apply", destinations=dests, **kw)
        b = await ask(c, how="apply", printer=printer,
                      parts=["general", "stock"], ids=a["ids"],
                      known=[{k: d[k] for k in ("id", "name", "type")}
                             for d in dests], **kw)
        d = next(d for d in c.settings["destinations"]
                 if d["name"] == "Phone")
        return a["notes"], b["notes"], d.get("problem")
    a, b, problem = await both(printer, both=True)
    check("its topic comes with the printer: nothing said to be missing",
          (a, b, problem) == ([], [], None), (a, b, problem))
    without = json.loads(json.dumps(printer))
    without["settings"]["dest_channels"] = {}
    a, b, problem = await both(without, both=True)
    check("it isn't in the backup: said once, after the printer",
          a == [] and len(b) == 1 and "Phone" in b[0] and problem,
          (a, b, problem))


async def test_custom_names():
    print("Custom notifications named door and door_email")
    c = await install({"enabled": True, "destinations": [
        dict(PHONE), {"id": "d2", "type": "email", "name": "Mail",
                      "email_host": "smtp.example.com",
                      "email_from": "a@example.com",
                      "email_to": "b@example.com"},
        {"id": "d3", "type": "webhook", "name": "Hook",
         "webhook_url": "https://hook.example.com/x"}],
        "custom": [{"name": "door", "when": "0", "to": ["d2", "d3"]},
                   {"name": "door_email", "when": "0", "to": ["d1"]},
                   {"name": "door_webhook", "when": "0", "to": ["d1"]},
                   {"name": "door_names", "when": "0", "to": ["d1"]}]})
    got = {r: [d.name for d in c.rows[r][1]] for r in c.rows
           if r.startswith("custom_")}
    check("each goes to its own destinations", got == {
        "custom_door": ["Mail", "Hook"], "custom_door_email": ["Phone"],
        "custom_door_webhook": ["Phone"], "custom_door_names": ["Phone"]},
        got)


async def test_export():
    print("Export leaves out where a notification goes")
    c = await install({"enabled": True, "destinations": [dict(PHONE)]})
    text = ("{% set topic = 'my-secret-topic' %}\n"
            "{% set destinations = ['Phone'] %}\n"
            "{% set priority = 'high' %}\nDone")
    for kind, head in (("custom", {"name": "Door"}),
                       ("stock", {"id": "complete"})):
        r = await ask(c, how="notification", notification=dict(
            head, pushraker_notification=1, kind=kind,
            notification={"title": "T", "contents": text}))
        n = r["file"]["notification"]
        check(f"{kind}: without its topic and destinations lines, the rest "
              "as it is", n["contents"]
              == "{% set priority = 'high' %}\nDone", n["contents"])
        check("...and says so", len(r["notes"]) == 1 and "topic, "
              "destinations" in r["notes"][0], r["notes"])
        r = await ask(c, how="notification", notification=dict(
            head, pushraker_notification=1, kind=kind,
            notification={"title": "T", "contents": "Done"}))
        check("...nothing left out: nothing said", r["notes"] == [],
              r["notes"])


async def test_clock():
    print("A time of day over the night the clock changes")
    try:
        from zoneinfo import ZoneInfo
        ZoneInfo("Europe/Berlin")
    except Exception:
        print("  skipped: no time zones here")
        return
    c = await install()
    real = datetime.datetime
    for zone, start, want in (
            ("Europe/Berlin", (2027, 3, 27, 21), "+1d 07:00"),
            ("Europe/Berlin", (2027, 10, 30, 20), "+1d 05:00"),
            ("America/New_York", (2027, 3, 14, 3), "+1d 07:00"),
            ("Europe/Berlin", (2027, 7, 1, 10), "20:00")):
        at = real(*start, tzinfo=datetime.timezone.utc)

        class Fixed(real):
            @classmethod
            def now(cls, tz=None):
                return at.astimezone(tz)
        c._zone = lambda zone=zone: ZoneInfo(zone)
        pn.datetime.datetime = Fixed
        try:
            got = c._clock(8 * 3600)
        finally:
            pn.datetime.datetime = real
        check(f"{zone}, 8 hours from {at:%d %b}: as the clock will show",
              got == want, got)


async def test_mute_button():
    print("Mute this print, once nothing prints")
    c = await install({"enabled": True, "destinations": [dict(PHONE)],
                       "printer_url": "http://u1.example.com",
                       "templates": {r: {"buttons": "ui,mute,"}
                                     for r in ("started", "complete")}})
    sent = []

    async def deliver(rid, dest, t, msgs, *a, **k):
        await t.gate.done(t.ticket)
        sent.append((rid, dest, c._links(rid)))
        return True
    c._deliver = deliver
    tp.STATE["print_stats"] = tp.ps("printing")
    c._status["print_stats"] = tp.ps("printing")
    c._print_begin(tp.STATE["print_stats"])
    await c._send("started", "T", "B")
    c._status["print_stats"] = tp.ps("complete")
    c._mute_end()
    await c._send("complete", "T", "B")
    check("both were sent", [r for r, *_ in sent] == ["started", "complete"],
          sent)
    (_, on, links), (_, off, after) = sent
    check("while it prints: the button, with this print's key",
          "mute_print" in on.url and "k%3D" in on.url
          and any("?k=" in u for _t, u in links), (on.url, links))
    check("print complete: no such button, the other stays",
          "mute_print" not in off.url and "u1.example.com" in off.url
          and not any("mute" in u for _t, u in after) and after,
          (off.url, after))


async def main():
    tp.reset_world()
    try:
        test_numbers()
        await test_mute_codes()
        await test_dnd()
        await test_two_steps()
        await test_custom_names()
        await test_export()
        await test_clock()
        await test_mute_button()
    finally:
        shutil.rmtree(tp.WORK, ignore_errors=True)


if __name__ == "__main__":
    asyncio.run(main())
    print(f"\n{F._passes} passed, {F._failures} failed")
    sys.exit(1 if F._failures else 0)
