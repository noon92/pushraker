#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Progress as one message that updates itself (Discord, Telegram), against
stand-ins for both services on localhost.

  python3 tests/test_progress_update.py
"""

import asyncio
import contextlib
import email
import email.policy
import json
import os
import re
import sys
import threading
import time
import types
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402
import test_pushraker as tp  # noqa: E402

# (out of the software since 25 Dec; its code is kept and goes on being tested)
tp.pn.cfgmod.ONE_MESSAGE = True

pn = tp.pn
st = pn.cfgmod
_passes = _failures = 0
HOOK = "123456789012345678/" + "h" * 40
BOT = "B" * 24 + ".abcdef." + "C" * 30
TG = "123456789:" + "T" * 35


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {str(detail)[:600]}")


# ---- the services ----------------------------------------------------------

class Services:
    """What Discord and Telegram keep: each message as it is now."""

    def __init__(self):
        self.messages = {}      # id -> {...}
        self.calls = []         # (method, what)
        self.answers = []       # [(status, body)]: the next calls' answers
        self.next = 100

    def new(self):
        self.next += 1
        return str(self.next)


W = Services()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_a):
        pass

    def answer(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def fields(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        kind = self.headers.get("Content-Type") or ""
        if kind.startswith("application/json"):
            return {"payload_json": raw.decode()}, {}
        if kind.startswith("multipart/"):
            msg = email.message_from_bytes(
                b"Content-Type: " + kind.encode() + b"\r\n\r\n" + raw,
                policy=email.policy.HTTP)
            fields, files = {}, {}
            for part in msg.iter_parts():
                name = part.get_param("name", header="content-disposition")
                if part.get_filename():
                    files[name] = part.get_payload(decode=True)
                else:
                    fields[name] = part.get_payload(decode=True).decode()
            return fields, files
        return dict(urllib.parse.parse_qsl(raw.decode())), {}

    def do_POST(self):
        fields, files = self.fields()
        path = urllib.parse.urlsplit(self.path).path
        W.calls.append((self.command, path.rsplit("/", 1)[-1]
                        if path.startswith("/bot") else
                        "discord", time.monotonic()))
        if W.answers:
            return self.answer(*W.answers.pop(0))
        if path.startswith("/bot"):
            return self.telegram(path.rsplit("/", 1)[-1], fields, files)
        self.discord(path, json.loads(fields["payload_json"]), files)

    do_PATCH = do_POST

    def discord(self, path, payload, files):
        if path.endswith("/users/@me/channels"):
            return self.answer(200, {"id": "777"})
        given = payload.get("attachments")
        if self.command == "PATCH":
            m = W.messages.get(path.rsplit("/", 1)[-1])
            if m is None:
                return self.answer(404, {"code": 10008,
                                         "message": "Unknown Message"})
            if given is not None:
                ids = [str(a["id"]) for a in given]
                m["attachments"] = [a for a in m["attachments"]
                                    if a["id"] in ids]
        else:
            i = W.new()
            m = W.messages[i] = {"id": i, "attachments": [], "edits": -1,
                                 "sent_as": payload}
        for data in files.values():
            m["attachments"].append({"id": W.new(), "size": len(data),
                                     "filename": given[0]["filename"]})
        m["edits"] += 1
        m["embeds"] = payload["embeds"]
        self.answer(200, m)

    def telegram(self, what, f, files):
        def bad(why, code=400):
            self.answer(code, {"ok": False, "error_code": code,
                               "description": why})
        if what.startswith("send"):
            i = W.new()
            m = W.messages[i] = {"id": i, "edits": 0, "photo": None,
                                 "sent_as": f}
            m["text"] = f.get("caption") or f.get("text")
            m["photo"] = files.get("photo")
            if m["photo"] is None and what == "sendPhoto":
                return bad("Bad Request: there is no photo in the request")
        else:
            m = W.messages.get(f["message_id"])
            if m is None:
                return bad("Bad Request: message to edit not found")
            if what == "editMessageMedia":
                media = json.loads(f["media"])
                m["photo"] = files[media["media"].split("://")[1]]
                text = media["caption"]
            elif what == "editMessageCaption":
                if not m["photo"]:
                    return bad("Bad Request: there is no caption in the "
                               "message to edit")
                text = f["caption"]
            else:
                if m["photo"]:
                    return bad("Bad Request: there is no text in the "
                               "message to edit")
                text = f["text"]
            if what != "editMessageMedia" and text == m["text"]:
                return bad("Bad Request: message is not modified: ...")
            m["text"] = text
            m["edits"] += 1
        limit = 1024 if m["photo"] else 4096
        if len(re.sub(r"<[^>]+>", "", m["text"])) > limit:
            return bad("Bad Request: message caption is too long")
        self.answer(200, {"ok": True, "result": {
            "message_id": int(m["id"])}})


httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=httpd.serve_forever, daemon=True).start()
HERE_URL = f"http://127.0.0.1:{httpd.server_port}"
pn.discord.API = HERE_URL + "/api/v10"
st.TELEGRAM_API = HERE_URL + "/bot"

URLS = {"discord": f"discordwh://{HOOK}?silent=yes&priority=low&name=U1",
        "dm": f"discorddm://{BOT}@555555?silent=yes&priority=low",
        "telegram": f"tgram://{TG}/-1001234?silent=yes&format=html"}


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


def printer(kinds=("discord", "telegram"), fresh=True, more=None, urls=None):
    """A printer whose Progress updates itself on these."""
    path = os.path.join(tp.WORK, "data", "pushraker", "progress.json")
    if fresh:
        W.__init__()
        if os.path.exists(path):
            os.remove(path)
    server, c = tp.make({}, more or {})
    c.rows["progress_live"] = ("snapshot", [
        pn.Destination("telegram" if k == "telegram" else "discord", None,
                       False, k, (urls or URLS)[k]) for k in kinds])
    c_of[server] = c
    return server, c


c_of = {}       # a stand-in Moonraker -> its Pushraker


async def to(server, pct, state="printing", file="Benchy.gcode", **kw):
    """The printer's own status, this far."""
    await c_of[server]._on_status_update({
        "print_stats": tp.ps(state, file, info={"current_layer": 3}, **kw),
        "virtual_sdcard": {"file_position": 1000 + 100 * pct}}, None)


