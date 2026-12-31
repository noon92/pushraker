#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What the code reviews of 24 Dec 2026 found in the component, each with
the case that went wrong. On test_pushraker.py's stand-in Moonraker.

  python3 tests/test_core_fixes.py
"""

import asyncio
import contextlib
import gzip
import json
import logging
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402
sys.path.insert(0, os.path.dirname(HERE))
import test_pushraker as tp  # noqa: E402

pn = tp.pn
st = pn.cfgmod
Request = tp.WebRequest
_passes = _failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {str(detail)[:400]}")


async def refused(coro):
    """What a request was refused with ("" it wasn't)."""
    try:
        await coro
        return ""
    except Exception as e:
        return f"{getattr(e, 'status_code', '')} {type(e).__name__}: {e}"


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


def printer(name, shared):
    """One of standalone's printers, its settings in a folder of its own,
    its destinations everyone's."""
    server = tp.Server()
    d = tempfile.mkdtemp(prefix="printer_", dir=tp.WORK)
    c = pn.PushNotifications(tp.Config(server, dict(
        name=name, config_dir=d, data_dir=d)))
    c.store.shared = st.DestinationStore(shared)
    return c


async def test_damaged_settings():
    print("A settings file that comes back empty after a power cut")
    tp.reset_world()

    async def started(d, **change):
        c = pn.PushNotifications(tp.Config(tp.Server(), dict(
            name="U1", config_dir=d, data_dir=d)))
        c.said = []
        c._pushraker_error = lambda what, cause, **kw: c.said.append(
            f"{what}: {cause}")
        await c._reload("start")
        if change:
            await c._save(change)
        return c
    d = tempfile.mkdtemp(prefix="cut_", dir=tp.WORK)
    c = await started(d, enabled=True, provider="ntfy", topic="t",
                      server="https://ntfy.example.com", auth="token",
                      secret="tk_one")
    path = c.store.settings_path
    for _ in range(2):
        c.store.keep_last()
    open(path, "w").close()
    await c._reload("file changed")
    await c._reload("file changed")
    view = await c._view()
    check("running: goes on with the last settings, told once, and on the "
          "page", "started" in c.rows and len(c.said) == 1
          and "last settings that worked" in c.said[0]
          and "pushraker.conf was damaged" in view["meta"]["stored_error"]
          and view["enabled"], (c.said, view["meta"]["stored_error"]))
    c = await started(d)
    check("started again: the same", "started" in c.rows
          and len(c.said) == 1 and (await c._view())["enabled"], c.said)
    await c._save({"name": "Again"})
    view = await c._view()
    c = await started(d)
    check("Save & Apply repairs it, token and all",
          not view["meta"]["stored_error"] and not c.said
          and c.settings["name"] == "Again"
          and c.settings["destinations"][0]["secret"] == "tk_one",
          (view["meta"]["stored_error"], c.said))
    for f in c.store.copies():
        os.remove(f)
    with open(path, "w") as f:
        f.write(st.FILE_TOP[0])
    c = await started(d)
    check("with no copy to go by: says that settings are lost",
          "some settings are lost"
          in (await c._view())["meta"]["stored_error"], c.said)


async def test_damaged_destinations():
    print("Standalone: the destinations' file damaged, with no copy of it")
    for what, data in (("empty", b""), ("only zeros", b"\0" * 300),
                       ("of something else", b"\x8f\x12\xffxx yy\nzz\n")):
        tp.reset_world()
        shared = tempfile.mkdtemp(prefix="shared_", dir=tp.WORK)
        c = printer("A", shared)
        await c._reload("start")
        await c._save({"enabled": True, "destinations": [dict(
            st.new_destination("ntfy", "d"), name="Phone", topic="t",
            server="https://ntfy.example.com", auth="token",
            secret="tk_one")]})
        with open(os.path.join(shared, "destinations.conf"), "wb") as f:
            f.write(data)
        paths = c.store.settings_path, c.store.secrets_path
        c = printer("A", shared)
        c.store.settings_path, c.store.secrets_path = paths
        said = []
        c._pushraker_error = lambda what, cause="", **k: said.append(what)
        await c._reload("start")
        meta = (await c._view())["meta"]
        check(f"{what}: the page says that, not only that there are no "
              "destinations", "destinations.conf was damaged"
              in str(meta["stored_error"]) and meta["sending"] == "nothing"
              and said == ["destinations.conf damaged"], (meta["stored_error"],
                                                          said))
    shared = tempfile.mkdtemp(prefix="shared_", dir=tp.WORK)
    c = printer("A", shared)
    await c._reload("start")
    check("none yet: nothing is damaged", not c.store.damage())


async def test_plugin_link():
    print("A plugin's link, on a printer whose settings were read earlier")
    tp.reset_world()
    shared = tempfile.mkdtemp(prefix="shared_", dir=tp.WORK)
    a, b = printer("A", shared), printer("B", shared)
    for c in (a, b):
        await c._ep_config(Request("GET"))
    # (B isn't connected: nothing reads its settings again by itself)
    await a._save({"enabled": True, "provider": "ntfy",
                   "server": "https://ntfy.example.com", "topic": "new"})
    want = [d["id"] for d in a.store.shared.load()]
    await b.set_plugin_link("happy_hare", "http://192.0.2.9:8291/")
    got = a.store.shared.load()
    check("the destinations another printer's page saved since stay",
          want and [d["id"] for d in got] == want, (want, got))
    check("...and the link is saved", b.store.load()["plugin_links"]
          == {"happy_hare": "http://192.0.2.9:8291/"},
          b.store.load().get("plugin_links"))
    c = printer("C", shared)
    said = await refused(c.set_plugin_link("happy_hare", "http://192.0.2.9/"))
    check("a printer whose settings were never read: saved too",
          said == "" and c.store.load()["plugin_links"], said)


async def test_universal():
    print("System notifications saved")
    tp.reset_world()
    server = tp.Server()
    d = tempfile.mkdtemp(prefix="printer_", dir=tp.WORK)
    c = pn.PushNotifications(tp.Config(server, dict(
        name="A", config_dir=d, data_dir=d)))
    await c._ep_config(Request("GET"))
    ready = dict(st.new_destination("ntfy", "ok"), name="Good",
                 server="https://ntfy.example.com", enabled=True)
    half = dict(st.new_destination("email", "half"), name="Half",
                enabled=True)
    await c._save({"enabled": True, "destinations": [ready, half],
                   "dest_channels": {"ok": "topic", "half": "a@b.example"}})

    def sent_to():
        return sorted({x.name for _, ds in c.rows.values() for x in ds})

    def marks():
        return {x["id"]: bool(x.get("problem"))
                for x in c.settings["destinations"]}
    check("(one destination is set up, one isn't)", sent_to() == ["Good"]
          and marks() == {"ok": False, "half": True}, (sent_to(), marks()))
    real, seen = c.settings, []
    row = dict(real["rows"][pn.ERROR_ROW], priority="max")
    # Its marks gone, as where the shared destinations are read again
    for x in c.settings["destinations"]:
        x.pop("problem", None), x.pop("problem_field", None)
    await c.take_universal({"rows": {pn.ERROR_ROW: row}, "templates": {}})
    check("one that isn't set up is still marked, and not sent to",
          sent_to() == ["Good"] and marks()["half"], (sent_to(), marks()))
    # A line typed into the file just now
    path = c.store.settings_path
    with open(path, encoding="utf-8") as f:
        text = f.read()
    with open(path, "w", encoding="utf-8") as f:
        f.write(re.sub(r"(?m)^name: .*$", "name: Typed by hand", text))
    os.utime(path, (1, 1))
    await c._ep_universal(Request("POST", {
        "rows": {pn.ERROR_ROW: dict(row, priority="low")}}))
    got = c.store.load()
    check("a line just typed into the file stays, the rest is saved",
          got["name"] == "Typed by hand"
          and got["rows"][pn.ERROR_ROW]["priority"] == "low",
          (got["name"], got["rows"][pn.ERROR_ROW]))
    # Standalone: a printer that isn't connected, its file edited
    with open(path, encoding="utf-8") as f:
        text = f.read()
    with open(path, "w", encoding="utf-8") as f:
        f.write(text.replace("Typed by hand", "Typed again"))
    os.utime(path, (2, 2))
    await c.take_universal({"rows": {pn.ERROR_ROW: row}, "templates": {}})
    got = c.store.load()
    check("...the same where another printer's page saved them",
          got["name"] == "Typed again"
          and got["rows"][pn.ERROR_ROW]["priority"] == "max", got["name"])


def test_start_asks_no_text():
    print("Pushraker loaded by Moonraker: no text is waited for")
    tp.reset_world()
    asked, real = [], pn.i18n._texts

    def texts(code):
        if threading.get_ident() == here:
            asked.append(code)
        return real(code)
    here = threading.get_ident()
    with patched(pn.i18n, _texts=texts):
        pn.PushNotifications(tp.Config(tp.Server(), dict(name="A")))
    check("none of its texts is needed while it loads (they are being "
          "read then)", not asked, asked)


async def test_error_before_the_loop():
    print("A Moonraker that makes its components before its loop runs")
    tp.reset_world()
    got, was = [], logging.root.manager.disable

    async def later(c):
        await c.component_init()
        c._pushraker_error = lambda *a, **k: got.append(a[0])
        c.rows = {pn.ERROR_ROW: ("none", [])}
        logging.disable(logging.NOTSET)
        t = threading.Thread(target=logging.error,
                             args=("[pushraker] from a thread",))
        t.start()
        t.join()
        logging.disable(was)
        await parts.pause(.1)
        await c.close()

    def moonraker():
        # (a thread of its own: no loop runs in it yet)
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        server = tp.Server()
        server.get_event_loop = lambda: types.SimpleNamespace(
            create_task=loop.create_task,
            run_in_thread=lambda f, *a: loop.run_in_executor(None, f, *a))
        loop.run_until_complete(later(
            pn.PushNotifications(tp.Config(server, dict(name="A")))))
        loop.close()
    had, pn.ErrorLog.installed = pn.ErrorLog.installed, None
    try:
        t = threading.Thread(target=moonraker)
        t.start()
        while t.is_alive():
            await asyncio.sleep(.05)
    finally:
        logging.getLogger().removeHandler(pn.ErrorLog.installed)
        pn.ErrorLog.installed = had
    check("an error first logged from a thread is reported",
          got == ["from a thread"], got)


async def test_error_page_follows():
    print("The maker's error page: the printer's as it is now")

    class Maker(pn.printers.Printer):
        error_index_url = "https://wiki.maker-a.example/errors"

    class ByModel(pn.printers.Printer):
        which = ""

        def error_index(self, _model):
            return "https://wiki.example/" + self.which
    tp.reset_world()
    c = pn.PushNotifications(tp.Config(tp.Server(), dict(name="A")))
    await c._on_klippy_ready()
    await c._save({"enabled": True, "destinations": [{
        "id": "d1", "name": "ntfy", "type": "ntfy", "enabled": True,
        "server": "http://127.0.0.1:9", "topic": "t1"}]})
    got = []
    model = ByModel([])
    for p, which in ((Maker([]), ""), (model, "a"), (model, "b"),
                     (pn.printers.Printer([]), "")):
        c.printer, model.which = p, which
        await c._reload("another")
        got.append((c.error_index_url, c.env.error_index_url))
    check("another harness, another model, none: each its own",
          [a for a, _ in got] == [Maker.error_index_url,
                                  "https://wiki.example/a",
                                  "https://wiki.example/b", ""]
          and all(a == b for a, b in got), got)
    await c.close()
    c = pn.PushNotifications(tp.Config(tp.Server(), dict(
        name="A", error_index_url="https://mine.example/")))
    await c._on_klippy_ready()
    check("...moonraker.conf's own goes before it",
          c.error_index_url == "https://mine.example/", c.error_index_url)
    await c.close()


async def test_ffmpeg_detected():
    print("FFmpeg, on a printer's own Pushraker")
    tp.reset_world()
    server, c = tp.make({}, {})
    c._on_printer = True

    async def shown(cams, **settings):
        c.env = st.Env(cameras=cams)
        c.settings = settings
        r = await c._ep_extensions(Request("GET"))
        return (next(x for x in r["extensions"] if x["id"] == "ffmpeg"),
                r["known"])
    http = {"snapshot": "http://cam/s", "stream": "http://cam/v"}
    rtsp = {"snapshot": "rtsp://cam/1", "stream": "rtsp://cam/1"}
    none, known = await shown({"A": http}, camera="A")
    used, known2 = await shown({"A": rtsp}, camera="A")
    changed = {k for k in used if used[k] != none.get(k)}
    check("detected when its camera needs it, not otherwise", changed
          and not none["needed"] and used["needed"],
          (changed, none, used))
    check("...and that says nothing of what Klipper has",
          known == known2 == bool(c.printer.objects), (known, known2))
    live = dict(http, stream="rtsp://cam/1")
    c.env, c.settings = st.Env(cameras={"A": live}), {"camera": "A"}

    async def env():
        return c.env
    c._env = env
    check("...the notification about new hardware goes by the same",
          await c._rtsp_only())


async def test_lookup_found():
    print("A Telegram chat found on a second look is kept")
    tp.reset_world()
    shared = tempfile.mkdtemp(prefix="shared_", dir=tp.WORK)
    c = printer("A", shared)
    await c._ep_config(Request("GET"))
    dest = dict(st.new_destination("telegram", "tg"), name="TG",
                enabled=True, telegram_chat="", lookup_failed="")
    c.store.shared.save([dest])
    c.settings["destinations"] = [dict(dest, lookup_failed="no message yet")]

    def found(s):
        for d in s["destinations"]:
            d.update(telegram_chat="42", lookup_failed="")
        return {}
    with patched(st, dest_lookups=found):
        await c._retry_lookups()
    got = c.store.shared.load()
    check("...even where the failure wasn't kept in the file",
          got and got[0]["telegram_chat"] == "42", got)


async def test_metadata_off_the_loop():
    print("G-code files are never read on Moonraker's event loop")
    tp.reset_world()
    tp.META.clear()                 # (Moonraker knows nothing of them)
    fx = os.path.join(HERE, "fixtures", "snapmaker-orca-benchy.gcode")
    names = [f"queued{i}.gcode" for i in range(60)]
    for n in names + ["job.gcode"]:
        shutil.copy(fx, os.path.join(tp.GCODES, n))
    server, c = tp.make({}, {})
    del c._thumbnail                # (make()'s stand-in for it)
    server.extra_components = {"job_queue": types.SimpleNamespace(
        queue_state="ready", queued_jobs=dict(enumerate(names)))}
    c._job_filename, c._job_active = "job.gcode", True
    c._status["print_stats"] = tp.ps("printing", "job.gcode")
    loop = asyncio.get_running_loop()
    here = threading.get_ident()
    reads = []                      # (the file, whether on the loop)

    async def in_thread(fn, *args):
        return await loop.run_in_executor(None, fn, *args)
    real, real_thumb = pn.gmeta.from_file, pn.thumbs.extract

    def spy(fn):
        def run(path, *a):
            reads.append((os.path.basename(path),
                          threading.get_ident() == here))
            return fn(path, *a)
        return run
    env = os.environ.pop("PUSHRAKER_PARITY", None)
    try:
        with patched(c.eventloop, run_in_thread=in_thread), \
                patched(pn.gmeta, from_file=spy(real)), \
                patched(pn.thumbs, extract=spy(real_thumb)):
            await c._template_context(["{{ job.progress }}"])
            queued = [f for f, _ in reads if f != "job.gcode"]
            check("a template that doesn't name the queue reads none of "
                  "its files", not queued, len(queued))
            c._queue_line("job.gcode", starting=True)
            _, text, _ = await c._compose("started", "t", "b", {})
            check("a print's start with 60 files queued: each read, none "
                  "on the loop", {f for f, _ in reads} >= set(names)
                  and not any(on for _, on in reads),
                  (len(reads), sum(on for _, on in reads)))
            check("...and the queue's total time is there",
                  "60 more prints in queue (total 4" in text, text)
            n = len(reads)
            await c._compose("started", "t", "b", {})
            check("...read once: a queue of any length is kept",
                  len(reads) == n, len(reads) - n)
            path = await c._image("render", "job.gcode", None, False)
            check("the file's own picture: read in a thread too",
                  path and not any(on for _, on in reads),
                  (path, reads[-1]))
            # What Moonraker knows all of isn't read
            reads.clear()
            getattr(c, "_gmeta_cache").clear()
            tp.META.update(estimated_time=60, filament_total=1000.,
                           filament_weight_total=3., filament_type="PLA")
            await c._compose("started", "t", "b", {})
            check("Moonraker has their metadata: not read",
                  not [f for f, _ in reads if f != "job.gcode"], reads[:3])
    finally:
        if env is not None:
            os.environ["PUSHRAKER_PARITY"] = env
    for n in names:
        os.remove(os.path.join(tp.GCODES, n))


async def test_parts_dont_wait():
    print("A destination that is down holds up only its own notifications")
    tp.reset_world()
    log = []
    ntfy = tp.FakeService(log, "ntfy")
    mail = tp.FakeService(log, "webhook", fail=99)
    server, c = tp.make({}, {r: [("ntfy", ntfy, False),
                                 ("webhook", mail, False)]
                             for r in ("filament_low", "resumed")})
    c._spawn(c._send_parts("filament_low", [("Spool low", "x", [])]))
    await asyncio.sleep(0.02)
    c._spawn(c._send("resumed", "Resumed", "x"))
    await parts.pause(0.4)
    got = [e["title"] for e in log if e["channel"] == "ntfy"]
    check("after a filament notification ntfy got, its next one goes out "
          "while the other destination still tries", len(got) == 2, got)
    for t in list(c._tasks):
        t.cancel()


async def test_parts_language():
    print("A filament notification follows a change of language")
    tp.reset_world()
    log = []
    server, c = tp.make({}, {"filament_low": [
        ("ntfy", tp.FakeService(log, "ntfy"), False)]})
    done = []

    async def reload(why):
        done.append(why)
        c._applied_in = "en"
    c._applied_in, c._reload = "xx", reload
    await c._send_parts("filament_low", [("Spool low", "x", [])])
    check("the settings are applied again first", done
          == ["language changed"], done)


async def test_selfupdate_waits():
    print("Pushraker's update, a print started while pip ran")
    tp.reset_world()
    server, c = tp.make({}, {})
    c._on_printer = True
    calls = []

    class Client:
        async def call(self, method, *a, **k):
            calls.append(method)
    server.client = Client()
    up = pn.selfupdate

    async def check_now(*a):
        return {"latest": "99.0"}

    async def pip(version):
        c._status["print_stats"] = tp.ps("printing")
    c._status["print_stats"] = tp.ps("standby")
    with patched(up, method=lambda *a: "pip", check=check_now,
                 pip_install=pip), patched(pn, REPICK_POLL=.05):
        said = await refused(c._ep_selfupdate(
            Request("POST", {"action": "update"})))
        await parts.pause(1.3)
        check("Moonraker isn't restarted under it", calls == [], calls)
        check("...and the page says when it will be",
              "when the print is over" in said, said)
        c._status["print_stats"] = tp.ps("complete")
        await parts.pause(.3)
        check("...restarted once it's over", calls == ["server.restart"],
              calls)


async def test_close_stops_diagnostics():
    print("Moonraker restarting stops a diagnostics run and its upload")
    tp.reset_world()
    server, c = tp.make({}, {})
    c._on_printer = True
    f = tempfile.NamedTemporaryFile(dir=tp.WORK, suffix=".zip", delete=False)
    f.close()
    c._diag_file = {"path": f.name, "name": "x.zip"}
    told, ended = [], threading.Event()

    def send(path, moved, stop):
        while not stop():
            time.sleep(.01)
        told.append(True)
        ended.set()
        raise pn.diagsend.Refused("stopped")
    c._status["print_stats"] = tp.ps("standby")
    pool = pn.lowprio.POOL
    with patched(pn.diagsend, send=send, available=lambda: True):
        await c._ep_diagnostics(Request("POST", {"action": "send"}))
        await parts.pause(.1)
        up = c._diag_file["up"]
        check("(the upload runs)", up.running and not told, up.info())
        c._on_printer = False       # (no API connection to close here)
        await c.close()
        got = await asyncio.get_running_loop().run_in_executor(
            None, ended.wait, 2.)
        check("the upload's thread ends (Moonraker's process would wait "
              "for it)", got, up.info())
        up.stop()
        await asyncio.get_running_loop().run_in_executor(pool, int)
    check("...and one being gathered is told to stop", c._diag_cancel)


async def test_custom_in_objects():
    print("The editor's Objects list in another language")
    tp.reset_world()
    server = tp.Server()
    c = pn.PushNotifications(tp.Config(server, dict(name="M")))
    await c._ep_config(Request("GET"))
    c.settings["custom"] = [{"name": "plug_on", "title": "x",
                             "contents": ""}]
    real = pn.i18n.t
    with patched(pn.i18n, t=lambda k, *a, **v: "le'"
                 if k == "srv.tree.custom" else real(k, *a, **v)):
        tree = str(c._pushraker_tree())
    check("the user's own notifications are in it",
          "pushraker.plug_on" in tree)


async def test_camera_password():
    print("A camera's password never reaches a notification")
    read = pn.PushNotifications._read_picture
    for url in ("http://user:hun/ter2@cam.invalid/snap",
                "http://user:hun#ter2@cam.invalid/snap",
                "http://user:hun?ter2@cam.invalid/snap",
                "http://user:12/ter 2@cam.invalid/snap",
                "http://user:hunter2@cam.invalid/snap"):
        data, why = read(url)
        check(f"...{url[7:-13]}", data is None and why
              and not re.search("hun|ter", why), why)


async def test_rtsp_camera_offered():
    print("A webcam with an RTSP stream and a snapshot address that's dead")
    tp.reset_world()
    server, c = tp.make({}, {})
    server.extra_components = {"webcam": tp.Webcams([
        tp.Webcam("Yard", "/webcam/?action=snapshot", "rtsp://cam/1"),
        tp.Webcam("Dead", "/webcam/?action=snapshot", "/s")])}
    c._bad_webcams = {"Yard", "Dead"}
    cams = (await c._env()).cameras
    check("offered by its stream; one with nothing else isn't",
          list(cams) == ["Yard (RTSP)"]
          and cams["Yard (RTSP)"]["snapshot"] == "rtsp://cam/1", cams)


async def test_screen_not_while_printing():
    print("HelixScreen, while printing")
    tp.reset_world()
    server, c = tp.make({}, {})
    done = []

    class Client:
        agent = "pushraker"

        async def http_json(self, method, path):
            if method != "GET":
                done.append(path)
            return {}

        async def fetch_text(self, path):
            return "pushraker 0.5 pushraker 1.0"

        async def upload(self, *a, **k):
            done.append(a)
    server.client = Client()
    c._status["print_stats"] = tp.ps("printing")
    for action in ("add", "remove"):
        said = await refused(c._ep_screen(Request("POST",
                                                  {"action": action})))
        check(f"{action}: refused, nothing written or deleted",
              said.startswith("409") and not done, (said, done[:1]))
    got = await c._ep_screen(Request("GET"))
    check("...looking still works", got["helixscreen"], got)


async def test_restart_said():
    print("A plugin's setting changed says nothing of Klipper")
    tp.reset_world()
    server, c = tp.make({}, {})
    reg = pn.extensions.REGISTRY
    with patched(reg, set_auto=lambda *a: None, set_option=lambda *a: None,
                 check_updates=lambda *a: None):
        for args in ({"action": "auto", "id": "happy_hare", "on": True},
                     {"action": "option", "id": "happy_hare", "key": "k"},
                     {"action": "check"}):
            r = await c._ep_extensions(Request("POST", args))
            check(f"{args['action']}: no restart asked for",
                  not r["error"] and r["restart"] is False,
                  (r["error"], r["restart"]))


async def test_marks_only_for_the_page():
    print("Send Test's marks are for the settings page")
    tp.reset_world()
    server = tp.Server()
    c = pn.PushNotifications(tp.Config(server, dict(name="M")))
    await c._ep_config(Request("GET"))
    await c._save({"enabled": True, "provider": "ntfy",
                   "server": "https://ntfy.example.com", "topic": "m"})

    async def ran(s):
        return {"ok": True, "lines": ["Sending…", "!! Not sent",
                                      "++ Test notification sent."]}
    c._run_test = ran
    r = await c._ep_test(Request("POST", {}))
    check("HelixScreen's Send Test: the lines as they are read",
          r["lines"] == ["Sending…", "Not sent",
                         "Test notification sent."], r)
    r = await c._ep_test(Request("POST", {
        "destinations": c.settings["destinations"]}))
    check("the page's keep them", r["lines"][1:] == [
        "!! Not sent", "++ Test notification sent."], r)


async def test_live_why():
    print("Why the camera bridge has no video")
    tp.reset_world()
    server, c = tp.make({}, {})
    c.bridge = lambda: types.SimpleNamespace(
        video_error="454 <script>alert(1)</script> & more")
    why = await c._ep_live_why(Request("GET"))
    check("what a camera answered is never a page's code",
          "<" not in why and "454 script" in why and "& more" in why, why)


async def test_bridge_memory():
    print("The camera bridge and a printer's memory")
    tp.reset_world()
    server, c = tp.make({}, {})
    c._on_printer = c._live_routes = True
    c._camera_rtsp = lambda: "rtsp://cam/1"
    ran, free = [], [100]

    def video(url, stop, secret="", **more):
        ran.append(url)
        yield ("start", "video/mp4", b"head")
        while not stop():
            time.sleep(.01)
            yield ("part", b"x")
    live = pn.rtsplive
    with patched(live, plugin=lambda what: types.SimpleNamespace(
            video=video)), \
            patched(pn.bootguard, free_mb=lambda: free[0]):
        said = await refused(c._live_video_open())
        check("short of memory: not started, and it says so",
              "LookupError" in said and "memory" in said and not ran, said)
        free[0] = 400
        with patched(live, MEMORY_EVERY=.05):
            _, pieces = await c._live_video_open()
            got = [await pieces.__anext__() for _ in range(3)]
            check("enough: it runs", got[0] == b"head", got)
            free[0] = 130
            await parts.pause(.2)
            await pieces.__anext__()
            check("...on, with what its own start took gone",
                  not c._rtsp_live._vtask.done())
            free[0] = 30
            n = 0
            with contextlib.suppress(asyncio.TimeoutError):
                async def rest():
                    nonlocal n
                    async for _ in pieces:
                        n += 1
                await asyncio.wait_for(rest(), 3)
            check("...ended when the printer runs out, with the reason",
                  "memory" in c._rtsp_live.video_error,
                  c._rtsp_live.video_error)


async def test_restart_after_sends():
    print("An update that waited for a print: Moonraker restarts after what "
          "is sent about its end")
    if not hasattr(pn, "SENDS_WAIT"):
        pn.SENDS_WAIT = pn.SENDS_POLL = 1.
    for held, limit in ((.5, 5.), (5., .3)):
        tp.reset_world()
        server, c = tp.make({}, {})
        asked = []

        class Client:
            async def call(self, method, *_a, **_k):
                asked.append((method, time.monotonic()))
        c._status["print_stats"]["state"] = "printing"
        with patched(pn, REPICK_POLL=.05, SENDS_POLL=.05, SENDS_WAIT=limit):
            t = asyncio.ensure_future(c._restart_moonraker(Client()))
            await parts.pause(.1)
            sending = c._reserve("ntfy:x", "complete")
            c._status["print_stats"]["state"] = "complete"
            over = time.monotonic()
            await parts.pause(.25)
            early = bool(asked)
            if held < limit:
                await asyncio.sleep(held)
                still = bool(asked)
                await sending.gate.done(sending.ticket)
                ok = not early and not still
            else:
                ok = not early
            await asyncio.wait_for(t, 3)
            took = asked[0][1] - over
            check("a send in flight: " + ("waited for" if held < limit else
                                          "for so long, no longer"),
                  ok and asked[0][0] == "server.restart" and took < 2,
                  (early, asked, took))
        if held > limit:
            await sending.gate.done(sending.ticket)


async def test_long_line():
    print("A G-code file with no line ends")
    tp.reset_world()
    path = os.path.join(tp.GCODES, "long.gcode")
    size = 24 * 1024 * 1024
    with open(path, "wb") as f:
        f.write(b"G1 X1\nPAUSE\nG1 " + b"PAUSE " * 100000)
        f.write(b"X" * size)
        f.write(b"\nM600\n")
    import tracemalloc
    tracemalloc.start()
    try:
        got = pn.jobfile.scan(path, {"pauses"})[1]
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
        os.remove(path)
    check("not read whole into memory", peak < 4 * 1024 * 1024,
          f"{peak >> 20} MB")
    check("...its pauses found, none in the middle of a line",
          [p["kind"] for p in got] == ["", "filament change"], got)


async def test_hook_texts():
    print("The incoming webhooks' errors have keys")
    tp.reset_world()
    server = tp.Server()
    c = pn.PushNotifications(tp.Config(server, dict(name="M")))
    await c._ep_config(Request("GET"))
    asked = []
    real = pn.i18n.t

    def t(key, *a, **v):
        asked.append(key)
        return real(key, *a, **v)
    with patched(pn.i18n, t=t):
        said = [await refused(c._ep_hooks(Request("POST", a))) for a in (
            {"add": "a/b"}, {"add": "Home"}, {"add": "home"}, {})]
    check("English as it was", "A name that starts with a letter" in said[0]
          and said[1] == "" and "There is already one named home" in said[2]
          and "Nothing to do" in said[3], said)
    check("...from the language file", {
        "srv.cmp.hooks.name", "srv.cmp.hooks.taken",
        "srv.cmp.hooks.nothing"} <= set(asked), asked)


async def test_request_language():
    print("?lang=: a request's texts, nothing kept in it")
    tp.reset_world()
    server = tp.Server()
    c = pn.PushNotifications(tp.Config(server, dict(name="M")))
    seen = []

    async def handler(req):
        seen.append((dict(req.get_args()),
                     str(pn.i18n.t("srv.cmp.invalid_request"))))
        with pn.i18n.own():
            seen.append(str(pn.i18n.t("srv.cmp.invalid_request")))
        return {}
    run = c._own_errors(handler)
    await run(Request("GET", {"lang": "tlh", "x": 1}))
    await run(Request("GET", {"lang": "junk"}))
    en = pn.i18n.t("srv.cmp.invalid_request")
    check("the endpoint never sees lang; its texts are in it",
          seen[0][0] == {"x": 1} and seen[0][1] != en, seen[0])
    check("...what is kept isn't; a code that is none is ignored",
          seen[1] == en and seen[2] == ({}, en), seen[1:])


async def test_errors_said():
    print("?errors=said: an error's own text, whatever Moonraker does with "
          "errors")
    tp.reset_world()
    server = tp.Server()
    c = pn.PushNotifications(tp.Config(server, dict(name="M")))
    seen = []

    async def handler(req):
        seen.append(dict(req.get_args()))
        if req.get_args().get("x") == "own":
            raise server.error("The disk is full", 507)
        raise OSError("gone")
    run = c._own_errors(handler)
    got = [await run(Request("POST", {"errors": "said", "x": x}))
           for x in ("own", "other")]
    check("the page is told what went wrong", got == [
        {"pushraker_error": {"code": 507, "message": "The disk is full"}},
        {"pushraker_error": {"code": 500, "message": "OSError: gone"}}], got)
    check("...the endpoint never sees that it was asked",
          seen == [{"x": "own"}, {"x": "other"}], seen)
    for where, args in (("not asked", {"x": "own"}),
                        ("standalone", {"x": "own", "errors": "said"})):
        c._on_printer = where != "standalone"
        try:
            await run(Request("POST", args))
            said = None
        except server.error as e:
            said = (e.status_code, str(e))
        check(f"{where}: an error as before",
              said == (507, "The disk is full"), said)


def test_paused_page():
    print("The paused page")
    page = pn.PAUSED_PAGE
    check("a refusal isn't taken for done", "r.ok" in page
          and page.index("throw 'HTTP") < page.index("dataset.done"))
    check("...and Moonraker's key can be typed there",
          "X-Api-Key" in page and 'id="key"' in page
          and "[[t:srv.paused.key]]" in page)


def test_packed_log():
    print("Diagnostics: a .gz log that unpacks to far more")
    diag = __import__("importlib").import_module(
        pn.extensions.REGISTRY.module("moonraker").__name__
        + ".diagnostics")
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "log0")
        line = b"2026-12-24 10:00:00,1 " + b"x" * 200 + b"\n"
        with gzip.open(path, "wb") as f:
            for _ in range(40):
                f.write(line * 5000)
            f.write(b"the end\n")
        most, steps = [0], [0]

        def moved(n):
            steps[0] += 1
            most[0] = max(most[0], sum(
                os.path.getsize(os.path.join(d, x)) for x in os.listdir(d)))
        limit = 4 << 20
        out = diag._plain(path, limit, moved)
        with open(out, "rb") as f:
            got = f.read()
        check("only its end is kept on disk", limit <= len(got)
              <= 2 * limit + diag.PIECE and got.endswith(b"x\nthe end\n")
              and most[0] <= 2 * limit + 2 * diag.PIECE,
              (len(got) >> 20, most[0] >> 20))
        check("...and it can be stopped as it unpacks", steps[0] > 20, steps)

        def stop(n):
            raise RuntimeError("cancelled")
        try:
            diag._plain(path, limit, stop)
            said = ""
        except RuntimeError as e:
            said = str(e)
        check("...at once", said == "cancelled", said)
        # Cut short, or damaged: what there was
        with open(path, "rb") as f:
            raw = bytearray(f.read())
        raw[len(raw) // 2:len(raw) // 2 + 50] = b"\0" * 50
        with open(path, "wb") as f:
            f.write(raw)
        check("a damaged one: what could be read",
              os.path.getsize(diag._plain(path, limit)) > 0)


async def test_diag_folder():
    print("Diagnostics on a printer work where the room was looked for")
    diag = __import__("importlib").import_module(
        pn.extensions.REGISTRY.module("moonraker").__name__
        + ".diagnostics")
    logs = tempfile.mkdtemp(prefix="logs_", dir=tp.WORK)
    left = os.path.join(logs, "pushraker-diag-old")
    os.makedirs(left)
    seen = []

    class Client:
        url, headers = "http://127.0.0.1:1", {}

        async def http_json(self, method, path):
            seen.append(sorted(os.listdir(logs)))
            raise RuntimeError("not here")

        def __getattr__(self, name):
            raise RuntimeError(name)

    async def run(fn, *a):
        return fn(*a)
    with contextlib.suppress(Exception):
        await diag.collect(Client(), {"on_printer": True}, "0", "P", run,
                           None, out_path=os.path.join(logs, "out.zip"))
    check("its working folder is beside the file, not in /tmp (memory on "
          "many printers); one a power cut left is gone",
          seen and any(n.startswith("pushraker-diag-") for n in seen[0])
          and "pushraker-diag-old" not in seen[0], seen[:1])
    check("...and is gone after", not [n for n in os.listdir(logs)
                                       if n.startswith("pushraker-diag-")],
          os.listdir(logs))


async def test_saves_at_once():
    print("Something saved while another save waits for a lookup")
    tp.reset_world()
    real = pn.lowprio.Loop.run_in_thread

    def found(s):
        for d in s["destinations"]:
            if d["type"] == "telegram":
                d.update(telegram_chat="42", lookup_failed="")
        return {"tg": ("42", "Found the chat.")}

    def slow(into):
        """The first lookup waits on the network; meanwhile `into`."""
        todo = [into]

        async def run(self, fn, *args):
            if fn is found and todo:
                await todo.pop()()
            return await real(self, fn, *args)
        return run
    tg = dict(st.new_destination("telegram", "tg"), name="TG",
              enabled=True, telegram_chat="", secret="1:abc",
              secret_for="telegram")
    nt = dict(st.new_destination("ntfy", "nt"), name="N", enabled=True,
              server="https://ntfy.example.com")
    for shares in (False, True):
        d = tempfile.mkdtemp(prefix="saves_", dir=tp.WORK)
        a, b = printer("A", d), printer("B", d)
        if not shares:
            a.store.shared = b.store.shared = None
        for c in (a, b):
            await c._ep_config(Request("GET"))
        what = "standalone" if shares else "on a printer"

        async def meanwhile():
            await a._ep_hooks(Request("POST", {"add": "door"}))
            await a._save({"driver_temp": 77})
            await b.set_plugin_link("happy_hare", "http://192.0.2.9/")
        with patched(st, dest_lookups=found), patched(
                pn.lowprio.Loop, run_in_thread=slow(meanwhile)):
            notes = await a._save({"enabled": True, "destinations": [tg],
                                   "report_interval": 45})
        got = a.store.load()
        check(f"{what}: an incoming webhook and a setting saved meanwhile "
              "stay, on disk and in use",
              [h["name"] for h in got["hooks"]] == ["door"]
              and got["driver_temp"] == 77
              and a.settings["driver_temp"] == 77
              and [h["name"] for h in a.settings["hooks"]] == ["door"],
              (got["hooks"], got["driver_temp"]))
        check("...with what was being saved, and what the lookup found",
              got["report_interval"] == 45 and not notes and pn.DEST_FOUND[("tg", "42")]
              == "Found the chat."
              and got["destinations"][0]["telegram_chat"] == "42",
              (got["report_interval"], notes, got["destinations"]))
        if shares:
            check("...another printer's own setting too", b.store.load()[
                "plugin_links"] == {"happy_hare": "http://192.0.2.9/"})

            async def others():
                await b._save({"destinations": [
                    dict(x) for x in b.store.shared.load()] + [nt]},
                    own_only=False)
            with patched(st, dest_lookups=found), patched(
                    pn.lowprio.Loop, run_in_thread=slow(others)):
                await a._save({"enabled": True, "driver_temp": 80})
            got = a.store.load()
            check("...and a destination another printer's page added",
                  [x["id"] for x in got["destinations"]] == ["tg", "nt"]
                  and got["driver_temp"] == 80,
                  [x["id"] for x in got["destinations"]])


async def test_put():
    print("Saved, and what comes after it")
    tp.reset_world()
    c = printer("A", tempfile.mkdtemp(prefix="put_", dir=tp.WORK))
    c.store.shared = None
    await c._ep_config(Request("GET"))

    def bad(*_a):
        raise ValueError("odd")
    with patched(st, render_options=bad):
        said = await refused(c._ep_hooks(Request("POST", {"add": "door"})))
    check("a webhook that can't be saved: said, nothing written",
          said.startswith("500") and "odd" in said
          and not c.store.load()["hooks"], said)
    c._apply_options, real = bad, c._apply_options
    said = await refused(c._save({"driver_temp": 78}))
    c._apply_options = real
    check("saved, then not applied: not told as refused, and read again",
          not said and c.store.changed()
          and c.store.load()["driver_temp"] == 78, said)
    passes, waits = [], []

    def count(*a):
        passes.append(1)
        return checked(*a)

    async def run(_self, fn, *a):
        waits.append(fn)
        return fn(*a)
    checked, c._checked = c._checked, count
    nt = dict(st.new_destination("ntfy", "nt"), name="N",
              server="https://ntfy.example.com")
    with patched(pn.lowprio.Loop, run_in_thread=run):
        await c._save({"enabled": True, "destinations": [nt]})
    check("nothing to look up: worked out once, nothing waited for",
          len(passes) == 1 and st.dest_lookups not in waits,
          (passes, waits))


async def test_unreadable_settings():
    print("A settings file that can't be read for a moment")
    tp.reset_world()
    d = tempfile.mkdtemp(prefix="unread_", dir=tp.WORK)
    c = pn.PushNotifications(tp.Config(tp.Server(), dict(
        name="A", config_dir=d, data_dir=d)))
    await c._ep_config(Request("GET"))
    await c._save({"driver_temp": 77})
    with open(c.store.settings_path, "a") as f:
        f.write("\n")
    with open(c.store.settings_path) as f:
        text = f.read()

    def busy(*_a):
        raise OSError(24, "Too many open files")
    with patched(st, _read_bytes=busy):
        await c._reload("file changed")
        await c._ep_config(Request("GET"))
        kept = c.settings["driver_temp"]
        said = await refused(c._save({"driver_temp": 90}))
    with open(c.store.settings_path) as f:
        same = f.read() == text
    check("the last ones stay in use, and nothing is saved over the file",
          kept == 77 and said and same, (kept, said, same))
    check("...it is looked at again", c.store.changed())
    await c._refresh()
    check("...and read when it can be", c.settings["driver_temp"] == 77
          and not c.store.changed())
    e = pn.PushNotifications(tp.Config(tp.Server(), dict(
        name="A", config_dir=d, data_dir=d)))
    with patched(st, _read_bytes=busy):
        said = await refused(e._ep_config(Request("GET")))
    check("unreadable since the start: the page says why",
          "Too many open files" in said, said)
    await e._ep_config(Request("GET"))
    check("...and has them as soon as it can",
          e.settings["driver_temp"] == 77)


# A backup's part, what is in it instead, and the answers: to Restore (400:
# refused in words), and to the window before it (what doesn't fit here)
DAMAGED = (("templates", [1], 400, "taken"),
           ("templates", {"started": "x"}, 400, "taken"),
           ("custom", 5, 400, "taken"), ("buttons", {"slots": 5}, 400, "taken"),
           ("rows", 3, 400, "taken"))


async def test_damaged_backup():
    print("A damaged backup file")
    tp.reset_world()
    d = tempfile.mkdtemp(prefix="damaged_", dir=tp.WORK)
    c = pn.PushNotifications(tp.Config(tp.Server(), dict(
        name="A", config_dir=d, data_dir=d)))
    await c._ep_config(Request("GET"))
    whole = (await c._ep_backup(Request("POST", {})))["backup"]
    out, want = {}, {}
    before = json.dumps(c.store.load(), sort_keys=True)
    opened = (await c._ep_backup(Request("POST", {
        "how": "restore", "backup": whole})))["view"]
    for n, (name, bad, *answers) in enumerate(DAMAGED):
        b = json.loads(json.dumps(whole))
        b["settings"][name] = bad
        for how in ("restore", "inspect"):
            try:
                got = await c._ep_backup(Request("POST", {"how": how,
                                                          "backup": b}))
                # (taken: without the damaged part, which stays as here)
                out[n, how, name] = "taken" if how == "inspect" or got[
                    "view"][name] == opened[name] else got["view"][name]
            except Exception as e:
                out[n, how, name] = getattr(e, "status_code", repr(e))
        want.update({(n, how, name): x for how, x in zip(
            ("restore", "inspect"), answers)})
    check("each damaged part: refused in words, or left out",
          out == want, {k: v for k, v in out.items() if want[k] != v})
    check("...and nothing is stored by looking at one",
          json.dumps(c.store.load(), sort_keys=True) == before)


async def test_backup_as_stored():
    print("A backup of a printer whose camera nobody chose")
    from pushraker import settings as st
    tp.reset_world()
    d = tempfile.mkdtemp(prefix="camera_", dir=tp.WORK)
    c = pn.PushNotifications(tp.Config(tp.Server(), dict(
        name="A", config_dir=d, data_dir=d)))
    await c._ep_config(Request("GET"))
    c.printer.cameras = lambda: ["case"]
    c.env.cameras = {"case": {}, "other": {}}

    async def as_it_is():
        pass
    c._refresh = as_it_is
    c._put(c._now())
    check("(the one in use is the printer's own)",
          c.settings["camera"] == "case", c.settings["camera"])
    one = (await c._ep_backup(Request("POST", {})))["backup"]
    part = (await c._ep_backup(Request("POST", {
        "how": "export", "parts": ["general"]})))["printer"]
    check("it says the default, not the printer's own as if chosen", all(
        x["settings"]["camera"] == "" and x["at_default"].get("camera") == ""
        for x in (one, part)), (one["settings"]["camera"], part["at_default"]))
    file = (await c._ep_backup(Request("POST", {
        "how": "bundle", "printers": [part]})))["backup"]
    p = st.backup_read(file)["printers"][0]
    for name, had in (("untouched", {"camera": "", "camera_none": False}),
                      ("another chosen since", {"camera": "other"}),
                      ("none chosen since", {"camera_none": True})):
        c._put(dict(c._now(), **had))
        view = (await c._ep_backup(Request("POST", {
            "how": "restore", "backup": one})))["view"]
        await c._ep_backup(Request("POST", {
            "how": "apply", "printer": p, "parts": ["general"]}))
        s = c.store.load()
        check(f"...restored, {name}: the printer's own again",
              (s["camera"], s["camera_none"], c.settings["camera"],
               view["camera"]) == ("", False, "case", "case"),
              (s["camera"], s["camera_none"], view["camera"]))


async def test_bridge_after_a_write():
    print("A camera bridge's Live Camera, after a write not from the page")
    tp.reset_world()
    d = tempfile.mkdtemp(prefix="bridge_", dir=tp.WORK)
    c = pn.PushNotifications(tp.Config(tp.Server(), dict(
        name="A", config_dir=d, data_dir=d)))
    await c._ep_config(Request("GET"))
    c._on_printer = False
    c.server.client = types.SimpleNamespace(live=None)
    c.printer.cameras = lambda: ["case"]
    s = c.store.load()
    s["live_camera"] = ""
    c.store.save(s)

    def now():
        return c.settings["live_camera"], c.settings["camera"]
    await c._reload("test")
    check("(read at the start: on)", now() == ("bridge", "case"), now())
    await c._ep_hooks(Request("POST", {"add": "Door"}))
    check("a webhook added: still on", now() == ("bridge", "case"), now())
    await c.take_universal({"rows": {}, "templates": {}})
    check("the System notifications saved: still on",
          now() == ("bridge", "case"), now())
    check("...and neither is stored as chosen", (
        c.store.load()["live_camera"], c.store.load()["camera"]) == ("", ""))
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                           "src", "pushraker", "component.py"),
              encoding="utf-8") as f:
        src = f.read()
    # (each place that sets them: with _in_use, or from what it gave)
    made = set(re.findall(r"self\.settings = (.{0,40})", src))
    odd = [m for m in made if "_in_use(" not in m]
    check("nothing else makes the settings in use", odd == ["live"],
          odd)


