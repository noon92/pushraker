#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Set preview conditions, and Test, in the notification editor
(conditions.py): the values found in every stock text and example, the
preview with some of them set, that nothing else changes by it, and that
Test sends what the preview shows (to a stand-in ntfy server).

  python3 tests/test_conditions.py [list]     # list: print every value
"""

import asyncio
import copy
import http.server
import json
import os
import re
import sys
import threading
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
LIST = "list" in sys.argv[1:]
sys.argv = sys.argv[:1]
sys.path.insert(0, HERE)
import parts  # noqa: E402
import test_pushraker as T  # noqa: E402  (sets up the stand-in Moonraker)

pn, st = T.pn, T.pn.cfgmod
from pushraker import conditions as cd, defaults, examples  # noqa: E402

_passes = _failures = 0
CAVITY = "temperature_sensor cavity"
OWN = ("title", "contents")


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {detail}")


class Ntfy(http.server.BaseHTTPRequestHandler):
    """Keeps what is published; answers `status`."""
    got, status = [], 200

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        Ntfy.got.append((self.path, dict(self.headers), body))
        self.send_response(Ntfy.status)
        self.end_headers()
        self.wfile.write(b'{"id": "1"}')
    do_PUT = do_POST

    def log_message(self, *_a):
        pass


SERVER = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Ntfy)
threading.Thread(target=SERVER.serve_forever, daemon=True).start()
ADDRESS = f"http://127.0.0.1:{SERVER.server_address[1]}"


def message(entry):
    """(title, text, topic, priority) of a published notification."""
    path, headers, body = entry
    try:
        d = json.loads(body)
        return (d.get("title"), d.get("message"), d.get("topic"),
                d.get("priority") or headers.get("X-Priority"))
    except ValueError:
        from urllib.parse import parse_qs, urlsplit
        q = {k: v[0] for k, v in parse_qs(urlsplit(path).query).items()}
        low = {k.lower(): v for k, v in headers.items()}
        return (q.get("title", low.get("title")),
                q.get("message", low.get("message"))
                or body.decode("utf-8", "replace"),
                urlsplit(path).path.strip("/"),
                q.get("priority", low.get("priority")))


async def component(printing=False, **more):
    T.reset_world()
    server = T.Server()
    T.STATE["heater_bed"] = {"temperature": 54.7, "target": 60.}
    T.STATE[CAVITY] = {"temperature": 31.2}
    c = pn.PushNotifications(T.Config(server, dict(name="U1")))
    T.STATE["print_stats"] = T.ps("printing" if printing else "standby")
    await server.handlers["server:klippy_ready"]()
    await parts.pause(.2)
    # (one a second at most to ntfy: not what is tested)
    data = dict({
        "enabled": True, "name": "U1", "timezone": "UTC",
        "destinations": [{"id": "d1", "type": "ntfy", "name": "Phone",
                          "enabled": True, "server": ADDRESS,
                          "topic": "u1"}],
        "dest_channels": {"d1": "u1"},
        "rows": {r: {"enabled": True, "to": ["d1"]}
                 for r in ("complete", "started", "paused", "error")}},
        **more)
    await call(server, "config", **data)
    del Ntfy.got[:]
    return server, c, data


async def call(server, endpoint, **args):
    try:
        return await server.endpoints[f"/server/pushraker/{endpoint}"](
            T.WebRequest("POST", args))
    except Exception as e:
        return {"error": str(e), "status": getattr(e, "status_code", 500)}


async def preview(server, key, title, contents, when="", **given):
    return await call(server, "preview", key=key, title=title,
                      contents=contents, when=when, values=True,
                      conditions=given.pop("given", {}))


def found(*texts):
    return [cd.text_of(f.path) for f in cd.values(texts)]


def test_reading():
    print("Which values a template uses")
    for text, want in (
            ("{{ job.layer }}", ["job.layer"]),
            ("{% set f = job.filaments %}{% for x in f %}{{ x.grams }}"
             "{% endfor %}", ["job.filaments[].grams"]),
            ("{{ job.filaments.materials|join(', ') }}"
             "{{ job.filaments[0].material }}",
             ["job.filaments[].material"]),
            ("{{ job.filaments|selectattr('material', 'equalto', 'PLA')"
             "|map(attribute='name')|join }}",
             ["job.filaments[].material", "job.filaments[].name"]),
            ("{% if event.time.weekday_number > 5 and event.time.hour < 8 %}"
             "x{% endif %}", ["event.time"]),
            ('{{ printer["temperature_sensor chamber"].temperature }}',
             ['printer["temperature_sensor chamber"].temperature']),
            ("{% macro m(f) %}{{ f.text }}{% endmacro %}"
             "{{ m(event.fault) }}", ["event.fault.text"]),
            ("{% set ns = namespace(n=job.layer) %}{{ ns.n }}",
             ["job.layer"]),
            ("{{ event.object.get('name') }}{{ job.file.upper() }}",
             ["event.object.name", "job.file"]),
            ("{% set k = 'layer' %}{{ job[k] }}{{ job.file }}",
             ["job.file"]),
            ("{% set job = 5 %}{{ event.card }}{{ loop.index }}", []),
            ("{# {{ job.layer }} #}{{ 'job.layer' }}", []),
            ("{{ job.layer ", [])):
        got = found(text)
        check(text[:58], [g for g in got if g != "job.layer" or
                          "job.layer" in want] == want
              and set(got) == set(want), got)
    check("the printer's name, addresses and Pushraker's settings aren't "
          "listed", found("{{ machine.name }}{{ machine.links.web_ui }}"
                          "{{ event.url }}{{ pushraker.push.enabled }}"
                          "{{ pushraker.complete.priority }}"
                          "{{ machine.connected }}{{ pushraker.complete.count"
                          " }}") == ["machine.connected",
                                     "pushraker.complete.count"])
    # A template made to be long to read
    deep = "{{ " + "(" * 60 + "job.layer" + ")" * 60 + " }}"
    t0 = time.monotonic()
    found(deep, "{% for a in job.filaments %}" * 40 + "{{ a.name }}"
          + "{% endfor %}" * 40, "{{ job.layer }}" * 6000)
    check("a very long one is read in time", time.monotonic() - t0 < 5)
    many = "".join("{{ printer.o%d.x }}" % i for i in range(200))
    check("at most so many are listed", len(cd.rows(
        cd.values([many]), {"printer": {}})) == cd.MOST)


async def test_every_text():
    print("Every stock text and example")
    server, c, _ = await component()
    texts = [(k, k, *defaults.default(k), "") for k in st.TEMPLATE]
    for e in examples.examples(CAVITY, True):
        s = e["set"]
        ev = s.get("evaluate", "poll")
        texts.append(("example " + e["id"], "custom_x" + (
            "" if ev == "poll" else "@" + ev), s["title"], s["contents"],
            s["when"]))
    bad, silent, unlike = [], [], []
    for name, key, title, contents, when in texts:
        r = await preview(server, key, title, contents, when)
        if LIST:
            print(f"-- {name}")
            for v in r["values"]:
                print(f"     {v['id']}: {v['name']} ({v['kind']}"
                      f"{', several' if v['many'] else ''}) = {v['actual']}"
                      f" {v.get('unit', '')}")
        # Every value named in the text is one of the list (or part of one)
        # (told by the plain chains, which engine.py finds its own way)
        ids = [v["id"] for v in r["values"]]
        for root, path in pn.jj.chains(title + contents + (
                st.when_template(when) if when else "")):
            if path and not cd._same_every_time((root,) + tuple(path)):
                stem = cd.text_of((root,) + tuple(path[:1]))
                if not any(i.startswith(stem) for i in ids):
                    silent.append((name, root, path))
        if r["error"] or r.get("changed"):
            bad.append((name, r["error"]))
        # Each value typed back in as it stands changes nothing
        same = {v["id"]: v["actual"] for v in r["values"]
                if v["actual"] and v["kind"] not in ("clock",)}
        again = await preview(server, key, title, contents, when,
                              given=same)
        wrong = [(v["id"], v["error"]) for v in again["values"]
                 if v.get("error")]
        # (a time is in whole minutes in its box)
        if wrong or [again[k] for k in OWN[:1]] != [r["title"]] or \
                re.sub(r"\d\d:\d\d", "", again["text"]) != \
                re.sub(r"\d\d:\d\d", "", r["text"]):
            unlike.append((name, wrong, r["text"], again["text"]))
    check(f"all {len(texts)} are read, no mistakes", not bad, bad)
    check("nothing that a text names is missing from its list", not silent,
          silent)
    check("each value put back as it stands: the same notification",
          not unlike, unlike)


async def test_set():
    print("The preview with values set")
    server, c, _ = await component()

    async def text(contents, given, key="complete", when=""):
        r = await preview(server, key, "T", contents, when, given=given)
        wrong = {v["id"]: v["error"] for v in r["values"] if "error" in v}
        return r["error"] or wrong or r["text"]
    for what, contents, given, want in (
        ("a number", "{{ job.layer + 1 }}", {"job.layer": "5"}, "6"),
        ("materials, wherever they're read",
         "{{ job.filaments.materials }}/{{ job.filaments.count }}/"
         "{% for f in job.filaments %}{{ f.material }};{% endfor %}/"
         "{{ job.filament2.material }}",
         {"job.filaments[].material": "ASA, ABS"},
         "ASA, ABS/2/ASA;ABS;/ABS"),
        ("materials in a loop, the first and a numbered one",
         "{% for m in job.filaments.materials %}{{ m }};{% endfor %}"
         "{{ job.filaments.materials|first }}/"
         "{{ job.filaments.materials[0] }}",
         {"job.filaments[].material": "ASA, ABS"}, "ASA;ABS;ASA/ASA"),
        ("a plain number of seconds as a duration",
         "{{ 5160|duration }} {{ 5160|duration('H:MM') }}", {},
         "1h 26m 1:26"),
        ("more items than there were", "{% for f in event.filaments %}"
         "{{ f.label }}|{% endfor %}",
         {"event.filaments[].label": 'A, "B, C", D'}, "A|B, C|D|"),
        ("two fields of a list", "{% for d in event.drivers %}{{ d.name }}="
         "{{ d.temperature }} {% endfor %}",
         {"event.drivers[].name": "Z", "event.drivers[].temperature": "99"},
         "Z=99 "),
        ("a list in a list", "{% for i in event.issues %}{% for b in "
         "i.backups %}{{ b.label }};{% endfor %}{% endfor %}",
         {"event.issues[].backups[].label": "x, y"}, "x;y;"),
        ("a printer's object", "{{ printer.heater_bed.temperature }} "
         f'{{{{ printer["{CAVITY}"].temperature }}}}',
         {"printer.heater_bed.temperature": "12,5",
          f'printer["{CAVITY}"].temperature': "80"}, "12.5 80"),
        ("one it doesn't have", "{{ printer.nothing.value }}",
         {"printer.nothing.value": "7"}, "7"),
        ("the date and time", "{{ event.time.weekday }} {{ event.time.hour }}"
         " {{ event.time }}", {"event.time": "2027-01-02T03:04"},
         "Saturday 3 03:04"),
        ("something that isn't there", "{% if event.object %}"
         "{{ event.object.name }} {{ event.object.count }}{% else %}-"
         "{% endif %}", {"event.object.name": "Lid"}, "Lid 40"),
        ("something taken away", "{% if job.queue.remaining %}q{% else %}-"
         "{% endif %}", {"job.queue.remaining": "0"}, "-"),
        ("yes or no", "{{ job.objects.by_object }}",
         {"job.objects.by_object": "no"}, "no"),
        ("a template's text is text", "{{ job.file }}",
         {"job.file": "{{ 7 * 7 }}{% raw %}"}, "{{ 7 * 7 }}{% raw %}"),
    ):
        key = "driver_hot" if "drivers" in contents else \
            "filament_short" if "issues" in contents else "complete"
        got = await text(contents, given, key)
        check(what, got == want, got)
    got = await text("{{ event.time.date }} {{ job.time.eta }} "
                     "{{ job.time.remaining }}",
                     {"event.time": "2027-01-02T23:30",
                      "job.time.remaining": "1h"})
    # (the ETA allows for what is left of the printer's preparation)
    check("the ETA follows from both", got.startswith("2027-01-02 ")
          and "+1d 00:" in got, got)
    # The printer in the sample paused, its fault gone
    got = await text("{% if event.fault %}F{% else %}-{% endif %}"
                     "{{ event.fault.text }}", {"event.fault.text": ""},
                     "error")
    check("a fault without its text is no fault", got == "-n/a", got)
    print("When")
    when = 'job.state == "paused" and printer.heater_bed.temperature > 60'
    r = await preview(server, "custom_x", "T", "x", when)
    check("false as it is", r["when_now"] is False, r)
    given = {"job.state": "paused", "printer.heater_bed.temperature": "61"}
    r = await preview(server, "custom_x", "T", "x", when, given=given)
    check("true with the values set", r["when_now"] is True, r)
    r = await preview(server, "custom_x", "T", "x",
                      "(" + when + ") for 3 minutes", given=given)
    check("...for 3 minutes: counts as passed", r["when_now"] is True
          and r["holds"][0]["done"], r)
    r = await preview(server, "custom_x", "T", "x",
                      "(" + when + ") for 3 minutes")
    check("...not without them", r["when_now"] is False
          and not r["holds"][0]["done"], r)
    r = await preview(server, "complete", '{% set image = "camera" %}T', "x")
    check("the picture the template chooses is the preview's",
          r["image"] == "camera", r)
    # Pushraker's own clock isn't touched
    r = await preview(server, "complete", "T", "{{ event.time.year }}")
    check("the next preview goes by the clock", r["text"] ==
          time.strftime("%Y", time.gmtime()), r["text"])


async def test_mqtt_test():
    """Test, in the editor, to a destination that gets data: the preview's
    values, not an idle printer's."""
    print("Test, to MQTT")
    import mqtt_broker
    b = mqtt_broker.Broker(user="")
    server, c, data = await component()
    dest = st.new_destination("mqtt", "m1")
    dest.update(name="Broker", service_server=b.address,
                service_channel="u1")
    data = json.loads(json.dumps(data))
    data["destinations"] = [dest]
    data["rows"]["paused"]["to"] = ["m1"]
    data["rows"]["complete"]["to"] = ["m1"]
    try:
        r = await call(server, "test_notification", **dict(data, note={
            "key": "paused", "conditions": {"job.file": "Vase"}}))
        got = json.loads(b.of("u1")[-1])
        check("paused: the file that was set, the sample's rest",
              r.get("ok") and got["event"] == "paused"
              and (got["state"], got["file"]) == ("paused", "Vase")
              and got["layer"] and got["progress"] is not None
              and got["layers"] and got["eta"] and got["time"], (r, got))
        r = await call(server, "test_notification", **dict(data, note={
            "key": "complete"}))
        got = json.loads(b.of("u1")[-1])
        check("complete: its file, and no progress, as a real one",
              r.get("ok") and got["state"] == "complete" and got["file"]
              and got["progress"] is None and got["eta"] is None, (r, got))
    finally:
        b.stop()


