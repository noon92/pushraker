#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Pushraker starts and the printer isn't ready: it is off (standalone),
or its Klipper can't start. The settings are read all the same, and what
doesn't need the printer is sent: incoming webhooks, updates, Pushraker's
own errors, custom notifications that don't read the printer. Nothing is
sent twice when the printer is ready at last. On test_restarts.py's
stand-in printer (standalone) and test_pushraker.py's Moonraker (on a
printer).

  python3 tests/test_before_ready.py [test_name ...]     (needs tornado)
"""

import asyncio
import json
import logging
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402
import test_pushraker as tp  # noqa: E402
import test_restarts as tr  # noqa: E402

ts, pn = tr.ts, tp.pn
check, wait_for, SENT = ts.check, ts.wait_for, tr.SENT
SETTINGS = {
    "enabled": True,
    "destinations": [{"id": "d1", "name": "Phone", "type": "ntfy",
                      "enabled": True, "server": "http://127.0.0.1:9",
                      "topic": "t1"}],
    "rows": {r: {"enabled": True, "to": ["d1"]}
             for r in ("updates", "reconnected", "complete")},
    "system": {"enabled": True}}


def custom(name, when):
    return {"name": name, "when": when, "title": name, "contents": "x",
            "to": ["d1"], "image": "none", "enabled": True}


class World(tr.World):
    """...whose printer can be off or not ready."""

    async def begin(self, extra=None):
        """The printer added, with SETTINGS and an incoming webhook."""
        await self.start()
        await self.post("config", dict(SETTINGS, **(extra or {})))
        hooks = await self.post("hooks", {"add": "Home"})
        self.key = hooks["hooks"][0]["key"]
        self.port = self.srv.port

    async def post(self, name, body, **query):
        pid = next(iter(self.host.printers))
        r = await self.client.post(f"/p/{pid}/server/pushraker/{name}",
                                   json=body, params=query)
        d = await r.json()
        return d.get("result", d)

    async def off(self):
        await self.srv.close()

    async def on(self):
        self.srv = ts.TestServer(self.fake.app(), port=self.port)
        await self.srv.start_server()

    async def again(self):
        """Pushraker starts, whatever the printer does."""
        from pushraker.standalone import host as hostmod
        self.host = hostmod.Host(self.data)
        self.client = ts.TestClient(ts.TestServer(self.host.app()))
        await self.client.start_server()
        await wait_for(lambda: self.host.printers, 10)
        self.c = next(iter(self.host.printers.values())).component


def rids():
    return [r for r, _ in SENT]


async def test_printer_off():
    print("Standalone, Pushraker starts and the printer is off")
    with tempfile.TemporaryDirectory() as data:
        w = World(data)
        try:
            await w.begin({"custom": [
                custom("Answers", "machine.connected"),
                custom("Clock", "event.time.timestamp > 0"),
                custom("Bed", "printer.heater_bed.temperature > 1")]})
            check("(the settings are the printer's)", "macro_default" in
                  w.c.rows and len(w.c.settings["custom"]) == 3,
                  (sorted(w.c.rows), w.c.settings.get("custom")))
            await w.stop()
            await w.off()
            del SENT[:]
            pn.CUSTOM_ALONE = 2.
            await w.again()
            got = await w.post("hook", {"title": "Door"}, key=w.key)
            check("an incoming webhook is sent at once",
                  got.get("queued") is True and await wait_for(
                      lambda: SENT and SENT[0][0] == "macro_default", 5),
                  (got, SENT))
            check("...and not with a key of nobody's", "unknown key" in str(
                await w.post("hook", {"title": "Door"}, key="nobody")))
            check("the settings are read, and the printer isn't ready",
                  not w.c._ready_once and w.c.settings.get("enabled")
                  and {pn.ERROR_ROW, "pushraker_update", "reconnected"}
                  <= set(w.c.rows), sorted(w.c.rows))
            del SENT[:]
            w.c._pushraker_error("The test", "it failed", key="before")
            check("an error of Pushraker's own is sent",
                  await wait_for(lambda: rids() == [pn.ERROR_ROW], 5), SENT)
            del SENT[:]
            # Another edit of the file is taken over meanwhile
            path = w.c.store.settings_path
            with open(path, encoding="utf-8") as f:
                text = f.read()
            with open(path, "w", encoding="utf-8") as f:
                f.write(text.replace("[pushraker]\n",
                                     "[pushraker]\nmin_level: 1\n"
                                     "driver_temp: 88\n", 1))
            check("an edit of pushraker.conf is applied",
                  await wait_for(lambda: w.c.driver_hot == 88, 5),
                  w.c.driver_hot)
            await wait_for(lambda: "Clock" in w.c._custom_was, 8)
            check("only the conditions that don't read the printer are "
                  "looked at", set(w.c._custom_was) == {"Answers", "Clock"}
                  and not SENT, (w.c._custom_was, SENT))
            await w.on()
            check("the printer is switched on: a condition about that is "
                  "sent", await wait_for(
                      lambda: rids() == ["custom_Answers"], 60), SENT)
            await wait_for(lambda: w.c._ready_once, 20)
            await wait_for(lambda: "Bed" in w.c._custom_was, 8)
            await parts.pause(1.)
            check("...once, and nothing else again at its ready",
                  rids() == ["custom_Answers"], SENT)
            # A quick restart with the printer on: nothing is news
            await w.stop()
            del SENT[:]
            await w.again()
            await wait_for(lambda: "Answers" in w.c._custom_was, 15)
            await parts.pause(1.)
            check("a restart with the printer on: nothing",
                  w.c._ready_once and not SENT, SENT)
        finally:
            await w.close()


async def test_klipper_not_ready():
    print("Standalone, Klipper can't start: its Moonraker answers")
    with tempfile.TemporaryDirectory() as data:
        w = World(data)
        try:
            await w.begin()
            await w.stop()
            w.fake.klippy = "error"
            await w.again()
            check("what that Moonraker has is known: Software updates",
                  await wait_for(lambda: "updates" in w.c.rows, 10)
                  and not w.c._ready_once, sorted(w.c.rows))
            real, seen = w.c._reload, []

            async def reload(why):
                seen.append(why)
                await real(why)
            w.c._reload = reload
            w.fake.klippy = "ready"
            await w.fake.push("notify_klippy_ready", [])
            await wait_for(lambda: "klippy ready" in seen, 10)
            await parts.pause(.6)
            check("ready at last: the settings read again, nothing sent",
                  "klippy ready" in seen and w.c._ready_once
                  and not SENT, (seen, SENT))
        finally:
            await w.close()


async def test_on_a_printer():
    print("On a printer, Moonraker starts and Klipper can't")
    tp.reset_world()
    pn._ERRORS_SEEN.clear()
    Request, was = tp.WebRequest, tp.STATE.get("webhooks")
    c = pn.PushNotifications(tp.Config(tp.Server(), dict(name="M")))
    await c._on_klippy_ready()
    await c._save(json.loads(json.dumps(SETTINGS)))
    key = (await c._ep_hooks(Request("POST", {"add": "Home"}))
           )["hooks"][0]["key"]
    await c.close()
    su = pn.selfupdate
    kept = (su.failed, su.back_due, su._back_said, su._installer)
    try:
        for state in ("error", "startup", "shutdown", "disconnected"):
            tp.STATE["webhooks"] = {"state": state}
            c = pn.PushNotifications(tp.Config(tp.Server(), dict(name="M")))
            await c.component_init()
            await wait_for(lambda: c.rows, 5)
            got = await c._ep_hook(Request("POST", {
                "key": key, "title": "x"}))
            check(f"Klipper {state}: the settings are read, a webhook sent",
                  not c._ready_once and pn.ERROR_ROW in c.rows
                  and got["queued"] is True, (sorted(c.rows), got))
            su.failed, su._installer = ("9.9.0", "it didn't start"), None
            su.back_due, su._back_said = True, False
            check("...an update that was taken back is said now",
                  c.update_taken_back() is True)
            await c.close()
        # The first request comes before anything was read
        c = pn.PushNotifications(tp.Config(tp.Server(), dict(name="M")))
        got = await c._ep_hook(Request("POST", {"key": key, "title": "x"}))
        check("a webhook in the first moment: read then", got["queued"], got)
        # What was applied before the printer was known is applied again at
        # its ready, also when something in the file can't be used
        c.settings = {}
        path = c.store.settings_path
        with open(path, encoding="utf-8") as f:
            text = f.read()
        with open(path, "w", encoding="utf-8") as f:
            f.write(text + "\n[pushraker destination bad!]\ntype: ntfy\n")
        applied = []
        real = c._apply_options
        c._apply_options = lambda o: (applied.append(1), real(o))
        await c._on_klippy_ready()
        check("...applied at Klipper's ready as well", applied, applied)
        await c.close()
    finally:
        su.failed, su.back_due, su._back_said, su._installer = kept
        tp.STATE["webhooks"] = was or {"state": "ready"}
        if was is None:
            tp.STATE.pop("webhooks", None)


async def test_a_cancel_that_is_lost():
    print("Pushraker ends while conditions are looked at")
    # Python 3.9 to 3.11 (asyncio.wait_for): what is waited for is there in
    # the same moment as the cancel, which is then lost
    c = pn.PushNotifications.__new__(pn.PushNotifications)
    began = asyncio.Event()

    async def look(_alone):
        began.set()
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            pass
    c._custom_sleep, c._custom_check = lambda: 0., look
    c._ready_once, c._klippy_shutdown = False, lambda: True
    c._custom_from = -1e9
    task = asyncio.ensure_future(c._custom_watch())
    await asyncio.wait_for(began.wait(), 5)
    c._closed = True
    task.cancel()
    await asyncio.wait([task], timeout=3)
    check("it ends all the same", task.done())
    task.cancel()


async def main():
    only = sys.argv[1:]
    real = pn.PushNotifications._send

    async def send(self, rid, title, body, *a, **k):
        if rid not in self.rows:
            return False
        SENT.append((rid, body() if callable(body) else body))
        return True
    was = pn.SETTINGS_POLL, pn.CUSTOM_ALONE, pn.CUSTOM_INTERVAL
    pn.PushNotifications._send = send
    pn.SETTINGS_POLL, pn.CUSTOM_INTERVAL = .5, .5
    try:
        for name, t in list(globals().items()):
            if name.startswith("test_") and (not only or name in only):
                try:
                    await asyncio.wait_for(t(), 150)
                except BaseException as e:
                    if os.environ.get("TRACE"):
                        import traceback
                        traceback.print_exc()
                    check(name, False, repr(e))
    finally:
        pn.PushNotifications._send = real
        pn.SETTINGS_POLL, pn.CUSTOM_ALONE, pn.CUSTOM_INTERVAL = was
        shutil.rmtree(tp.WORK, ignore_errors=True)


if __name__ == "__main__":
    if ts.web is None:
        print("tornado isn't installed: skipped")
        sys.exit(0)
    logging.disable(logging.CRITICAL)
    asyncio.run(main())
    print(f"{ts._passes} passed, {ts._failures} failed")
    sys.exit(1 if ts._failures else 0)
