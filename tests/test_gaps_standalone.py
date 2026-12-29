#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What small breakages of standalone's login, its guards while a printer
prints and its incoming webhooks went unnoticed by the other tests (the
review of 25 Dec 2026): each test here fails with its breakage in. On
test_standalone.py's stand-in Moonraker.

  python3 tests/test_gaps_standalone.py [test_name ...]
"""

import asyncio
import contextlib
import logging
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_standalone as ts  # noqa: E402

check, wait_for = ts.check, ts.wait_for


@contextlib.contextmanager
def patched(obj, **kw):
    old = {k: getattr(obj, k) for k in kw}
    for k, v in kw.items():
        setattr(obj, k, v)
    try:
        yield
    finally:
        for k, v in old.items():
            setattr(obj, k, v)


@contextlib.asynccontextmanager
async def standalone():
    """Pushraker standalone with one printer, Alpha: (host, client,
    printer)."""
    from pushraker.standalone import host as hostmod
    from pushraker import extensions as exmod
    srv = ts.TestServer(ts.FakeMoonraker().app())
    await srv.start_server()
    with tempfile.TemporaryDirectory() as data:
        exmod.REGISTRY.install_dir = None
        host = hostmod.Host(data)
        client = ts.TestClient(ts.TestServer(host.app()))
        await client.start_server()
        try:
            _st, j = await ts.add_printer(
                client, address=f"127.0.0.1:{srv.port}", name="Alpha")
            yield host, client, host.printers[j["result"]["id"]]
        finally:
            await client.close()
            await srv.close()


async def test_sessions():
    """Logged in: until the session's end, or another password"""
    from pushraker.standalone import host as hostmod
    async with standalone() as (host, client, _p):
        async def let_in(token):
            client.session.cookie_jar.clear()
            r = await client.get("/api/printers", headers={
                "Cookie": f"{hostmod.COOKIE}={token}"})
            return r.status == 200

        async def login(password):
            client.session.cookie_jar.clear()
            r = await client.post("/login", data={"password": password},
                                  allow_redirects=False)
            return r.cookies.get(hostmod.COOKIE)
        await client.post("/api/password", json={"password": "first one"})
        got = await login("first one")
        check("the session's cookie can't be read by a script, nor is it "
              "sent along by another site's page", got is not None
              and got["httponly"] and got["samesite"] == "Lax", got)
        token = got.value if got else ""
        check("logged in: let in", await let_in(token))
        hour = int(time.time()) + 3600
        check("a session an hour from its end: let in",
              await let_in(host._token(hour)))
        check("...one that ended a minute ago: not",
              not await let_in(host._token(int(time.time()) - 60)))
        sig = host._token(hour).split(".", 1)[1]
        for how, bad in (("a later end written into it", f"{hour + 1}.{sig}"),
                         ("another signature", f"{hour}.{'0' * 64}"),
                         ("no signature", f"{hour}."), ("nothing", "")):
            check(f"{how}: not let in", not await let_in(bad))
        # Another password: whoever is logged in elsewhere is out
        r = await client.post("/api/password", json={"password": "second"},
                              headers={"Cookie":
                                       f"{hostmod.COOKIE}={token}"})
        fresh = r.cookies.get(hostmod.COOKIE)
        check("the password changed: this browser stays logged in",
              r.status == 200 and fresh and await let_in(fresh.value),
              r.status)
        check("...the sessions from before it are over",
              not await let_in(token))
        # ...after a restart too: the new key is on the disk
        again = hostmod.Host(host.data_dir)
        check("...and after a restart", not again._valid(token)
              and again._valid(fresh.value))


async def test_files_private():
    """Standalone's own file, which holds the key logins are signed with"""
    from pushraker.standalone import host as hostmod
    with tempfile.TemporaryDirectory() as data:
        host = hostmod.Host(data)
        made, real = {}, os.open

        def opened(path, flags, mode=0o777, **k):
            if flags & os.O_CREAT:
                made[os.path.basename(str(path))] = mode
            return real(path, flags, mode, **k)
        was = os.umask(0)
        try:
            with patched(os, open=opened):
                host.save()
                host.save()
        finally:
            os.umask(was)
        modes = {n: oct(os.stat(os.path.join(data, n)).st_mode & 0o777)
                 for n in (hostmod.CONFIG, hostmod.CONFIG + ".bak")}
        check("it and its copy: read by their owner only",
              set(modes.values()) == {"0o600"}, modes)
        check("...from the moment they are made", made == {
            hostmod.CONFIG + ".part": 0o600,
            hostmod.CONFIG + ".bak": 0o600}, made)


