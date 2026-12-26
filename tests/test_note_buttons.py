#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""A notification's own buttons, from the settings to what is sent: the
editor's choice, a template's ({% set button3 = "mmu" %}) over it, a
fault's own page on top; ntfy's actions, Pushover's link and the links in
the text; one notification's file, Reset, and a backup of some parts.

    python3 tests/test_note_buttons.py
"""

import asyncio
import json
import os
import sys
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402
import test_pushraker as T  # noqa: E402  (sets up the stand-in Moonraker)

pn, st = T.pn, T.pn.cfgmod
_passes = _failures = 0
INDEX = "https://wiki.example.com/errors"
PAGE = "https://wiki.example.com/errors/0300"
MMU = [{"plugin": "happy_hare", "name": "Box", "port": 8291, "path": "/"}]
SHOP = {"id": "c1", "name": "Shop cam", "url": "http://10.0.0.7/cam"}


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {detail}")


def actions(url):
    """The (title, address) of an ntfy address's buttons."""
    q = urllib.parse.parse_qs(url.partition("?")[2])
    return [tuple(x.strip().strip('"') for x in a.split(",")[1:3])
            for a in (q.get("actions") or [""])[0].split(";") if a.strip()]


async def component():
    T.reset_world()
    server = T.Server()
    c = pn.PushNotifications(T.Config(server, dict(name="U1")))
    T.STATE["print_stats"] = T.ps("standby")
    await server.handlers["server:klippy_ready"]()
    await parts.pause(0.2)
    c.printer.error_index_url = INDEX
    c.printer.error_page = lambda code: PAGE if code == "0300" else ""
    s = st.validate({
        "enabled": True, "remote_host": "u1.home",
        "destinations": [
            {"id": "d1", "type": "ntfy", "name": "ntfy", "enabled": True,
             "server": "http://10.0.0.2", "topic": "u1"},
            {"id": "d2", "type": "email", "name": "Email", "enabled": True,
             "email_host": "10.0.0.3", "email_port": 25,
             "email_security": "none", "email_from": "a@example.com",
             "email_to": "b@example.com"}],
        "dest_channels": {"d1": "u1", "d2": "b@example.com"},
        "rows": {r: {"enabled": True, "to": ["d1", "d2"]} for r in
                 ("complete", "error", "filament_change", "filament_low")},
        "buttons": {"slots": [{"kind": "ui"}, {"kind": "camera"},
                              {"kind": "auto"}],
                    "fault": {"kind": "error"},
                    "urls": {"camera": ":8080/", "spoolman":
                             "http://10.0.0.4:7912/"},
                    "custom": [SHOP]}}, c.settings, c.env)
    return server, c, s


def apply(c, s, **kw):
    """The settings with these notifications' templates, applied."""
    c.env.error_index_url, c.env.mmu_ui = INDEX, MMU
    c.env.spoolman_url = "http://10.0.0.4:7912"
    c.settings = st.validate(kw, s, c.env)
    c._apply_options(st.render_options(c.settings, c.env))


async def sent(c, rid, event=None, parts=False):
    """What each destination of a notification gets: ntfy's buttons, the
    links in the email."""
    out = {}

    async def deliver(rid_, d, ticket, msgs, *a, **kw):
        if d.email:
            out["email"] = [
                (t, u) for t, u in c._links(rid_)]
            out["page"] = c._prepare(rid_, d, msgs[0][0], msgs[0][1],
                                     None)[1]
        else:
            out["ntfy"] = actions([x.url(privacy=False) for x in d.ap][0])
        await ticket.gate.done(ticket.ticket)
        return True
    real, c._deliver = c._deliver, deliver
    try:
        if parts:
            await c._send_parts(rid, [("Title", "Text", [])], event=event)
        else:
            await c._send(rid, "Title", "Text", event=event)
    finally:
        c._deliver = real
    return out


UI = ("Web UI", "http://u1.home/")
CAM = ("Live Camera", "http://u1.home:8080/")
SPOOL = ("Spoolman", "http://10.0.0.4:7912/")
MMU_B = ("MMU", "http://u1.home:8291/")
ERR = ("Error page", INDEX)
OWN = (SHOP["name"], SHOP["url"])