async def test_limits():
    print("What isn't taken")
    server, c, data = await component()
    ask = dict(key="complete", title="T", contents="{{ job.layer }}"
               "{{ job.file }}{{ job.time.eta }}{{ job.time.remaining }}"
               "{{ job.filaments.materials }}{{ job.objects.by_object }}",
               values=True)
    for what, given in (
            ("a list", ["a"]), ("a text", "x"),
            ("a value that is an object", {"job.file": {"a": 1}}),
            ("a value that is a number", {"job.layer": 5}),
            ("too many", {f"a{i}": "1" for i in range(cd.MOST + 1)}),
            ("a long name", {"a" * 201: "1"}),
            ("a long text", {"job.file": "x" * (cd.LONGEST + 1)})):
        r = await call(server, "preview", **dict(ask, conditions=given))
        check(f"{what}: refused", r.get("status") == 400, r)
        r = await call(server, "test_notification", **dict(
            data, note={"key": "complete", "conditions": given}))
        check("...by Test too, nothing sent", r.get("status") == 400
              and not Ntfy.got, (r, Ntfy.got))
    for ident, text in (
            ("job.layer", "x"), ("job.layer", "nan"), ("job.layer", "1e30"),
            ("job.layer", "inf"), ("job.time.eta", "tomorrow"),
            ("job.time.eta", "9999-01-01T00:00"),
            ("job.time.eta", "2026-02-31T00:00"),
            ("job.time.remaining", "a while"),
            ("job.objects.by_object", "maybe"),
            ("job.filaments[].material", ",".join("a" * 41))):
        r = await call(server, "preview", **dict(
            ask, conditions={ident: text}))
        row = next(v for v in r["values"] if v["id"] == ident)
        check(f"{ident} = {text[:20]}: said, and left as it is",
              row.get("error") and row["value"] == row["actual"], row)
    r = await call(server, "preview", **dict(ask, conditions={
        "machine.name": "x", "event.__class__": "x", "nonsense": "1"}))
    check("a value the text doesn't use: left out", not any(
        v["changed"] for v in r["values"]) and not r["error"], r)
    r = await call(server, "preview", key="complete", title="T",
                   contents="{% for x in job.filaments %}{% for y in "
                   "job.filaments %}{% for z in job.filaments %}{% for w in "
                   "job.filaments %}{{ w.name }}{% endfor %}{% endfor %}"
                   "{% endfor %}{% endfor %}", values=True,
                   conditions={"job.filaments[].name": ",".join("a" * 40)})
    check("a render stays within its limits", r["error"], r["text"][:80])
    r = await call(server, "test_notification", **data)
    check("Test without saying of what: refused", r.get("status") == 400, r)
    r = await call(server, "test_notification", **dict(
        data, note={"key": "nonsense"}))
    check("...of one that doesn't exist too", r.get("status") == 400, r)