async def test_half_character():
    print("Half an emoji in a text, which no file can hold")
    from pushraker import settings as st
    tp.reset_world()
    d = tempfile.mkdtemp(prefix="half_", dir=tp.WORK)
    c = pn.PushNotifications(tp.Config(tp.Server(), dict(
        name="A", config_dir=d, data_dir=d)))
    await c._ep_config(Request("GET"))
    await c._ep_config(Request("POST", {"templates": {
        "complete": {"title": "Done \ud83d!"}}}))
    got = c.store.load()["templates"]["complete"]
    check("saved without it", got == {"title": "Done !"}, got)
    s = c.store.load()
    s["destinations"] = [dict(st.new_destination("ntfy", "n"),
                              secret="tk_new")]
    s["templates"]["complete"]["title"] = "Half \ud83d"

    def files():
        return {n: open(os.path.join(d, n), "rb").read()
                for n in sorted(os.listdir(d))
                if os.path.isfile(os.path.join(d, n))}
    was = files()
    try:
        c.store.save(s)
        said = ""
    except OSError as e:
        said = str(e)
    check("...one that gets as far as the files: neither is written",
          said and files() == was, (said, sorted(files())))


async def test_macro_bytes():
    print("printer.cfg's bytes, when the macros go in and out")
    from pushraker import macros
    odd = ("[printer]\nmax_accel: 5000  # 45\N{DEGREE SIGN}\n"
           "[include pushraker.cfg]\n").encode("latin-1") + \
        "# \u6253\u5370\r\n".encode("gbk") + b"kinematics: corexy\n"
    files = {"printer.cfg": odd}

    class Client:
        async def fetch_bytes(self, path):
            return files.get(path.rsplit("/", 1)[1])

        async def fetch_text(self, path):
            b = files.get(path.rsplit("/", 1)[1])
            return None if b is None else b.decode("utf-8", "replace")

        async def call(self, method, params=None):
            return {"objects": [], "status": {}}

        async def upload(self, root, name, data, path=""):
            files[name] = data

    class Earlier(Client):
        fetch_bytes = property()
    await macros.install(Client(), [])
    want = odd.replace(b"[include pushraker.cfg]",
                       macros.INCLUDE.encode())
    check("added: only the include's line differs, every other byte as "
          "it was", files["printer.cfg"] == want, files["printer.cfg"])
    files["printer.cfg"] = odd
    await macros.remove(Client(), [])
    check("...removed: the same", files["printer.cfg"] == want,
          files["printer.cfg"])
    import re
    for old in (macros.INCLUDE,) + macros.OLD_INCLUDE:
        files["printer.cfg"] = f"[a]\n{old}\n".encode()
        await macros.install(Client(), [])
        # As Klipper reads a section's name on Python 3.9 and older
        name = re.search(rb"(?m)^\[(include [^]]+)\]$",
                         files["printer.cfg"])
        check(f"{old}: an include every Klipper reads whole, once",
              name and name.group(1) == b"include pushraker.cf?"
              and files["printer.cfg"].count(b"include") == 1,
              files["printer.cfg"])
    await macros.install(Client(), [])
    good = files["printer.cfg"]
    files["printer.cfg"] = good.replace(macros.INCLUDE.encode(),
                                        b"[include pushraker.cf[g]]")
    got = await macros.status(Client(), [])
    check("the macros there, by the include Klipper skipped: said, for the "
          "page to offer Replace", got["current"] and got["old_include"], got)
    files["printer.cfg"] = good
    check("...not with the new one", not (await macros.status(
        Client(), []))["old_include"])
    files["printer.cfg"] = odd
    said = await refused(macros.install(Earlier(), []))
    check("...an earlier connector, which only reads text: refused, not "
          "written back damaged", said and files["printer.cfg"] == odd,
          said)