async def test_sending(c, s):
    print("A notification's own buttons, sent")

    async def both(name, want, rid="complete", event=None, parts=False,
                   **tpl):
        apply(c, s, templates={rid: dict({"image": "none"}, **tpl)})
        got = await sent(c, rid, event, parts)
        check(name, got.get("ntfy") == want and got.get("email") == want
              and all(u in got.get("page", "") for _, u in want),
              {k: v for k, v in got.items() if k != "page"})
    await both("default: as Buttons/links, in ntfy and in the email",
               [UI, CAM, SPOOL])
    await both("the MMU as the third: ntfy's third button, and a link in "
               "the email", [UI, CAM, MMU_B], buttons=",,mmu")
    await both("one of the user's own first, none second",
               [OWN, SPOOL], buttons="custom:c1,none,")
    await both('{% set button3 = "mmu" %} wins over the editor\'s choice; '
               "the others stay the editor's", [OWN, CAM, MMU_B],
               buttons="custom:c1,,spoolman",
               contents='{% set button3 = "mmu" %}x')
    await both("...set inside an if, and a custom button by its name, any "
               "case", [("Shop cam", SHOP["url"]), CAM, SPOOL],
               contents='{% if 1 %}{% set button1 = "SHOP CAM" %}{% endif %}x')
    await both("...none: no button there", [UI, SPOOL],
               contents='{% set button2 = "none" %}x')
    await both("...set in the title", [UI, CAM, MMU_B],
               title='{% set button3 = "MMU" %}t')
    await both("an unknown value: as without it", [UI, CAM, MMU_B],
               buttons=",,mmu", contents='{% set button3 = "toaster" %}x')
    # Something this printer has nothing for
    apply(c, s, templates={"complete": {
        "image": "none", "contents": '{% set button3 = "mmu" %}x'}})
    c.env.mmu_ui = []
    got = await sent(c, "complete")
    check("...the MMU on a printer without one: as without it",
          got["ntfy"] == [UI, CAM, SPOOL] == got["email"], got["ntfy"])
    # The sends made in parts (the filament notifications)
    await both("the filament notifications (sent in parts): the template's "
               "third button", [UI, CAM, MMU_B], rid="filament_low",
               parts=True, contents='{% set button3 = "mmu" %}x')
    await both("...and nothing of it left for the next one",
               [UI, CAM, SPOOL], rid="filament_low", parts=True)
    print("Faults")
    ev = {"fault": {"code": "0300", "message": "x"}}
    await both("an error: button 3 is the maker's page for that error",
               [UI, CAM, ("Error page", PAGE)], rid="error", event=ev,
               contents="x")
    await both("...with the third chosen: that one",
               [UI, CAM, MMU_B], rid="error", event=ev, contents="x",
               buttons=",,mmu")
    await both("...the page on another button, by the template: that "
               "error's own page there too", [("Error page", PAGE), CAM,
                                              SPOOL], rid="error", event=ev,
               contents='{% set button1 = "error" %}x')
    await both("the error page on a notification that isn't an error: the "
               "maker's list", [UI, CAM, ERR], buttons=",,error")
    # A custom notification
    c.env.mmu_ui = MMU
    c.settings = st.validate({"custom": [{
        "name": "door", "title": "Door", "contents": "x", "image": "none",
        "to": ["d1", "d2"], "buttons": "none,none,custom:c1"}]}, s, c.env)
    c._apply_options(st.render_options(c.settings, c.env))
    got = await sent(c, "custom_door")
    check("a custom notification's own buttons", got["ntfy"] == [OWN]
          == got["email"], got.get("ntfy"))


async def test_default(c, s):
    print("The third, unless chosen: Mute this print while one prints")
    apply(c, s, printer_url="http://u1.home/", rows=dict(
        s["rows"], started={"enabled": True, "to": ["d1", "d2"]},
        paused={"enabled": True, "to": ["d1", "d2"]}))
    c.env.mute_url = c._mute_url()
    c._status["print_stats"].update(T.ps("printing"))
    c._print_begin(T.ps("printing"))
    link = f"{c.env.mute_url}?k={c._mute['key']}"
    mute = ("Mute this print", link)
    got = await sent(c, "started")
    check("started: this print's link, in ntfy and in the email",
          got["ntfy"] == [UI, CAM, mute] == got["email"], got)
    got = await sent(c, "filament_low", parts=True)
    check("filament_low (sent in parts): Spoolman, which the printer has",
          got["ntfy"] == [UI, CAM, SPOOL] == got["email"], got)
    got = await sent(c, "complete")
    check("the print's end: Spoolman", got["ntfy"] == [UI, CAM, SPOOL]
          == got["email"], got["ntfy"])
    c.settings["templates"] = {"started": {"buttons": ",,spoolman"}}
    got = await sent(c, "started")
    check("Spoolman chosen: kept", got["ntfy"][2] == SPOOL, got["ntfy"])
    c.settings["templates"] = {}
    c._status["print_stats"].update(T.ps("standby"))
    got = await sent(c, "started")
    check("nothing prints: Spoolman, no dead button",
          got["ntfy"] == [UI, CAM, SPOOL] == got["email"], got["ntfy"])
    c._status["print_stats"].update(T.ps("printing"))
    c.env.mute_url = ""
    got = await sent(c, "started")
    check("no address for the page: Spoolman", got["ntfy"]
          == [UI, CAM, SPOOL] == got["email"], got["ntfy"])
    c._status["print_stats"].update(T.ps("standby"))
    c._mute = None


async def test_preview(server, c, s):
    print("The editor's preview")
    apply(c, s)
    r = await server.endpoints["/server/pushraker/preview"](T.WebRequest(
        "POST", {"key": "complete", "title": '{% set button1 = "none" %}t',
                 "contents": '{% set button3 = "MMU" %}x'}))
    check("what the template set its buttons to is in the answer",
          r["buttons"] == ["none", "", "MMU"], r)


