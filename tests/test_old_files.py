#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The backups and notification files of every release since 0.3.7.1, each
made by that release's own code (tests/gen_upgrade_files.py), restored by
this version: on a new install, and over settings changed since. What each
release sent where is in its sent.json. Nothing leaves this computer.

  python3 tests/test_old_files.py
"""

import asyncio
import json
import os
import shutil
import socket
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_core_fixes as F  # noqa: E402

pn, st, tp, Request, check = F.pn, F.st, F.tp, F.Request, F.check
FILES = os.path.join(HERE, "fixtures", "upgrade")
TAGS = ["v0.3.7.1", "v0.4", "v0.4.1", "v0.4.2", "v0.4.3", "v0.4.4.1",
        "v0.4.5", "v0.4.6", "v0.4.7", "v0.4.8", "v0.5.0b1", "v0.5.0b2",
        "v0.5.0b3"]
ENV = st.Env(cameras={"case": {"snapshot": "http://127.0.0.1/c",
                               "stream": "/webcam/"}},
             spoolman_url="http://10.0.0.9:7912", preprint=True,
             printer_host="10.0.0.5")
MODEL = "Snapmaker U1"


def read(tag, name):
    path = os.path.join(FILES, tag, name + ".json")
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


async def install(change=None):
    """A printer's Pushraker, new or with its settings changed."""
    d = tempfile.mkdtemp(prefix="old_", dir=tp.WORK)
    c = pn.PushNotifications(tp.Config(tp.Server(), dict(
        name="Printer", config_dir=d, data_dir=d)))

    async def env(self=None):
        return ENV
    c._env, c.env = env, ENV
    c.printer.model = lambda *a: MODEL
    await c._ep_config(Request("GET"))
    if change:
        await c._save(change)
    return c


async def restore(c, file, dests=True, parts=None):
    """As the page does it. What it says."""
    ask = lambda **a: c._ep_backup(Request("POST", a))      # noqa: E731
    rd = await ask(how="read", backup=file)
    notes, there = [], rd["destinations"]
    if dests:
        r = await ask(how="apply", destinations=there)
        ids, notes = r["ids"], r["notes"]
    else:
        ids = (await ask(how="map", known=there))["ids"]
    p = rd["printers"][0]
    r = await ask(how="apply", printer=p, parts=parts or p["parts"], ids=ids,
                  known=[{k: d[k] for k in ("id", "name", "type")}
                         for d in there])
    return notes + r["notes"]


def goes(s, by_name):
    """Where each notification goes: destinations' names, or kinds."""
    is_ = {d["id"]: d["name"] if by_name else st.dest_kind(d["type"])
           for d in s["destinations"]}
    out = {r: st.row_to(s, s["rows"][r], r) for r in s["rows"]}
    out.update({"custom_" + c["name"]: st.row_to(s, c) for c in s["custom"]})
    return {r: sorted(is_[x] for x in to) for r, to in out.items()}


def followed(s, by_name, sent):
    """Where each one goes now: as that version sent it, or where its
    default sends it today when it went where that version's default did."""
    was, now = json.loads(json.dumps(s)), json.loads(json.dumps(s))
    for rid, (on, _prio, mail) in st.old_defaults.ROWS.items():
        was["rows"][rid].update(enabled=on, email=mail, to=None)
        now["rows"][rid].update(st.row_default(rid), to=None)
    was, now = goes(was, by_name), goes(now, by_name)
    # (Software updates: the only one a webhook didn't get by default)
    was["updates"] = []
    return {r: now[r] if r in st.old_defaults.ROWS and sorted(v) == was[r]
            else sorted(v) for r, v in sent.items()}