def test_history_keep():
    print("How many notifications are kept, saved whole")
    from pushraker import history as hm
    d = tempfile.mkdtemp(prefix="keep_", dir=tp.WORK)
    was = hm.KEEP, hm.MB, hm._keep_file, hm.INSTANCES
    hm.INSTANCES = type(hm.INSTANCES)()
    try:
        hm.load_keep(d)
        hm.set_keep_all(120, 9)
        h = hm.History(os.path.join(d, "history"))
        for n in range(100):
            os.makedirs(os.path.join(h.folder, "%013d-000" % (
                1700000000000 + n)))

        def full(*_a):
            raise OSError(28, "No space left on device")
        said = ""
        with patched(os, fsync=full):
            try:
                hm.set_keep_all(50)
            except OSError as e:
                said = str(e)
        path = os.path.join(d, "history_keep")
        with open(path) as f:
            text = f.read()
        check("a full disk: said, the number and the notifications as "
              "they were", "No space" in said and text == "120 9 0\n"
              and (hm.KEEP, hm.MB) == (120, 9) and len(h._ids()) == 100,
              (said, text, hm.KEEP, len(h._ids())))
        for odd in ("", "\0\0\0", "120 9x"):
            with open(path, "w") as f:
                f.write(odd)
            said = []
            with patched(hm.logging, warning=lambda m, *a: said.append(
                    m % a)):
                hm.load_keep(d)
            h.prune()
            check("...said in the log, with how many are kept now",
                  len(said) == 1 and "500 notifications" in said[0], said)
            check(f"{odd!r} in the file: nothing is deleted at a start",
                  len(h._ids()) == 100, (hm.KEEP, len(h._ids())))
        # Standalone, with no ceiling: more than a printer may keep
        cap, hm._cap = hm._cap, None
        try:
            hm.set_keep_all(2000, 900)
            for n in range(100, 700):
                os.makedirs(os.path.join(h.folder, "%013d-000" % (
                    1700000000000 + n)))
            open(path, "w").close()
            hm.load_keep(d)
            h.prune()
            check("...standalone, 700 kept there: none is deleted",
                  len(h._ids()) == 700, (hm.KEEP, len(h._ids())))
        finally:
            hm._cap = cap
        os.remove(path)
        check("no file: the default", hm.load_keep(d) == hm.KEEP_DEFAULT)
        # One still being sent while as many newer ones as Keep finish
        h = hm.History(os.path.join(d, "sending"), 2)
        hm.KEEP, hm.MB = 2, 9
        pic = os.path.join(d, "a.jpg")
        with open(pic, "wb") as f:
            f.write(b"\xff\xd8photo")
        slow = h.start("complete", "complete", "x", "slow", "", [])
        slow.picture(pic)
        for n in range(3):
            h.finish(h.start("started", "started", "x", str(n), "", []))
        check("one waiting to be sent keeps its picture, however many "
              "newer ones finish", os.listdir(slow.folder) == ["pic-0.jpg"]
              and len(h._ids()) == 3, h._ids())
        h.finish(slow)
        check("...and once sent it is one of the oldest, as any other",
              slow.id not in h._ids() and len(h._ids()) == 2, h._ids())
    finally:
        hm.KEEP, hm.MB, hm._keep_file, hm.INSTANCES = was


