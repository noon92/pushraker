#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What the owner decided on 25 Dec 2026 about when a notification is sent
and what it says. On test_pushraker.py's stand-in Moonraker.

  python3 tests/test_decisions.py [test_name ...]
"""

import asyncio
import email.utils
import http.server
import json
import os
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402
import test_pushraker as tp  # noqa: E402
import test_review_core as rc  # noqa: E402

pn, JobEvent = tp.pn, tp.JobEvent
st = pn.cfgmod
mk, pause = rc.mk, rc.pause
_passes = _failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {str(detail)[:600]}")


def said(log):
    """Each notification: its title without the printer, and its last
    line."""
    return [(e["title"].split(" ", 2)[2], e["body"].split("\n")[-1])
            for e in log if e["ok"]]


# ---- 2: a runout the printer refills from a backup spool -----------------

RUNOUT = {"id": 523, "index": 0, "code": 0, "message": "e0_filament runout",
          "level": 2}
REFILLING = ("print paused",
             "Why: Filament ran out, refilling from the backup spool.")


def two_spools(**kw):
    """Two toolheads with the same filament, refill on."""
    return dict({
        "extruder_map_table": [0, 0], "filament_spool_id": [0, 0],
        "extruders_used": [True, False], "auto_replenish_filament": True,
        "replenish_ignore_color": False, "filament_exist": [True, True],
        "filament_vendor": ["X", "X"], "filament_type": ["PLA", "PLA"],
        "filament_sub_type": ["", ""],
        "filament_color_rgba": ["FF0000FF"] * 2}, **kw)


async def runout(rows, ptc=None, **waits):
    """A print whose first toolhead just ran out."""
    server, c, log = mk(rows)
    for k, v in waits.items():
        setattr(pn, k, v)
    tp.STATE["print_task_config"] = ptc or two_spools()
    await tp.start_job(server)
    await parts.pause(.3)
    log.clear()
    await pause(server, c, "paused", exception=dict(RUNOUT))
    return server, c, log


async def test_refill():
    print("A runout the printer refills from a backup spool")
    was = pn.REFILL_WAIT, pn.REFILL_MOST
    check("the wait is longer than a refill timed at 1 min 53 s",
          113 < pn.REFILL_WAIT <= 150, pn.REFILL_WAIT)
    ROWS = ["paused", "error", "spool_switch"]
    try:
        # It works: said at once, then the switch, never an error
        server, c, log = await runout(ROWS, REFILL_WAIT=1., REFILL_MOST=30.)
        await parts.pause(.4)
        check("said at once", said(log) == [REFILLING], said(log))
        check("...with the empty spool as its picture",
              log and log[0].get("attach"), log)
        await c._on_status_update(
            {"print_task_config": {"extruder_map_table": [1, 0]}}, 0)
        await parts.pause(2.)
        check("begun, and longer than the wait: no error",
              [t for t, _ in said(log)] ==
              ["print paused", "switched to backup spool"], said(log))
        await pause(server, c, "printing", exception=dict(RUNOUT))
        await parts.pause(1.)
        check("printing again: nothing more",
              len(log) == 2 and c._runout_held is None, said(log))

        # The printer says that it is refilling (the same toolhead: its
        # map stays)
        server, c, log = await runout(ROWS, REFILL_WAIT=1.)
        await c._on_status_update(
            {"machine_state_manager": {"action_code": 131}}, 0)
        await parts.pause(2.)
        check("the printer says that it's refilling: no error",
              said(log) == [REFILLING], said(log))
        # ...and nothing comes of it
        pn.REFILL_MOST = 2.
        await parts.pause(1.2)
        check("...but not for ever", [t for t, _ in said(log)] ==
              ["print paused", "Error: paused"], said(log))

        # The printer can't: it reports the runout as a fault, only then
        server, c, log = await runout(ROWS, REFILL_WAIT=60., REFILL_MOST=60.)
        await parts.pause(.5)
        await c._on_exception(dict(RUNOUT))
        await parts.pause(1.)
        got = said(log)
        check("the printer says that it couldn't: the error at once",
              [t for t, _ in got] == ["print paused", "Error: paused"], got)
        await asyncio.sleep(c.settle_time + .5)
        check("...and once", len(log) == 2, said(log))

        # It began, and the backup spool didn't load
        server, c, log = await runout(ROWS)
        await c._on_status_update(
            {"print_task_config": {"extruder_map_table": [1, 0]}}, 0)
        await parts.pause(.5)
        await c._on_exception({"id": 525, "index": 3, "code": 16, "level": 2,
                               "message": "another feeder"})
        await parts.pause(.8)
        check("another toolhead's feeder says nothing about it",
              c._runout_held is not None and "Error: paused" not in
              [t for t, _ in said(log)], said(log))
        log.clear()
        await c._on_exception({"id": 525, "index": 1, "code": 5, "level": 2,
                               "message": "backup feeder timed out"})
        await parts.pause(.8)
        got = [(t, b) for t, b in said(log) if t == "Error: paused"]
        check("the backup's feeder: the error, naming that",
              len(got) == 1 and "Toolhead 2 filament feeder loading timed out"
              in got[0][1], said(log))

        # The printer's word came before the pause was seen
        server, c, log = mk(ROWS)
        tp.STATE["print_task_config"] = two_spools()
        await tp.start_job(server)
        await parts.pause(.3)
        log.clear()
        await c._on_exception(dict(RUNOUT))
        await pause(server, c, "paused", exception=dict(RUNOUT))
        await parts.pause(.8)
        check("refused before the pause was seen: only the error",
              [t for t, _ in said(log)] == ["Error: paused"], said(log))

        # No word from the printer at all
        server, c, log = await runout(ROWS, REFILL_WAIT=1.5)
        await parts.pause(2.5)
        check("no refill and no word: the error after the wait",
              [t for t, _ in said(log)] == ["print paused", "Error: paused"],
              said(log))

        # Error off: a refill that doesn't come is still said
        server, c, log = await runout(["paused"], REFILL_WAIT=1.)
        await parts.pause(2.)
        check("Error off: Print paused says that it couldn't",
              said(log) == [REFILLING, (
                  "print paused", "Why: Filament ran out, couldn't refill from "
                  "the backup spool.")], said(log))

        # Nothing that would say it: the error at once
        server, c, log = await runout(["error"], REFILL_WAIT=60.)
        await parts.pause(.8)
        check("neither Print paused nor Switched to backup spool on: the "
              "error at once", [t for t, _ in said(log)] == ["Error: paused"],
              said(log))
        # Found so when the printer is back: it may be hours old
        server, c, log = mk(ROWS)
        tp.STATE["print_task_config"] = two_spools()
        await tp.start_job(server)
        await parts.pause(.3)
        log.clear()
        c._status["print_stats"]["state"] = "paused"
        await c._on_job_event(JobEvent.PAUSED, {}, tp.ps(
            "paused", exception=dict(RUNOUT)), found=True)
        await parts.pause(3.6)
        check("a runout found when the printer is back: the error at once",
              [t for t, _ in said(log)] == ["Error: paused"], said(log))
        log.clear()
        pn._ERRORS_SEEN.clear()
        c._status["machine_state_manager"]["action_code"] = 131
        await c._on_job_event(JobEvent.PAUSED, {}, tp.ps(
            "paused", exception=dict(RUNOUT)), found=True)
        await parts.pause(.5)
        check("...unless the printer says that it is refilling",
              said(log) == [REFILLING], said(log))
        # No backup spool: the error at once, as ever
        server, c, log = await runout(ROWS, two_spools(
            filament_type=["PLA", "PETG"]))
        await parts.pause(.8)
        check("no backup spool: the error at once",
              [t for t, _ in said(log)] == ["Error: paused"], said(log))
        # ...but a new one waiting in the same toolhead's feeder is one
        c._feeds = ["filament_feed left"]
        c._status["filament_feed left"] = {"extruder0": {
            "module_exist": True, "filament_detected": True,
            "disable_auto": False}}
        check("a new spool in the toolhead's own feeder counts",
              c._refill_expected(RUNOUT))
        c._status["filament_feed left"]["extruder0"]["disable_auto"] = True
        check("...not with that feeder switched off",
              not c._refill_expected(RUNOUT))
    finally:
        pn.REFILL_WAIT, pn.REFILL_MOST = was


# ---- 11: the second backup spool ------------------------------------------

async def test_then():
    print("Two backup spools: the second line says Then")
    server, c, log = mk(["filament_low"])
    b = [dict(ch=1, sid=0, name="X PLA", rem=300., own=0., exact=True),
         dict(ch=2, sid=0, name="X PLA", rem=0., own=0., exact=False)]
    c._status["print_task_config"].update(two_spools())
    it = dict(ch=0, sid=0, name="X PLA", rem=40., full=1000., need=0.,
              refill_on=True, exact=True, backups=b, blockers=[])
    text = c._low_text(it, None)
    check("built in", "Refill is on. Next: Toolhead 2 (X PLA), 300 g left, "
          "an exact match.\nThen: Toolhead 3 (X PLA), amount left unknown, "
          "an inexact match" in text and text.count("Refill is on") == 1,
          text)
    event = {"issues": [{
        "label": "Toolhead 1", "grams_left": 40., "grams_full": 1000.,
        "backups": [{"label": "ACE 1 slot 1", "ace": True},
                    {"label": "ACE 1 slot 2", "ace": True},
                    {"label": "Toolhead 2", "grams_left": 300.,
                     "exact": True}], "refill": True, "blockers": []}]}
    want = ("Quad Replenish is on: ACE 1 slot 1 is an exact match.\n"
            "Then: ACE 1 slot 2, an exact match.\n"
            "Then: Toolhead 2, 300 g left, an exact match.")
    _t, text, _s = await c._compose("filament_low", "", "", event)
    check("...and by the notification's own text", want in text, text)
    pieces = pn.dflt.translated("filament_low", "en")
    ctx = await c._template_context(list(pieces), False, event)
    text = (await c._render_pair(pieces[0], pieces[1], ctx))[1]
    check("...put together from its translated pieces too", want in text,
          text)


# ---- 13: a printer with one toolhead ---------------------------------------

async def test_one_toolhead():
    print("A printer with one toolhead: no Toolhead 1 over the spool")
    server, c, log = mk(["filament_change"])
    spool = dict(ch=0, sid=0, name="PLA", rem=40., full=1000., need=50.,
                 colour=(200, 60, 40), status="red", backups=[],
                 refill_on=False, exact=True, blockers=[])
    c.printer.extruders = ["extruder"]
    rows = [c._issue_row(dict(spool)), c._low_row(dict(spool)),
            await c._runout_row(), c._sample_rows("filament_change")[0]]
    check("not in the picture", [r["toolhead"] for r in rows] == [""] * 4,
          rows)
    card = await c._status_card("paused")
    check("nor in the status card", "extruder_label" not in card, card)
    slot = dict(spool, mmu={"slot": {"label": "ACE 1 slot 2"}})
    check("an MMU's slot is still named",
          c._issue_row(slot)["toolhead"] == "ACE 1 slot 2")
    one = os.path.join(tp.WORK, "one.jpg")
    two = os.path.join(tp.WORK, "two.jpg")
    from PIL import Image
    pn.images.render([rows[0]], one)
    pn.images.render([dict(rows[0], toolhead="Toolhead 1")], two)
    sizes = [Image.open(p).size for p in (one, two)]
    check("...and no empty line where it stood", sizes[0][1] < sizes[1][1],
          sizes)
    c.printer.toolhead_labels = ("Left nozzle",)
    check("a nozzle its printer names is still named",
          c._issue_row(dict(spool))["toolhead"] == "Left nozzle")
    del c.printer.toolhead_labels
    c.printer.extruders = ["extruder", "extruder1"]
    check("several toolheads: named",
          c._issue_row(dict(spool))["toolhead"] == "Toolhead 1")


# ---- 16: updates that Do not disturb held back ----------------------------

async def test_updates_held():
    print("Do not disturb: a notification about an update, at the next "
          "check")
    import test_do_not_disturb as dnd
    sat, sun = dnd.at(2026, 12, 26, 12, 0), dnd.at(2026, 12, 27, 12, 0)
    su = pn.selfupdate
    was = su.notified_file
    work = tempfile.mkdtemp()
    su.notified_file = os.path.join(work, "notified")
    log = []
    new = {"latest": "99.0.0", "date": "2026-12-20", "security": False}

    def made(rules):
        tp.reset_world()
        del log[:]
        server, c = dnd.quiet_component(
            rules, ("pushraker_update", "updates"), log, sat)
        c._updates_path = os.path.join(work, "updates.json")
        if os.path.exists(c._updates_path):
            os.remove(c._updates_path)
        return server, c

    def went():
        got = sorted(e["channel"] for e in log)
        del log[:]
        return got
    try:
        # One destination sleeps on Saturday
        server, c = made({"B": dnd.SATURDAY})
        ok = await c.pushraker_update(new)
        su.mark_notified("99.0.0")
        check("a new Pushraker: to the others", ok and went() ==
              ["A", "Mail"])
        await c.pushraker_update(new)
        check("...the next check, still held back there: nothing",
              went() == [])
        c._dnd_at = lambda event: sun
        ok = await c.pushraker_update(new)
        check("...the check after that: to that one alone", ok and
              went() == ["B"])
        await c.pushraker_update(new)
        check("...once", went() == [])

        # Every destination sleeps
        server, c = made(dict.fromkeys(("A", "B", "Mail"), dnd.SATURDAY))
        os.remove(su.notified_file)
        ok = await c.pushraker_update(new)
        check("held back everywhere: not taken for told", not ok and
              went() == [] and su.notified() == "")
        c._dnd_at = lambda event: sun
        ok = await c.pushraker_update(new)
        check("...told at the next check", ok and
              went() == ["A", "B", "Mail"])

        # A plugin
        server, c = made({"B": dnd.SATURDAY})
        u = {"id": "happy_hare", "name": "Box", "latest": "9.9", "current": "1.0",
             "ok": True, "held": False}
        reg, real = pn.extensions.REGISTRY, pn.extensions.REGISTRY.updates
        reg.updates = lambda: [u]
        try:
            await c.plugin_update(u)
            check("a plugin's update: to the others", went() ==
                  ["A", "Mail"])
            c._dnd_at = lambda event: sun
            await c.plugin_owed()
            check("...at the next check to that one", went() == ["B"])
            await c.plugin_owed()
            check("...once", went() == [])
            c._dnd_at = lambda event: sat
            await c.plugin_update(u)
            went()
            u["latest"] = "9.10"
            c._dnd_at = lambda event: sun
            await c.plugin_owed()
            check("...not for a version that a newer one has replaced",
                  went() == [])
        finally:
            reg.updates = real

        # Software updates (Moonraker's update manager)
        server, c = made({"B": dnd.SATURDAY})
        c.update_notify = "changes"
        status = pn.compat.update_status

        async def found(*a, **k):
            return {"klipper": {"configured_type": "git_repo",
                                "version": "v1", "remote_version": "v2"}}
        pn.compat.update_status = found
        try:
            await c._check_updates()
            check("Software updates: to the others", went() ==
                  ["A", "Mail"])
            c._dnd_at = lambda event: sun
            await c._check_updates()
            check("...at the next check to that one, though nothing is new",
                  went() == ["B"])
            await c._check_updates()
            check("...once", went() == [])
            server, c = made(dict.fromkeys(("A", "B", "Mail"),
                                           dnd.SATURDAY))
            c.update_notify = "changes"
            out = await c._update_check()
            check("...held back everywhere: said why", not out["sent"] and
                  out["reason"] == "not sent: Do not disturb", out)
            c._dnd_at = lambda event: sun
            await c._check_updates()
            check("...and told at the next check", went() ==
                  ["A", "B", "Mail"])
        finally:
            pn.compat.update_status = status
    finally:
        su.notified_file = was


async def test_security_update():
    print("A security update goes to every destination")
    tp.reset_world()
    server, c = tp.make({}, {})
    s = st.defaults("U1")
    s.update(enabled=True, destinations=[
        dict(st.new_destination("ntfy", "n1"), name="Phone",
             server="https://n.example"),
        dict(st.new_destination("email", "e1"), name="Mail",
             email_host="mail.example", email_from="a@example.com"),
        dict(st.new_destination("ntfy", "n2"), name="Tablet",
             server="https://n.example")],
        dest_channels={"n1": "a", "n2": "b", "e1": "b@example.com"})
    s["rows"]["pushraker_update"].update(to=["n1"], enabled=True)
    c.env, c.settings = st.Env(), s
    c._apply_options(st.render_options(s, c.env))
    went = []

    async def send(rid, *a, **k):
        went.append(sorted(d.name for d in c.rows[rid][1]))
        return True
    c._send = send
    su = pn.selfupdate
    was, su.notified_file = su.notified_file, os.path.join(
        tempfile.mkdtemp(), "notified")
    try:
        await c.pushraker_update({"latest": "99.0.0"})
        await c.pushraker_update({"latest": "99.0.1", "security": True})
        await c.pushraker_update({"latest": "99.0.2"})
        check("an ordinary one where it is ticked, a security update "
              "everywhere, email too, and then as before", went == [
                  ["Phone"], ["Mail", "Phone", "Tablet"], ["Phone"]], went)
        # The only one that it goes to can't be used, and another has its
        # topic at another printer only (standalone sends from one)
        s["destinations"][0]["server"] = ""
        del s["dest_channels"]["n2"]
        c._apply_options(st.render_options(s, c.env))
        del went[:]
        await c.pushraker_update({"latest": "99.0.3", "security": True})
        await c.pushraker_update({"latest": "99.0.4", "security": True}, [
            None, {"dest_channels": {"n2": "b"}}])
        check("its only destination can't be used: the others all the same, "
              "with another printer's topic too", went == [
                  ["Mail"], ["Mail", "Tablet"]], went)
        # ...marked as without a topic when these settings were saved
        # (none of this printer's own goes there)
        for r in s["rows"].values():
            r.update(to=["e1"], enabled=True)
        s["rows"]["pushraker_error"].update(to=["n2"])
        kept = st.validate(json.loads(json.dumps(s)), s, c.env)
        c.settings = kept
        c._apply_options(st.render_options(kept, c.env))
        del went[:]
        await c.pushraker_update({"latest": "99.0.45", "security": True}, [
            {"dest_channels": {"n2": "b"}}])
        check("...and marked so by a save", kept["destinations"][2].get(
            "problem_field") == "system_channels" and "Tablet" in went[0],
              (went, kept["destinations"][2].get("problem_field")))
        c.settings = s
        s["rows"]["pushraker_update"].update(to=[], enabled=False)
        c._apply_options(st.render_options(s, c.env))
        del went[:]
        await c.pushraker_update({"latest": "99.0.5", "security": True})
        check("turned off: not even that", went == [], went)
    finally:
        su.notified_file = was


# ---- 30: what a webhook's program answers ----------------------------------

class Program(http.server.BaseHTTPRequestHandler):
    """Another program: answers each POST with the next of `say` (a
    status, or a status and its Retry-After), then 200."""
    say, heard = [], []

    def do_POST(self):
        body = json.loads(self.rfile.read(
            int(self.headers["Content-Length"])))
        code = self.say.pop(0) if self.say else 200
        code, wait = code if isinstance(code, tuple) else (code, None)
        self.heard.append((time.monotonic(), code,
                           bool(body.get("attachments"))))
        self.send_response(code)
        if wait is not None:
            self.send_header("Retry-After", wait)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *a):
        pass


async def test_webhook_answers():
    print("What a webhook's program answers")
    import apprise
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Program)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    was = (pn.SEND_RETRY_DELAYS, pn.SEND_LATER_FOR, pn.SEND_LATER_EVERY)
    pn.SEND_RETRY_DELAYS = (.05,) * 4
    pn.SEND_LATER_FOR, pn.SEND_LATER_EVERY = 6., .1

    async def send(*say, image="none"):
        tp.reset_world()
        errors = []
        server, c = tp.make({}, {"pushraker_error": [
            ("telegram", tp.FakeService(errors, "telegram"), False)]})
        ap = apprise.Apprise()
        ap.add(f"json://127.0.0.1:{srv.server_port}/hook")
        for x in ap:
            x.request_rate_per_sec = 0
        pn.answers.limit(ap)
        c.rows["complete"] = (image, [pn.Destination("webhook", ap, False,
                                                     "Hook")])
        Program.say, Program.heard = list(say), []
        ok = await c._send("complete", "Complete", "x")
        await parts.pause(.2)
        return ok, Program.heard, [e["body"] for e in errors]
    try:
        for code in (500, 502, 503, 408, 425, 429):
            ok, heard, errors = await send(code, code)
            check(f"{code}: tried again until it is taken",
                  ok and len(heard) == 3 and not errors, (ok, heard, errors))
        ok, heard, errors = await send(*(503,) * 8)
        check("503 for longer than the first attempts: still tried",
              ok and len(heard) == 9 and len(errors) == 1
              and "Still trying" in errors[0], (ok, len(heard), errors))
        for code in (400, 401, 403, 404, 405, 410, 422):
            ok, heard, errors = await send(*(code,) * 9)
            check(f"{code}: failed at once, and reported once",
                  not ok and len(heard) == 1 and len(errors) == 1
                  and str(code) in errors[0] and "Couldn't send" in
                  errors[0], (ok, heard, errors))
        for code, tries in ((404, 1), (410, 1), (413, 2)):
            ok, heard, errors = await send(*(code,) * 9, image="snapshot")
            check(f"{code} to one with a picture: " + (
                "not tried without it" if tries == 1 else
                "once more without it"), not ok and
                [p for _, _, p in heard] == [True, False][:tries],
                (ok, heard))
        ok, heard, errors = await send((429, "1"))
        gap = heard[1][0] - heard[0][0] if len(heard) > 1 else 0
        check("429 with Retry-After: 1: tried again after a second",
              ok and 1. <= gap < 2., (ok, gap))
        at = email.utils.formatdate(time.time() + 3, usegmt=True)
        ok, heard, errors = await send((503, at))
        gap = heard[1][0] - heard[0][0] if len(heard) > 1 else 0
        check("...or after a date", ok and 1. <= gap < 4., (ok, gap))
        pn.SEND_LATER_FOR = 1.
        try:
            # (a limit of its own: it would sleep for the day)
            ok, heard, errors = await asyncio.wait_for(
                send((503, "86400")), 10)
        except asyncio.TimeoutError:
            ok, heard = False, Program.heard
        gap = heard[1][0] - heard[0][0] if len(heard) > 1 else 0
        check("...asked to wait a day: no longer than it is tried",
              ok and len(heard) == 2 and gap < 1.5, (ok, heard))
        ok, heard, errors = await send((503, "soon"))
        check("...something that is neither: as without it", ok and
              len(heard) == 2, (ok, heard))
    finally:
        srv.shutdown()
        (pn.SEND_RETRY_DELAYS, pn.SEND_LATER_FOR,
         pn.SEND_LATER_EVERY) = was


async def main():
    only = sys.argv[1:]
    for name, fn in list(globals().items()):
        if name.startswith("test_") and (not only or name in only):
            await fn()
    print(f"\n{_passes} passed, {_failures} failed")
    return 1 if _failures else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
