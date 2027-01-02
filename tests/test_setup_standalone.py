#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Standalone with a printer that hasn't connected since Pushraker started,
and with an older connector: what the second review of 25 Dec 2026 found.
On test_standalone.py's stand-in Moonraker.

  python3 tests/test_setup_standalone.py      (needs tornado)
"""

import asyncio
import hashlib
import json
import logging
import os
import re
import shutil
import sys
import tempfile
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_standalone as ts  # noqa: E402
import test_review_standalone as rs  # noqa: E402

check = ts.check


async def with_one_off(data, **settings):
    """Standalone with Alpha, which answers, and "Able" (first by name),
    which has been switched off since before Pushraker started. Both send
    to one ntfy."""
    from pushraker import settings as st
    folder = os.path.join(data, "printers", "off")
    os.makedirs(os.path.join(folder, "config"))
    with open(os.path.join(data, "standalone.json"), "w") as f:
        json.dump({"printers": [{"id": "off", "name": "Able", "api_key": "",
                                 "url": "http://127.0.0.1:1"}],
                   "port": 4665, "password": None, "tailscale_site": 41}, f)
    shared = st.DestinationStore(data)
    d = st.new_destination("ntfy", "d1", "ntfy")
    d["server"] = "http://127.0.0.1:9"
    store = st.Store(os.path.join(folder, "config"), folder, name="Able",
                     shared=shared)
    s = store.load()
    s.update(destinations=[d], dest_channels={"d1": "mytopic"},
             enabled=True, **settings)
    store.save(s)
    return await rs.standalone(rs.Printer(), data)


async def test_off_and_reset():
    print("A printer that is off: Diagnostics ready, and Reset › "
          "Destinations")
    with tempfile.TemporaryDirectory() as data:
        srv, host, client, p = await with_one_off(data)
        off = host.printers["off"]
        try:
            asked = []

            async def ready(info, url):
                asked.append("Alpha")
                return True

            async def isnt(info, url):
                asked.append("Able")
                return False
            p.component.diagnostics_ready = ready
            off.component.diagnostics_ready = isnt
            await host._diag_notify({"url": ""})
            check("Diagnostics ready: a printer that can't send it is "
                  "passed over", asked == ["Able", "Alpha"], asked)
            asked.clear()
            off.component.diagnostics_ready = ready
            await host._diag_notify({"url": ""})
            check("...and it goes out once", asked == ["Alpha"], asked)
            r = await client.post("/api/destinations/reset", json={})
            now = off.component.store.now()
            check("the reset: its notifications are off too",
                  r.status == 200 and not now["enabled"], now["enabled"])
            r = await client.post("/p/off/server/pushraker/config",
                                  json={"layers_complete": 3})
            check("...so another setting can be saved for it",
                  r.status == 200, await r.text())
        finally:
            await client.close()
            await srv.close()


async def test_sidebar_link_said():
    print("A printer that is off: what is left on it, when it's removed")
    with tempfile.TemporaryDirectory() as data:
        srv, host, client, _p = await with_one_off(
            data, mainsail_link="shown")
        try:
            got = [x["id"] for x in host.added_to(host.printers["off"])]
            check("the link in Mainsail's menu is said", got == ["sidebar"],
                  got)
        finally:
            await client.close()
            await srv.close()


async def test_macro_notes_gone():
    print("A printer removed, and another added under its name")
    from pushraker import extensions
    with tempfile.TemporaryDirectory() as data:
        srv, host, client, p = await rs.standalone(rs.Printer(), data)
        reg = extensions.REGISTRY
        was, reg.install_dir = reg.install_dir, os.path.join(data, "ext")
        try:
            await p.component._macros_note(
                failed=3, kept={"now": 3}, **{"": 3})
            reg._write_json("macros.json", dict(
                reg._read_json("macros.json", {}), other=2))
            await host.remove_printer(p.id)
            got = reg._read_json("macros.json", {})
            check("its macros' notes went with it, not another's",
                  got == {"other": 2}, got)
        finally:
            reg.install_dir = was
            await client.close()
            await srv.close()


class Klipper(rs.Printer):
    """A printer whose Klipper has the macros it read when it last started,
    whatever the files say since (and says its configuration as it was
    then)."""
    FIRMWARE = ""               # macros of its firmware's own

    def __init__(self):
        super().__init__()
        self.plain = list(self.objects)
        self.files["config/printer.cfg"] = (
            b"[printer]\n\n[gcode_macro PRINT_END]\ngcode:\n    G28\n")
        self.starts = 0
        self.klipper_starts()

    def klipper_starts(self):
        def text(name):
            return self.files.get("config/" + name, b"").decode()
        cfg = text("printer.cfg")
        read = self.FIRMWARE + cfg
        for name in ("pushraker.cfg", "pushraker_wrap.conf"):
            if f"[include {name[:-1]}?]" in cfg:
                read += "\n" + text(name)
        self.config = {}
        for part in re.split(r"^(?=\[)", read, flags=re.M):
            m = re.match(r"\[(gcode_macro \w+)\]", part)
            if m:
                got = self.config[m[1]] = {"gcode": part}
                r = re.search(r"^rename_existing: (\S+)", part, re.M)
                if r:
                    got["rename_existing"] = r[1]
        self.objects = self.plain + list(self.config)
        self.starts += 1

    async def answer(self, method, params):
        r = await super().answer(method, params)
        asked = params.get("objects") or {}
        if method == "printer.objects.query":
            if "config" in (asked.get("configfile") or ()):
                r["status"]["configfile"]["config"] = self.config
            hooks = self.config.get("gcode_macro _PUSHRAKER_HOOKS")
            if hooks and "gcode_macro _PUSHRAKER_HOOKS" in asked:
                m = re.search(r"^variable_version: (\d+)", hooks["gcode"],
                              re.M)
                r["status"]["gcode_macro _PUSHRAKER_HOOKS"] = {
                    "via_console": 1, "version": int(m[1]) if m else 0}
        return r

    def running(self):
        return "gcode_macro _PUSHRAKER_HOOKS" in self.objects

    def has(self):
        return "[gcode_macro _PUSHRAKER_HOOKS]" in self.files.get(
            "config/pushraker.cfg", b"").decode()


async def add(client, srv):
    """A printer added as onboarding does, with yes to its macros: whether
    it was asked, its line of the report, the console."""
    address = f"127.0.0.1:{srv.port}"
    d = await (await client.post("/api/probe",
                                 json={"address": address})).json()
    r = await client.post("/api/apply", json={"printers": [
        {"name": "Alpha", "address": address, "macros": True}]})
    job = (await r.json())["job"]
    for _ in range(200):
        j = await (await client.get("/api/jobs/" + job)).json()
        if j["done"]:
            break
        await asyncio.sleep(.05)
    return not d["macros_present"], j["result"][0], j["lines"]


async def test_added_again():
    print("A printer removed and added again at once: its macros")
    from pushraker import macros
    for how in ("idle", "printing", "stand-ins of an earlier version"):
        with tempfile.TemporaryDirectory() as data:
            fake = Klipper()
            srv, host, client, p = await rs.standalone(fake, data)
            try:
                await client.post(f"/api/printers/{p.id}/macros")
                check(f"{how}: the macros are in", fake.has() and fake.running())
                if how == "printing":
                    fake.ps["state"] = fake.state = "printing"
                r = await client.delete(f"/api/printers/{p.id}")
                check("...removed: the stand-ins, Klipper has the macros "
                      "still", r.status == 200 and not fake.has()
                      and fake.running(), await r.text())
                if how.startswith("stand"):
                    text = fake.files["config/pushraker.cfg"].decode()
                    fake.files["config/pushraker.cfg"] = text.replace(
                        f"[{macros.STUB_OBJECT}]\ngcode:\n"
                        "    {% set nothing = 0 %}\n\n", "").encode()
                    check("(as it left them)", macros.STUB_OBJECT not in
                          fake.files["config/pushraker.cfg"].decode())
                n = fake.starts
                asked, item, said = await add(client, srv)
                check("...added again: asked about, and the macros are "
                      "there", asked and item["macros"] == "installed"
                      and fake.has() and "Macros added" in said,
                      (asked, item, said))
                pid = item["id"]
                if how == "printing":
                    check("...Klipper isn't restarted under a print",
                          fake.starts == n)
                    fake.ps["state"] = fake.state = "standby"
                    fake.klipper_starts()
                else:
                    check("...Klipper restarted for them",
                          fake.starts == n + 1)
                st = await (await client.get(
                    f"/api/printers/{pid}/macros")).json()
                check("...and in effect", fake.running() and st["file"]
                      and st["included"] and st["loaded"]
                      and not st["elsewhere"], st)
            finally:
                await client.close()
                await srv.close()


async def test_removed_then_restarts():
    print("The macros removed, and what the page is told afterwards")
    from pushraker import macros
    with tempfile.TemporaryDirectory() as data:
        fake = Klipper()
        srv, host, client, p = await rs.standalone(fake, data)
        url = f"/api/printers/{p.id}/macros"

        async def told():
            return await (await client.get(url)).json()
        try:
            await client.post(url)
            await client.delete(url)
            # (Pushraker connects again: a ready without a new Klipper)
            await p.component._on_klippy_ready()
            st = await told()
            check("Pushraker connected again, Klipper not restarted: not "
                  "taken for another Pushraker's (Add macros is there)",
                  fake.running() and not st["elsewhere"] and st["stub"]
                  and not st["file"], st)
            fake.klipper_starts()
            st = await told()
            check("...nor once Klipper runs the stand-ins",
                  not fake.running() and not st["elsewhere"], st)
            # A firmware with the macros put on it since
            fake.FIRMWARE = "[gcode_macro _PUSHRAKER_HOOKS]\ngcode:\n    M117\n"
            fake.klipper_starts()
            r = await client.post(url)
            st = await told()
            check("a firmware's own beside the stand-ins: no second copy",
                  st["elsewhere"] and r.status != 200 and not fake.has(), st)
            old = fake.files["config/pushraker.cfg"].decode().replace(
                f"[{macros.STUB_OBJECT}]\n", "[gcode_macro _PUSHRAKER_X]\n")
            fake.files["config/pushraker.cfg"] = old.encode()
            fake.klipper_starts()
            st = await told()
            check("...with stand-ins of an earlier version too",
                  st["elsewhere"], st)
        finally:
            await client.close()
            await srv.close()


async def test_there_but_not_running():
    print("A printer added whose macros are there, but not in Klipper")
    with tempfile.TemporaryDirectory() as data:
        fake = Klipper()
        srv, host, client, p = await rs.standalone(fake, data)
        try:
            await client.post(f"/api/printers/{p.id}/macros")
            # The file is there, printer.cfg doesn't include it any more
            cfg = fake.files["config/printer.cfg"]
            fake.files["config/printer.cfg"] = cfg.replace(
                b"[include pushraker.cf?]\n", b"")
            fake.klipper_starts()
            # (removed from Pushraker, the macros left on it)
            await host.remove_printer(p.id, unhook=False)
            _a, item, said = await add(client, srv)
            check("their include is gone: written again, not \"already on "
                  "this printer\"", item["macros"] == "installed"
                  and fake.running(), (item, said))
            # File and include there, Klipper started before them
            files = dict(fake.files)
            fake.files["config/pushraker.cfg"] = b""
            fake.klipper_starts()
            fake.files.update(files)
            await host.remove_printer(item["id"], unhook=False)
            _a, item, said = await add(client, srv)
            check("Klipper hasn't restarted since they were added: it is "
                  "now", item["macros"] == "present" and fake.running(),
                  (item, said))
        finally:
            await client.close()
            await srv.close()


async def test_site_number():
    print("Another Tailscale site number, and a printer it can't be saved "
          "for")
    with tempfile.TemporaryDirectory() as data:
        srv, host, client, p = await with_one_off(
            data, remote_host="192-168-7-5-via-41")
        off = host.printers["off"]
        try:
            p.component.settings["remote_host"] = "192-168-7-6-via-41"
            saved, broken = [], [True]

            def saves(name, comp):
                real = comp._ep_config

                async def save(req):
                    if req.get_action() == "GET":
                        return await real(req)
                    if name == "Able" and broken[0]:
                        raise RuntimeError("disk full")
                    saved.append((name, req.get_args()["remote_host"]))
                    return {}
                comp._ep_config = save
            saves("Able", off.component)
            saves("Alpha", p.component)

            async def site(n):
                r = await client.post("/api/tailscale", json={
                    "action": "site", "site": n})
                return r.status, (await r.json()).get("error", {}).get(
                    "message", "")
            got = await site(42)
            check("the others are on the new one, and the number is kept",
                  saved == [("Alpha", "192-168-7-6-via-42")]
                  and host.conf["tailscale_site"] == 42
                  and host.conf["tailscale_old_sites"] == [41],
                  (saved, host.conf))
            check("...the one that isn't is named", got
                  == (502, "Not changed for Able: disk full"), got)
            broken[0] = False
            saved.clear()
            p.component.settings["remote_host"] = "192-168-7-6-via-42"
            got = await site(42)
            check("saved again: that one too, though it is off",
                  got[0] == 200 and saved == [("Able",
                                               "192-168-7-5-via-42")],
                  (got, saved))
            broken[0] = True
            saved.clear()
            r = await client.post("/api/tailscale",
                                  json={"action": "reset"})
            check("Reset: the same", r.status == 502
                  and [n for n, _h in saved] == ["Alpha"]
                  and host.conf["tailscale_site"] != 42
                  and 42 in host.conf["tailscale_old_sites"],
                  (r.status, saved, host.conf))
        finally:
            await client.close()
            await srv.close()


async def test_older_connector():
    print("Bambu Lab printers with an older connector, and no way to "
          "download the newer")
    from pushraker import extensions as ex
    from pushraker.standalone import host as hostmod
    reg = ex.REGISTRY
    keep = (reg.dev, reg.install_dir, reg.opener)
    root = os.path.join(HERE, "..", "harnesses")
    with tempfile.TemporaryDirectory() as data:
        there = os.path.join(data, "extensions")
        for i in ("moonraker", "bambu"):
            shutil.copytree(os.path.join(root, i), os.path.join(there, i),
                            ignore=shutil.ignore_patterns("__pycache__"))
        with open(os.path.join(there, "bambu", "client.py"), "a") as f:
            f.write("\n# an earlier version\n")
        files = {}
        for k in reg.catalog["bambu"]["files"]:
            with open(os.path.join(there, "bambu", k), "rb") as f:
                files[k] = hashlib.sha256(f.read()).hexdigest()
        with open(os.path.join(there, "bambu", ex.AS_INSTALLED), "w") as f:
            json.dump(files, f)
        with open(os.path.join(data, "standalone.json"), "w") as f:
            json.dump({"port": 4665, "password": None, "printers": [
                {"id": f"b{n}", "name": f"B{n}", "connector": "bambu",
                 "url": f"bambu://127.0.0.{n + 2}", "api_key": "",
                 "username": f"01P00A00000000{n}", "password": "12345678"}
                for n in range(2)]}, f)
        loop, tried = threading.get_ident(), []

        def opener(url, timeout=0):
            tried.append(threading.get_ident() == loop)
            raise OSError("timed out")
        reg.dev, reg.opener = False, opener
        app = None
        try:
            host = hostmod.Host(data)
            app = host.app()
            await host._startup(app)
            check("they start with the one that is here",
                  sorted(host.printers) == ["b0", "b1"]
                  and tried, (host.printers, tried))
            p = host.printers.pop("b0")
            await p.close()
            host._add(p.conf)
            check("the newer one is never waited for where every printer's "
                  "messages are handled", not any(tried), tried)
        finally:
            if app is not None:
                await host._cleanup(app)
            reg.dev, reg.install_dir, reg.opener = keep
            for i in ("bambu", "moonraker"):
                reg.forget(i)


async def main():
    only = sys.argv[1:]
    for name, t in list(globals().items()):
        if name.startswith("test_") and callable(t) and (
                not only or name in only):
            try:
                await asyncio.wait_for(t(), 120)
            except BaseException as e:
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
