#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What the reviews of 25 Dec 2026 found in standalone, on
test_standalone.py's stand-in Moonraker.

  python3 tests/test_review_standalone.py      (needs tornado)
"""

import asyncio
import logging
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402
import test_standalone as ts  # noqa: E402

check, wait_for = ts.check, ts.wait_for


class Printer(ts.FakeMoonraker):
    """A stand-in Moonraker with a print of its own: `ps` is its
    print_stats, `jobs` its job history (newest first)."""

    def __init__(self):
        super().__init__()
        self.ps = {"state": "standby", "filename": "", "info": {},
                   "print_duration": 0, "total_duration": 0,
                   "filament_used": 0}
        self.jobs = []
        self.objects = self.objects + ["exclude_object"]

    async def answer(self, method, params):
        if method in ("printer.objects.query", "printer.objects.subscribe"):
            r = await super().answer(method, params)
            if "print_stats" in r["status"]:
                r["status"]["print_stats"] = dict(self.ps)
            return r
        if method == "server.history.list":
            return {"jobs": list(self.jobs)}
        if method == "server.history.get_job":
            return {"job": next((j for j in self.jobs
                                 if j["job_id"] == params.get("uid")), None)}
        return await super().answer(method, params)

    async def drop(self):
        for ws in list(self.ws):
            await ws.close()


def job(i, status, ago=0, pd=0):
    return {"job_id": i, "filename": "benchy.gcode", "status": status,
            "start_time": 1.0, "print_duration": pd, "total_duration": pd,
            "end_time": time.time() - ago if ago else None}


async def standalone(fake, data):
    from pushraker.standalone import host as hostmod
    from pushraker import extensions as exmod
    srv = ts.TestServer(fake.app())
    await srv.start_server()
    exmod.REGISTRY.install_dir = None
    host = hostmod.Host(data)
    client = ts.TestClient(ts.TestServer(host.app()))
    await client.start_server()
    _st, j = await ts.add_printer(client, address=f"127.0.0.1:{srv.port}",
                                  name="Alpha")
    p = host.printers[j["result"]["id"]]
    return srv, host, client, p


def listen(comp, rids):
    """What the component sends: [(notification, text)]."""
    sent = []

    async def send(rid, title, body, *a, **k):
        try:
            text = body() if callable(body) else body
        except Exception as e:
            text = repr(e)
        sent.append((rid, text))
        return True
    comp._send = send
    rows = {r: ("none", []) for r in rids}
    comp.rows = dict(rows)
    apply = comp._apply_options

    def applied(*a, **k):
        # (the settings are read again at each Klipper ready)
        r = apply(*a, **k)
        comp.rows = dict(rows)
        return r
    comp._apply_options = applied
    return sent


async def test_gap():
    print("standalone: what a print did while the printer couldn't be "
          "reached")
    fake = Printer()
    with tempfile.TemporaryDirectory() as data:
        srv, host, client, p = await standalone(fake, data)
        try:
            c = p.component
            sent = listen(c, ["started", "paused", "resumed", "complete",
                              "progress_25", "progress_50", "first_layer",
                              "layer_started"])
            # (what adding the printer still does is over)
            await parts.pause(2.)
            fake.jobs = [job("0001", "in_progress")]
            fake.ps = dict(fake.ps, state="printing",
                           filename="benchy.gcode", print_duration=100,
                           total_duration=100,
                           info={"current_layer": 3, "total_layer": 50})
            await fake.push("notify_status_update",
                            [{"print_stats": dict(fake.ps)}, 1.0])
            ok = await wait_for(lambda: c._job_active
                                and any(r == "started" for r, _ in sent))
            check("a print begins: followed", ok and c._job_hist == "0001",
                  (sent, c._job_hist))
            del sent[:]
            n = c._job_number
            ready = []
            p.shim.register_event_handler("server:klippy_ready",
                                          lambda: ready.append(1))
            # It pauses while the connection is down
            fake.ps = dict(fake.ps, state="paused", total_duration=130)
            await fake.drop()
            ok = await wait_for(lambda: any(r == "paused" for r, _ in sent),
                                15)
            check("paused while unreachable: Print paused after the "
                  "reconnect, once", ok and
                  [r for r, _ in sent] == ["paused"]
                  and c._job_number == n, sent)
            # ...and is printing again by the next reconnect
            del sent[:], ready[:]
            fake.ps = dict(fake.ps, state="printing", total_duration=150)
            await fake.drop()
            ok = await wait_for(lambda: any(r == "resumed" for r, _ in sent),
                                15)
            check("resumed while unreachable: Print resumed",
                  ok and [r for r, _ in sent] == ["resumed"], sent)
            # The print ends and the same file begins again
            del sent[:], ready[:]
            fake.jobs = [job("0002", "in_progress"),
                         job("0001", "completed", ago=300, pd=3600)]
            fake.ps = dict(fake.ps, state="printing", print_duration=20,
                           total_duration=20,
                           info={"current_layer": 0, "total_layer": 50})
            await fake.drop()
            ok = await wait_for(lambda: ready and c._job_number == n + 1
                                and len(sent) > 1, 15)
            check("the same file printed again meanwhile: the first "
                  "print's end told, then the start of the next, a job of "
                  "its own", ok and [r for r, _ in sent] ==
                  ["complete", "started"]
                  and "5m ago" in sent[0][1] and c._job_hist == "0002"
                  and not c._milestones_sent, (sent, c._job_number, n))
        finally:
            await client.close()
            await srv.close()


async def test_busy():
    print("standalone: what counts as printing")
    from pushraker import selfupdate
    from pushraker.standalone import host as hostmod
    fake = Printer()
    with tempfile.TemporaryDirectory() as data:
        srv, host, client, p = await standalone(fake, data)
        try:
            c = p.component
            fake.ps = dict(fake.ps, state="printing",
                           filename="benchy.gcode")
            await fake.push("notify_status_update",
                            [{"print_stats": dict(fake.ps)}, 1.0])
            await wait_for(lambda: c._busy())
            check("a printer that prints", host.printing() == ["Alpha"],
                  host.printing())
            api = f"/p/{p.id}/server/pushraker/extensions"
            r = await client.post(api, json={"action": "install",
                                             "id": "afc"})
            check("a plugin change through the printer's own address: "
                  "refused while printing", r.status == 409,
                  (r.status, await r.text()))
            r = await client.post(api, json={"action": "versions",
                                             "id": "afc"})
            check("...looking isn't", r.status != 409, r.status)

            # Updated while a print began: the restart waits for its end
            calls = []
            was = (selfupdate.pip_install, selfupdate.restart_self,
                   selfupdate.method, selfupdate.check, selfupdate.newer,
                   hostmod.RESTART_POLL)
            idle = dict(fake.ps, state="complete")

            async def pip(version, standalone=False):
                # (a print begins while pip runs)
                c._status["print_stats"]["state"] = "printing"

            async def newest():
                return {"latest": "99.0.0"}
            c._status["print_stats"]["state"] = "standby"
            selfupdate.pip_install = pip
            selfupdate.restart_self = lambda: calls.append(1)
            selfupdate.method = lambda: "pip"
            selfupdate.check = newest
            selfupdate.newer = lambda v: True
            hostmod.RESTART_POLL = .1
            try:
                r = await client.post("/api/selfupdate",
                                      json={"action": "update"})
                d = await r.json()
                await parts.pause(1.6)
                waited = not calls
                c._status["print_stats"]["state"] = "complete"
                ok = await wait_for(lambda: calls, 5)
                check("an update during which a print began: Pushraker "
                      "restarts when the print is over", r.status == 200
                      and waited and ok, (r.status, d, waited, calls))
            finally:
                (selfupdate.pip_install, selfupdate.restart_self,
                 selfupdate.method, selfupdate.check, selfupdate.newer,
                 hostmod.RESTART_POLL) = was
                host._updating = False

            # Switched off in mid-print
            c._status["print_stats"]["state"] = "printing"
            await fake.drop()
            await srv.close()
            await wait_for(lambda: p.shim._lost_at is not None, 10)
            check("a short drop in mid-print still counts as printing",
                  p.shim._lost_at is not None
                  and host.printing() == ["Alpha"], host.printing())
            p.shim._lost_at = time.time() - c.reconnect_minutes * 60 - 5
            check("not heard of for longer than its Connection lost time: "
                  "not printing", host.printing() == [], host.printing())
            ok = True
            try:
                host._not_printing("afc")
            except RuntimeError:
                ok = False
            check("...and plugin changes go ahead", ok)
        finally:
            await client.close()
            await srv.close()


class NameHeld(ts.FakeMoonraker):
    """Moonraker still holding this pushraker's name for its connection
    from before: refused `held` times, then free."""
    held = 0

    @property
    def agent_taken(self):
        self.held -= 1
        return self.held >= 0


async def test_name_kept():
    print("standalone: its name at Moonraker after a drop only this side "
          "noticed")
    from pushraker.standalone import host as hostmod
    pkg = hostmod.connector(hostmod.CONNECTOR)
    mr = sys.modules[pkg.MoonrakerClient.__module__]
    was = mr.AGENT_WAITS
    mr.AGENT_WAITS = (.2, .2, .2)
    fake = NameHeld()
    fake.held = 2
    srv = ts.TestServer(fake.app())
    await srv.start_server()
    c = mr.MoonrakerClient(f"http://127.0.0.1:{srv.port}")
    try:
        c.start()
        await asyncio.wait_for(c.connected.wait(), 10)
        check("the name still held for a moment: waited for, and kept",
              c.agent == "pushraker" and fake.agents == ["pushraker"] * 3,
              (c.agent, fake.agents))
        # Another pushraker really has it: one of its own, for that
        # connection only
        fake.held = 99
        del fake.agents[:]
        c.connected.clear()
        for ws in list(fake.ws):
            await ws.close()
        await asyncio.wait_for(c.connected.wait(), 15)
        other = c.agent
        check("taken for good: joined under another name",
              other.startswith("pushraker-") and c.saved_agent == "pushraker",
              (other, fake.agents))
        fake.held = 0
        del fake.agents[:]
        c.connected.clear()
        for ws in list(fake.ws):
            await ws.close()
        await asyncio.wait_for(c.connected.wait(), 15)
        check("...and under its own again at the next connection",
              c.agent == "pushraker" and fake.agents == ["pushraker"],
              (c.agent, fake.agents))
    finally:
        mr.AGENT_WAITS = was
        await c.close()
        await srv.close()


async def main():
    only = sys.argv[1:]
    for name, t in list(globals().items()):
        if name.startswith("test_") and (not only or name in only):
            try:
                await asyncio.wait_for(t(), 120)
            except BaseException as e:
                if os.environ.get("TRACE"):
                    import traceback
                    traceback.print_exc()
                check(name, False, repr(e))


if __name__ == "__main__":
    if ts.web is None:
        print("tornado isn't installed: skipped")
        sys.exit(0)
    logging.disable(logging.CRITICAL)
    asyncio.run(main())
    print(f"{ts._passes} passed, {ts._failures} failed")
    sys.exit(1 if ts._failures else 0)