def frozen(c):
    """All of a component's own state that is data."""
    out = {}
    for k, v in vars(c).items():
        if k in ("_row_services", "settings_at") or callable(v):
            continue
        try:
            out[k] = json.dumps(v, sort_keys=True, default=lambda x: (
                sorted(map(str, x)) if isinstance(x, (set, frozenset))
                else f"{type(x).__name__}:{id(x)}"))
        except (TypeError, ValueError):
            out[k] = f"{type(v).__name__}:{id(v)}"
    return out


def files():
    """Everything on disk under the data folder but the history's."""
    out = {}
    for folder, _d, names in os.walk(T.WORK):
        for n in names:
            p = os.path.join(folder, n)
            if "history" not in p:
                with open(p, "rb") as f:
                    out[p] = f.read()
    return out


async def test_isolation():
    print("A print goes on as it was")
    server, c, data = await component(printing=True, custom=[{
        "name": "mine", "enabled": True, "to": ["d1"], "evaluate": "poll",
        "when": "job.layer > 1000", "title": "Mine", "contents": "x",
        "repeat": "job", "limit": 5}])
    await server.handlers["job_state:state_changed"](
        T.JobEvent.STARTED, {}, dict(T.STATE["print_stats"]))
    await parts.pause(1.)
    del Ntfy.got[:]
    given = {"job.layer": "5000", "job.file": "other", "job.state": "error",
             "event.time": "2027-01-02T03:00",
             "job.filaments[].material": "ASA",
             "printer.heater_bed.temperature": "300"}
    contents = "{{ job.layer }}{{ job.file }}{{ job.state }}" \
        "{{ event.time }}{{ job.filaments.materials }}" \
        "{{ printer.heater_bed.temperature }}{{ job.time.eta }}"
    was, disk, world = frozen(c), files(), copy.deepcopy(T.STATE)
    calls = list(getattr(server, "calls", []))
    r = await preview(server, "custom_mine", "T", contents,
                      "job.layer > 1000 for 3 minutes", given=given)
    check("the preview has them", r["when_now"] is True
          and "5000other" in r["text"], r)
    mine = dict(data["custom"][0], title="Changed", contents=contents)
    r = await call(server, "test_notification", **dict(
        data, custom=[mine], note={"key": "custom_mine",
                                   "conditions": given}))
    check("Test sends it", r.get("ok") and len(Ntfy.got) == 1, r)
    now = frozen(c)
    odd = {k for k in was if was[k] != now.get(k)} | set(now) - set(was)
    # (caches of what the printer answered, the log's and the history's
    # own, and the clock of the last look)
    odd -= {"_tasks", "history", "env", "_file_cache", "_gmeta"}
    check("nothing of the printer's bookkeeping changed", not odd, {
        k: (was.get(k, "")[:200], now.get(k, "")[:200]) for k in odd})
    check("...nor a file on disk", files() == disk, [
        p for p in set(files()) | set(disk)
        if files().get(p) != disk.get(p)])
    check("...nor the printer", T.STATE == world and
          list(getattr(server, "calls", [])) == calls)
    r = await call(server, "config")
    del Ntfy.got[:]
    ctx = await c._template_context(["{{ job.file }}{{ job.layer }}"])
    text = await c._render("{{ job.file }} {{ event.time.year }}", ctx)
    check("a real one is rendered with the print's own values",
          "other" not in text and "2027" not in text, text)
    # The limit of "at most one every" isn't used up by the test
    await c._send("custom_mine", "x", "", event={"name": "mine",
                                                 "trigger": "gcode"})
    await parts.pause(2.5)
    check("...and is sent, its limit unused", len(Ntfy.got) == 1
          and message(Ntfy.got[0])[0] == "Mine", Ntfy.got)