async def test_plugins_while_printing():
    """Plugins don't change while any printer prints"""
    from pushraker import extensions as exmod
    done = []
    async with standalone() as (host, client, p):
        reg = exmod.REGISTRY
        names = ("install", "update", "remove", "install_repo",
                 "install_upload", "install_version", "release")
        off = dict(host.conf.get("plugins_off") or {})
        with patched(reg, custom=lambda i: True, **{
                n: lambda *a, _n=n, **k: done.append(_n) or []
                for n in names}):
            try:
                for busy in (True, False):
                    p.component._busy = lambda busy=busy: busy
                    done.clear()
                    said = {}
                    for action in ("install", "remove", "update", "repo",
                                   "upload", "version", "release", "revert",
                                   "printers"):
                        r = await client.post("/api/plugins", json={
                            "action": action, "id": "happy_hare", "version": "1",
                            "url": "https://github.com/x/y", "data": "",
                            "uninstall": [p.id]})
                        said[action] = (await r.json())["error"]
                    if busy:
                        check("one prints: every change refused, naming it",
                              all("Alpha" in s and "printing" in s
                                  for s in said.values()), said)
                        check("...and nothing changed", not done and off == (
                            host.conf.get("plugins_off") or {}), done)
                    else:
                        check("none prints: each goes through",
                              set(names) <= set(done)
                              and not any("printing" in s
                                          for s in said.values()),
                              (done, said))
            finally:
                del p.component._busy
                for n in names + ("custom",):
                    reg.__dict__.pop(n, None)


async def test_printer_page_while_printing():
    """...nor through one printer's page while another prints"""
    async with standalone() as (host, client, p):
        ran = []

        def endpoint(name):
            async def run(request):
                ran.append((name, request.get_args().get("action")))
                return {}
            path = "/server/pushraker/" + name
            methods, _h, kw = p.shim.endpoints[path]
            p.shim.endpoints[path] = (methods, run, kw)
        endpoint("extensions")
        endpoint("screen")
        host.printing = lambda but="": ["Beta"]
        got = {}
        for name, action in (("screen", "add"), ("screen", "remove"),
                             ("extensions", "install"),
                             ("extensions", "remove"),
                             ("extensions", "one nobody thought of")):
            r = await client.post(f"/p/{p.id}/server/pushraker/{name}",
                                  json={"action": action, "id": "afc"})
            got[name, action] = r.status
        check("plugins, and HelixScreen on its screen: refused",
              set(got.values()) == {409} and not ran, (got, ran))
        r = await client.get(f"/p/{p.id}/server/pushraker/screen")
        check("...looking isn't", r.status == 200 and len(ran) == 1, ran)


async def test_selfupdate():
    """Standalone's own update: not under a print, one at a time"""
    from pushraker import selfupdate
    from pushraker.standalone import host as hostmod
    async with standalone() as (host, client, _p):
        pips, restarts, busy, gate = [], [], ["Alpha"], asyncio.Event()

        async def newest(*a):
            return {"latest": "99.0.0"}

        async def pip(version, standalone=False):
            pips.append(version)
            await asyncio.wait_for(gate.wait(), 5)
            if len(pips) == 1:
                raise RuntimeError("pip failed")

        async def press():
            r = await client.post("/api/selfupdate",
                                  json={"action": "update"})
            return r.status
        host.printing = lambda but="": list(busy)
        with patched(selfupdate, method=lambda *a: "pip", check=newest,
                     pip_install=pip,
                     restart_self=lambda: restarts.append(1)), \
                patched(hostmod, RESTART_POLL=.05):
            got = await press()
            check("a printer prints: refused, nothing installed",
                  got == 409 and not pips, (got, pips))
            busy.clear()
            first = asyncio.ensure_future(press())
            await wait_for(lambda: pips)
            got = await press()
            check("pressed twice: the second is refused",
                  got == 409 and len(pips) == 1, (got, pips))
            gate.set()
            got = await first
            check("one that failed: said, Pushraker isn't restarted",
                  got == 502 and not restarts, (got, restarts))
            got = await press()
            await wait_for(lambda: restarts, 3)
            check("...and it can be tried again", got == 200
                  and len(pips) == 2 and restarts, (got, pips, restarts))


