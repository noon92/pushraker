#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""An update on a printer comes back sending, with nobody opening a page
and no network: this version's package as pip installs it, over what an
earlier version left (tests/fixtures/upgrade: settings that version
wrote; its Moonraker connector), loaded by the file it left in Moonraker's
components folder, in a process of its own. And each start is counted
before anything heavy is imported (start.py), and an update takes over
when Moonraker restarts within its process.

  python3 tests/test_upgrade.py
"""

import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OLD = ("v0.4.6", "v0.4.7", "v0.4.9", "v0.5.0b1", "v0.5.0b2")
# What `python -m pushraker install` wrote into Moonraker's components
# folder in each of them (the paths are the test's)
LOADER = '''# pushraker: Moonraker loads components from this folder; this file hands
# over to the installed package. Written by `python -m pushraker install`.
import sys
for _p in {paths!r}:
    if _p and _p not in sys.path:
        sys.path.append(_p)
from pushraker.component import load_component  # noqa: E402,F401
'''

_passes = 0
_failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}" + (f": {detail}" if detail else ""))


def skip(what):
    """Not tested here. On GitHub, whose workflow brings all it needs: a
    failure."""
    if os.environ.get("CI"):
        check(f"nothing is left out on GitHub: {what}", False)
    else:
        print(f"  skip  {what}")


# ---- the printer's Moonraker: a process that loads the component ----------

def moonraker(work, data, port):
    """The child process: Moonraker's way of loading a component (and of
    restarting: in the same process, on a line "restart"; "stop" ends
    it). Nothing but this computer can be reached."""
    import importlib
    import socket

    def local(host):
        return str(host) in ("127.0.0.1", "localhost", "::1", "0.0.0.0")
    connect, lookup = socket.socket.connect, socket.getaddrinfo

    def no_connect(self, address):
        if isinstance(address, tuple) and not local(address[0]):
            raise OSError(101, "Network is unreachable")
        return connect(self, address)

    def no_lookup(host, *a, **kw):
        if host and not local(host):
            raise socket.gaierror(-3, "no network")
        return lookup(host, *a, **kw)
    socket.socket.connect, socket.getaddrinfo = no_connect, no_lookup
    sys.path.insert(0, work)

    def say(**kw):
        print("@" + json.dumps(kw), flush=True)

    class Server:
        def __init__(self):
            self.endpoints = {}

        def get_app_args(self):
            return {"data_path": data}

        def get_host_info(self):
            return {"address": "0.0.0.0", "port": port}

        def register_endpoint(self, path, methods, handler, **kw):
            self.endpoints[path] = handler

        def lookup_component(self, name, default=KeyError):
            return default

        def get_event_loop(self):
            return None

    class Config:
        def __init__(self, server):
            self.server = server

        def get_server(self):
            return self.server

        def get_name(self):
            return "pushraker"

        def error(self, msg):
            return Exception(msg)

        def get(self, key, default=None):
            return {"name": "Printer"}.get(key, default)

        def getint(self, key, default=None, **kw):
            return default
        getfloat = getboolean = getint

    async def run():
        loop = asyncio.get_event_loop()
        while True:
            c = None
            try:
                mod = importlib.import_module("moonraker.components.pushraker")
                c = mod.load_component(Config(Server()))
                if hasattr(c, "component_init"):
                    await c.component_init()
                here = sys.modules["pushraker"]
                if os.environ.get("TEST_UPGRADED"):
                    sys.modules["pushraker.component"].UPGRADED_TRIES = (
                        2., 25., 25., 25., 25.)
                    # (the second only when the first has given up, as
                    # 15 minutes are after 10)
                # Which version's code sends to Discord, and how many of
                # its handlers are on the loggers
                import logging
                senders = getattr(sys.modules.get("pushraker.sending"),
                                  "SENDERS", {})
                now = sys.modules.get("pushraker.discord")
                mine = bool(senders) and senders["discordwh"].send is \
                    getattr(now, "send_webhook", None)
                handlers = sum(
                    type(h).__module__.startswith("pushraker.") or
                    "pushraker.log" in str(getattr(h, "baseFilename", ""))
                    for lg in [logging.getLogger()] + [
                        x for x in logging.Logger.manager.loggerDict.values()
                        if isinstance(x, logging.Logger)]
                    for h in lg.handlers)
                say(loaded=type(c).__name__, version=here.__version__,
                    file=here.__file__,
                    heavy="requests" in sys.modules, senders=mine,
                    handlers=handlers, marked=getattr(
                        sys.modules.get("pushraker.settings"), "MARK", 0),
                    endpoints=len(c.server.endpoints))
            except Exception as e:
                say(loaded="", error=f"{type(e).__name__}: {e}")
            line = await loop.run_in_executor(None, sys.stdin.readline)
            if c is not None:
                await c.close()
            if line.strip() != "restart":
                break
        say(stopped=True)
    asyncio.run(run())
    # (threads still looking for a network don't matter)
    os._exit(0)


class Child:
    def __init__(self, work, data, port):
        self.p = subprocess.Popen(
            [sys.executable, os.path.abspath(__file__), "--moonraker", work,
             data, str(port)], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=open(os.path.join(
                work, "log"), "ab"), cwd=work,
            # (never this checkout's harnesses, nor a pushraker installed
            # here)
            env=dict({k: v for k, v in os.environ.items()
                      if k != "PUSHRAKER_EXTENSIONS"
                      and not k.lower().endswith("_proxy")},
                     PYTHONPATH=os.path.join(work, "site")))
        self.work = work

    async def says(self, timeout=60):
        def read():
            for line in self.p.stdout:
                if line.startswith(b"@"):
                    return json.loads(line[1:])
            return {"ended": self.p.wait()}
        return await asyncio.wait_for(
            asyncio.get_event_loop().run_in_executor(None, read), timeout)

    def tell(self, line):
        self.p.stdin.write(line.encode() + b"\n")
        self.p.stdin.flush()

    def log(self, n=1500):
        with open(os.path.join(self.work, "log"), errors="replace") as f:
            return f.read()[-n:]

    def end(self):
        if self.p.poll() is None:
            self.p.kill()
        self.p.wait()
        self.p.stdout.close()
        self.p.stdin.close()


def package(dest):
    """This tree's package, as its wheel has it (pyproject.toml's
    packages and where they are)."""
    build = tempfile.mkdtemp(prefix="pushraker_wheel_")
    try:
        for name in ("pyproject.toml", "README.md", "LICENSE"):
            shutil.copy(os.path.join(ROOT, name), build)
        no = shutil.ignore_patterns("__pycache__", "*.egg-info")
        shutil.copytree(os.path.join(ROOT, "src"),
                        os.path.join(build, "src"), ignore=no)
        shutil.copytree(os.path.join(ROOT, "harnesses", "moonraker"),
                        os.path.join(build, "harnesses", "moonraker"),
                        ignore=no)
        r = subprocess.run(
            [sys.executable, "-c",
             "from setuptools import build_meta as b; print(b.build_wheel("
             "'.'))"], cwd=build, capture_output=True, text=True)
        if "No module named 'setuptools'" in r.stderr:
            # (Python 3.12 and newer come without it: by hand, then)
            skip("building the wheel: no setuptools here")
            shutil.copytree(os.path.join(build, "src"), dest,
                            dirs_exist_ok=True)
            shutil.copytree(os.path.join(build, "harnesses", "moonraker"),
                            os.path.join(dest, "pushraker", "connectors",
                                         "moonraker"))
            return ""
        if r.returncode:
            return r.stderr[-600:]
        import zipfile
        with zipfile.ZipFile(os.path.join(
                build, r.stdout.strip().splitlines()[-1])) as z:
            z.extractall(dest)
        return ""
    finally:
        shutil.rmtree(build, ignore_errors=True)


def printer(work, site, loader="pushraker"):
    """A printer's folders: Moonraker with Pushraker's file, and its data
    folder."""
    comps = os.path.join(work, "moonraker", "components")
    os.makedirs(comps)
    for d in (os.path.dirname(comps), comps):
        open(os.path.join(d, "__init__.py"), "w").close()
    with open(os.path.join(comps, loader + ".py"), "w") as f:
        f.write(LOADER.format(paths=[os.path.join(work, "site")]))
    shutil.copytree(site, os.path.join(work, "site"))
    data = os.path.join(work, "printer_data")
    os.makedirs(os.path.join(data, "config"))
    os.makedirs(os.path.join(data, "gcodes"))
    return data


def left_behind(data, tag, port):
    """What version `tag` leaves on a printer: its settings, and its
    connector (from git; without the tags, a stand-in for its files)."""
    src = os.path.join(HERE, "fixtures", "upgrade", tag)
    for name, folder in (("pushraker.conf", "config"),
                         ("pushraker.secrets", "")):
        with open(os.path.join(src, name)) as f:
            text = f.read().replace("127.0.0.1:4999", f"127.0.0.1:{port}")
        with open(os.path.join(data, folder, name), "w") as f:
            f.write(text)
    if tag.startswith("v0.4."):
        return "no connector (it had none)"
    ext = os.path.join(data, "pushraker", "extensions")
    os.makedirs(ext)
    r = subprocess.run(["git", "-C", ROOT, "archive", tag,
                        "harnesses/moonraker"], capture_output=True)
    if r.returncode == 0:
        import io
        import tarfile
        with tarfile.open(fileobj=io.BytesIO(r.stdout)) as t:
            for m in t.getmembers():
                if m.isfile():
                    to = os.path.join(ext, m.name.split("/", 1)[1])
                    os.makedirs(os.path.dirname(to), exist_ok=True)
                    with open(to, "wb") as f:
                        f.write(t.extractfile(m).read())
        return "its connector"
    os.makedirs(os.path.join(ext, "moonraker"))
    with open(os.path.join(ext, "moonraker", "__init__.py"), "w") as f:
        f.write("raise ImportError('an earlier version')\n")
    return "a stand-in for its connector"


def new_version(work, v):
    """The package's files as another version's."""
    init = os.path.join(work, "site", "pushraker", "__init__.py")
    with open(init) as f:
        text = f.read()
    was = text.split('__version__ = "')[1].split('"')[0]
    with open(init, "w") as f:
        f.write(text.replace(f'"{was}"', f'"{v}"'))
    # (its own second: Python takes a compiled file for the same source's
    # by the time in seconds and the size)
    new_version.at = getattr(new_version, "at", 1700000000) + 2
    os.utime(init, (new_version.at, new_version.at))


async def wait_for(what, timeout=20):
    for _ in range(int(timeout * 10)):
        if what():
            return True
        await asyncio.sleep(0.1)
    return False


async def updated(site, tag, no_own=False, restarted=False):
    """restarted: this version runs already, is updated, and Moonraker
    restarts within its process."""
    from aiohttp import web
    from aiohttp.test_utils import TestServer
    from test_standalone import FakeMoonraker
    got = []

    async def ntfy(request):
        got.append((request.path, request.headers.get("Authorization"),
                    (await request.read())[:400], dict(request.query)))
        return web.json_response({"id": "x"})
    sink = web.Application()
    sink.router.add_route("*", "/{path:.*}", ntfy)
    ssrv = TestServer(sink)
    await ssrv.start_server()
    fake = FakeMoonraker()
    msrv = TestServer(fake.app())
    await msrv.start_server()
    work = tempfile.mkdtemp(prefix="pushraker_upgrade_")
    child = None
    try:
        data = printer(work, site)
        had = left_behind(data, tag, ssrv.port)
        what = f"from {tag}, {had} there, no network"
        if no_own:
            shutil.rmtree(os.path.join(work, "site", "pushraker",
                                       "connectors"))
            what += ", a package without its own connector"
        child = Child(work, data, msrv.port)
        r = await child.says()
        check(f"{what}: Pushraker itself loads, not a paused page",
              r.get("loaded") == "PushNotifications"
              and r.get("file", "").startswith(work), (r, child.log()))
        if restarted:
            await wait_for(
                lambda: "printer.objects.subscribe" in fake.calls, 40)
            new_version(work, "9.9.9")
            fake.calls.clear()
            child.tell("restart")
            r = await child.says()
            check("...and updated again, Moonraker restarted within its "
                  "process: the new version", r.get("version") == "9.9.9"
                  and r.get("loaded") == "PushNotifications",
                  (r, child.log()))
        ready = await wait_for(
            lambda: "printer.objects.subscribe" in fake.calls, 40)
        await asyncio.sleep(1.5)
        fake.state = "printing"
        await fake.push("notify_status_update", [{"print_stats": {
            "state": "printing", "filename": "benchy.gcode"}}, 2.0])
        await wait_for(lambda: any(b"started" in g[2] for g in got), 30)
        check("...and a print's start is sent, to the topic and with the "
              "token from before",
              ready and any("myprinter" in g[0] or b"myprinter" in g[2]
                            for g in got)
              and any("tk_example" in str(g[1]) for g in got),
              (ready, got, child.log()))
        await asyncio.sleep(1)
        # (a computer that was just switched on is told of too: GitHub's)
        started = [g for g in got if b"booted" not in g[2]
                   and "/hook" not in g[0]]
        check("...once", len(started) == 1, got)
        restarts = [m for m in fake.calls if "restart" in m]
        check("...nothing was restarted for it", not restarts, restarts)
        child.tell("stop")
        await child.says()
        if os.environ.get("SHOW"):
            print(child.log(6000))
    finally:
        if child is not None:
            child.end()
        await ssrv.close()
        await msrv.close()
        shutil.rmtree(work, ignore_errors=True)


async def smtp(got, broken):
    """A mail server that takes everything (while broken[0]: nothing); what
    it was given in got."""
    async def one(r, w):
        async def say(line):
            w.write(line.encode() + b"\r\n")
            await w.drain()
        try:
            if broken[0]:
                return
            await say("220 here")
            while True:
                line = (await r.readline()).decode("utf-8", "replace")
                word = line.strip().upper()
                if not line or word == "QUIT":
                    await say("221 bye")
                    break
                if word == "DATA":
                    await say("354 go on")
                    text = b""
                    while not text.endswith(b"\r\n.\r\n"):
                        text += await r.readline()
                    got.append(text)
                await say("250 ok")
        except (OSError, asyncio.IncompleteReadError):
            pass
        finally:
            w.close()
    return await asyncio.start_server(one, "127.0.0.1", 0)


async def told(site, tag, objects, plugins, down=False, off=False,
               web=True, late=""):
    """Upgraded from 0.4: said once, to the push service, by email and to
    the webhook, with the plugins that this printer needs now. down: the
    network isn't there at first; off: notifications were off; web: the
    address of the printer's web interface is known; late: "mail", the mail
    server is down at first; "cut", what is owed was written by halves."""
    import email
    from aiohttp import web
    from aiohttp.test_utils import TestServer
    from test_standalone import FakeMoonraker
    got, mails, broken = [], [], [down]
    no_mail = broken if late != "mail" else [True]

    async def take(request):
        body = (await request.read()).decode("utf-8", "replace")
        if broken[0]:
            return web.Response(status=503)
        got.append((request.path, body, dict(request.query),
                    dict(request.headers)))
        return web.json_response({"id": "x"})
    sink = web.Application()
    sink.router.add_route("*", "/{path:.*}", take)
    ssrv = TestServer(sink)
    await ssrv.start_server()
    mail = await smtp(mails, no_mail)
    fake = FakeMoonraker()
    fake.objects = fake.objects + objects
    msrv = TestServer(fake.app())
    await msrv.start_server()
    work = tempfile.mkdtemp(prefix="pushraker_told_")
    child = None
    os.environ["TEST_UPGRADED"] = "1"
    try:
        data = printer(work, site)
        left_behind(data, tag, ssrv.port)
        conf = os.path.join(data, "config", "pushraker.conf")
        with open(conf) as f:
            text = f.read().replace("email_port: 4998", "email_port: "
                                    f"{mail.sockets[0].getsockname()[1]}")
        if not web:
            text = text.replace("printer_url: http://192.0.2.7/",
                                "printer_url: ")
        if off:
            text = text.replace("\nenabled: true", "\nenabled: false")
        with open(conf, "w") as f:
            f.write(text)
        mark = os.path.join(data, "pushraker", "upgraded")

        def ours():
            return [g for g in got if "upgraded to" in g[1] + str(g[2])]

        def marked():
            try:
                with open(mark) as f:
                    return f.read().strip()
            except OSError:
                return ""
        if late == "cut":
            os.makedirs(os.path.dirname(mark), exist_ok=True)
            with open(mark, "w"):
                pass
        child = Child(work, data, msrv.port)
        r = await child.says()
        what = f"from {tag}" + (f", {' and '.join(objects)}" if objects
                                else "")
        if down or off:
            await asyncio.sleep(7)
            check(f"{what}, {'no network' if down else 'notifications off'}:"
                  " not told yet, and still owed", not ours()
                  and marked() == "owed", (ours(), marked(), child.log()))
            if off:
                return
            broken[0] = False
        if no_mail is not broken:
            await wait_for(lambda: len(ours()) >= 2
                           and len(marked().splitlines()) == 2, 40)
            check(f"{what}, the mail server down: the others have it, and "
                  "only the email is still owed", len(ours()) == 2
                  and not mails and marked().startswith("owed ")
                  and len(marked().splitlines()) == 2,
                  (ours(), marked(), child.log()))
            child.tell("restart")
            await child.says()
            no_mail[0] = False
        await wait_for(lambda: len(ours()) >= 2 and mails
                       and marked() == "told", 40)
        await asyncio.sleep(1)
        push = [g for g in ours() if "/hook" not in g[0]]
        hook = [g for g in ours() if "/hook" in g[0]]
        said = [email.message_from_bytes(m) for m in mails]
        letter = "".join(
            p.get_payload(decode=True).decode("utf-8", "replace")
            for m in said for p in m.walk() if not p.is_multipart())
        check(f"{what}: told once each, by push, by email and to the webhook",
              len(push) == 1 and len(hook) == 1 and len(mails) == 1,
              (got, mails, child.log()))
        texts = [push[0][1] if push else "", hook[0][1] if hook else "",
                 letter]
        check("...what to do", all(
            "need your attention or configuration" in t for t in texts),
            texts)
        check("...the plugins it needs, and no other", all(
            t.count("Install the plugin") == len(plugins) * n
            and all(p in t for p in plugins)
            for t, n in zip(texts[:1], (1,))) and all(
            p in t for t in texts for p in plugins) and (
            plugins or not any("Install the plugin" in t for t in texts)),
            texts)
        page = "http://192.0.2.7/server/pushraker/page" + (
            "#plugins" if plugins else "")
        page = page if web else "Open Pushraker's settings page"
        check("...and the way to the page", page in str(push)
              and page in letter, (push, letter))
        if os.environ.get("SHOW"):
            print(push, hook, letter, sep="\n----\n")
        child.tell("restart")
        await child.says()
        await asyncio.sleep(6)
        check("...not again after a restart", len(ours()) == 2
              and len(mails) == 1, (ours(), mails))
        child.tell("stop")
        await child.says()
    finally:
        del os.environ["TEST_UPGRADED"]
        if child is not None:
            child.end()
        mail.close()
        await ssrv.close()
        await msrv.close()
        shutil.rmtree(work, ignore_errors=True)


async def counted(site):
    """A process that dies while Pushraker's packages load (an illegal
    instruction, out of memory): counted, and Pushraker paused with none
    of them imported."""
    for loader in ("pushraker", "push_notifications", "other"):
        work = tempfile.mkdtemp(prefix="pushraker_count_")
        try:
            data = printer(work, site, loader)
            if loader == "other":
                # (a firmware that loads the file under a name of its own)
                comps = os.path.join(work, "moonraker", "components")
                os.makedirs(os.path.join(work, "plug", "components"))
                shutil.move(os.path.join(comps, "other.py"), os.path.join(
                    work, "plug", "components", "pushraker.py"))
                with open(os.path.join(comps, "__init__.py"), "w") as f:
                    f.write(
                        "import importlib.util as u, sys\n"
                        "s = u.spec_from_file_location('kiln_plugin', "
                        f"{os.path.join(work, 'plug')!r} + "
                        "'/components/pushraker.py')\n"
                        "sys.path.insert(0, "
                        f"{os.path.join(work, 'site')!r})\n"
                        "m = u.module_from_spec(s)\n"
                        "s.loader.exec_module(m)\n"
                        "sys.modules['moonraker.components.pushraker'] = m"
                        "\n")
            elif loader != "pushraker":
                # (0.1's file; the child asks for the current name)
                comps = os.path.join(work, "moonraker", "components")
                with open(os.path.join(comps, "pushraker.py"), "w") as f:
                    f.write("from moonraker.components.push_notifications "
                            "import load_component\n")
            os.makedirs(os.path.join(work, "site", "requests"))
            with open(os.path.join(work, "site", "requests", "__init__.py"),
                      "w") as f:
                f.write("import os\nos._exit(77)\n")
            starts = []
            for n in range(5):
                child = Child(work, data, 9)
                r = await child.says()
                if r.get("loaded"):
                    child.tell("stop")
                    await child.says()
                child.end()
                starts.append(r)
            try:
                with open(os.path.join(data, "pushraker",
                                       "starts.json")) as f:
                    rec = json.load(f)
            except OSError:
                rec = {}
            check(f"{loader}.py: dying while a package is imported is counted; "
                  "after 3, Moonraker starts, with the paused page",
                  [s.get("ended") for s in starts[:3]] == [77] * 3
                  and all(s.get("loaded") == "Paused" and not s["heavy"]
                          and s["endpoints"] == 3 for s in starts[3:])
                  and rec.get("paused"), (starts, rec))
        finally:
            shutil.rmtree(work, ignore_errors=True)


async def record(site):
    """Whatever the record of the starts holds, Pushraker loads; and a
    package it needs missing is Pushraker's failure, not a failed start."""
    work = tempfile.mkdtemp(prefix="pushraker_record_")
    try:
        data = printer(work, site)
        folder = os.path.join(data, "pushraker")
        os.makedirs(folder)
        path = os.path.join(folder, "starts.json")
        out = []
        for odd in (b"\xff\xfe\x00", b"[1]", b'{"unfinished": "x"}',
                    b'{"unfinished": [1]}', b'{"unfinished": 1e999}',
                    b"[" * 100000):
            with open(path, "wb") as f:
                f.write(odd)
            child = Child(work, data, 9)
            out.append((odd[:20], await child.says()))
            child.end()
        # A folder where the file goes: it can't be written
        os.remove(path)
        os.makedirs(os.path.join(path, "x"))
        child = Child(work, data, 9)
        out.append(("a folder", await child.says()))
        child.end()
        check("a garbled or unwritable record never keeps Pushraker from "
              "loading", all(r.get("loaded") == "PushNotifications"
                             for _o, r in out), out)
        shutil.rmtree(path)
        os.makedirs(os.path.join(work, "site", "requests"))
        with open(os.path.join(work, "site", "requests", "__init__.py"),
                  "w") as f:
            f.write("raise ImportError('not here')\n")
        child = Child(work, data, 9)
        seen = []
        for _ in range(5):
            seen.append(await child.says())
            child.tell("restart")
        child.end()
        check("a package missing: Moonraker runs without Pushraker, said "
              "each time, never paused for it",
              all(r.get("loaded") == "" and "not here" in r["error"]
                  for r in seen), seen)
    finally:
        shutil.rmtree(work, ignore_errors=True)