async def test_sends():
    print("Test sends what the preview shows")
    server, c, data = await component()

    async def test(key, **more):
        del Ntfy.got[:]
        note = {"key": key, "conditions": more.pop("given", {})}
        r = await call(server, "test_notification",
                       **dict(data, note=note, **more))
        return r, [message(g) for g in Ntfy.got]
    title, contents = defaults.default("complete")
    given = {"job.file": "Vase", "event.filament_grams": "77",
             "job.queue.remaining": "0"}
    want = await preview(server, "complete", title, contents, given=given)
    r, got = await test("complete", given=given)
    check("a stock one, to its destination, word for word", r.get("ok")
          and r["sent"] == ["Phone"] and len(got) == 1
          and got[0][:3] == (want["title"], want["text"], "u1"),
          (r, got, want))
    check("...without a word about a test", "est" not in got[0][0], got)
    edited = {"complete": {
        "title": "Unsaved {{ job.layer }}", "contents":
        '{% set priority = "max" %}{% set send = false %}Hello',
        "image": "none", "camera": "", "remaining": True, "card": True,
        "topic": "elsewhere", "limit": 60, "buttons": ",,", "remind": 0}}
    r, got = await test("complete", templates=edited)
    check("as in the editor, not as saved: text, topic, priority (and sent "
          "though its template says not to)", r.get("ok") and got and
          got[0][:3] == ("Unsaved 120", "Hello", "elsewhere")
          and str(got[0][3]) in ("5", "max"), (r, got, Ntfy.got))
    r, got = await test("complete", templates=edited)
    check("...again at once: no limit", r.get("ok") and len(got) == 1, r)
    stored = await server.endpoints["/server/pushraker/config"](
        T.WebRequest("GET", {}))
    check("...and nothing of it is saved", "Unsaved" not in
          json.dumps(stored.get("templates") or {}))
    mine = {"name": "mine", "enabled": True, "to": ["d1"], "email": False,
            "evaluate": "poll", "when": "false", "title": "My {{ job.file }}",
            "contents": "x", "image": "none", "priority": "low"}
    r, got = await test("custom_mine", custom=[mine])
    check("a custom one that was never saved, its When false",
          r.get("ok") and got[0][0].startswith("My 3DBenchy"), (r, got))
    r, got = await test("custom_mine", custom=[dict(
        mine, contents="{{ job.layer ")])
    check("a mistake in it: said, nothing sent", not r.get("ok")
          and r.get("error") and not got, (r, got))
    r, got = await test("complete", templates={"complete": dict(
        edited["complete"], contents="{{ 1 / 0 }}")})
    check("...one that shows when it runs too", not r.get("ok")
          and "zero" in str(r.get("error")) and not got, (r, got))
    r, got = await test("complete", rows={"complete": {
        "enabled": False, "to": []}})
    check("no destination chosen: said", "No destination" in str(
        r.get("error")) and not got, (r, got))
    r, got = await test("complete", templates={"complete": dict(
        edited["complete"], contents='{% set destinations = ["Email"] %}x')})
    check("the template leaves out all of them: said", "leaves out"
          in str(r.get("error")) and not got, (r, got))
    for key in ("progress", "macro", "reconnected", "error", "driver_hot"):
        row = st.TEMPLATE[key][1]
        t = await preview(server, key, *defaults.default(key))
        r, got = await test(key, rows={row: {"enabled": True,
                                             "to": ["d1"]}})
        check(f"{key}: as in its preview", r.get("ok") and
              got[0][:2] == (t["title"], t["text"] or t["title"]),
              (r, got, t))
    # Do not disturb, all day, nothing sent
    await call(server, "do_not_disturb", times=[{
        "kind": "manual", "on": True, "hours": 0, "off": True,
        "all_dests": True, "all_printers": True}])
    r, got = await test("complete")
    check("while Do not disturb is on too", r.get("ok") and len(got) == 1,
          (r, got))
    Ntfy.status = 403
    r, got = await test("complete")
    Ntfy.status = 200
    check("refused by the server: its own words, once", r.get("ok") is False
          and "Phone" in r["failed"][0] and "403" in r["failed"][0],
          (r, len(got)))
    check("...and no Pushraker error of it", not any(
        "Pushraker error" in str(g[0]) for g in got), got)
    hist = await server.endpoints["/server/pushraker/history"](
        T.WebRequest("GET", {}))
    labels = [e["label"] for e in hist.get("entries") or []]
    check("Notification history calls each a test, and of what", labels and
          all(x.startswith("Send Test: ") for x in labels), labels[:4])


