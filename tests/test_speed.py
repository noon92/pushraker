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
        try:
            c._apply_options(dict(opts, paused="none, nothing"))
            check("an address that can't be read: refused", False)
        except ValueError:
            pass
        check("...and everything stays as it was", c.rows is kept)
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


if __name__ == "__main__":
    test_services_kept()
    test_template_kept()
    test_unchanged_files()
    test_history_sizes()
    asyncio.run(test_page_packed())
    print(f"\n{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