async def event(server, ev, state, file="Benchy.gcode"):
    tp.STATE["print_stats"] = tp.ps(state, file)
    await server.handlers["job_state:state_changed"](
        ev, {}, tp.STATE["print_stats"])


async def quiet(c, seconds=5.):
    """Until nothing of the message's is on its way."""
    until = time.monotonic() + seconds
    await asyncio.sleep(0.02)
    while time.monotonic() < until and any(
            "_onemsg_" in getattr(t.get_coro(), "__name__", "")
            for t in c._tasks):
        await asyncio.sleep(0.01)


def texts(m):
    if "text" in m:
        return m["text"]
    e = m["embeds"][0]
    return "\n".join([e["title"], e.get("description", "")] + [
        f"{f['name']}: {f['value']}" for f in e.get("fields", [])])


async def test_print():
    print("One message for the print, on Discord (webhook, bot) and Telegram")
    tp.reset_world()
    server, c = printer(("discord", "dm", "telegram"))
    said = []
    c._pushraker_error = lambda *a, **k: said.append(a)
    await tp.start_job(server)
    c._onemsg_due = 0.
    await c._on_status_update({
        "virtual_sdcard": {"file_position": 1000}}, None)
    await quiet(c)
    check("nothing before it prints", not W.messages, W.calls)
    await to(server, 10)
    await quiet(c)
    check("one message each", len(W.messages) == 3, W.calls)
    check("...silent at Low, as another notification", [
        m["sent_as"].get("flags") or m["sent_as"].get("disable_notification")
        for m in W.messages.values()] == [4096, 4096, "true"], W.messages)
    check("...with the progress and the picture", all(
        "10%" in texts(m) and (m.get("photo") or m.get("attachments"))
        for m in W.messages.values()), [texts(m) for m in W.messages.values()])
    first = [m for m in W.messages.values() if "embeds" in m][0]
    check("Discord: the status card is in it",
          "Printing" in texts(first) and "10%" in str(
              first["embeds"][0].get("fields")), texts(first))
    n = len(W.calls)
    for pct in (11, 12, 13):
        await to(server, pct)
    await quiet(c)
    check("steady: not again before 5 minutes", len(W.calls) == n
          and c._onemsg_due - time.monotonic() > 290, W.calls[n:])
    was = first["attachments"][0]["id"]
    c._onemsg_due = 0.
    await to(server, 40)
    await quiet(c)
    check("then changed, no new one", len(W.messages) == 3 and all(
        m["edits"] == 1 and "40%" in texts(m) and "10%" not in texts(m)
        for m in W.messages.values()), [texts(m) for m in W.messages.values()])
    check("Discord: the new picture in place of the old",
          len(first["attachments"]) == 1
          and first["attachments"][0]["id"] != was, first)
    # Paused, resumed
    n = len(W.calls)
    pic = first["attachments"][0]["id"]
    await event(server, tp.JobEvent.PAUSED, "paused")
    # (said once the pause is told: one over within moments, with nothing
    # saying why, a timelapse's, changes nothing)
    for _ in range(100):
        if c._pause_rec is None or c._pause_rec["told"] is not None:
            break
        await asyncio.sleep(0.05)
    await quiet(c)
    check("paused: said once the pause is told", all(
        "Paused" in texts(m) for m in W.messages.values()),
        [texts(m) for m in W.messages.values()])
    check("...and its picture is new too", first["attachments"][0]["id"] != pic
          and first["embeds"][0]["image"]["url"].endswith(
              first["attachments"][0]["filename"]), first)
    await event(server, tp.JobEvent.RESUMED, "printing")
    await quiet(c)
    check("resumed: said at once", not any(
        "Paused" in texts(m) for m in W.messages.values()))
    await event(server, tp.JobEvent.COMPLETE, "complete")
    await quiet(c)
    check("the end state, in the same messages", len(W.messages) == 3 and all(
        "✅ U1 print complete" in texts(m) and "Benchy" in texts(m)
        and "10m" in texts(m) for m in W.messages.values()),
        [texts(m) for m in W.messages.values()])
    check("no errors on the way (the templates among them)", not said, said)
    check("nothing left on disk", json.load(open(c._onemsg_path)) ==
          {"prints": []}, open(c._onemsg_path).read())
    with open(c._onemsg_path) as f:
        text = f.read()
    entry = c.history._ids()[0]
    with open(os.path.join(c.history.folder, entry, "entry.json")) as f:
        entry = json.load(f)
    check("Notification history: one entry, with its updates",
          entry["label"] == "Progress" and len(entry["sends"]) == 3 and all(
              "Updated 6 times" in str(x["log"]) for x in entry["sends"]),
          entry)
    check("no token on disk", TG not in text and HOOK not in text)