async def test_too_soon():
    print("A condition true again too soon after the last one")
    gap, pn.CUSTOM_GAP = pn.CUSTOM_GAP, 1.5
    server, c, data = await component()
    c._custom_sleep = lambda: 999
    bed = T.STATE["heater_bed"]
    hot = "printer.heater_bed.temperature > "

    async def look(temp):
        bed["temperature"], n = temp, len(Ntfy.got)
        await c._custom_check()
        await parts.pause(.3)
        return [message(m)[0] for m in Ntfy.got[n:]]

    async def save(name, when, **more):
        r = await call(server, "config", **dict(data, custom=[dict({
            "name": name, "when": when, "title": name, "contents": "x",
            "to": ["d1"], "image": "none"}, **more)]))
        assert "error" not in r, r
    try:
        await save("A", hot + "60")
        check("true: sent", not await look(50) and await look(70) == ["A"])
        check("true again within the minute: not yet",
              not await look(50) and not await look(70))
        await parts.pause(1.5)
        got = [await look(70) for _ in range(3)]
        check("...still true after it: sent then, once",
              got == [["A"], [], []], got)
        await look(50), await look(70)
        check("...over before then: not sent", not await look(50))
        await parts.pause(1.5)
        check("...nor later", not await look(50))
        await save("B", hot + "60", repeat="minutes", repeat_minutes=60)
        await look(50)
        check("at most every 60 minutes: sent", await look(70) == ["B"])
        await look(50)
        check("...true again: not within the hour", not await look(70))
        c._custom_sent["B"] -= 3601
        got = [await look(70), await look(70)]
        check("...still true after it: sent, once", got == [["B"], []], got)
        await save("C", hot + "60", repeat="job")
        await look(50), await look(70), await look(50)
        await parts.pause(1.5)
        got = [await look(70), await look(70)]
        check("once per print job stays once", got == [[], []], got)
        # (4: edited to a condition that is true already)
        await save("D", hot + "100")
        await look(70)
        await save("D", hot + "20")
        got = [await look(70), await look(70)]
        check("another condition written in its place, true already: isn't "
              "news", got == [[], []], got)
        await look(10)
        await parts.pause(1.5)
        check("...the next time it turns true is", await look(70) == ["D"])
    finally:
        pn.CUSTOM_GAP = gap