async def test_clock_set_back():
    print("The clock set back: history and 'at most one every N minutes'")
    from pushraker import history as hm
    tp.reset_world()
    d = tempfile.mkdtemp(dir=tp.WORK)
    real = time.time

    def add(h, title):
        e = h.start("complete", "complete", "Print complete", title, "b", [])
        h.finish(e)
        return e.id, os.path.isdir(e.folder)
    h = hm.History(d, 3)
    ids = [add(h, str(i))[0] for i in range(3)]
    month = 30 * 86400
    with patched(time, time=lambda: real() - month):
        t0 = time.monotonic()
        # (a million tries for each quarter of an hour, on Moonraker's
        # event loop: with a timer, as it would never have ended)
        done = threading.Event()
        late = []

        def go():
            late.append(add(h, "running"))
            done.set()
        threading.Thread(target=go, daemon=True).start()
        while not done.is_set() and time.monotonic() - t0 < 5:
            await asyncio.sleep(.01)
        check("set back while running: the next entry at once",
              done.is_set() and late[0][1] and late[0][0] > ids[-1], late)
        if not done.is_set():
            os._exit(1)         # (that thread never stops)
        got = add(hm.History(d, 3), "after a restart")
    check("started with an old date: a new entry is kept, as the newest",
          got[1] and got[0] == max(os.listdir(d)), got)

    log = []
    _s, c = tp.make({}, {"error": [("ntfy", tp.FakeService(log, "ntfy"),
                                    False)]})
    real_tpl = c._template
    c._template = lambda k: dict(real_tpl(k), limit=5)
    await c._send("error", "one", "x")
    c._last_sent["error"] -= 301       # 5 minutes and a second later
    with patched(time, time=lambda: real() - month):
        await c._send("error", "two", "x")
        await parts.pause(.3)
    check("a notification limited to one every 5 minutes: sent again "
          "after them, though the clock was set back",
          len([e for e in log if e["ok"]]) == 2, [e["title"] for e in log])