async def test_ends():
    print("Cancelled, an error, another print right after")
    for ev, state, words in (
            (tp.JobEvent.CANCELLED, "cancelled", "🚫 U1 print cancelled"),
            (tp.JobEvent.ERROR, "error", "❌ U1 print stopped by an error")):
        tp.reset_world()
        server, c = printer()
        await tp.start_job(server)
        c._onemsg_due = 0.
        await to(server, 30)
        await quiet(c)
        await event(server, ev, state)
        await quiet(c)
        check(state, len(W.messages) == 2 and all(
            words in texts(m) for m in W.messages.values()),
            [texts(m) for m in W.messages.values()])
    tp.reset_world()
    server, c = printer()
    await tp.start_job(server)
    c._onemsg_due = 0.
    await to(server, 30)
    await quiet(c)
    # (its end can't get through yet, and the next print begins)
    W.answers = [(500, {}), (500, {})]
    with patched(pn, LIVE_END_RETRY=(0.4,)):
        await event(server, tp.JobEvent.COMPLETE, "complete")
        await parts.pause(0.1)
        await event(server, tp.JobEvent.STARTED, "printing", "Boat.gcode")
        c._onemsg_due = 0.
        await to(server, 5, file="Boat.gcode")
        await parts.pause(0.2)
        got = [texts(m) for m in W.messages.values()]
        check("the next print has a message of its own at once",
              len(got) == 4 and all("Boat" in t for t in got[2:])
              and all("Benchy" in t and "30%" in t for t in got[:2]), got)
        await quiet(c)
    got = [texts(m) for m in W.messages.values()]
    check("...and the first one's end is still its own",
          all("✅" in t and "Benchy" in t for t in got[:2])
          and all("Boat" in t and "5%" in t for t in got[2:]), got)