def test_no_value():
    print("job.time.remaining and the like, without a value")
    jj, tpl = pn.jj, pn.tp

    def said(text, value=None):
        view = jj.View(
            lambda p: value if p == ["time", "remaining"] else None,
            lambda p: p in (["time"], ["time", "remaining"], ["queue"]),
            lambda p: [] if p == ["queue"] else None, [], "job")
        return jj.render(text, {"job": view, "event": {}, "printer": {}})
    rem = "job.time.remaining"
    got = [said(t) for t in (
        '{{ %s|default("unknown") }}' % rem, '{{ %s|d("unknown") }}' % rem,
        "{{ %s|int }}" % rem, "{{ %s|int(5) }}" % rem,
        "{%% if %s|int < 600 %%}soon{%% endif %%}" % rem,
        "{{ job.queue|default([1])|length }}")]
    check("|default gives its text, |int stays n/a, which isn't less than "
          "anything", got == ["unknown", "unknown", "n/a", "5", "", "0"],
          got)
    got = [said(t, tpl.Duration(300)) for t in (
        '{{ %s|default("unknown") }}' % rem, "{{ %s|int }}" % rem,
        "{%% if %s|int < 600 %%}soon{%% endif %%}" % rem)]
    check("...with one, as before", got == ["5m", "300", "soon"], got)