# Settings somebody changed since: other lists, topics, addresses, texts
def changed(file):
    """...with the destinations of the file, each with what a backup never
    holds, a list of its own for every notification, and another name and
    port for the Web UI."""
    dests = []
    for d in st.backup_read(json.loads(json.dumps(file)))["destinations"]:
        d = dict(d, enabled=True)
        d.update({"webhook": {"webhook_url": "https://other.example.com/"},
                  "discord": {"secret": "https://discord.com/api/webhooks/"
                              "123456789012/" + "c" * 68}}.get(d["type"], {}))
        dests.append(d)
    first = [dests[0]["id"]]
    return {
        "enabled": True, "destinations": dests, "driver_temp": 77,
        "layers_complete": 1, "progress_marks": "50",
        "progress_values": "20,40,60", "remote_host": "10.0.0.50",
        "rows": {r: {"to": [] if r == "complete" else first,
                     "priority": "min"} for r in st.ROW_IDS},
        "dest_channels": {d["id"]: {
            "ntfy": "other-topic", "email": "other@example.com"}[d["type"]]
            for d in dests if d["type"] in ("ntfy", "email")},
        "templates": {"complete": {"title": "zz", "image": "none"}},
        "custom": [{"name": "Hot", "when": "0", "to": first},
                   {"name": "Added", "when": "0", "to": first}],
        "printer_url": "http://10.0.0.50:81/x",
        "buttons": {"slots": [{"kind": "ui"}, {"kind": "custom", "id": "c1"},
                              {"kind": "none"}], "fault": {"kind": "error"},
                    "urls": {"ui": ":81/x"}, "custom": [
                        {"id": "c1", "name": "Mine",
                         "url": "https://mine.example.com/"}]}}


def differs(got, want):
    return {k: (got.get(k), v) for k, v in want.items() if got.get(k) != v}


async def test_backups():
    print("Every release's backup")
    for tag in TAGS:
        file, sent = read(tag, "backup"), read(tag, "sent")
        beta = tag.startswith("v0.5")
        for where, c in (("a new install", await install()),
                         ("changed settings", await install(changed(file)))):
            notes = await restore(c, file)
            s = c.store.now()
            to = goes(s, beta)
            # (one of 0.4's that the webhook always got is chosen now)
            want = followed(s, beta, {r: v for r, v in sent["to"].items()
                                      if r in to})
            bad = differs(to, want)
            check(f"{tag} on {where}: each notification goes where it went, "
                  "or by today's default",
                  not bad and len(want) > 25, bad)
            check("...every destination on, notifications on",
                  s["enabled"] and len(s["destinations"]) == (
                      8 if beta else 3) and all(
                      d["enabled"] for d in s["destinations"]),
                  [(d["name"], d["enabled"]) for d in s["destinations"]])
            check("...the Web UI's address", s["printer_url"]
                  == sent["printer_url"], s["printer_url"])
            mail = next(d for d in s["destinations"] if d["type"] == "email")
            chans = {d["type"]: st.channel(s, d) or d["topic"]
                     for d in s["destinations"] if d["type"] == "ntfy"}
            check("...the topic and the recipients", chans in (
                {}, {"ntfy": "tank2" if beta else "tank"})
                and st.view(s, mail)["email_to"] == (
                    "x@example.com" if beta
                    else "a@example.com, b@example.com"),
                (chans, st.view(s, mail)["email_to"]))
            hot = next(x for x in s["custom"] if x["name"] == "Hot")
            bad = differs(dict(s, title=st.template(s, "complete")["title"],
                               hot=hot["title"], image=st.template(
                                   s, "started")["image"],
                               priority=s["rows"]["complete"]["priority"]),
                          {"name": "Tank 3.1", "driver_temp": 90,
                           "layers_complete": 3, "progress_marks": "25,75",
                           # (0.3.7.1 to 0.4.3 had no such setting)
                           "console": "failures" if '"console"' in json.dumps(
                               file) else "all", "priority": "high",
                           "title": "Fertig {{ machine.name }}",
                           "hot": "T # {{ machine.name }}", "image": "none"})
            check("...texts, numbers, priorities", not bad, bad)
            check("...nothing said to be left out", not notes, notes)
            if where != "a new install" and not beta:
                check("...the buttons, which it didn't know, stay",
                      [b["kind"] for b in s["buttons"]["slots"]]
                      == ["ui", "custom", "none"], s["buttons"])
            # Only its token, password or address is missing, and the page
            # marks where
            if where == "a new install":
                bad = [(d["name"], d.get("problem_field"))
                       for d in c.settings["destinations"]
                       if d.get("problem_field") not in st.SECRET_FIELDS]
                check("...each marked as missing its token, password or "
                      "address", not bad, bad)