async def test_files(server, c, s):
    print("One notification in a file")
    apply(c, s)
    ep = server.endpoints["/server/pushraker/backup"]

    async def call(how, **kw):
        return await ep(T.WebRequest("POST", dict(how=how, **kw)))

    def stock(buttons):
        return {"pushraker_notification": 1, "kind": "stock",
                "id": "complete", "notification": {"buttons": buttons}}
    f = (await call("notification", via="download", notification=stock(
        "ui,,custom:Shop cam")))["file"]
    check("exported: a custom button by its name",
          f["notification"]["buttons"] == "ui,,custom:Shop cam",
          f["notification"].get("buttons"))
    f2 = (await call("notification", via="download", notification=stock(
        ",,custom:Not saved")))["file"]
    check("...one added on the page and not saved yet too",
          f2["notification"]["buttons"] == ",,custom:Not saved",
          f2["notification"].get("buttons"))
    # Here the same id is another button, and that name another id
    other = dict(s["buttons"], custom=[
        dict(SHOP, name="Other", url="http://10.0.0.8/"),
        dict(SHOP, id="c2", name="shop cam")])
    apply(c, s, buttons=other)
    r = await call("notification_import", file=f)
    check("imported where another button has that id: found by name",
          r["template"]["buttons"] == "ui,,custom:c2", r["template"])
    apply(c, s, buttons=dict(s["buttons"], custom=[]))
    r = await call("notification_import", file=f)
    n = (await call("notification_inspect", file=f))["notes"]
    check("...where there's none of that name: the default, and the Import "
          "box says so", r["template"]["buttons"] == "ui,,"
          and "No custom button here named Shop cam: default used." in n,
          (r["template"], n))
    try:
        await call("notification_import", file=stock("ui,toaster,"))
        ok = False
    except Exception as e:
        ok = "no such button" in str(e)
    check("...a button that isn't one: refused, with why", ok)


async def test_backup(server, c, s):
    print("Backup, restore and Reset")
    ep = server.endpoints["/server/pushraker/backup"]

    async def call(how, **kw):
        return await ep(T.WebRequest("POST", dict(how=how, **kw)))
    door = {"name": "door", "title": "Door", "contents": "x",
            "to": ["d1"], "buttons": "custom:c1,,"}
    await c._save(st.validate({
        "templates": {"complete": {"buttons": ",,custom:c1"}},
        "custom": [door]}, s, c.env))
    everything = (await call("export", parts=[
        "general", "buttons", "stock", "custom"]))["printer"]
    stock = (await call("export", parts=["stock", "custom"]))["printer"]
    stock = st.backup_read({"pushraker_backup": 2,
                            "printers": [stock]})["printers"][0]

    def now():
        return ((c.settings["templates"].get("complete") or {}).get(
            "buttons"), c.settings["custom"][0]["buttons"]
            if c.settings["custom"] else None)
    await call("reset_now", sections=["stock"])
    check("Reset, Stock notifications: the default again; the custom "
          "ones' stay", now() == (None, "custom:c1,,"), now())
    await call("apply", printer=everything, parts=[
        "general", "buttons", "stock", "custom"])
    check("everything restored: as it was", now() == (
        ",,custom:c1", "custom:c1,,"), now())
    # Notifications only, onto buttons in another order
    await c._save(dict(c.settings, templates={"complete": None}, custom=[],
                       buttons=dict(s["buttons"], custom=[
                           dict(SHOP, name="Other"), dict(SHOP, id="c2")])))
    await call("apply", printer=stock, parts=["stock", "custom"])
    check("the notifications without Buttons/links: each custom button by "
          "its name here", now() == (",,custom:c2", "custom:c2,,"), now())
    # Buttons/links only: the notifications here follow their buttons
    await call("apply", printer=everything, parts=["buttons"])
    check("Buttons/links alone: the notifications here still open the "
          "button of that name", now() == (",,custom:c1", "custom:c1,,"),
          now())
    # A custom button deleted
    await c._save(dict(c.settings, buttons=dict(s["buttons"], custom=[])))
    check("a custom button deleted: the notifications that opened it are "
          "back to the default, saved so", now() == (None, ",,")
          and "custom:c1" not in json.dumps(c.store.load()), now())
    r = await call("apply", printer=stock, parts=["stock", "custom"])
    check("...restored where no button has that name: the default, and "
          "said so", now() == (None, ",,") and any(
              "No custom button here named Shop cam" in x
              for x in r["notes"]), (now(), r["notes"]))


async def main():
    server, c, s = await component()
    await test_sending(c, s)
    await test_default(c, s)
    await test_preview(server, c, s)
    await test_files(server, c, s)
    await test_backup(server, c, s)
    c._closed = True


if __name__ == "__main__":
    asyncio.run(main())
    print(f"\n{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