async def test_trouble():
    print("Deleted, too fast, no network, another token")
    tp.reset_world()
    server, c = printer()
    await tp.start_job(server)
    c._onemsg_due = 0.
    await to(server, 10)
    await quiet(c)
    W.messages.clear()
    for pct in (20, 30):
        c._onemsg_due = 0.
        await to(server, pct)
        await quiet(c)
    n = len(W.calls)
    check("deleted: no new one for this print", not W.messages, W.calls)
    c._onemsg_due = 0.
    await to(server, 40)
    await quiet(c)
    check("...and nothing asked any more", len(W.calls) == n)

    tp.reset_world()
    server, c = printer(("telegram",))
    await tp.start_job(server)
    c._onemsg_due = 0.
    await to(server, 10)
    await quiet(c)
    W.answers = [(429, {"ok": False, "description": "Too Many Requests",
                        "parameters": {"retry_after": 60}})]
    n = len(W.calls)
    for pct in (20, 30):
        c._onemsg_due = 0.
        await to(server, pct)
        await quiet(c)
    check("told to wait: nothing sent until then", len(W.calls) == n + 1,
          W.calls)
    c._onemsg_wait.clear()
    c._onemsg_due = 0.
    await to(server, 35)
    await quiet(c)
    check("...then the next update says it all",
          "35%" in texts(list(W.messages.values())[0]))

    # No network: the other notifications aren't held up
    tp.reset_world()
    log = []
    ntfy = tp.FakeService(log, "telegram")
    server, c = printer(("telegram",), more={
        "status_report": [("telegram", ntfy, False)]})
    await tp.start_job(server)
    with patched(st, TELEGRAM_API="http://127.0.0.1:9/bot"):
        c._onemsg_due = 0.
        await to(server, 10)
        await quiet(c)
        check("no network: nothing kept to send again", not any(
            g.waiting for g in c._gates.values()) and not W.messages)
        await c._send("status_report", "⏱️ U1 status report", "x", key="_")
        check("...and others go out at once", len(log) == 1, log)
    c._onemsg_due = 0.
    await to(server, 20)
    await quiet(c)
    check("...sent once it's back", len(W.messages) == 1
          and "20%" in texts(list(W.messages.values())[0]))
    # Another token, or chat, mid-print
    c.rows["progress_live"] = ("snapshot", [pn.Destination(
        "telegram", None, False, "telegram",
        URLS["telegram"].replace("-1001234", "-1009999"))])
    c._onemsg_due = 0.
    await to(server, 30)
    await quiet(c)
    got = list(W.messages.values())
    check("another chat: a new message there, the old as it was",
          len(got) == 2 and got[1]["sent_as"]["chat_id"] == "-1009999"
          and "20%" in texts(got[0]) and "30%" in texts(got[1]), got)

    # A token that is refused: once, and said by Pushraker errors
    tp.reset_world()
    server, c = printer(("discord",))
    said = []
    c._pushraker_error = lambda *a, **k: said.append(a)
    await tp.start_job(server)
    W.answers = [(401, {"message": "401: Unauthorized", "code": 0})]
    for pct in (10, 20):
        c._onemsg_due = 0.
        await to(server, pct)
        await quiet(c)
    check("a refused token: asked once, reported once",
          len(W.calls) == 1 and len(said) == 1, (W.calls, said))