async def in_process(site):
    """Moonraker's own restart keeps the process and every module in it."""
    work = tempfile.mkdtemp(prefix="pushraker_restart_")
    child = None
    try:
        data = printer(work, site)
        new_version(work, "9.0.0")
        child = Child(work, data, 9)
        a = await child.says()
        child.tell("restart")
        b = await child.says()
        new_version(work, "9.0.10")
        child.tell("restart")
        c = await child.says()
        child.tell("restart")
        d = await child.says()
        check("Moonraker restarted within its process after an update: the "
              "new version runs, not the old one's code",
              [x.get("version") for x in (a, b, c, d)]
              == ["9.0.0", "9.0.0", "9.0.10", "9.0.10"]
              and all(x.get("loaded") == "PushNotifications"
                      for x in (a, b, c, d)), (a, b, c, d, child.log()))
        check("...its own Discord sender with it, and one set of log "
              "handlers", all(x["senders"] for x in (a, b, c, d))
              and len({x["handlers"] for x in (a, b, c, d)}) == 1
              and "already defined" not in child.log(20000),
              [(x["senders"], x["handlers"]) for x in (a, b, c, d)])
        # A restart while pip is between files: the version is the new
        # one's, a file is still the old; pip ends, another restart
        new_version(work, "9.0.11")
        child.tell("restart")
        await child.says()
        with open(os.path.join(work, "site", "pushraker", "settings.py"),
                  "a") as f:
            f.write("\nMARK = 1\n")
        child.tell("restart")
        e = await child.says()
        check("...a file that arrived after the version's: loaded at the "
              "next restart", e.get("marked") == 1, e)
        # Another file cut short: what ran goes on
        comp = os.path.join(work, "site", "pushraker", "component.py")
        with open(comp) as f:
            good = f.read()
        new_version(work, "9.0.12")
        with open(comp, "w") as f:
            f.write(good[:len(good) // 2] + "\n(")
        child.tell("restart")
        e = await child.says()
        check("...component.py cut short: the version before runs on",
              e.get("loaded") == "PushNotifications"
              and e.get("version") == "9.0.11", (e, child.log()))
        with open(comp, "w") as f:
            f.write(good + "\nraise RuntimeError('half in place')\n")
        child.tell("restart")
        e = await child.says()
        check("...the same when the rest had loaded: with its own senders",
              e.get("version") == "9.0.11" and e.get("senders"),
              (e, child.log()))
        with open(comp, "w") as f:
            f.write(good)
        child.tell("restart")
        e = await child.says()
        check("...and the new one once the file is whole",
              e.get("version") == "9.0.12", (e, child.log()))
        # Files half in place: what ran goes on
        with open(os.path.join(work, "site", "pushraker", "start.py")) as f:
            good = f.read()
        new_version(work, "9.0.20")
        with open(os.path.join(work, "site", "pushraker", "start.py"),
                  "w") as f:
            f.write(good[:len(good) // 2] + "\n(")
        child.tell("restart")
        e = await child.says()
        check("...an update that can't be loaded: the one before runs on",
              e.get("loaded") == "PushNotifications"
              and e.get("version") == "9.0.12", (e, child.log()))
        child.tell("stop")
        await child.says()
    finally:
        if child is not None:
            child.end()
        shutil.rmtree(work, ignore_errors=True)


async def main():
    site = tempfile.mkdtemp(prefix="pushraker_site_")
    try:
        why = package(site)
        check("the package builds, as pip does it", not why, why)
        if why:
            return
        own = os.path.join(site, "pushraker", "connectors", "moonraker")
        with open(os.path.join(site, "pushraker", "extensions.json")) as f:
            files = next(e for e in json.load(f)["extensions"]
                         if e["id"] == "moonraker")["files"]
        check("...with every file of the Moonraker connector in it",
              all(os.path.isfile(os.path.join(own, n)) for n in files),
              sorted(files))
        want, have = [], []
        for base, into in ((os.path.join(ROOT, "src"), want),
                           (site, have)):
            for r, _d, names in os.walk(os.path.join(base, "pushraker")):
                rel = os.path.relpath(r, base)
                if "__pycache__" not in rel and "connectors" not in rel:
                    into += [os.path.join(rel, n) for n in names
                             if not n.endswith(".pyc")]
        check("...and every file of Pushraker's own", set(want) == set(have),
              set(want) ^ set(have))
        for tag in OLD:
            await updated(site, tag, restarted=tag == "v0.5.0b2")
        if subprocess.run(["git", "-C", ROOT, "rev-parse", "-q", "--verify",
                           "v0.5.0b2"], capture_output=True).returncode == 0:
            await updated(site, "v0.5.0b2", no_own=True)
        else:
            skip("the earlier version's own connector (no tags in this "
                 "checkout)")
        for tag in ("v0.4.7", "v0.4.9"):
            await told(site, tag, [], [])
        await told(site, "v0.4.9", ["ace"], ["multiACE"])
        await told(site, "v0.4.7", ["AFC", "ace"], [
            "Automated Filament Control", "multiACE"], down=True)
        await told(site, "v0.4.9", ["ace"], [], off=True)
        await told(site, "v0.4.9", [], [], web=False)
        await told(site, "v0.4.9", [], [], late="mail")
        await told(site, "v0.4.9", [], [], late="cut")
        await counted(site)
        await record(site)
        await in_process(site)
    finally:
        shutil.rmtree(site, ignore_errors=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--moonraker"]:
        moonraker(sys.argv[2], sys.argv[3], int(sys.argv[4]))
        sys.exit(0)
    sys.path.insert(0, os.path.join(ROOT, "src"))
    sys.path.insert(0, HERE)
    asyncio.run(main())
    print(f"{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