async def test_left_out():
    print("What a backup can't bring back is said")
    file = read("v0.4.8", "backup")
    c = await install({"enabled": True, "destinations": [
        {"id": "d1", "type": "ntfy", "name": "Mine",
         "server": "https://ntfy.example.com", "topic": "mine"}]})
    notes = await restore(c, file, dests=False)
    s = c.store.now()
    check("without its destinations, no email account or webhook here: said",
          len(notes) == 1 and "Email" in notes[0] and "Webhook" in notes[0]
          and "ntfy" not in notes[0], notes)
    check("...push goes to the push service here",
          goes(s, True)["complete"] == ["Mine"], goes(s, True)["complete"])
    c = await install(changed(file))
    await restore(c, file, parts=["general", "stock", "custom"])
    s = c.store.now()
    check("without Buttons/links: the backup's name, the port and path here",
          s["printer_url"].split("://")[1] == "u1.tail.example.com:81/x",
          s["printer_url"])
    c = await install(changed(file))
    file["from"]["printer"] = "Creality Hi"
    await restore(c, file)
    s = c.store.now()
    check("another model's: the Web UI's address here stays",
          s["printer_url"] == "http://10.0.0.50:81/x", s["printer_url"])


async def test_notifications():
    print("Every release's notification file (none before 0.4)")
    for tag in TAGS[1:]:
        file = read(tag, "notification")
        # (0.5.0b3 writes them)
        beta = tag in ("v0.5.0b1", "v0.5.0b2")
        for where, here in (("a new install", None), ("changed settings", {
                "progress_values": "20,40,60", "progress_marks": "50",
                "progress_update": True,
                "rows": {"progress": {"enabled": False,
                                      "priority": "max"}}})):
            c = await install(here)
            r = await c._ep_backup(Request("POST", {
                "how": "notification_import", "file": file}))
            # Before 0.5 there were only 25, 50 and 75. The betas could
            # change them; the first two left them out of the file. None had one
            # message that is updated: what a file lacks is the default
            want = {"progress_update": False, "progress_marks": "25,75", "progress_values":
                    "20,40,60" if beta and here else
                    "10,50,90" if tag == "v0.5.0b3" else "25,50,75"}
            # (settings from after that release: at their defaults)
            new = {k: v for k, v in r["options"].items() if k not in want}
            check(f"{tag} on {where}: on, its priority, its percentages",
                  r["row"]["enabled"] and r["row"]["priority"] == "min"
                  and dict(r["options"], **want) == r["options"]
                  and new == {k: st.defaults()[k] for k in new},
                  (r["row"], r["options"]))
            notes = (await c._ep_backup(Request("POST", {
                "how": "notification_inspect", "file": file})))["notes"]
            check("...and the percentages said to be missing"
                  if beta else "...nothing said to be missing",
                  any("percentages" in n for n in notes) == beta, notes)


tried = []


def only_here(real):
    """Connections to this computer only; any other is refused and told."""
    def connect(self, address):
        host = address[0] if isinstance(address, tuple) else "127.0.0.1"
        # (a datagram socket's connect sends nothing: how this computer's
        # own address is found)
        if host not in ("127.0.0.1", "::1", "localhost") \
                and self.type != socket.SOCK_DGRAM:
            tried.append(host)
            raise OSError("no network in this test")
        return real(self, address)
    return connect


def no_names(real):
    def look(host, *a, **k):
        if host not in ("127.0.0.1", "::1", "localhost", None):
            tried.append(host)
            raise OSError("no network in this test")
        return real(host, *a, **k)
    return look


async def main():
    socket.socket.connect = only_here(socket.socket.connect)
    socket.getaddrinfo = no_names(socket.getaddrinfo)
    tp.reset_world()
    try:
        await test_backups()
        await test_left_out()
        await test_notifications()
        check("nothing was sent or asked for outside this computer",
              not tried, tried)
    finally:
        shutil.rmtree(tp.WORK, ignore_errors=True)


if __name__ == "__main__":
    asyncio.run(main())
    print(f"\n{F._passes} passed, {F._failures} failed")
    sys.exit(1 if F._failures else 0)