async def test_restart():
    print("Pushraker restarts mid-print")
    tp.reset_world()
    server, c = printer()
    await tp.start_job(server)
    c._onemsg_due = 0.
    await to(server, 30)
    await quiet(c)

    async def again(state, file="Benchy.gcode", pct=50, **kw):
        await c.close()
        tp.STATE["print_stats"] = tp.ps(state, file, info={
            "current_layer": 9}, **kw)
        tp.STATE["virtual_sdcard"] = {"file_position": 1000 + 100 * pct,
                                      "progress": pct / 100}
        srv, new = printer(fresh=False)
        await srv.handlers["server:klippy_ready"]()
        await quiet(new)
        return srv, new
    server, c = await again("printing", total_duration=900)
    await to(server, 50)
    await quiet(c)
    check("the same messages go on", len(W.messages) == 2 and all(
        "50%" in texts(m) for m in W.messages.values()),
        [texts(m) for m in W.messages.values()])
    server, c = await again("complete")
    check("it ended meanwhile: brought to its end", len(W.messages) == 2
          and all("✅" in texts(m) for m in W.messages.values()),
          [texts(m) for m in W.messages.values()])
    # The same file, printed again while Pushraker was off
    server, c = await again("printing", pct=20, total_duration=600)
    c._onemsg_due = 0.
    await to(server, 20)
    await quiet(c)
    rec = json.load(open(c._onemsg_path))
    rec["prints"][0]["at"] -= 7200
    json.dump(rec, open(c._onemsg_path, "w"))
    server, c = await again("printing", pct=3, total_duration=60)
    await to(server, 3)
    await quiet(c)
    got = [texts(m) for m in W.messages.values()]
    check("the same file again is another print", len(got) == 6 and all(
        "print ended" in t for t in got[2:4]) and all(
        "3%" in t for t in got[4:]), got)
    # The printer lost power: its print goes on as a new job
    server, c = await again("standby", "")
    got = [texts(m) for m in W.messages.values()]
    check("the print isn't there any more: ended", all(
        "print ended" in t for t in got[4:]), got)
    c.printer.power_loss_env_paths = ["/nonexistent"]
    tp.STATE["virtual_sdcard"] = {"file_position": 1500, "progress": .05}
    await event(server, tp.JobEvent.STARTED, "printing")
    c._onemsg_due = 0.
    await to(server, 5)
    await quiet(c)
    got = [texts(m) for m in W.messages.values()]
    check("resumed after a power loss: the same message again",
          len(got) == 6 and all("5%" in t for t in got[4:]), got)
    with open(c._onemsg_path, "w") as f:
        f.write("{broken")
    c._onemsgs, c._onemsg_read = [], False
    c._onemsg_load()
    check("a damaged file: as if there were none", c._onemsgs == [])


class Hist:
    """The printer's job history: [(id, file, status, seconds)]."""

    def __init__(self, *jobs):
        self.jobs = jobs
        self.cached_job_ids = [j[0] for j in jobs]
        self.current_job_id = next(
            (j[0] for j in jobs if j[2] == "in_progress"), None)

    async def get_job(self, job_id):
        return next(({"job_id": i, "filename": f, "status": s,
                      "print_duration": d, "end_time": None}
                     for i, f, s, d in self.jobs if i == job_id), None)