async def test_uptime_clock():
    print("Standalone's clock set: not a printer switched off and on")
    from harnesses.moonraker import client as mc, shim as ms
    d = tempfile.mkdtemp(dir=tp.WORK)
    s = ms.Shim("p", mc.MoonrakerClient("http://127.0.0.1:1"), d)
    up = [5000.]

    async def call(method, *_a, **_k):
        return {"system_uptime": up[0]}
    s.client.call = call
    first = await s._read_uptime()
    real = time.time
    with patched(time, time=lambda: real() + 3600):
        moved = await s._read_uptime()
    up[0] = 20.
    booted = await s._read_uptime()
    check("the clock moved an hour: the same start; up for 20 s: a new one",
          (first, moved, booted) == (False, False, True),
          (first, moved, booted))
    s.forget()


async def main():
    for t in [v for k, v in globals().items() if k.startswith("test_")
              and callable(v)]:
        try:
            r = t()
            if asyncio.iscoroutine(r):
                await asyncio.wait_for(r, 60)
        except BaseException as e:
            if os.environ.get("TRACE"):
                import traceback
                traceback.print_exc()
            check(t.__name__, False, repr(e))
    shutil.rmtree(tp.WORK, ignore_errors=True)


if __name__ == "__main__":
    asyncio.run(main())
    print(f"\n{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