async def test_other_destination():
    """A destination of 0.5.0b3's type "Other": told once, through those
    that are left, and on the page until it is saved; it stays in the file."""
    from pushraker import component
    async with standalone() as (_host, _client, p):
        c = p.component
        for _ in range(600):
            if c._ready_applied:
                break
            await asyncio.sleep(.05)
        sent = []

        async def send(rid, title, body, **kw):
            sent.append((rid, body))
            return bool(took)
        c._send = send
        path = c.store.shared.settings_path
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n[pushraker destination d9]\ntype: apprise\n"
                    "name: Zulip\n")
        c.settings["enabled"] = True
        component._LEFT_OUT_TOLD.clear()

        async def look():
            del sent[:]
            c._left_out_look()
            await asyncio.sleep(.3)
            return [b for r, b in sent if r == component.ERROR_ROW]
        took = []
        first = await look()
        took.append(1)
        second, third = await look(), await look()
        component._LEFT_OUT_TOLD.clear()        # (another start)
        fourth = await look()
        check("told until it arrived, then never again",
              len(first) == len(second) == 1 and not third and not fourth
              and "Zulip" in first[0] and "Other (Apprise address)"
              in first[0], (first, second, third, fourth))
        view = await c._view()
        check("the page says it", "Zulip" in str(
            view["meta"].get("stored_error")), view["meta"].get(
                "stored_error"))
        c._put(c._now())
        view = await c._view()
        with open(path, encoding="utf-8") as f:
            text = f.read()
        check("...until it is saved; the file still has it",
              "Zulip" not in str(view["meta"].get("stored_error"))
              and "type: apprise" in text and "name: Zulip" in text,
              (view["meta"].get("stored_error"), text))


async def test_webhook_key_first():
    """An incoming webhook's key is looked at before what it sends"""
    from pushraker.standalone import host as hostmod
    async with standalone() as (_host, client, p):
        path = f"/p/{p.id}/server/pushraker/hook"
        # (once the settings were read: that replaces them)
        for _ in range(600):
            if p.component._ready_applied:
                break
            await asyncio.sleep(.05)
        p.component.settings["hooks"] = [{"name": "Obico", "key": "k" * 40}]

        async def announced(query, size):
            """The answer to a body that is announced, never sent."""
            r, w = await asyncio.open_connection(client.host, client.port)
            w.write((f"POST {path}{query} HTTP/1.1\r\n"
                     f"Host: {client.host}:{client.port}\r\n"
                     "Content-Type: application/json\r\n"
                     f"Content-Length: {size}\r\n\r\n").encode())
            try:
                line = await asyncio.wait_for(r.readline(), 3)
            except asyncio.TimeoutError:
                line = b"it waits for the body"
            finally:
                w.close()
            return line.decode().strip()
        got = await announced("?key=wrong", 19 << 20)
        check("a wrong key: refused without reading 19 MB",
              " 401 " in got, got)
        got = await announced("", hostmod.HOOK_KEYLESS_BODY + 1)
        check("no key in the address: only a small body is read for it",
              " 401 " in got, got)
        good = "?key=" + "k" * 40
        got = await announced(good, hostmod.HOOK_BODY + 1)
        check("the right key, too large: refused unread", " 413 " in got, got)
        from pushraker import component
        check("...the same sizes as on a printer", (
            hostmod.HOOK_BODY, hostmod.HOOK_KEYLESS_BODY) == (
            component.HOOK_BODY, component.HOOK_KEYLESS_BODY))

        async def pieces():
            for _ in range(hostmod.HOOK_BODY // 65536 + 2):
                yield b" " * 65536
        r = await client.post(path + good, data=pieces())
        check("...one that doesn't say its size too", r.status == 413,
              r.status)

        async def small():
            yield b'{"title": "x"}'
        r = await client.post(path + good, data=small())
        check("...a small one that doesn't: read", r.status == 200, r.status)
        r = await client.post(path + "?key=" + "k" * 40,
                              json={"title": "x", "message": "y"})
        d = await r.json()
        check("the right key: read", r.status == 200
              and "queued" in d["result"], d)
        r = await client.post(path, json={"key": "k" * 40, "title": "x"})
        check("...in the body too", r.status == 200, r.status)


async def main():
    only = sys.argv[1:]
    for name, t in list(globals().items()):
        if name.startswith("test_") and (not only or name in only):
            print(t.__doc__)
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