async def test_clock_at_boot():
    print("custom notifications before the clock is set")
    pn = T.pn
    for what, when, before in (
            ("one that reads the printer and the time isn't missed",
             'job.state == "printing" and event.time.weekday_number <= 7',
             True),
            ("one that goes by the time alone waits",
             "event.time.weekday_number <= 7", False)):
        T.reset_world()
        log = []
        custom = pn.cfgmod.clean_custom([dict(
            pn.cfgmod.CUSTOM_DEFAULT, name="n", title="N", contents="x",
            when=when)])
        rid = pn.cfgmod.custom_rid("n")
        _s, c = T.make({}, {rid: [("ntfy", T.FakeService(log, "ntfy"),
                                   False)]})
        c.settings = dict(c.settings or pn.cfgmod.defaults("U1"),
                          custom=custom)
        c._boot_clock = types.SimpleNamespace(known=lambda: False)
        for state in ("standby", "printing"):
            T.STATE["print_stats"].update(state=state, filename="a.gcode")
            c._status["print_stats"] = dict(T.STATE["print_stats"])
            await c._custom_check()
        await parts.pause(.3)
        check(what, bool(log) == before and
              ("n" in c._custom_was) == before, (log, c._custom_was))
        for t in list(c._tasks):
            t.cancel()