async def test_connection_lost():
    print("Another print while the printer couldn't be reached")
    for file, status, sign in (("Boat.gcode", "completed", "✅"),
                               ("Benchy.gcode", "completed", "✅"),
                               ("Benchy.gcode", "interrupted", "⏹️")):
        tp.reset_world()
        server, c = printer()
        first = ("1", "Benchy.gcode", "in_progress", 0)
        server.extra_components = {"history": Hist(first)}
        await tp.start_job(server)
        c._onemsg_due = 0.
        await to(server, 60, total_duration=9000)
        await quiet(c)
        server.extra_components = {"history": Hist(
            ("1", "Benchy.gcode", status, 9000),
            ("2", file, "in_progress", 0))}
        tp.STATE["print_stats"] = tp.ps("printing", file, total_duration=300,
                                        info={"current_layer": 2})
        tp.STATE["virtual_sdcard"] = {"file_position": 1500, "progress": .05}
        server.same_klipper = True
        await server.handlers["server:klippy_ready"]()
        await quiet(c)
        c._onemsg_due = 0.
        await to(server, 5, file=file)
        await quiet(c)
        got = [texts(m) for m in W.messages.values()]
        check(f"{'the same file' if file[1] == 'e' else 'another file'}, "
              f"the first {status}: the first one's message says how it "
              "ended, the second has its own", len(got) == 4
              and all(sign in t and "5%" not in t for t in got[:2])
              and all("5%" in t for t in got[2:]), got)
        await c.close()


async def test_choices():
    print("The picture, At most one every, long texts")
    tp.reset_world()
    server, c = printer(("telegram",))
    c.settings["templates"] = {"progress": {"limit": 20}}
    await tp.start_job(server)
    c._onemsg_due = 0.
    await to(server, 10)
    await quiet(c)
    check("At most one every 20 min: updated every 20 min",
          1190 < c._onemsg_due - time.monotonic() <= 1200)
    c.settings["templates"] = {"progress": {
        "contents": "<b> & " * 500, "title": "T"}}
    c._onemsg_due = 0.
    await to(server, 20)
    await quiet(c)
    m = list(W.messages.values())[0]
    check("a long text is cut to what a picture's text may be",
          m["text"].startswith("<b>T</b>") and "&lt;b&gt;" in m["text"]
          and m["edits"] == 1, m["text"][:80])

    # The camera fails: the picture that is there stays
    tp.reset_world()
    server, c = printer()
    await tp.start_job(server)
    c._onemsg_due = 0.
    await to(server, 10)
    await quiet(c)

    async def none(*_a, **_k):
        return pn.SnapshotProblem("", "no answer")
    snap, c._fetch_snapshot = c._fetch_snapshot, none
    c._onemsg_due = 0.
    await to(server, 20)
    await quiet(c)
    check("no picture from the camera: the last one stays", all(
        "20%" in texts(m) and (m.get("photo") or m.get("attachments"))
        for m in W.messages.values()), W.messages)
    # With the light on for pictures: a new one with every update too, and
    # the light on for no longer than each picture takes
    c._fetch_snapshot = types.MethodType(type(c)._fetch_snapshot, c)
    light, taken = [], []

    @contextlib.asynccontextmanager
    async def on(_rush=False):
        light.append("on")
        yield True
        light.append("off")

    def camera(*_a):
        taken.append(len(light) % 2)
        return b"\xff\xd8" + b"%d" % len(taken) + b"\xff\xd9", ""

    async def own(*_a):
        return True
    # (three within a second here: each its own picture)
    with patched(pn, SNAPSHOT_SHARED=0.), patched(
            c, _picture=camera, _own_picture=own,
                 _light_wanted=lambda *_a, **_k: True,
                 snapshot_url="http://127.0.0.1/s",
                 _light=types.SimpleNamespace(on=on)):
        for pct in (30, 40, 50):
            c._onemsg_due = 0.
            await to(server, pct)
            await quiet(c)
            check(f"with the light for pictures: at {pct} % a new picture "
                  "and the current percent",
                  taken == [1] * (pct // 10 - 2) and all(
                      f"{pct}%" in texts(m) for m in W.messages.values()),
                  (taken, W.messages))
        check("...and the light on only while each is taken",
              light == ["on", "off"] * 3, light)
    await test_slow_camera()
    # No picture first, then one
    tp.reset_world()
    server, c = printer(("telegram",))
    snap, c._fetch_snapshot = c._fetch_snapshot, none
    await tp.start_job(server)
    c._onemsg_due = 0.
    await to(server, 10)
    await quiet(c)
    m = list(W.messages.values())[0]
    check("the first one without a picture says why",
          m["photo"] is None and "no answer" in m["text"], m)
    c._fetch_snapshot, c._onemsg_due = snap, 0.
    await to(server, 20)
    await quiet(c)
    check("...and gets one when there is one", bool(m["photo"])
          and "20%" in m["text"] and m["edits"] == 1, m)


