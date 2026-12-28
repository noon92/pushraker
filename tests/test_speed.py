#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Work pushraker doesn't do twice: what is on the printer's small
computer costs it as little as it can.

  python3 tests/test_speed.py
"""

import asyncio
import gzip
import os
import shutil
import stat
import sys
import tempfile
import tracemalloc
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
from pushraker import engine, history, settings as st  # noqa: E402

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


def test_template_kept():
    print("A template is read once")
    when = "{% if printer.extruder.temperature > 200 %}1{% endif %}"
    made = []
    real = engine.ENV.from_string

    def from_string(*a, **k):
        made.append(a)
        return real(*a, **k)
    engine.ENV.from_string = from_string
    try:
        out = [engine.render(when, {"printer": {"extruder": {
            "temperature": t}}}) for t in (150, 250, 150, 250)]
        check("a condition looked at four times: read once",
              len(made) == 1, len(made))
        check("...each look by the values of its moment",
              out == ["", "1", "", "1"], out)
        made.clear()
        for _ in range(2):
            try:
                engine.render("{% if %}", {})
                check("a text with a mistake: refused", False)
            except engine.TemplateError:
                pass
        check("...and read again each time", len(made) == 2, len(made))
        made.clear()
        for n in range(200):
            engine.render("{{ %d }}" % n, {})
        kept = engine.compile_template.cache_info()
        check("no more than 64 kept", kept.currsize <= 64 == kept.maxsize,
              kept)
    finally:
        engine.ENV.from_string = real


def forced(run):
    """The files forced to the disk while run() runs, by name."""
    names = []
    real = os.fsync

    def fsync(fd):
        names.append(os.path.basename(os.readlink(f"/proc/self/fd/{fd}"))
                     if os.path.isdir("/proc/self/fd") else "?")
        real(fd)
    os.fsync = fsync
    try:
        run()
    finally:
        os.fsync = real
    return [n[:-len(".tmp")] if n.endswith(".tmp") else n for n in names]


def test_unchanged_files():
    print("A save writes only the files that change")
    tmp = tempfile.mkdtemp()
    try:
        shared = st.DestinationStore(tmp)
        stores = []
        for name in ("a", "b"):
            os.makedirs(os.path.join(tmp, name))
            stores.append(st.Store(os.path.join(tmp, name),
                                   os.path.join(tmp, name), name, shared))
        a, b = stores
        s = a.load()
        s.update(enabled=True, destinations=[dict(
            st.new_destination("ntfy", "d1"), name="Phone", enabled=True,
            server="https://ntfy.example.com", auth="token", secret="tk_1",
            secret_for="ntfy|ntfy.example.com")])
        a.save(s)
        b.save(dict(b.load(), enabled=True))
        b.load()
        files = [shared.settings_path, shared.secrets_path,
                 a.settings_path]
        for f in files:
            os.utime(f, ns=(10 ** 18, 10 ** 18))
        b.load()
        check("(the other printer has read everything)", not b.changed())
        s = a.load()
        wrote = forced(lambda: a.save(s))
        check("the same again: no file written", wrote == [] and all(
            os.stat(f).st_mtime_ns == 10 ** 18 for f in files), wrote)
        s["driver_temp"] = 99
        wrote = forced(lambda: a.save(s))
        check("one setting of the printer's own: its file alone",
              wrote == [st.CONF_NAME], wrote)
        check("...the destinations' files as they were", all(
            os.stat(f).st_mtime_ns == 10 ** 18 for f in files[:2]))
        check("...and the other printer has nothing to read again",
              not b.changed())
        check("...what was saved is in the file",
              a.load()["driver_temp"] == 99)
        s = a.load()
        s["destinations"][0]["name"] = "Tablet"
        wrote = forced(lambda: a.save(s))
        check("a destination renamed: its file written, the secrets not",
              wrote == ["destinations.conf"], wrote)
        check("...and the other printer reads it", b.changed()
              and b.load()["destinations"][0]["name"] == "Tablet")
        if os.name == "posix":
            os.chmod(shared.secrets_path, 0o644)
            a.save(a.load())
            mode = stat.S_IMODE(os.stat(shared.secrets_path).st_mode)
            check("a secrets file others can read: written again, private",
                  mode == 0o600, oct(mode))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_history_sizes():
    print("Notification history: a written entry is measured once")
    tmp = tempfile.mkdtemp()
    real, was_mb = history._size, history.MB
    measured = []

    def size(path):
        measured.append(os.path.basename(path))
        return real(path)
    history._size = size
    try:
        h = history.History(os.path.join(tmp, "h"), 50)
        pic = os.path.join(tmp, "p.jpg")
        with open(pic, "wb") as f:
            f.write(b"x" * 300000)

        def one():
            e = h.start("complete", "complete", "P", "t", "b", [])
            e.picture(pic)
            h.finish(e)
            return e.id
        ids = [one() for _ in range(5)]
        measured.clear()
        waiting = h.start("complete", "complete", "P", "t", "b", [])
        waiting.picture(pic)
        last = one()
        check("one more notification: only it is measured",
              measured == [last], measured)
        measured.clear()
        h.prune()
        check("...nothing at the next look", measured == [], measured)
        h.finish(waiting)
        check("one that was still being sent: measured when written",
              measured == [waiting.id], measured)
        history.MB = 1
        h.prune()
        left = h._ids()
        check("past the size limit: the oldest go, as before",
              left == sorted([waiting.id, last, ids[-1]], reverse=True),
              (left, ids))
        check("...and are forgotten", set(h._sizes) == set(left), h._sizes)
    finally:
        history._size, history.MB = real, was_mb
        shutil.rmtree(tmp, ignore_errors=True)


def test_services_kept():
    print("Applying the settings: an address as before keeps its service")
    sys.path.insert(0, HERE)
    import test_pushraker as tp
    pn = tp.pn
    tp.reset_world()
    d = tempfile.mkdtemp(prefix="speed_", dir=tp.WORK)
    c = pn.PushNotifications(tp.Config(tp.Server(), dict(
        name="U1", config_dir=d, data_dir=d)))
    one, two = "json://127.0.0.1/one", "json://127.0.0.1/two"

    def aps(rid):
        return [x.ap for x in c.rows[rid][1]]
    opts = {"name": "U1", "started": f"none, {one}\nnone, {one}",
            "complete": f"snapshot, {one}", "paused": f"none, {two}"}
    c._apply_options(opts)
    before = {r: aps(r) for r in ("started", "complete", "paused")}
    every = before["started"] + before["complete"] + before["paused"]
    check("each line of each notification has a service of its own",
          len({id(a) for a in every}) == 4, every)
    made = []
    real = pn.apprise.Apprise

    def counted(*a, **k):
        made.append(1)
        return real(*a, **k)
    with mock.patch.object(pn.apprise, "Apprise", counted):
        c._apply_options(dict(opts, name="Other"))
        check("applied again, addresses as they were: none made",
              not made and c.name == "Other"
              and all(x is y for r in before
                      for x, y in zip(sorted(aps(r), key=id),
                                      sorted(before[r], key=id))), made)
        c._apply_options(dict(opts, paused=f"none, {one}",
                              complete=f"none, {one}"))
        check("an address changed: its service made anew, never another "
              "notification's", len(made) == 1
              and aps("paused")[0] not in every
              and aps("complete") == before["complete"]
              and c.rows["complete"][0] == "none", made)
        kept = c.rows
        store, c.store = c.store, None
        try:
            c._apply_options(dict(opts, paused="none, nothing"))
            check("in moonraker.conf, an address that can't be read: "
                  "refused", False)
        except ValueError:
            pass
        c.store = store or object()
        check("...and everything stays as it was", c.rows is kept)
        c._apply_options(dict(opts, paused="none, nothing"))
        check("in pushraker.conf: only that one is left out",
              "paused" not in c.rows and "complete" in c.rows, c.rows)
        c.store = store
        made.clear()
        c._apply_options(dict(opts))
        check("...the next one applied still finds its services",
              len(made) == 1 and len(c._row_services) == 3, made)
        c._apply_options({"name": "U1", "started": f"none, {one}"})
        check("addresses no longer used are let go",
              list(c._row_services) == [("started", one)]
              and len(c._row_services[("started", one)]) == 1, c._row_services)
    twice = []
    srv = list(aps("started")[0])[0]
    check("answers are still limited once (not once more at each save)",
          getattr(srv.send, "__wrapped__", None) is not None and getattr(
              srv.send.__wrapped__, "__wrapped__", None) is None, twice)


async def test_page_packed():
    print("Standalone: the settings page is sent packed")
    sys.path.insert(0, HERE)
    import test_standalone as ts
    from pushraker.standalone import host as hostmod
    from pushraker import extensions as exmod
    fake = ts.FakeMoonraker()
    moon = ts.TestServer(fake.app())
    await moon.start_server()
    with tempfile.TemporaryDirectory() as data:
        exmod.REGISTRY.install_dir = None
        host = hostmod.Host(data)
        client = ts.TestClient(ts.TestServer(host.app()))
        await client.start_server()
        try:
            _st, j = await ts.add_printer(
                client, address=f"127.0.0.1:{moon.port}", name="Alpha")
            pid = j["result"]["id"]
            own = await host.printers[pid].component._ep_page(
                hostmod.Request("GET", {}))
            comp, asked = host.printers[pid].component, []
            methods = comp._time_methods
            with mock.patch.object(comp, "_time_methods", lambda: (
                    asked.append(1), methods())[1]):
                tree = await comp._ep_objects(
                    hostmod.Request("GET", {"key": "complete"}))
            check("the editor's list of values: the ways of working out the "
                  "time left are read a few times, not for each value",
                  len(tree["categories"]) > 3 and 0 < len(asked) < 12,
                  len(asked))
            print("Klipper's configuration, read by a condition")
            real, asked, text = comp._query, [], "{{ printer.configfile." \
                "settings.printer.max_accel }} {{ printer.extruder.target }}"
            answer = {"configfile": {"settings": {"printer": {
                "max_accel": 5000}}}, "extruder": {"target": 210}}

            async def query(objects):
                if "extruder" not in objects:
                    return await real(objects)
                asked.append(set(objects))
                return {o: v for o, v in answer.items() if o in objects}
            with mock.patch.object(comp, "_query", query):
                async def said():
                    return await comp._render(
                        text, await comp._template_context([text]))
                first, second = await said(), await said()
                check("asked of the printer once, and still read",
                      first == second == "5000 210" and [
                          "configfile" in a for a in asked] == [True, False],
                      (first, second, asked))
                answer["configfile"]["settings"] = {
                    "printer": {"max_accel": 9000}}
                await comp._on_klippy_ready()
                asked.clear()
                third = await said()
                check("...and again after Klipper restarted", third ==
                      "9000 210" and "configfile" in asked[0], (third, asked))
            got = {}
            for how in ("identity", "gzip"):
                r = await client.get(f"/p/{pid}/", auto_decompress=False,
                                     headers={"Accept-Encoding": how})
                got[how] = (r.headers.get("Content-Encoding"),
                            r.headers.get("Vary"), await r.read(),
                            r.headers.get("Content-Type"))
            plain, packed = got["identity"], got["gzip"]
            check("a browser that takes gzip gets it", packed[0] == "gzip"
                  and packed[1] == "Accept-Encoding", packed[:2])
            check("...under a third of the size",
                  len(packed[2]) * 3 < len(plain[2]),
                  (len(packed[2]), len(plain[2])))
            check("...and the same page",
                  gzip.decompress(packed[2]) == plain[2])
            check("one that doesn't gets it plain", plain[0] is None
                  and plain[3] == packed[3] == "text/html; charset=utf-8",
                  plain[:2] + plain[3:])
            text = plain[2].decode("utf-8")
            head, end = own.index("</head>"), own.rindex("</body>")
            mark = '<div class="tb-main nt-body">'
            at = own.index(mark) + len(mark)
            check("the printer's page with Pushraker's parts in their "
                  "places", isinstance(own, str)
                  and text.startswith(own[:head] + "<script>window."
                                      "PUSHRAKER_BASE=")
                  and text.endswith(hostmod._HOME_SCRIPT + own[end:])
                  and own[head:at] in text
                  and own[at:end] in text
                  and text.index(own[head:at]) < text.index(own[at:end]),
                  len(text))
        finally:
            await client.close()
    await moon.close()


async def test_page_on_printer():
    print("A printer: the settings page costs little memory")
    from pushraker import component, door, extensions, i18n

    class Printer:
        _on_printer, server = True, None

        def _unknown_name(self, *_a, **_k):
            return ""

    class Asked:
        def __init__(self, args):
            self.args = args

        def get_args(self):
            return self.args
    path = os.path.join(os.path.dirname(component.__file__), "web",
                        "index.html")
    with open(path, encoding="utf-8") as f:
        text = extensions.docs_links(f.read())
    for args, code in (({}, "en"), ({"klingon": ""}, "tlh")):
        want = door.in_page(i18n.localize(text, code)).encode("utf-8")
        component._PAGES.clear()
        tracemalloc.start()
        try:
            got = await component.PushNotifications._ep_page(
                Printer(), Asked(args))
            peak = tracemalloc.get_traced_memory()[1] / len(want)
        finally:
            tracemalloc.stop()
        check(f"the page in {code}: bytes, the same as made from its text",
              got == want, (type(got), len(got), len(want)))
        check("...made with a few times its size in memory, not fifteen",
              peak < 6, round(peak, 1))


async def test_start_hands_back():
    print("A printer: what starting took is handed back")
    from pushraker import component, resources
    ran = []

    class Client:
        def start(self):
            pass

    class Server:
        host, client = object(), Client()

    class Printer:
        _on_printer, server, _guard, _obico = True, Server(), None, None

        def __getattr__(self, _name):
            return lambda *_a, **_k: None

        def _spawn(self, coro):
            if getattr(coro, "__qualname__", "") == "run":
                ran.append(asyncio.ensure_future(coro))
    took = []
    with mock.patch.object(resources, "trim",
                           lambda *a: took.append(a)), \
            mock.patch.object(component.debuglog, "start_memory_log",
                              lambda *_a: None), \
            mock.patch.object(component.obicomod.LINK, "attach",
                              lambda *_a: None):
        await component.PushNotifications.component_init(Printer())
        for t in ran:
            await t
    check("Moonraker keeps nothing of what compiling Pushraker took; "
          "nothing stops the rest meanwhile", took == [(False,)], took)


async def test_download_paced():
    print("A download is held up while its reader is behind")
    import importlib.util
    from aiohttp import web
    from aiohttp.test_utils import TestServer
    # (under a name of its own: test_pushraker has a stand-in "moonraker")
    folder = os.path.join(HERE, "..", "harnesses", "moonraker")
    spec = importlib.util.spec_from_file_location(
        "speed_moonraker", os.path.join(folder, "__init__.py"),
        submodule_search_locations=[folder])
    sys.modules["speed_moonraker"] = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sys.modules["speed_moonraker"])
    from speed_moonraker import client as cl
    from speed_moonraker import tornado_http as th
    data = os.urandom(1 << 20) * 24
    sent = [0]

    async def big(request):
        r = web.StreamResponse()
        r.content_length = len(data)
        await r.prepare(request)
        try:
            for i in range(0, len(data), 1 << 16):
                await r.write(data[i:i + (1 << 16)])
                sent[0] = i + (1 << 16)
        except (ConnectionError, asyncio.CancelledError):
            pass
        return r
    app = web.Application()
    app.router.add_get("/server/files/gcodes/big.gcode", big)
    app.router.add_get("/small.cfg", lambda r: web.Response(
        body=data[:5000]))
    srv = TestServer(app)
    await srv.start_server()
    url = f"http://127.0.0.1:{srv.port}"
    session = th.ClientSession()
    try:
        most, got = 0, []
        async with session.get(url + "/server/files/gcodes/big.gcode") as r:
            n = 0
            async for chunk in r.content.iter_chunked(65536):
                got.append(chunk)
                n += 1
                if n % 8 == 0:
                    await asyncio.sleep(0.02)   # (a slow card)
                most = max(most, r._q.qsize())
        check("a slow reader: at most %d pieces wait for it" % th.AHEAD,
              most <= th.AHEAD, most)
        check("...and every byte arrives, in order", b"".join(got) == data)
        del got
        sent[0] = 0
        async with session.get(url + "/server/files/gcodes/big.gcode") as r:
            await asyncio.sleep(0.5)
            held, task = sent[0], r._task
            check("nobody reading: the sender is held up, not read into "
                  "memory", r._q.qsize() <= th.AHEAD and held < len(data) / 2,
                  (r._q.qsize(), held))
        await asyncio.sleep(0.3)
        check("left before its end: the transfer ends", task.done())
        with tempfile.TemporaryDirectory() as d:
            c = cl.MoonrakerClient(url, session=session)
            dest = os.path.join(d, "big.gcode")
            on_loop = []
            real_open = cl.open if hasattr(cl, "open") else open
            main = __import__("threading").main_thread()

            class Watched:
                def __init__(self, f):
                    self.f = f

                def __enter__(self):
                    return self

                def __exit__(self, *a):
                    self.f.close()

                def writelines(self, lines):
                    on_loop.append(
                        __import__("threading").current_thread() is main)
                    self.f.writelines(lines)

                def write(self, b):
                    on_loop.append(
                        __import__("threading").current_thread() is main)
                    return self.f.write(b)
            cl.open = lambda p, m="r", *a, **k: Watched(
                real_open(p, m, *a, **k)) if "w" in m \
                else real_open(p, m, *a, **k)
            try:
                ok = await c.download("/server/files/gcodes/big.gcode", dest,
                                      1 << 26)
            finally:
                del cl.open
            with open(dest, "rb") as f:
                same = f.read() == data
            check("a download: whole and the same", ok and same)
            check("...written off the event loop, half a megabyte at a "
                  "time", on_loop and not any(on_loop)
                  and len(on_loop) <= len(data) // (512 * 1024) + 1,
                  (len(on_loop), sum(on_loop)))
            on_loop.clear()
            cl.open = lambda p, m="r", *a, **k: Watched(
                real_open(p, m, *a, **k)) if "w" in m \
                else real_open(p, m, *a, **k)
            try:
                ok = await c.download("/small.cfg", dest + ".cfg", 1 << 20)
            finally:
                del cl.open
            with open(dest + ".cfg", "rb") as f:
                same = f.read() == data[:5000]
            os.remove(dest + ".cfg")
            check("a small file: whole, and with no wait for a thread",
                  ok and same and on_loop == [True], on_loop)
            check("one over its limit is still refused, nothing kept",
                  not await c.download("/server/files/gcodes/big.gcode",
                                       dest + "2", 1 << 20)
                  and os.listdir(d) == ["big.gcode"], os.listdir(d))
    finally:
        await session.close()
        await srv.close()


if __name__ == "__main__":
    test_services_kept()
    test_template_kept()
    test_unchanged_files()
    test_history_sizes()
    asyncio.run(test_page_packed())
    asyncio.run(test_page_on_printer())
    asyncio.run(test_start_hands_back())
    asyncio.run(test_download_paced())
    print(f"\n{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