async def test_kept():
    print("Saved with the notification")
    server, c, data = await component()
    given = {"job.file": "Vase", "event.time": "2027-01-02T03:04",
             "event.filaments[].label": 'A, "B, C"'}
    text = {"contents": "{{ job.file }} {{ event.time.weekday }} "
            "{% for f in event.filaments %}{{ f.label }}{% endfor %}"}
    mine = {"name": "mine", "enabled": True, "to": ["d1"], "email": False,
            "evaluate": "poll", "when": 'job.state == "paused"',
            "title": "M", "contents": "x",
            "conditions": {"job.state": "paused", "job.layer": "7"}}

    async def stored(what=""):
        return await server.endpoints["/server/pushraker/config"](
            T.WebRequest("GET", {}))
    path = c.store.settings_path if hasattr(c.store, "settings_path") \
        else os.path.join(T.WORK, "data", "config", "pushraker.conf")
    r = await call(server, "config", **dict(
        data, custom=[mine], templates={
            "complete": dict(text, conditions=dict(
                given, **{"job.layers": "5"})),
            "started": {"conditions": {"job.file": "Only this"}}}))
    now = await stored()
    check("a stock one's, as they were set; one it doesn't use is dropped",
          now["templates"]["complete"].get("conditions") == given,
          (r.get("error"), now["templates"]))
    check("a custom one's too (its When counts)", now["custom"][0][
        "conditions"] == {"job.state": "paused"}, now["custom"])
    with open(path, encoding="utf-8") as f:
        said = f.read()
    check("in pushraker.conf, readable", 'complete_conditions: {"event.'
          in said and "conditions: {" in said.split("[pushraker custom")[1],
          said[-900:])
    again = st.load(path, path + ".none")[0] if hasattr(st, "load") \
        else c.store.load()
    check("...and read back", again["templates"]["complete"]["conditions"]
          == given and again["custom"][0]["conditions"] == {
              "job.state": "paused"}, again["templates"])
    check("they don't make a notification a changed one: its text is the "
          "default's", set(now["templates"]["started"]) == {"conditions"}
          and st.template(now, "started")["title"] ==
          defaults.default("started")[0])
    s = json.loads(json.dumps(now))
    row = next(iter(st.PLUGIN_ROWS))
    s["templates"][row] = {"conditions": {"job.file": "x"}}
    check("...nor a plugin's one something to ask about at its uninstall",
          row not in st.changed_plugin_rows(s, st.PLUGIN_ROWS[row]))
    s["templates"][row]["title"] = "x"
    check("...a changed text is", row in st.changed_plugin_rows(
        s, st.PLUGIN_ROWS[row]))
    del Ntfy.got[:]
    await c._send("started", "x", "", filename="Real.gcode")
    await parts.pause(2.5)
    # (the custom one above can turn true meanwhile, on a slow computer)
    began = [m for m in map(str, map(message, Ntfy.got))
             if "print started" in m]
    check("a real one never reads them", len(began) == 1 and "Only this"
          not in began[0], Ntfy.got)

    async def bk(**args):
        return await call(server, "backup", **args)
    got = (await bk(how="notification", via="download", notification={
        "pushraker_notification": 1, "kind": "stock", "id": "complete",
        "notification": dict(text, conditions=given)}))
    file = json.loads(json.dumps(got.get("file") or got.get("backup")
                                 or got.get("data") or got))
    check("in an exported notification", (file.get("notification") or {})
          .get("conditions") == given, got)
    r = await bk(how="notification_import", file=file)
    kept = json.dumps(r)
    check("...and back out of one", "Vase" in kept
          and "error" not in r, r)
    bad = json.loads(json.dumps(file))
    bad["notification"]["conditions"] = {"job.file": {"a": [1]}}
    r = await bk(how="notification_import", file=bad)
    check("a file's are checked as a request's are", "error" in r
          and "preview conditions" in r["error"], r)
    whole = (await bk(how="download"))["backup"]
    check("in a backup", "Vase" in json.dumps(whole))
    # (Reset in the window, saved: none)
    r = await call(server, "config", **dict(
        data, custom=[dict(mine, conditions={})], templates={
            "complete": dict(text, conditions=None), "started": None}))
    now = await stored()
    check("taken away again", "conditions" not in now["templates"][
        "complete"] and "started" not in now["templates"]
        and not now["custom"][0]["conditions"], now["templates"])
    r = await bk(how="restore", backup=whole, sections=None,
                 parts=["general", "stock", "custom"])
    now = await stored()
    back = json.dumps(r) + json.dumps(now["templates"])
    check("back with a restore", "Vase" in back and "error" not in r, r)
    # What is typed into the file
    for said, want in (('{"job.file": "ok"}', {"job.file": "ok"}),
                       ('{"job.file": 5}', None), ("nonsense", None),
                       ("[" * 5000, None), ('{"a": "%s"}' % ("x" * 501),
                                            None)):
        got = st.clean_conditions(said)
        check(f"in the file, {said[:20]}: {'taken' if want else 'left out'}",
              got == want, got)
    got = st.clean_custom([dict(mine, conditions="nonsense")])
    check("...a custom notification itself is never lost by them",
          len(got) == 1 and got[0]["conditions"] == {}, got)


async def test_card():
    print("With a status card (Discord, email)")
    server, c, data = await component()
    got = []

    async def notify(ap, **kw):
        got.append((kw, [getattr(s, "headers", None) for s in ap]))
        return True
    c._notify = notify
    r = await call(server, "test_notification", **dict(data, destinations=[{
        "id": "d1", "type": "email", "name": "Email", "enabled": True,
        "email_host": "127.0.0.1", "email_port": 25, "email_security":
        "none", "email_from": "a@example.com", "email_to":
        "b@example.com"}], dest_channels={"d1": "b@example.com"},
        rows={"status_report": {"enabled": True, "email": True,
                                "to": ["d1"]}},
        note={"key": "status_report", "conditions": {
            "job.layer": "77", "job.progress": "12"}}))
    page = got[0][0]["body"] if got else ""
    check("an email, its card saying what the preview says", r.get("ok")
          and "77" in page and "12" in page and "Vase" not in page
          and "3DBenchy" in page, (r, page[-900:]))


async def main():
    test_reading()
    await test_every_text()
    if not LIST:
        await test_set()
        await test_mqtt_test()
        await test_limits()
        await test_isolation()
        await test_sends()
        await test_too_soon()
        test_no_value()
        await test_clock_at_boot()
        await test_kept()
        await test_card()
    print(f"\n{_passes} passed, {_failures} failed")
    return 1 if _failures else 0

if __name__ == "__main__":
    code = asyncio.run(main())
    sys.stdout.flush()
    os._exit(code)