async def test_slow_camera():
    print("A slow camera")
    tp.reset_world()
    server, c = printer(("telegram",))
    snap, gate, made = c._fetch_snapshot, asyncio.Event(), []

    async def slow(*_a, **_k):
        made.append(1)
        await gate.wait()
        return await snap()
    await tp.start_job(server)
    c._onemsg_due = 0.
    await to(server, 10)
    await quiet(c)
    m = list(W.messages.values())[0]
    c._fetch_snapshot = slow
    c._onemsg_due = 0.
    await to(server, 20)
    await parts.pause(0.1)
    await to(server, 26)
    check("...is waited for", "10%" in m["text"], m["text"])
    # A pause meanwhile isn't
    await c._onemsg_update(c._onemsg_now(), False, True)
    check("...but a pause is said at once, with the current percent",
          "Paused" in m["text"] and "26%" in m["text"], m["text"])
    gate.set()
    await quiet(c)
    check("the picture there: the percent is the one at that moment",
          "26%" in m["text"] and "Paused" not in m["text"], m["text"])
    # One that doesn't answer in time: the text goes without it
    gate.clear()
    with patched(pn, LIVE_PICTURE=0.1):
        for pct in (30, 40):
            c._onemsg_due = 0.
            await to(server, pct)
            await parts.pause(0.4)
            check(f"no picture in time: {pct} % all the same",
                  f"{pct}%" in m["text"], m["text"])
    check("...and never two waiting for the camera", len(made) == 2, made)
    dropped = []
    with patched(c, _drop_picture=dropped.append):
        gate.set()
        await quiet(c)
        await parts.pause(0.1)
    check("...the late one's file is removed", len(dropped) == 1, dropped)
    c._onemsg_due = 0.
    await to(server, 50)
    await quiet(c)
    check("...and the next update has a picture again", len(made) == 3
          and "50%" in m["text"], (made, m["text"]))


def test_settings():
    print("The setting")
    env = st.Env({})
    s = st._defaults("U1")
    check("off by default", s["progress_update"] is False)
    s.update(enabled=True, destinations=[
        dict(st.new_destination("telegram", "a"), secret=TG,
             telegram_chat="5", name="A"),
        dict(st.new_destination("ntfy", "b"), topic="u1", name="B",
             server="https://ntfy.example.com")])
    s["rows"]["progress"].update(enabled=True, to=["a", "b"])
    out = st.render_options(s, env)
    check("off: as before, both at each percentage",
          out["progress_25_names"] == "A\nB" and "progress_live" not in out,
          out.keys())
    s["progress_update"] = True
    out = st.render_options(s, env)
    check("on: Telegram gets the message, ntfy the percentages",
          out["progress_live_names"] == "A"
          and all(out[f"progress_{m}_names"] == "B" for m in (25, 50, 75))
          and "tgram" not in out["progress_25"], out)
    s["rows"]["progress"]["to"] = ["a"]
    out = st.render_options(s, env)
    check("only Telegram: no percentages", "progress_25" not in out
          and "progress_live" in out, out)


async def main():
    test_settings()
    await test_print()
    await test_ends()
    await test_trouble()
    await test_restart()
    await test_connection_lost()
    await test_choices()
    print(f"\n{_passes} passed, {_failures} failed")
    return 1 if _failures else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
