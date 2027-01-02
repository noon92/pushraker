#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/paxx12-snapmaker-u1/SnapmakerU1-Extended-Firmware
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

# Offline regression tests for Push Notifications: the Moonraker component
# (against a stand-in Moonraker, Spoolman and fake services) and
# notifications-config.py (validation, generated Moonraker and Klipper
# config). Needs Python 3.9+, requests and Pillow; no printer or network.
#
#   python3 overlays/firmware-extended/42-feature-notifications/test/notifications_test.py
#
# Exits non-zero if any check fails.

import asyncio
import base64
import datetime
import logging
import copy
import email
import hashlib
import importlib.util
import json
import os
import re
import zipfile
import io
import shutil
import smtplib
import sys

# The build copies root/ as it is: no bytecode left in it by a test run
sys.dont_write_bytecode = True
import tempfile
import threading
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "..", "src")
sys.path.insert(0, HERE)
import parts  # noqa: E402

_passes = 0
_failures = 0
# Every notification sent also renders its default template; they must
# match (see parity_report)
os.environ["PUSHRAKER_PARITY"] = "1"
# (tests never send to the project's real diagnostics relay)
os.environ["PUSHRAKER_DIAG_RELAY"] = "none"


# (nor to anywhere else but this computer)
parts.stay_here()


def _no_to(rows):
    """Rows without their destinations (the page's view fills them in)."""
    return {k: {f: x for f, x in v.items() if f != "to"}
            for k, v in rows.items()}


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}" + (f": {detail}" if detail else ""))


# ---- stand-in Moonraker ----------------------------------------------------

WORK = tempfile.mkdtemp(prefix="notifications_test_")


def printer_chosen(data=None):
    """As after Pushraker › Printer's Save & Apply: the tests' printer
    installs have their printer chosen (a fresh install, before that,
    downloads no harness: tested on its own)."""
    d = os.path.join(data or os.path.join(WORK, "data"), "pushraker")
    os.makedirs(d, exist_ok=True)
    open(os.path.join(d, "printer_set"), "w").close()


printer_chosen()
printer_chosen(os.path.join(WORK, "olddata"))
PKG = os.path.join(WORK, "moonraker")
os.makedirs(os.path.join(PKG, "components"))
open(os.path.join(PKG, "__init__.py"), "w").close()
open(os.path.join(PKG, "components", "__init__.py"), "w").close()
with open(os.path.join(PKG, "common.py"), "w") as f:
    f.write('''from enum import Enum
class KlippyState(Enum):
    DISCONNECTED = 1; STARTUP = 2; READY = 3; ERROR = 4; SHUTDOWN = 5
class JobEvent(Enum):
    STANDBY = 1; STARTED = 2; PAUSED = 3; RESUMED = 4
    COMPLETE = 5; CANCELLED = 6; ERROR = 7
    def __str__(self): return self.name.lower()
    @property
    def finished(self): return self.value >= 5
    @property
    def aborted(self): return self.value >= 6
    @property
    def is_printing(self): return self.value in (2, 4)
''')
sys.path.insert(0, WORK)
sys.path.insert(0, SRC)

from moonraker.common import JobEvent  # noqa: E402
import pushraker.component as pn  # noqa: E402
from pushraker import extensions as _extensions  # noqa: E402
from pushraker import lowprio as _lowprio  # noqa: E402

# Work "in threads" runs in place here (Loop below), so notifications come
# out in a set order; the low-priority threads have their own test
# (test_lowprio.py)
_lowprio.USE_POOL = False


def _ext(ext_id):
    """A harness or plugin module (loaded from harnesses/, plugins/)."""
    return _extensions.REGISTRY.module(ext_id)


pn.SEND_RETRY_DELAYS = (0.2, 0.2, 0.2, 0.2)
# (tried on for minutes after those: tests/test_review_core.py)
pn.SEND_LATER_FOR = 0.
pn.INTERNET_POLL = 0.05
# The tests never ask the internet (the no-internet test sets its own)
pn.has_internet = lambda *a: True
# (this computer's own clock: right, whatever it says of it)
pn.clocks.synchronized = lambda: True
# The tests' own sends (delivery, not contents): no template to match
pn.PushNotifications._send_unchecked = \
    lambda self, *a, **k: self._send(*a, key="_", **k)
pn.CONSOLE_GROUP = 0.05
# Camera discovery probes 127.0.0.1: never on the machine running the tests
# (test_discovered_cameras drives it)
DISCOVERED = {}
pn.FIND_CAMERAS = lambda known=(), *a, **k: {
    n: c for n, c in DISCOVERED.items()
    if not any(pn.discover.same_url(c["snapshot"], x) for x in known)}
# Moonraker webcams' snapshots: a picture unless a test says not
BAD_SNAPSHOTS = set()
pn.PROBE_IMAGE = lambda url, *a, **k: url not in BAD_SNAPSHOTS
# The same for the web pages (test_web_pages drives it)
WEB_PAGES = []
WEB_SKIPS = []
pn.FIND_WEB_PAGES = lambda skip=(): (WEB_SKIPS.append(list(skip)),
                                     list(WEB_PAGES))[1]
RANK_RED = 2
CONSOLE = []
pn.PAUSE_SNAPSHOT_DELAY = 0.1
pn.FILAMENT_POLL = 0.2
pn.SEND_GAP = {}       # tested on its own in test_send_gap
# The machine's uptime and boot ID: long up (no Printer on) unless a test
# says otherwise (test_printer_on)
pn.UPTIME_PATH = os.path.join(WORK, "uptime")
pn.BOOT_ID_PATH = os.path.join(WORK, "boot_id")


def set_boot(uptime, boot_id="boot-1"):
    with open(pn.UPTIME_PATH, "w") as f:
        f.write(f"{uptime} 0.00\n")
    with open(pn.BOOT_ID_PATH, "w") as f:
        f.write(boot_id + "\n")


set_boot(100000.)

STATE = {}
GCODE = []
META = {}
SPOOLS = {}
SECRETS = {}


class Loop:
    def create_task(self, coro):
        return asyncio.get_event_loop().create_task(coro)

    async def run_in_thread(self, fn, *args):
        return fn(*args)


class Meta:
    def get(self, key, default=None):
        return dict(META)


GCODES = tempfile.mkdtemp(prefix="gcodes_", dir=WORK)


class FileManager:
    def get_metadata_storage(self):
        return Meta()

    def get_directory(self, root):
        if root == "config":
            return os.path.join(WORK, "data", "config")
        return GCODES


class Klippy:
    async def query_objects(self, objs, default=None):
        return {k: copy.deepcopy(STATE.get(k, {})) for k in objs}

    async def subscribe_objects(self, objs, cb, default=None):
        return {k: copy.deepcopy(STATE.get(k, {})) for k in objs}

    async def get_object_list(self, default=None):
        return list(STATE) + ["gcode_macro _PUSHRAKER_HOOKS"]

    async def run_gcode(self, script, default=None):
        GCODE.append(script)


class Resp:
    def __init__(self, code, data):
        self.status_code = code
        self._data = data

    def json(self):
        return self._data


class Http:
    async def get(self, url, enable_cache=False):
        sid = int(url.rstrip("/").rsplit("/", 1)[1])
        spool = SPOOLS.get(sid)
        return Resp(200, copy.deepcopy(spool)) if spool else Resp(404, None)


class Server:
    def __init__(self):
        self.handlers = {}
        self.remote = {}

    def get_event_loop(self):
        return Loop()

    def register_event_handler(self, name, fn):
        self.handlers[name] = fn

    def send_event(self, name, *args):
        if name == "server:gcode_response":
            CONSOLE.append(args[0])

    def register_remote_method(self, name, fn):
        self.remote[name] = fn

    def register_endpoint(self, path, methods, handler, transports=None,
                          wrap_result=True, content_type=None,
                          auth_required=True):
        # current Moonraker's keywords (the old one: up to wrap_result)
        self.endpoints = getattr(self, "endpoints", {})
        self.endpoints[path] = handler
        self.endpoint_kw = getattr(self, "endpoint_kw", {})
        self.endpoint_kw[path] = dict(
            transports=transports, wrap_result=wrap_result,
            content_type=content_type, auth_required=auth_required)

    class error(Exception):
        def __init__(self, message, status=500):
            super().__init__(message)
            self.status_code = status

    def lookup_component(self, name, default=None):
        extra = getattr(self, "extra_components", {})
        if name in extra:
            return extra[name]
        return {"klippy_apis": Klippy(), "file_manager": FileManager(),
                "http_client": Http()}.get(name, default)

    def get_app_args(self):
        return {"data_path": os.path.join(WORK, "data"),
                "config_file": os.path.join(WORK, "data", "config",
                                            "moonraker.conf")}


class WebRequest(pn.door.Inside):
    def __init__(self, action, args=None):
        self.action, self.args = action, args or {}

    def get_action(self):
        return self.action

    def get_args(self):
        return self.args


class Webcam:
    def __init__(self, name, snapshot, stream, enabled=True, service="mjpegstreamer-adaptive"):
        self.name, self.snapshot_url, self.stream_url = name, snapshot, stream
        self.enabled = enabled
        self.service = service

    async def get_snapshot_url(self, convert_local=False):
        # As Moonraker does: a partial URL on its default host
        return self.snapshot_url if "://" in self.snapshot_url \
            else "http://127.0.0.1/" + self.snapshot_url.lstrip("/")


class Webcams:
    def __init__(self, cams):
        self.cams = cams

    def get_webcams(self):      # sync in Moonraker (0.9+)
        return {c.name: c for c in self.cams}


class Spoolman:
    spoolman_url = "http://spoolman:7912/api"   # as Moonraker sets it


class Config:
    error = Exception

    def __init__(self, server, values):
        self.server = server
        self.values = values

    def get_server(self):
        return self.server

    def get_name(self):
        return "pushraker"

    def get(self, key, default=None):
        return self.values.get(key, default)

    def getint(self, key, default=None, **_kw):
        return int(self.values.get(key, default))

    def getfloat(self, key, default=None, **_kw):
        return float(self.values.get(key, default))

    def getboolean(self, key, default=None, **_kw):
        v = self.values.get(key, default)
        return v if isinstance(v, bool) else str(v).lower() == "true"

    def gettemplate(self, key, default=None, **_kw):
        # Moonraker renders {secrets.<section>.<name>} from its secrets file
        value = str(self.values.get(key, default))

        class T:
            def render(self_):
                return re.sub(r"\{secrets\.notifications\.(\w+)\}",
                              lambda m: SECRETS.get(m.group(1), ""), value)
        return T()


# ---- fake services ---------------------------------------------------------

class FakeServer:
    headers = {}
    socket_connect_timeout = 1.
    socket_read_timeout = 1.

    def send(self, *_args, **_kw):
        return True


class FakeService:
    """A stand-in for a sender: records what was sent, fails the first `fail`
    attempts, takes `delay` seconds per attempt."""

    def __init__(self, log, channel, fail=0, delay=0.0, why=""):
        self.log, self.channel, self.fail, self.delay = log, channel, fail, delay
        self.why = why      # what a sender would log on a failure
        self.srv = FakeServer()

    def __iter__(self):
        return iter([self.srv])

    async def async_notify(self, body, title, attach=None, notify_type=None):
        await asyncio.sleep(self.delay)
        ok = self.fail <= 0
        self.fail -= 1
        if not ok and self.why:
            getattr(self.srv, "_pushraker_msgs", []).append(self.why)
        self.log.append(dict(channel=self.channel, title=title, body=body,
                             attach=attach, ok=ok, t=time.monotonic(),
                             headers=dict(self.srv.headers)))
        return ok


def snapshot_file():
    from PIL import Image
    d = tempfile.mkdtemp(prefix="snap_", dir=WORK)  # the component deletes d
    p = os.path.join(d, "snapshot.jpg")
    Image.new("RGB", (64, 48), (40, 160, 200)).save(p)
    return p


def make(values, services):
    """A component with fake services: services = {row: [(channel, fake,
    email)]}."""
    server = Server()
    # Only this test's component reports pushraker errors, afresh
    if pn.ErrorLog.installed is not None:
        pn.ErrorLog.installed.components.clear()
    pn._ERRORS_SEEN.clear()
    os.makedirs(os.path.join(WORK, "data"), exist_ok=True)
    for state in (".pushraker.json", ".push_notifications.json"):
        state = os.path.join(WORK, "data", state)
        if os.path.exists(state):
            os.remove(state)
    c = pn.PushNotifications(Config(server, dict(
        dict(name="U1", settle_time="0.1", settings="options"), **values)))
    c.rows = {rid: ("snapshot" if not rid.startswith(("filament", "spool", "slot"))
                    else "spool",
                    [pn.Destination(ch, fake, em) for ch, fake, em in dests])
              for rid, dests in services.items()}

    async def snap(*_a, **_k):
        return snapshot_file()
    c._fetch_snapshot = snap
    c._thumbnail = lambda *_a: None
    return server, c


def ps(state, filename="Benchy.gcode", **kw):
    d = dict(state=state, filename=filename, print_duration=600, info={})
    d.update(kw)
    return d


async def start_job(server, filename="Benchy.gcode"):
    STATE["print_stats"] = ps("printing", filename)
    STATE["virtual_sdcard"] = {"file_position": 1000, "progress": 0}
    await server.handlers["server:klippy_ready"]()
    await server.handlers["job_state:state_changed"](
        JobEvent.STARTED, {}, STATE["print_stats"])


async def came(cond, limit=20.):
    """Until it's so, for at most `limit` seconds: on a busy computer what
    takes a moment takes longer. The check after it is what says."""
    end = time.monotonic() + limit
    while not cond() and time.monotonic() < end:
        await asyncio.sleep(0.02)


async def told(log, n, more):
    """The `n` notifications that are due, however long a busy computer
    takes to draw their pictures (Pushraker draws a spool picture before it
    sends: well under a second here, seconds with other work on every
    core), then `more` seconds in which one too many would show itself.
    A fixed wait instead took a late one for a missing one, and let it
    land in the next check's log."""
    await came(lambda: len(log) >= n)
    await parts.pause(more)


def push_dest(provider="ntfy", **kw):
    """Settings with one push destination (and nothing else to send to)."""
    return [dict(pn.cfgmod.new_destination(provider, "push"), **kw)]


def reset_world():
    STATE.clear()
    STATE.update(print_stats={}, virtual_sdcard={}, print_task_config={},
                 webhooks={"state": "ready"})
    META.clear()
    META.update(gcode_start_byte=1000, gcode_end_byte=11000,
                estimated_time=3600)
    SPOOLS.clear()
    # (a new world: not the last one's print, which a component that
    # starts would take for the print it followed before a restart)
    try:
        os.remove(os.path.join(WORK, "data", "pushraker", "print.json"))
    except OSError:
        pass


# ---- component tests -------------------------------------------------------

async def test_order_and_priority():
    print("Send order and priority")
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({}, {r: [("ntfy", ntfy, False)] for r in
                          ("paused", "resumed", "progress_25", "error")})
    await start_job(server)
    # paused waits for its snapshot; resumed happens right after (a pause
    # that is over before its picture isn't told: test_review_core.py)
    await server.handlers["job_state:state_changed"](
        JobEvent.PAUSED, {}, ps("paused"))
    await asyncio.sleep(pn.PAUSE_SNAPSHOT_DELAY + 0.02)
    await server.handlers["job_state:state_changed"](
        JobEvent.RESUMED, {}, ps("printing"))
    await parts.pause(0.6)
    titles = [e["title"] for e in log]
    check("paused arrives before resumed",
          titles[:2] == ["⏸️ U1 print paused", "▶️ U1 print resumed"], titles)

    # A status notification that is retrying doesn't hold up a fault
    log.clear()
    ntfy.fail = 2
    c._spawn(c._send_unchecked("progress_25", "⏳ U1 25%", "Benchy"))
    await asyncio.sleep(0.05)
    c._spawn(c._send_unchecked("error", "⚠️ U1 Error: fault", "Benchy\ncode"))
    await parts.pause(1.0)
    sent = [e["title"] for e in log if e["ok"]]
    check("fault goes ahead of a retrying status notification",
          sent[:2] == ["⚠️ U1 Error: fault", "⏳ U1 25%"], sent)


async def test_failing_destination_holds_nothing():
    print("A failing destination doesn't hold up the others' next sends")
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    hook = FakeService(log, "webhook", fail=99)
    server, c = make({}, {"macro_default": [("ntfy", ntfy, False),
                                            ("webhook", hook, False)]})
    for n in (1, 2, 3):
        c._spawn(c._send_unchecked("macro_default", f"#{n}", "x"))
    await parts.pause(0.3)
    sent = [e["title"] for e in log if e["channel"] == "ntfy" and e["ok"]]
    check("ntfy sends #1, #2, #3 at once while the webhook still retries #1",
          sent == ["#1", "#2", "#3"], sent)
    await parts.pause(1.2)


async def test_expiry_and_independence():
    print("Expiry, retries, independent services")
    reset_world()
    pn.STATUS_EXPIRY = 0.3
    log = []
    ntfy = FakeService(log, "ntfy", fail=99)
    mail = FakeService(log, "email")
    server, c = make({}, {"progress_25": [("ntfy", ntfy, False)],
                          "complete": [("ntfy", ntfy, False),
                                       ("email", mail, True)]})
    await start_job(server)
    c._spawn(c._send_unchecked("progress_25", "⏳ U1 25%", "Benchy"))
    c._spawn(c._send_unchecked("complete", "✅ U1 complete", "Benchy"))
    await parts.pause(2.05)
    tries = [e for e in log if e["channel"] == "ntfy"
             and e["title"].endswith("25%")]
    check("an expired status notification stops retrying",
          1 <= len(tries) < 4, f"{len(tries)} attempts")
    done = [e for e in log if e["channel"] == "ntfy"
            and e["title"].endswith("complete")]
    # (by their order, not by the clock: a busy computer is slower)
    mails = [e for e in log if e["channel"] == "email"]
    check("email isn't held up by a failing push service",
          len(mails) == 1 and len(done) > 1 and mails[0]["t"]
          < done[1]["t"], (mails, done))
    check("complete keeps retrying (never expires): five attempts",
          len(done) == 5, f"{len(done)} attempts")
    check("last attempt is sent without the image",
          done and done[-1]["attach"] is None and done[0]["attach"])
    pn.STATUS_EXPIRY = 300.


async def test_history():
    print("Notification history")
    reset_world()
    from pushraker import history as hm
    log = []
    ok_svc = FakeService(log, "ntfy")
    bad = FakeService(log, "webhook", fail=99, why="502 Bad Gateway")
    server, c = make({}, {"complete": [("ntfy", ok_svc, False),
                                       ("webhook", bad, False)]})
    folder = tempfile.mkdtemp(dir=WORK)
    c.history = hm.History(folder, 9)

    async def no_parity(*_a, **_k):
        return None
    c._parity = no_parity       # (texts of its own, not the template's)
    await c._send("complete", "✅ U1 Print complete", "Benchy",
                  snapshot=snapshot_file(), snapshot_ready=True)
    await parts.pause(0.3)
    got = await c._ep_history(WebRequest("GET", {}))
    e = got["entries"][0] if got["entries"] else {}
    sends = {s["type"]: s for s in e.get("sends", [])}
    check("a notification kept: its title, text, picture and each "
          "destination's send", len(got["entries"]) == 1
          and e["title"] == sends.get("ntfy", {}).get("title")
          and e["title"] in [x["title"] for x in log]
          and e["label"] == "Print complete"
          and sends.get("ntfy", {}).get("ok") and sends["ntfy"]["picture"]
          and sends["ntfy"]["tries"] == 1 and got["size"] > 0, e)
    check("...a send that failed: its tries, why, and each attempt",
          not sends.get("webhook", {}).get("ok")
          and sends["webhook"]["tries"] == 1 + len(pn.SEND_RETRY_DELAYS)
          and len(sends["webhook"]["log"]) >= 2, sends.get("webhook"))
    pic = await c._ep_history(WebRequest("POST", {
        "action": "picture", "id": e["id"], "name": e["pictures"][0]}))
    check("...its picture, as a data URL",
          pic["image"].startswith("data:image/"))
    try:
        await c._ep_history(WebRequest("POST", {
            "action": "picture", "id": e["id"], "name": "../entry.json"}))
        check("...only its own pictures", False)
    except server.error:
        check("...only its own pictures", True)
    for i in range(12):
        await c._send("complete", f"n{i}", "x")
    await parts.pause(0.5)
    got = await c._ep_history(WebRequest("GET", {}))
    ids = [x["id"] for x in got["entries"]]
    check("the newest 9 kept, newest first", len(ids) == 9
          and ids == sorted(ids, reverse=True)
          and e["id"] not in ids, ids)
    other = hm.History(tempfile.mkdtemp(dir=WORK))      # another printer
    keep_dir = tempfile.mkdtemp(dir=WORK)
    hm.load_keep(keep_dir)
    got = await c._ep_history(WebRequest("POST", {"action": "keep",
                                                  "keep": 0}))
    check("Keep (Pushraker's, every printer's) off: none kept, saved",
          not c.history.entries() and not c.history.on and not other.on
          and open(os.path.join(keep_dir, "history_keep")).read().split()[0]
          == "0", got.get("keep"))
    # The size limit: the oldest beyond it go, the newest always stays
    big = hm.History(tempfile.mkdtemp(dir=WORK), keep=27)
    for i in range(4):
        d = os.path.join(big.folder, "%013d-%03d" % (1700000000000 + i, 0))
        os.makedirs(d)
        with open(os.path.join(d, "p.jpg"), "wb") as f:
            f.write(b"x" * (2 * 1024 * 1024))
    was_mb = hm.MB
    hm.MB = 5
    big.prune()
    left = big._ids()
    hm.MB = was_mb
    got2 = await c._ep_history(WebRequest("POST", {"action": "keep",
                                                   "keep": 0, "mb": 20}))
    check("history over its MB limit: the oldest removed (4 of 2 MB at 5 "
          "MB: the newest 2 stay); the limit saved beside Keep",
          left == ["1700000000003-000", "1700000000002-000"]
          and got2.get("mb") == 20
          and open(os.path.join(keep_dir, "history_keep")).read().split()
          [:2] == ["0", "20"], (left, got2.get("mb")))
    hm.MB = hm.MB_DEFAULT
    # One History: the system notifications told apart, cleared apart
    mix = hm.History(tempfile.mkdtemp(dir=WORK), keep=27)
    for i, rid in enumerate(("complete", "pushraker_update", "started")):
        d = os.path.join(mix.folder, "%013d-%03d" % (1700000000000 + i, 0))
        os.makedirs(d)
        with open(os.path.join(d, "entry.json"), "w") as f:
            json.dump({"id": os.path.basename(d), "rid": rid,
                       "time": 1700000000 + i}, f)
    c0 = mix.counts()
    w0 = mix.would_delete(9, 5), mix.would_delete(0, 5)
    mix.clear("system")
    c1 = [e["rid"] for e in mix.entries()]
    mix.clear("own")
    check("history: system notifications counted and cleared apart from "
          "the printer's own; a smaller Keep says how many it deletes",
          c0 == {"own": 2, "system": 1} and c1 == ["started", "complete"]
          and not mix.entries() and w0 == (0, 3), (c0, c1, w0))
    await c._send("complete", "not kept", "x")
    await parts.pause(0.3)
    check("...and none stored", not c.history.entries())
    for bad_args in ({"keep": 501}, {"keep": "ten"}, {"keep": -1},
                     {"keep": 30, "mb": 201}, {"keep": 30, "mb": 0}):
        try:
            await c._ep_history(WebRequest("POST", dict(bad_args,
                                                        action="keep")))
            check(f"...on a printer, {bad_args} refused", False)
        except server.error:
            check(f"...on a printer, {bad_args} refused", True)
    got = await c._ep_history(WebRequest("POST", {"action": "keep",
                                                  "keep": "500", "mb": 200}))
    check("...any number up to 500 notifications and 200 MB",
          got["keep"] == 500 and got["mb"] == 200
          and got["cap"] == (500, 200), (got["keep"], got["mb"]))
    got = await c._ep_history(WebRequest("POST", {
        "action": "keep", "keep": 2000, "mb": 900, "clamp": True}))
    check("...a restore asking for more: the most allowed",
          got["keep"] == 500 and got["mb"] == 200)
    await c._ep_history(WebRequest("POST", {"action": "keep", "keep": 27,
                                            "mb": 5}))
    await c._send("complete", "kept", "x")
    await parts.pause(0.3)
    got = await c._ep_history(WebRequest("GET", {}))
    check("every printer's together (Pushraker › General)",
          got["totals"]["count"] >= 1 and got["totals"]["size"] >= got["size"],
          got["totals"])
    await c._ep_history(WebRequest("POST", {"action": "clear"}))
    check("Clear history: this printer's gone", not c.history.entries())
    e2 = other.start("complete", "complete", "x", "t", "b", [])
    other.finish(e2)
    await c._ep_history(WebRequest("POST", {"action": "clear", "all": True}))
    check("...Clear history for every printer: theirs too",
          not other.entries())
    got = c._hist_received("macro_high", {
        "title": "Spaghetti", "message": "Box Riser", "priority": "high",
        "source": "Obico", "webhook": True})
    got2 = c._hist_received("custom_bed", {
        "name": "bed", "trigger": "webhook", "where": "Box Riser",
        "source": "Obico", "webhook": True, "_at": 1})
    check("an incoming notification: where it came from and what it said; "
          "a custom one called by name: its values; nothing for others",
          got == {"from": "Incoming webhook: Obico", "title": "Spaghetti",
                  "message": "Box Riser", "priority": "high"}
          and got2 == {"from": "Incoming webhook: Obico",
                       "values": {"where": "Box Riser"}}
          and c._hist_received("complete", {}) is None, (got, got2))
    check("its source, for the history's line",
          pn.hist_source({"source": "Obico", "webhook": True})
          == {"kind": "webhook", "name": "Obico"}
          and pn.hist_source({"source": "gcode", "webhook": False})
          == {"kind": "gcode"} and pn.hist_source({}) is None)
    await c._send("complete", "Spaghetti", "Box Riser",
                  event={"source": "Obico", "webhook": True})
    await parts.pause(0.4)
    got = await c._ep_history(WebRequest("GET", {}))
    check("...kept with the notification",
          got["entries"] and got["entries"][0].get("source")
          == {"kind": "webhook", "name": "Obico"},
          got["entries"][:1])
    # The history page: only the page shown is read
    paged = hm.History(tempfile.mkdtemp(dir=WORK), keep=500)
    for i in range(30):
        d = os.path.join(paged.folder, "%013d-%03d" % (1700000000000 + i, 0))
        os.makedirs(d)
        with open(os.path.join(d, "entry.json"), "w") as f:
            json.dump({"id": os.path.basename(d), "time": 1700000000 + i,
                       "rid": "pushraker_error" if i % 3 == 0
                       else "complete"}, f)
        if i >= 15:
            open(os.path.join(d, "rid." + ("pushraker_error" if i % 3 == 0
                                           else "complete")), "w").close()
    paged.index()       # the ones from before rid files: read once, marked
    reads = []
    real_read = paged.read

    def counting(ident):
        reads.append(ident)
        return real_read(ident)
    paged.read = counting
    was_h, c.history = c.history, paged
    got = await c._ep_history(WebRequest("GET", {"page": 1, "per": 9}))
    check("one page of the history: only its entries are read",
          len(reads) == 9 and [e["id"] for e in got["entries"]] == reads
          and got["page"] == 1 and got["pages"] == 4 and got["count"] == 30
          and got["counts"] == {"sys": 10, "own": 20}, (len(reads), got.get("count")))
    reads.clear()
    got = await c._ep_history(WebRequest("GET", {"filter": "sys",
                                                 "per": 9}))
    check("...a filter is chosen without reading the rest",
          len(reads) == 9 and got["count"] == 10 and got["pages"] == 2
          and all(e["rid"] == "pushraker_error" for e in got["entries"]),
          (len(reads), got.get("count")))
    reads.clear()
    got = await c._ep_history(WebRequest("GET", {"page": 99, "per": 9}))
    check("...a page past the end: the last one",
          got["page"] == 3 and len(got["entries"]) == 3)
    check("...entries from before rid files got theirs",
          all(any(n.startswith("rid.") for n in os.listdir(
              os.path.join(paged.folder, i))) for i in paged._ids()))
    c.history = was_h
    # A printer's Enable notification history off: its own deleted, no
    # more kept; the system notifications still kept
    c.settings["history_enabled"] = False
    await c._history_own()
    await c._send("complete", "not kept", "x")
    sysn = c.history.start("pushraker_error", "pushraker_error", "x", "t",
                           "b", [])
    c.history.finish(sysn)
    await parts.pause(0.3)
    left = [e["rid"] for e in c.history.entries()]
    check("Enable notification history off: the printer's own deleted and "
          "none kept, the system notifications still kept",
          left == ["pushraker_error"], left)
    c.settings["history_enabled"] = True
    await c._history_own()
    hm.load_keep(tempfile.mkdtemp(dir=WORK))


async def test_diagnostics_ready():
    print("Diagnostics ready")
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({}, {"pushraker_diagnostics": [("ntfy", ntfy, False)]})
    ok = await c.diagnostics_ready({
        "name": "pushraker-diagnostics-P-2026-12-21-1500.zip",
        "size": 48 * 1048576,
        "url": "http://10.0.0.5/server/files/logs/pushraker-diagnostics-P-"
               "2026-12-21-1500.zip"})
    await parts.pause(0.2)
    got = [(e["title"], e["body"]) for e in log if e["ok"]]
    check("Diagnostics ready: sent, with the file, its size, its link and "
          "how long it's kept", ok and len(got) == 1
          and "diagnostics ready" in got[0][0]
          and "(48 MB)" in got[0][1] and "Download: http://" in got[0][1]
          and "24 hours" in got[0][1], got)
    # Pushraker's own: no printer's name in the title (a download can be
    # Pushraker's alone)
    check("...titled \"Pushraker diagnostics ready\", no printer's name",
          got and got[0][0] == "📦 Pushraker diagnostics ready",
          got and got[0][0])
    log.clear()
    ok = await c.diagnostics_ready(None)
    check("...nothing when there's no file", not ok and not log)


async def test_hardware_found():
    print("New supported hardware detected")
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({}, {"pushraker_hardware": [("ntfy", ntfy, False)]})
    reg = pn.extensions.REGISTRY
    was_dir = reg.install_dir
    reg.install_dir = tempfile.mkdtemp()
    found = [{"id": "happy_hare", "name": "Happy Hare", "installed": False}]
    real = reg.suggestions
    try:
        reg.suggestions = lambda objs, on=True: [] if "happy_hare" not in objs \
            else found
        await c._hardware_check(["toolhead"])
        await c._hardware_check(["toolhead"])
        await parts.pause(0.2)
        check("a printer seen the first time: only remembered (onboarding "
              "asked about it)", not log, log)
        await c._hardware_check(["toolhead", "happy_hare"])
        await parts.pause(0.3)
        got = [(e["title"], e["body"]) for e in log if e["ok"]]
        check("hardware newly seen whose plugin isn't on: one notification, "
              "its plugin named", len(got) == 1
              and "new supported hardware detected" in got[0][0]
              and "Happy Hare plugin supports" in got[0][1], got)
        log.clear()
        await c._hardware_check(["toolhead", "happy_hare"])
        await parts.pause(0.2)
        check("...not again while it stays", not log, log)
        await c._hardware_check([])
        await parts.pause(0.2)
        check("...objects not read: nothing said, nothing forgotten",
              not log and reg.hardware_new("printer", ["happy_hare"]) == [], log)
        found[0]["installed"] = True
        await c._hardware_check(["toolhead"])
        await c._hardware_check(["toolhead", "happy_hare"])
        await parts.pause(0.2)
        check("...gone and back with its plugin on: nothing to say",
              not log, log)
        # Removed from this printer on purpose: its hardware coming back
        # stays quiet; put back, it's reported again
        found[0]["installed"] = False
        reg.hardware_decline("printer", "happy_hare", True)
        await c._hardware_check(["toolhead"])
        await c._hardware_check(["toolhead", "happy_hare"])
        await parts.pause(0.2)
        check("a plugin removed on purpose: its hardware coming back stays "
              "quiet", not log, log)
        reg.hardware_decline("printer", "happy_hare", False)
        # Two found together: one notification naming both
        found[:] = [{"id": "happy_hare", "name": "Happy Hare",
                     "installed": False},
                    {"id": "afc", "name": "AFC", "installed": False}]
        reg.suggestions = lambda objs, on=True: [] if "happy_hare" not in objs \
            else found
        await c._hardware_check(["toolhead"])
        await c._hardware_check(["toolhead", "happy_hare"])
        await parts.pause(0.3)
        got = [e["body"] for e in log if e["ok"]]
        check("two found together: one notification, both named",
              len(got) == 1 and "Happy Hare and AFC plugins support"
              in got[0], got)
    finally:
        reg.suggestions = real
        reg.install_dir = was_dir


async def test_pushraker_update():
    print("Pushraker updates")
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({}, {"pushraker_update": [("ntfy", ntfy, False)]})
    pn.selfupdate.load_auto(tempfile.mkdtemp())
    prios = []
    real = c._at_priority
    c._at_priority = lambda rid, d, p=None, *a: (prios.append(p),
                                                 real(rid, d, p, *a))[1]
    info = {"latest": "99.0.0", "date": "2026-12-20", "security": False}
    sent = await c.pushraker_update(info)
    again = await c.pushraker_update(info)
    await parts.pause(0.3)
    got = [(e["title"], e["body"]) for e in log if e["ok"]]
    check("a newer Pushraker: one notification with its version and date, "
          "not again for the same version", sent and not again
          and len(got) == 1 and got[0][0] == "⬆️ Pushraker 99.0.0 available"
          and "99.0.0 (2026-12-20) is available" in got[0][1], got)
    log.clear()
    info["security"] = True
    sent = await c.pushraker_update(info)
    again = await c.pushraker_update(info)
    await parts.pause(0.3)
    got = [e["body"] for e in log if e["ok"]]
    check("told already, and only then marked as a security update: once "
          "more, saying so", sent and not again and len(got) == 1
          and "security update" in got[0], got)
    log.clear()
    sent = await c.pushraker_update(
        {"latest": "99.0.1", "date": "", "security": True})
    await parts.pause(0.3)
    got = [e for e in log if e["ok"]]
    check("a security update: high priority, and says so",
          sent and prios and prios[-1] == "high" and got
          and "security update" in got[-1]["body"], (prios, got))
    log.clear()
    check("not newer than this one: nothing",
          not await c.pushraker_update({"latest": "0.0.1"}) and not log)
    c._at_priority = real


async def test_screen_follow():
    """The HelixScreen plugin's part on the printer's screen, once added
    there, follows the plugin: updated with it when it's older, removed
    with it; never added by an install; a failure is said, never
    raised."""
    print("HelixScreen follows its plugin")
    reset_world()
    server, c = make({}, {})
    state = {"helixscreen": True, "added": False, "by_hand": False,
             "current": False}
    done = []

    async def screen(req):
        if req.get_action() == "POST":
            done.append(req.get_args()["action"])
            if req.get_args()["action"] == "add":
                state.update(added=True, current=True)
            else:
                state.update(added=False)
        return dict(state)
    c._ep_screen = screen
    log = []
    await c.screen_follow("install", log)
    check("installing the plugin doesn't add it to the printer (that's "
          "the plugin's Settings, printer by printer)", done == [], done)
    state.update(added=True, current=True)
    await c.screen_follow("update", log)
    check("...an update when it's current: nothing", done == [], done)
    state["current"] = False
    await c.screen_follow("update", log)
    check("...older: updated", done == ["add"]
          and log[-1] == "U1: HelixScreen plugin updated", log)
    done.clear()
    await c.screen_follow("remove", log)
    check("...removed with the plugin", done == ["remove"], done)
    done.clear()
    await c.screen_follow("update", log)
    check("...not added to this printer: an update leaves it alone",
          done == [], done)

    async def broken(req):
        raise RuntimeError("the printer didn't answer")
    c._ep_screen = broken
    log.clear()
    await c.screen_follow("install", log)
    check("a failure is said, not raised",
          log and log[0].startswith("!! U1: HelixScreen:"), log)


async def test_toolhead_labels():
    print("Toolhead labels: as the printer names its toolheads")
    reset_world()
    server, c = make({}, {})
    check("no labels: Toolhead 1, 2", c._toolhead(0) == "Toolhead 1"
          and c._toolhead(1) == "Toolhead 2")
    c.printer.toolhead_labels = ("Right nozzle", "Left nozzle")
    check("a harness's labels: Right nozzle (0), Left nozzle (1)",
          c._toolhead(0) == "Right nozzle" and c._toolhead(1) == "Left nozzle"
          and c._toolhead(2) == "Toolhead 3")
    check("...in the template values (extruders.extruder1.label)",
          c._extruder_values(1, None, False)["label"] == "Left nozzle")
    import pushraker.templating as tpl
    check("...named under extruders, like filament and slot",
          tpl.jinja_name("extruder1.label") == "extruders.extruder1.label")
    c.printer.toolhead_labels = ()


async def test_reconnected():
    print("Connection lost / restored")
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({}, {"reconnected": [("ntfy", ntfy, False)]})
    c.reconnect_minutes = 10
    await c._on_reconnected(5 * 60)
    c._lost_announced = True                # (its Connection lost went)
    await c._on_reconnected(42 * 60)
    await parts.pause(0.4)
    titles = [e["title"] for e in log if e["ok"]]
    check("unreachable 5 min (under 10): nothing; 42 min: sent once",
          len(titles) == 1 and "reachable again" in titles[0], titles)
    # Its Connection lost held back (the hourly limit) or never sent:
    # no Connection restored either
    log.clear()
    await c._on_reconnected(42 * 60)
    await parts.pause(0.3)
    check("Connection lost not sent: no Connection restored", not log,
          [e["title"] for e in log])

    # Lost: after the minutes, one step above the row's priority
    log.clear()
    prios = []
    real = c._at_priority
    c._at_priority = lambda rid, d, p=None, *a: (prios.append(p),
                                                 real(rid, d, p, *a))[1]
    c.reconnect_minutes = 0.005             # 0.3 s
    c.reconnected_priority = "default"
    await c._on_connection_lost()
    await c._on_connection_lost()           # (still the one timer)
    await parts.pause(0.7)
    titles = [e["title"] for e in log if e["ok"]]
    check("Connection lost: sent once after the minutes",
          titles == ["🔗 U1 unreachable"], titles)
    check("...and Connection restored will follow it",
          c._lost_announced is True)
    check("...one priority step above the row's (default: high)",
          prios == ["high"], prios)
    await c._on_reconnected(60)             # (it answers again: that was told)
    await parts.pause(0.3)
    log.clear()
    await c._on_connection_lost()
    await asyncio.sleep(0.05)
    await c._on_reconnected(0.1)            # back before the minutes
    await parts.pause(0.5)
    check("back before the minutes: neither lost nor restored", not log,
          [e["title"] for e in log])
    c._at_priority = real
    # Lost again within the hour: not sent again
    log.clear()
    c._lost_sent_at = time.monotonic()
    c._lost_announced = False
    await c._on_connection_lost()
    await parts.pause(0.5)
    check("lost again within the hour: not sent again", not log,
          [e["title"] for e in log])
    await c._on_reconnected(42 * 60)
    await parts.pause(0.3)
    check("...nor its Connection restored", not log,
          [e["title"] for e in log])
    c._lost_sent_at = None
    # Closed (standalone: the printer removed, or Reset): its connection
    # closing after reads as lost; nothing is ever sent
    log.clear()
    await c.close()
    await c._on_connection_lost()
    await parts.pause(0.5)
    await c._on_reconnected(42 * 60)
    await parts.pause(0.2)
    check("closed: no Connection lost, nothing at all", not log,
          [e["title"] for e in log])


async def test_send_errors():
    print("Retries: wrong password, no internet; pushraker errors")
    reset_world()
    pn._ERRORS_SEEN.clear()
    log = []
    ntfy = FakeService(log, "ntfy", fail=99,
                       why="Failed to send ntfy notification: error=401")
    mail = FakeService(log, "email")
    server, c = make({}, {"complete": [("ntfy", ntfy, False)],
                          "pushraker_error": [("ntfy", ntfy, False),
                                              ("email", mail, True)]})
    await c._send_unchecked("complete", "✅ U1 complete", "Benchy")
    await parts.pause(0.3)
    tries = [e for e in log if e["channel"] == "ntfy"]
    check("a wrong password or token (401): one attempt, not retried",
          len(tries) == 1, f"{len(tries)} attempts")
    errs = [e for e in log if e["channel"] == "email"]
    check("...reported at once as a pushraker error, not through the "
          "destination that failed",
          # By email: "Pushraker error" the subject (never the printer's
          # name: not every error is a printer's), the title in the email
          len(errs) == 1 and errs[0]["title"] == "Pushraker error"
          and "Pushraker error" in errs[0]["body"]
          and "401" in errs[0]["body"],
          [(e["channel"], e["title"]) for e in log])
    check("...its text starts with the printer's name (one printer's own "
          "error; the title is Pushraker's)",
          errs and "U1: Couldn" in errs[0]["body"],
          errs and errs[0]["body"])

    # The same error again within the hour: not reported again; then with
    # the count
    log.clear()
    for _ in range(2):
        await c._send_unchecked("complete", "✅ U1 complete", "Benchy")
    await parts.pause(0.3)
    check("the same error within the hour: not reported again",
          not [e for e in log if e["channel"] == "email"])
    for k in pn._ERRORS_SEEN:
        pn._ERRORS_SEEN[k][0] -= pn.ERROR_EVERY + 1
    log.clear()
    await c._send_unchecked("complete", "✅ U1 complete", "Benchy")
    await parts.pause(0.3)
    errs = [e for e in log if e["channel"] == "email"]
    check("...after the hour: reported again, with how many times",
          len(errs) == 1 and "3 times since the last report" in
          errs[0]["body"], [e["body"] for e in errs])

    # Unreachable and no internet: the attempt isn't counted; taken again
    # once the internet is back
    pn._ERRORS_SEEN.clear()
    log.clear()
    ntfy.fail, ntfy.why = 1, "Connection refused"
    net = iter([False, False, True])
    real = pn.has_internet
    pn.has_internet = lambda *a: next(net, True)
    await c._send_unchecked("complete", "✅ U1 complete", "Benchy")
    pn.has_internet = real
    tries = [e for e in log if e["channel"] == "ntfy"]
    check("no internet: waited for it, then the same attempt again "
          "(sent at the second)",
          len(tries) == 2 and tries[-1]["ok"]
          and tries[1]["t"] - tries[0]["t"] < 0.2 + 0.15,
          [(e["ok"], round(e["t"] - tries[0]["t"], 2)) for e in tries])
    check("...not a pushraker error",
          not [e for e in log if e["channel"] == "email"])

    # A destination on this network: no internet check
    local = pn.Destination("ntfy", FakeService([], "ntfy"), False)
    local.ap.srv.host = "192.168.1.20"
    cloud = pn.Destination("discord", FakeService([], "discord"), False)
    check("a destination at a local address needs no internet; a cloud "
          "service does", pn.dest_is_local(local)
          and not pn.dest_is_local(cloud))

    # Errors nobody anticipated: any error pushraker logs is reported, from
    # the event loop or a thread; the same log line once an hour
    log.clear()
    ntfy.fail = 0
    logging.error("[pushraker] something unexpected: %s", "x")
    logging.error("[pushraker] something unexpected: %s", "y")
    await asyncio.get_running_loop().run_in_executor(
        None, lambda: logging.error("[pushraker] from a thread"))
    try:
        raise ValueError("bad value")
    except ValueError:
        logging.exception("[pushraker] crashed")
    logging.error("[pushraker] already reported", extra=pn.REPORTED)
    logging.getLogger("someone.else").error("not ours")
    await parts.pause(0.4)
    import html as _html
    bodies = [_html.unescape(re.sub(r"<[^>]+>", " ", e["body"]))
              for e in log if e["channel"] == "email"]
    check("any error pushraker logs is a pushraker error (a thread's too; "
          "with the exception); another program's isn't",
          len(bodies) == 4 and all(
              any(w in b for b in bodies) for w in (
                  "something unexpected: x", "something unexpected: y",
                  "crashed: ValueError: bad value", "from a thread"))
          and not any("not ours" in b for b in bodies), bodies)
    # Send Test: what fails is shown on the page and the console, not sent
    # as a pushraker error; and that stays inside the test
    log.clear()

    class Req:
        def get_args(self):
            return {}

    async def run_test(s):
        logging.error("[pushraker] test: webhook failed")
        return {}

    async def nothing():
        return None
    saved = (c.store, c._refresh, c._run_test, pn.cfgmod.validate,
             pn.cfgmod.dest_lookups)
    c.store, c._refresh, c._run_test = object(), nothing, run_test
    pn.cfgmod.validate = lambda *a: {}
    pn.cfgmod.dest_lookups = lambda s: None
    try:
        await c._ep_test(Req())
    finally:
        (c.store, c._refresh, c._run_test, pn.cfgmod.validate,
         pn.cfgmod.dest_lookups) = saved
    logging.error("[pushraker] after the test")
    await parts.pause(0.3)
    bodies = [_html.unescape(re.sub(r"<[^>]+>", " ", e["body"]))
              for e in log if e["channel"] == "email"]
    check("Send Test: a failure isn't a pushraker error; the next error "
          "after it is", len(bodies) == 1 and "after the test" in bodies[0],
          bodies)

    log.clear()
    pn._ERRORS_SEEN.clear()     # (more than the 5 an hour were sent above)
    for v in ("p", "q"):
        logging.error("[pushraker] the same line: %s", v)
    await parts.pause(0.3)
    check("...the same log line again within the hour: reported once",
          len([e for e in log if e["channel"] == "email"]) == 1)
    check("...on the printer the row isn't offered (it can't be cut off "
          "from itself)", "reconnected" in c._missing_services()
          if c._on_printer else True)


async def test_rate_limit():
    print("At most one every N minutes")
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({}, {"error": [("ntfy", ntfy, False)],
                          "warning": [("ntfy", ntfy, False)]})
    c.settings = dict(c.settings or pn.cfgmod.defaults("U1"))
    c.settings["templates"] = {"error": {"limit": 5}}
    # Made-up texts: not the parity check's business
    parity = len(pn.PARITY_LOG)
    for _ in range(3):
        await c._send("error", "⚠️ U1 Error: x", "code")
    await c._send("warning", "⚠️ U1 Warning: y", "code")
    await parts.pause(0.6)
    titles = [e["title"] for e in log if e["ok"]]
    errs = lambda: sum(t.startswith("⚠️ U1 Error") for t in titles)
    check("a notification limited to one every 5 minutes: sent once, "
          "the others dropped; another notification unaffected",
          errs() == 1 and sum(t.startswith("⚠️ U1 Warning")
                              for t in titles) == 1, titles)
    # One dropped that came with a picture of its own (an incoming
    # webhook's): the picture isn't left in the temp folder
    folder = tempfile.mkdtemp(prefix="pushraker_")
    picture = os.path.join(folder, "snapshot.jpg")
    with open(picture, "wb") as f:
        f.write(b"\xff\xd8picture")
    await c._send("error", "⚠️ U1 Error: x", "code", snapshot=picture,
                  snapshot_ready=True)
    left_behind = os.path.exists(folder)
    shutil.rmtree(folder, ignore_errors=True)
    check("...a dropped one's own picture is deleted", not left_behind)
    c._last_sent["error"] -= 301
    await c._send("error", "⚠️ U1 Error: x", "code")
    await parts.pause(0.3)
    titles = [e["title"] for e in log if e["ok"]]
    check("...and sent again once the 5 minutes are up", errs() == 2,
          titles)
    del pn.PARITY_LOG[parity:]
    s = pn.cfgmod.defaults("U1")
    v = pn.cfgmod.validate({"templates": {"error": {"limit": 10}}}, s, None)
    check("the limit saves (one of the choices), and is written to "
          "pushraker.conf", v["templates"]["error"]["limit"] == 10
          and any(ln.startswith("error_limit: 10")
                  for ln in pn.cfgmod.section_lines(v)),
          v["templates"].get("error"))
    try:
        pn.cfgmod.validate({"templates": {"error": {"limit": 7}}}, s, None)
        check("a limit that isn't a choice is refused", False)
    except pn.cfgmod.ConfigError:
        check("a limit that isn't a choice is refused", True)


async def test_fault_dedup():
    print("Fault de-duplication")
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({}, {"error": [("ntfy", ntfy, False)],
                          "paused": [("ntfy", ntfy, False)]})
    await start_job(server)
    ex = {"level": 2, "id": 532, "index": 0, "code": 2,
          "message": "detected noodle"}
    STATE["print_stats"] = ps("paused", exception=ex)
    await server.handlers["job_state:state_changed"](
        JobEvent.PAUSED, {}, STATE["print_stats"])
    await server.handlers["snapmaker:exception_notification"](ex)
    await parts.pause(0.6)
    errors = [e for e in log if "Error" in e["title"]]
    check("a fault that paused the print is reported once",
          len(errors) == 1, [e["title"] for e in log])
    check("the pause is reported as the error, not as a plain pause",
          errors and errors[0]["title"] == "⚠️ U1 Error: paused")


async def test_fault_once_and_power_loss():
    print("A fault on several indexes is reported once; a U1 power loss isn't a fault")
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({}, {"error": [("ntfy", ntfy, False)],
                          "warning": [("ntfy", ntfy, False)]})
    c.printer = _ext("snapmaker_u1").SnapmakerU1([])
    c.settle_time = 0.05
    for i in range(5):
        await server.handlers["snapmaker:exception_notification"](
            {"level": 3, "id": 522, "index": i, "code": 17,
             "message": "Power loss info saved"})
    await server.handlers["snapmaker:exception_notification"](
        {"level": 3, "id": 522, "index": 0, "code": 17,
         "message": "mcu: Power loss triggered"})
    await parts.pause(0.3)
    check("a U1 power loss isn't sent as an error", log == [],
          [e["title"] for e in log])
    for i in range(4):
        await server.handlers["snapmaker:exception_notification"](
            {"level": 2, "id": 523, "index": i, "code": 3,
             "message": "Nozzle heating failed"})
    await parts.pause(0.3)
    check("the same fault on four indexes is sent once", len(log) == 1,
          [e["title"] for e in log])
    await server.handlers["snapmaker:exception_notification"](
        {"level": 2, "id": 523, "index": 5, "code": 3,
         "message": "Another message"})
    await parts.pause(0.3)
    check("a different message is its own fault", len(log) == 2,
          [e["title"] for e in log])
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "ace_t", os.path.join(HERE, "..", "plugins", "ace", "__init__.py"))
    ace = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ace)
    c.printer.mmu_mods = [ace]
    await server.handlers["snapmaker:exception_notification"](
        {"level": 2, "id": 525, "index": 0, "code": 1,
         "message": "[multiACE] MMU 2 comms lost (Head 3) - check "
                    "USB/power, then RESUME"})
    await parts.pause(0.3)
    check("a multiACE fault in plain words",
          len(log) == 3 and "Lost the connection to ACE 2 (toolhead 3)"
          in log[-1]["body"], log[-1]["body"])


async def test_same_preparation_everywhere():
    print("Telegram and Discord preparation for every notification")
    reset_world()
    log = []
    tg = FakeService(log, "telegram")
    dc = FakeService(log, "discord")
    server, c = make({"web_ui_url": "http://u1/"},
                     {r: [("telegram", tg, False), ("discord", dc, False)]
                      for r in ("complete", "filament_low")})
    await start_job(server, "A & <B>.gcode")
    await c._send_unchecked("complete", "✅ U1 complete", "A & <B>\nPrint time: 1m")
    item = dict(ch=0, sid=7, name="Tom & <Jerry> PLA", rem=40., full=1000.,
                colour=(200, 0, 0), need=0., backups=[], refill_on=False,
                exact=True, status="orange", together="green",
                unknown_backup=False, total=40.)
    await c._low_alert([item])
    tgs = [e for e in log if e["channel"] == "telegram"]
    dcs = [e for e in log if e["channel"] == "discord"]
    check("Telegram text is escaped (status notification)",
          "A &amp; &lt;B&gt;" in tgs[0]["body"], tgs[0]["body"])
    check("Telegram text is escaped (spool notification)",
          len(tgs) == 2 and "Tom &amp; &lt;Jerry&gt;" in tgs[1]["body"],
          tgs[-1]["body"])
    check("Telegram spool notification has the links",
          len(tgs) == 2 and '<a href="http://u1/">Web UI</a>' in tgs[1]["body"])
    check("Discord spool notification has the links and escaping",
          len(dcs) == 2 and "[Web UI](http://u1/)" in dcs[1]["body"]
          and "\\<Jerry\\>" not in dcs[1]["body"]
          and "Tom & <Jerry>" in dcs[1]["body"].replace("\\", ""))


async def test_discord_status_card():
    print("Discord status card")
    import pushraker.discord as dc
    reset_world()
    # Two printers' messages of one title at once: each its own card (one
    # table by title gave both the last printer's)
    built = {}

    def keep(url, headers, payload, attach):
        built[payload["embeds"][0]["description"]] = payload["embeds"][0]
        return types.SimpleNamespace(status_code=204)
    aps = {}
    for who in ("A", "B", "plain"):
        aps[who] = pn.sending.Services()
        aps[who].add(f"discordwh://1234/{who}?name={who}")
        dc.carry_card(aps[who], None if who == "plain" else {
            "state": "printing", "file": who + ".gcode", "name": who})
    real_post, dc._post = dc._post, keep
    try:
        sent = await asyncio.gather(*(ap.async_notify(
            body="from " + who, title="Print paused")
            for who, ap in aps.items()))
        dc.carry_card(aps["A"], None)
        await aps["A"].async_notify(body="again", title="Print paused")
    finally:
        dc._post = real_post
    check("status card: two printers' messages of one title at once, each "
          "with its own", all(sent) and all(
              built["from " + x].get("footer") == {"text": x}
              for x in ("A", "B")), built)
    check("...none for a message without one, sent before or after",
          "footer" not in built["from plain"]
          and "footer" not in built["again"], built)

    class Payloads(FakeService):
        """Discord stand-in: what discord.py would post."""
        posted = []

        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            self.srv.send = lambda *a: Payloads.posted.append(
                dc._payload(*a, {}))

        async def async_notify(self, body, title, attach=None,
                               notify_type=None):
            self.srv.send(body, title, notify_type)
            return await super().async_notify(body, title, attach,
                                              notify_type)
    log = []
    hook = Payloads(log, "discord")
    server, c = make({}, {r: [("discord", hook, False)]
                          for r in ("progress_25", "complete", "error")})
    check("on by default: no global switch",
          not hasattr(c, "discord_card") and c._card_on("complete", {}))
    await start_job(server, "Benchy.gcode")
    STATE["extruder"] = {"temperature": 209.6, "target": 210.}
    STATE["heater_bed"] = {"temperature": 60.2, "target": 60.}
    c._status["print_stats"].update(
        state="printing", filename="Benchy.gcode", print_duration=1800.,
        total_duration=1900., info={"current_layer": 12, "total_layer": 80})
    c._status["virtual_sdcard"]["file_position"] = 6000
    await c._send_unchecked("progress_25", "⏳ U1 50%", "Benchy\n~30m left")
    emb = Payloads.posted[-1]["embeds"][0]
    fields = {f["name"]: f["value"] for f in emb.get("fields", [])}
    check("printing: status, temperatures, progress, time, ETA, layer, file",
          fields.get("Status") == "🖨️ Printing"
          and fields.get("Toolhead 1") == "210°C / 210°C"
          and "Extruder" not in fields
          and fields.get("Bed") == "60°C / 60°C"
          and fields.get("Progress") == "█████░░░░░ 50%"
          and fields.get("Print time") == pn.format_duration(1800.)
          and fields.get("ETA", "").startswith("<t:")
          and fields.get("Layer") == "12 / 80"
          and fields.get("File") == "Benchy", fields)
    check("...the file name line moved out of the text into File",
          emb.get("description") == "\\~30m left"
          or "Benchy" not in emb.get("description", ""), emb)
    check("...footer: the printer's name; a timestamp; green",
          emb.get("footer") == {"text": "U1"} and emb.get("timestamp")
          and emb["color"] == dc.CARD_STATES["printing"][2], emb)
    check("...the card is let go once sent",
          getattr(dc._sending, "card", None) is None)
    await c._send_unchecked("complete", "✅ U1 complete", "Benchy")
    emb = Payloads.posted[-1]["embeds"][0]
    fields = {f["name"]: f["value"] for f in emb.get("fields", [])}
    check("complete: its state before Klipper shows it, progress full, "
          "total time, file",
          fields.get("Status") == "✅ Complete"
          and fields.get("Total time") == pn.format_duration(1900.)
          and "100%" in fields.get("Progress", "")
          and fields.get("File") == "Benchy", fields)
    await c._send_unchecked("error", "⚠️ U1 Error", "Heater fault")
    emb = Payloads.posted[-1]["embeds"][0]
    check("a failure is red", emb["color"] == dc.COLOURS["failure"], emb)
    c._status["print_stats"].update(state="standby", filename="")
    c._job_filename = ""
    STATE["heater_bed"] = {"temperature": 22.4, "target": 0.}
    await c._send_unchecked("progress_25", "⏳ U1 test", "Test")
    emb = Payloads.posted[-1]["embeds"][0]
    fields = {f["name"]: f["value"] for f in emb.get("fields", [])}
    check("idle: Ready, temperatures (no target when off), no job fields",
          fields == {"Status": "✅ Ready", "Toolhead 1": "210°C / 210°C",
                     "Bed": "22°C"}, fields)
    several = c.printer.extruders
    c.printer.extruders = ["extruder"]
    await c._send_unchecked("progress_25", "⏳ U1 test", "Test")
    fields = {f["name"]: f["value"]
              for f in Payloads.posted[-1]["embeds"][0].get("fields", [])}
    c.printer.extruders = several
    check("...one toolhead: Extruder", "Extruder" in fields
          and "Toolhead 1" not in fields, fields)
    # A notification not about the printer's state (software updates):
    # no card
    check("software updates get no card", "updates" in pn.NO_CARD_ROWS)
    real_rows = pn.NO_CARD_ROWS
    pn.NO_CARD_ROWS = frozenset({"progress_25"})
    try:
        await c._send_unchecked("progress_25", "⬆️ U1 updates", "klipper")
    finally:
        pn.NO_CARD_ROWS = real_rows
    emb = Payloads.posted[-1]["embeds"][0]
    check("...a row without a card: no fields, no footer",
          "fields" not in emb and "footer" not in emb, emb)
    # Off for one notification (a custom one here: its own settings)
    def custom(**kw):
        c.settings = dict(c.settings or pn.cfgmod.defaults("U1"),
                          custom=pn.cfgmod.clean_custom([dict(
                              {"name": "door", "title": "🚪 U1 door"}, **kw)]))
    c.rows["custom_door"] = ("none", [pn.Destination("discord", hook,
                                                       False)])
    custom(contents="open", card=False)
    await c._send("custom_door", "x", "y", key="custom_door")
    emb = Payloads.posted[-1]["embeds"][0]
    check("turned off for a notification: no fields, no footer",
          "fields" not in emb and "footer" not in emb
          and emb.get("description") == "open", emb)
    custom(contents="{% set card = false %}done")
    await c._send("custom_door", "x", "y", key="custom_door")
    emb = Payloads.posted[-1]["embeds"][0]
    check("{% set card = false %} in the template: no card",
          "fields" not in emb and emb.get("description") == "done", emb)
    # {% set send = false %}: not sent at all
    before = len(Payloads.posted)
    custom(contents="{% if 'ASA' not in job.filaments.materials %}"
                    "{% set send = false %}{% endif %}cooled")
    counted = json.dumps(c._sent, sort_keys=True, default=str)
    was_sent = await c._send("custom_door", "x", "y", key="custom_door")
    await parts.pause(0.2)
    check("{% set send = false %}: the notification isn't sent",
          len(Payloads.posted) == before, Payloads.posted[before:])
    check("...nor counted as sent (pushraker.<it>.count, fired, last)",
          was_sent is pn.REFUSED and not was_sent
          and json.dumps(c._sent, sort_keys=True, default=str) == counted,
          (was_sent, c._sent))
    # The text sent with the card is rendered with event.card, so it can
    # leave out what the card shows; other services get the plain text
    custom(contents="{% if event.card %}carded{% else %}plain{% endif %}")
    ntfy = FakeService(log, "ntfy")
    c.rows["custom_door"] = ("none", [
        pn.Destination("discord", hook, False),
        pn.Destination("ntfy", ntfy, False)])
    log.clear()
    await c._send("custom_door", "x", "y", key="custom_door")
    await parts.pause(0.2)
    emb = Payloads.posted[-1]["embeds"][0]
    plain = [e["body"] for e in log if e["channel"] == "ntfy"]
    check("event.card: yes in the version with the card (Discord), no for "
          "the others (ntfy)",
          emb.get("description") == "carded" and plain == ["plain"]
          and "fields" in emb, (emb, plain))
    c.settings["custom"] = []
    real = dc.card_embed

    def broken(*_a):
        raise ValueError("bad card")
    dc.card_embed = broken
    try:
        dc._sending.card = {"state": "printing"}
        emb = dc._payload("text", "t", "info", {})["embeds"][0]
    finally:
        dc.card_embed = real
        dc._sending.card = None
    check("a card that fails: the plain embed goes out",
          emb == {"title": "t", "description": "text",
                  "color": dc.COLOURS["info"]}, emb)
    side = {p: dc._payload("x", "t", "failure", {"priority": p})["embeds"][0]
            .get("color") for p in ("min", "low", "default", "high", "max")}
    check("the side line by priority: blue for min and low, none for "
          "default, red for high and max", side == {
              "min": 0x3498DB, "low": 0x3498DB, "default": None,
              "high": 0xB02626, "max": 0xB02626}, side)
    STATE.pop("extruder", None)
    STATE.pop("heater_bed", None)


async def test_email_card():
    """The status card in an email: under the text, with the file moved
    out of the text; none without a card."""
    print("Email: the status card")
    reset_world()
    server, c = make({}, {})
    card = {"state": "paused", "extruder": (218.4, 220.), "bed": (65., 65.),
            "file": "Benchy.gcode", "progress": 0.48, "print_time": "1h 52m",
            "eta_text": "21:40", "layer": 112, "layers": 234, "name": "U1"}
    _s, page, _h = c._email_prepare("paused", "⏸️ U1 paused",
                                    "Benchy.gcode\nWhy: Filament ran out.",
                                    None, card)
    text = re.sub(r"<[^>]+>", " ", page)
    check("the card: status, temperatures, progress, times, layer, file",
          all(x in text for x in ("Paused", "218°C / 220°C", "65°C / 65°C",
                                  "Progress · 48%", "1h 52m", "21:40",
                                  "112 / 234", "Benchy.gcode")), text)
    check("...the file only in the card, not the text as well",
          text.count("Benchy.gcode") == 1 and "Why: Filament ran out."
          in text, text)
    done = dict(card, state="complete", total_time="3h 58m",
                extruder=(31., 0.), bed=(40., 0.))
    _s, page, _h = c._email_prepare("complete", "✅ U1 complete", "Benchy.gcode",
                                    None, done)
    text = re.sub(r"<[^>]+>", " ", page)
    check("complete: progress full, total time; heaters off show no target",
          "3h 58m" in text and "Progress · 100%" in text and "31°C" in text
          and "31°C /" not in text and "1h 52m" not in text, text)
    _s, page, _h = c._email_prepare("complete", "✅ U1 complete",
                                    "Benchy.gcode", None, None)
    check("no card: the email as before", "Progress" not in page
          and "Benchy.gcode" in page and "Status" not in page)
    _s, page, _h = c._email_prepare("paused", "⏸️ U1 paused", "Benchy.gcode",
                                    None, dict(card, extruder_label="Toolhead 2"))
    text = re.sub(r"<[^>]+>", " ", page)
    check("several toolheads: the one in use by name, not Extruder",
          "Toolhead 2" in text and "Extruder" not in text, text)


async def test_email_threads():
    print("Email: HTML card and threads")
    reset_world()
    sent = []

    class SMTP:
        sock = None

        def __init__(self, *_a, **_k):
            pass

        def __getattr__(self, name):
            def fn(*a, **_k):
                return (250, b"ok")
            return fn

        def sendmail(self, _from, _to, message, *_a, **_k):
            sent.append(message)
            return {}
    smtplib.SMTP = SMTP
    smtplib.SMTP_SSL = SMTP
    url = ("mailtos://u:p@smtp.example.com:587?from=a@example.com&"
           "to=b@example.com&name=U1&format=html&inline=yes&mode=starttls")
    ap = pn.sending.Services()
    ap.add(url)
    server, c = make({"web_ui_url": "http://u1/"},
                     {r: [("email", ap, True)] for r in (
                         "started", "complete", "bed_cooled",
                         "filament_change", "calibration",
                         "pushraker_update")})
    await start_job(server)
    await parts.pause(0.3)
    await c._send_unchecked("complete", "✅ U1 complete", "Benchy\nPrint time: 10m")
    # Bed cooled, an hour after the print ended
    c._job_active = False
    c._job_ended = time.monotonic() - 3600
    await c._send_unchecked("bed_cooled", "🛏️ U1 bed cooled to 40 °C",
                            "Benchy\nBed 39 °C, 1h after the print finished")
    msgs = [email.message_from_string(m) for m in sent]
    check("three emails sent", len(msgs) == 3, len(msgs))
    if len(msgs) == 3:
        refs = [m["References"] for m in msgs]
        check("all in one thread (same References), Bed cooled an hour "
              "later too", refs[0] and refs[0] == refs[1] == refs[2], refs)
        subj = [str(m["Subject"]) for m in msgs]
        check("...with the print's subject", len(set(subj)) == 1, subj)
    # Outside a print: the printer's general thread, not the last print's
    sent.clear()
    await c._send_unchecked("filament_change", "🧵 U1 filament loaded", "T0")
    await c._send_unchecked("calibration", "📐 U1 Bed levelling complete", "")
    c._job_active = True
    await c._send_unchecked("filament_change", "🧵 U1 filament loaded", "T0")
    await c._send_unchecked("pushraker_update", "⬆️ Pushraker 9 available", "")
    c._job_active = False
    more = [email.message_from_string(m) for m in sent]
    e1 = c._email_prepare("pushraker_error", "⚠️ Pushraker error", "x")
    g1 = c._email_prepare("pushraker_update", "⬆️ Pushraker 9", "y")
    check("a Pushraker error by email: \"Pushraker error\" the subject "
          "(never the printer's name), in a thread of its own",
          e1[0] == "Pushraker error" and g1[0] == "U1"
          and e1[2]["References"] != g1[2]["References"]
          and "errors.pushraker@" in e1[2]["References"],
          (e1[0], g1[0], e1[2]))
    if len(more) == 4 and len(msgs) == 3:
        r2 = [m["References"] for m in more]
        check("outside a print: one general thread for the printer, its "
              "name as the subject; in a print: the print's thread, but "
              "never a system notification",
              r2[0] == r2[1] == r2[3] and r2[0] != msgs[0]["References"]
              and r2[2] == msgs[0]["References"]
              and str(more[0]["Subject"]) == "U1", (r2, str(more[0]["Subject"])))
    else:
        check("four more emails sent", False, len(more))
    if len(msgs) == 3:
        pieces = [p.get_content_type() for p in msgs[1].walk()]
        check("HTML with a plain-text version and the image inline",
              "text/html" in pieces and "text/plain" in pieces
              and any(p.get("Content-ID") for p in msgs[1].walk()), pieces)


async def test_filament_measured():
    print("Filament still needed is measured from Spoolman")
    reset_world()
    nm = lambda v, n, m: type(make({}, {})[1])._spool_name(
        {"filament": {"vendor": {"name": v}, "name": n, "material": m}})
    check("a Spoolman name without its material gets it, after the vendor; "
          "one that has it is left alone",
          nm("Alma", "transparent", "HIPS") == "Alma HIPS transparent"
          and nm("Alma", "Alma transparent", "HIPS") == "Alma HIPS transparent"
          and nm("X", "PLA+ Red", "PLA") == "X PLA+ Red"
          and nm("eSun", "", "PETG") == "eSun PETG",
          nm("Alma", "transparent", "HIPS"))
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({"spoolman_url": "http://spoolman:7912",
                      "filament_low_percent": "0", "filament_low_grams": "0"},
                     {"filament_short": [("ntfy", ntfy, False)]})

    def spool(sid, rem, name="PLA"):
        SPOOLS[sid] = {"id": sid, "remaining_weight": rem,
                       "initial_weight": 1000,
                       "filament": {"name": name, "vendor": {"name": "X"},
                                    "color_hex": "FF0000", "weight": 1000}}
    # T0 on toolhead 1 (spool 10) 50 g; T1 on toolhead 2 (spool 20) 100 g,
    # used only late in the print
    META["filament_weight"] = [50.0, 100.0]
    STATE["print_task_config"] = {
        "extruder_map_table": [0, 1], "filament_spool_id": [10, 20],
        "extruders_used": [True, True], "auto_replenish_filament": False,
        "replenish_ignore_color": False, "filament_exist": [True, True],
        "filament_vendor": ["X", "X"], "filament_type": ["PLA", "PLA"],
        "filament_sub_type": ["", ""], "filament_color_rgba": ["FF0000FF"] * 2}
    spool(10, 400.0)
    spool(20, 160.0)
    await start_job(server)
    await parts.pause(0.3)
    check("no alert at start when every spool has enough",
          not [e for e in log if e["ok"]], [e["title"] for e in log])
    # Half way through the file: T0 used 25 g, T1 nothing yet
    STATE["virtual_sdcard"]["file_position"] = 6000
    c._status["virtual_sdcard"]["file_position"] = 6000
    spool(10, 375.0)
    await c._poll_spools("Benchy.gcode", {0: dict(sid=10, reported=0),
                                          1: dict(sid=20, reported=0)})
    check("a filament used late still needs all of it at 50%",
          c._need_now(1) == 100.0, c._need_now(1))
    check("a filament used evenly needs what's left",
          c._need_now(0) == 25.0, c._need_now(0))
    # Untracked usage: nothing used well into the print
    c._spool_now = dict(c._spool_start)
    check("no usage tracked: the mid-print check is skipped",
          c._need_now(1) is None)


async def test_filament_alerts():
    print("Filament alerts: not enough at start, worse mid-print, "
          "running low (remembered across restarts), long messages split")
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({"spoolman_url": "http://spoolman:7912",
                      "filament_low_percent": "10",
                      "filament_low_grams": "50"},
                     {"filament_short": [("ntfy", ntfy, False)],
                      "filament_low": [("ntfy", ntfy, False)]})

    def spool(sid, rem, name="PLA"):
        SPOOLS[sid] = {"id": sid, "remaining_weight": rem,
                       "initial_weight": 1000,
                       "filament": {"name": name, "vendor": {"name": "X"},
                                    "color_hex": "FF0000", "weight": 1000}}
    # T0 on toolhead 1 needs 120 g of a spool with 100 g (red); T1 on
    # toolhead 2 needs 20 g of 24 g (orange, within 20 g); toolhead 3 is
    # an exact-match backup for toolhead 1 with 300 g
    META["filament_weight"] = [120.0, 20.0]
    STATE["print_task_config"] = {
        "extruder_map_table": [0, 1], "filament_spool_id": [10, 20, 30],
        "extruders_used": [True, True, False],
        "auto_replenish_filament": True, "replenish_ignore_color": False,
        "filament_exist": [True, True, True], "filament_vendor": ["X"] * 3,
        "filament_type": ["PLA"] * 3, "filament_sub_type": [""] * 3,
        "filament_color_rgba": ["FF0000FF"] * 3}
    spool(10, 100.0)
    spool(20, 24.0)
    spool(30, 300.0)
    # Moonraker up first (idle), then the job starts
    STATE["print_stats"] = ps("standby")
    await server.handlers["server:klippy_ready"]()
    STATE["print_stats"] = ps("printing")
    STATE["virtual_sdcard"] = {"file_position": 1000, "progress": 0}
    await server.handlers["job_state:state_changed"](
        JobEvent.STARTED, {}, STATE["print_stats"])
    await told(log, 1, 0.4)
    titles = [e["title"] for e in log]
    check("one not-enough notification at start, for both toolheads",
          titles == ["🧵 U1 filament problems on 2 toolheads"], titles)
    body = log[0]["body"] if log else ""
    check("...red names the shortfall and the refill chain (toolhead 2 "
          "first, with what the print needs from it, then 3)",
          "Toolhead 1 (X PLA, spool #10): not enough filament. Needs ~120 g, "
          "100 g left.\nRefill is on. Next: Toolhead 2 (X PLA, spool #20), "
          "24 g left, an exact match. This print also needs ~20 g from it.\n"
          "Then: Toolhead 3 (X PLA, spool #30), 300 g left, an "
          "exact match.\nTogether 404 g: enough for this print." in body,
          body)
    check("...orange says may be insufficient",
          "Toolhead 2 (X PLA, spool #20): remaining filament may be "
          "insufficient. Needs ~20 g, 24 g left." in body, body)
    check("spools reported at start aren't also reported as running low",
          not [t for t in titles if "running low" in t], titles)
    log.clear()
    # A loaded spool Spoolman shows at 0 g: "amount unknown" at start,
    # unless that warning is turned off
    for unknown_on in (True, False):
        reset_world()
        log2 = []
        server2, c2 = make({"spoolman_url": "http://spoolman:7912",
                            "filament_low_percent": "0",
                            "filament_low_grams": "0",
                            "filament_unknown": unknown_on},
                           {"filament_short": [("ntfy", FakeService(log2, "ntfy"), False)]})
        META["filament_weight"] = [50.0]
        STATE["print_task_config"] = {
            "extruder_map_table": [0], "filament_spool_id": [40],
            "extruders_used": [True], "auto_replenish_filament": False,
            "replenish_ignore_color": False, "filament_exist": [True],
            "filament_vendor": ["X"], "filament_type": ["PLA"],
            "filament_sub_type": [""], "filament_color_rgba": ["FF0000FF"]}
        spool(40, 0.0)
        STATE["print_stats"] = ps("standby")
        await server2.handlers["server:klippy_ready"]()
        STATE["print_stats"] = ps("printing")
        STATE["virtual_sdcard"] = {"file_position": 1000, "progress": 0}
        await server2.handlers["job_state:state_changed"](
            JobEvent.STARTED, {}, STATE["print_stats"])
        await told(log2, 1 if unknown_on else 0, 0.4)
        got = [e["title"] for e in log2]
        if unknown_on:
            check("a 0 g spool is reported as amount unknown",
                  got == ["🧵 U1 filament amount unknown"], got)
        else:
            check("...not when that warning is off", got == [], got)
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({"spoolman_url": "http://spoolman:7912",
                      "filament_low_percent": "10",
                      "filament_low_grams": "50"},
                     {"filament_short": [("ntfy", ntfy, False)],
                      "filament_low": [("ntfy", ntfy, False)]})
    META["filament_weight"] = [120.0, 20.0]
    STATE["print_task_config"] = {
        "extruder_map_table": [0, 1], "filament_spool_id": [10, 20, 30],
        "extruders_used": [True, True, False],
        "auto_replenish_filament": True, "replenish_ignore_color": False,
        "filament_exist": [True, True, True], "filament_vendor": ["X"] * 3,
        "filament_type": ["PLA"] * 3, "filament_sub_type": [""] * 3,
        "filament_color_rgba": ["FF0000FF"] * 3}
    spool(10, 100.0)
    spool(20, 24.0)
    spool(30, 300.0)
    STATE["print_stats"] = ps("standby")
    await server.handlers["server:klippy_ready"]()
    STATE["print_stats"] = ps("printing")
    STATE["virtual_sdcard"] = {"file_position": 1000, "progress": 0}
    await server.handlers["job_state:state_changed"](
        JobEvent.STARTED, {}, STATE["print_stats"])
    await told(log, 1, 0.4)
    log.clear()
    # Mid-print (half way): toolhead 1 used 50 g and needs 70 more of its
    # 50 g (worse than the orange it was reported as); toolhead 2 is as
    # it was: only the one that got worse is reported
    STATE["virtual_sdcard"]["file_position"] = 6000
    c._status["virtual_sdcard"]["file_position"] = 6000
    spool(10, 50.0)
    track = {0: dict(sid=10, reported=1), 1: dict(sid=20, reported=1)}
    await c._poll_spools("Benchy.gcode", track)
    await told(log, 1, 0.4)
    titles = [e["title"] for e in log]
    check("mid-print: only a toolhead that got worse is reported again",
          titles == ["🧵 U1 not enough filament"]
          and "Toolhead 1 (X PLA, spool #10): not enough filament. Needs "
          "~70 g, 50 g left." in log[0]["body"]
          and "Toolhead 2 (X PLA, spool #20): " not in log[0]["body"],
          (titles, log and log[0]["body"]))
    log.clear()
    await c._poll_spools("Benchy.gcode", track)
    await parts.pause(0.3)
    check("...and not again while it stays the same", log == [])

    # Running low: whichever of 10% / 50 g comes first; once per spool
    # until it is refilled, remembered across a restart
    low_path = c._low_path
    spool(30, 90.0)
    track = {2: dict(sid=30, reported=0)}
    c._switched_to = set()
    await c._poll_spools("Benchy.gcode", track)
    await told(log, 1, 0.3)
    check("a spool at 9% of a full spool is running low",
          [e["title"] for e in log] == ["🧵 U1 spool running low"]
          and "90 of 1000 g left" in log[0]["body"],
          [(e["title"], e["body"]) for e in log])
    it = dict(rem=66., need=11.)
    check("running low says whether this print still fits",
          c._low_need_line(it) == "This print needs ~11 g: enough is left "
          "for it." and c._low_need_line(dict(rem=8., need=11.)) ==
          "This print needs ~11 g: more than is left.")
    log.clear()
    spool(30, 80.0)
    await c._poll_spools("Benchy.gcode", track)
    await parts.pause(0.3)
    check("...once: not again as it goes lower", log == [])
    # Moonraker restarted: the memory is read back from disk
    c._low_sent = None
    check("the low spool is remembered on disk",
          "30" in c._low_load(), c._low_load())
    await c._poll_spools("Benchy.gcode", track)
    await parts.pause(0.3)
    check("...so it isn't reported again after a restart", log == [])
    spool(30, 900.0)
    await c._poll_spools("Benchy.gcode", track)
    spool(30, 45.0)
    await c._poll_spools("Benchy.gcode", track)
    await told(log, 1, 0.3)
    check("refilled, then below 50 g: reported again (grams before %)",
          [e["title"] for e in log] == ["🧵 U1 spool running low"]
          and "45 of 1000 g left" in log[0]["body"],
          [(e["title"], e["body"]) for e in log])

    # Long messages: 4 toolheads with long spool names on a service with
    # a short limit are split into parts, none cutting a toolhead's text
    log.clear()
    limits = dict(pn.BODY_LIMITS)
    pn.BODY_LIMITS["ntfy"] = (True, 360)
    try:
        issues = []
        for ch in range(4):
            spool(100 + ch, 10.0, name="A very long filament name " * 3)
            issues.append(await c._issue(
                STATE["print_task_config"], ch, 100 + ch, SPOOLS[100 + ch],
                10.0, 200.0, {ch: 200.0}))
        await c._short_alert("Benchy.gcode", issues)
        await parts.pause(0.4)
        pieces = [e for e in log if "filament problems" in e["title"]]
        check("split into numbered parts that each fit",
              len(pieces) > 1 and all(f"({n}/{len(pieces)})" in e["title"]
                                     for n, e in enumerate(pieces, 1))
              and all(len(e["body"]) <= 360 for e in pieces),
              [(e["title"], len(e["body"])) for e in pieces])
        check("...every toolhead once, none split across parts",
              sorted(th for e in pieces for th in
                     ["Toolhead %d" % (i + 1) for i in range(4)
                      if f"\nToolhead {i + 1} (" in "\n" + e["body"]
                      and ": not enough" in e["body"]])
              == ["Toolhead 1", "Toolhead 2", "Toolhead 3", "Toolhead 4"]
              and all(e["body"].count(": not enough filament") == 1
                      for e in pieces),
              [e["body"] for e in pieces])
    finally:
        pn.BODY_LIMITS.clear()
        pn.BODY_LIMITS.update(limits)


async def test_faults_over_a_job():
    print("Faults across pause, resume and cancel")
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({}, {r: [("ntfy", ntfy, False)] for r in
                          ("error", "paused", "resumed", "cancelled",
                           "shutdown")})
    await start_job(server)
    ex = {"level": 2, "id": 532, "index": 0, "code": 2,
          "message": "filament runout"}
    events = server.handlers["job_state:state_changed"]
    STATE["print_stats"] = ps("paused", exception=ex)
    await events(JobEvent.PAUSED, {}, STATE["print_stats"])
    await server.handlers["snapmaker:exception_notification"](ex)
    # Resumed: Klipper keeps print_stats.exception
    STATE["print_stats"] = ps("printing", exception=ex)
    await events(JobEvent.RESUMED, {}, STATE["print_stats"])
    # A plain pause an hour later must not be the old fault again
    STATE["print_stats"] = ps("paused", exception=ex)
    await events(JobEvent.PAUSED, {}, STATE["print_stats"])
    await asyncio.sleep(pn.PAUSE_SNAPSHOT_DELAY + 0.05)
    STATE["print_stats"] = ps("printing", exception=ex)
    await events(JobEvent.RESUMED, {}, STATE["print_stats"])
    # ...nor a cancel from the print hook
    await server.remote["pushraker"](event="cancelled")
    await parts.pause(0.6)
    titles = [e["title"].split(" ", 1)[1] for e in log]
    check("a resumed fault doesn't colour a later pause or cancel",
          titles == ["U1 Error: paused", "U1 print resumed",
                     "U1 print paused", "U1 print resumed",
                     "U1 print cancelled"], titles)

    # The same fault again is a new fault
    log.clear()
    await start_job(server)
    STATE["print_stats"] = ps("paused", exception=ex)
    await events(JobEvent.PAUSED, {}, STATE["print_stats"])
    STATE["print_stats"] = ps("printing", exception=ex)
    await events(JobEvent.RESUMED, {}, STATE["print_stats"])
    await parts.pause(0.6)
    c._faults_sent.clear()
    await server.handlers["snapmaker:exception_notification"](ex)
    STATE["print_stats"] = ps("paused", exception=ex)
    await events(JobEvent.PAUSED, {}, STATE["print_stats"])
    await parts.pause(0.6)
    titles = [e["title"].split(" ", 1)[1] for e in log]
    check("the fault happening again is reported again",
          titles[-1] == "U1 Error: paused", titles)

    # Fault-pause, then the user cancels: one error, then a cancel
    # naming the fault
    log.clear()
    await start_job(server)
    STATE["print_stats"] = ps("paused", exception=ex)
    c._faults_sent.clear()
    await events(JobEvent.PAUSED, {}, STATE["print_stats"])
    await server.remote["pushraker"](event="cancelled")
    await parts.pause(0.6)
    titles = [e["title"].split(" ", 1)[1] for e in log]
    check("cancel after a reported fault-pause: no second error",
          titles == ["U1 Error: paused", "U1 print cancelled"]
          and "After:" in log[-1]["body"], (titles, log[-1]["body"]))

    # A small file: 1 % at start is the start G-code, not a recovery
    log.clear()
    STATE["virtual_sdcard"] = {"file_position": 1200, "progress": 0.02}
    STATE["print_stats"] = ps("printing", print_duration=0)
    await server.handlers["server:klippy_ready"]()
    await events(JobEvent.STARTED, {}, STATE["print_stats"])
    await parts.pause(0.3)
    check("a fresh job 2 % into a small file is 'started'",
          c._thread_recovered is False if hasattr(c, "_thread_recovered")
          else not [e for e in log if "power loss" in e["title"]])


async def test_spool_switch():
    print("Refill from a backup spool (happens while paused)")
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({"spoolman_url": "http://spoolman:7912",
                      "filament_low_percent": "0", "filament_low_grams": "0"},
                     {"spool_switch": [("ntfy", ntfy, False)]})
    for sid in (10, 20):
        SPOOLS[sid] = {"id": sid, "remaining_weight": 500.0,
                       "initial_weight": 1000,
                       "filament": {"name": "PLA", "vendor": {"name": "X"},
                                    "color_hex": "FF0000", "weight": 1000}}
    META["filament_weight"] = [50.0]
    STATE["print_task_config"] = {
        "extruder_map_table": [0, 0], "filament_spool_id": [10, 20],
        "extruders_used": [True, False], "auto_replenish_filament": True,
        "replenish_ignore_color": False, "filament_exist": [True, True],
        "filament_vendor": ["X", "X"], "filament_type": ["PLA", "PLA"],
        "filament_sub_type": ["", ""], "filament_color_rgba": ["FF0000FF"] * 2}
    await start_job(server)
    await parts.pause(0.3)
    # Runout: the printer pauses, moves T0 to toolhead 2, resumes
    STATE["print_stats"]["state"] = "paused"
    c._status["print_stats"]["state"] = "paused"
    # SpoolLink clears the emptied toolhead's spool before the refill
    await c._on_status_update(
        {"print_task_config": {"filament_spool_id": [0, 20]}}, 0)
    await c._on_status_update(
        {"print_task_config": {"extruder_map_table": [1, 0]}}, 0)
    await told(log, 1, 0.6)
    check("a refill while paused is reported",
          [e["title"] for e in log] == ["🔄 U1 switched to backup spool"],
          [e["title"] for e in log])
    check("...naming the emptied spool even after it was unassigned",
          log and "spool #10" in log[0]["body"] and "#0)" not in log[0]["body"],
          log and log[0]["body"])
    STATE["print_task_config"]["filament_spool_id"] = [10, 20]
    STATE["print_task_config"]["filament_vendor"] = ["X", "Y"]
    c._job_map = [0, 0]
    log.clear()
    await c._on_status_update(
        {"print_task_config": {"extruder_map_table": [1, 0],
                               "filament_vendor": ["X", "Y"]}}, 0)
    await parts.pause(0.4)
    check("another vendor isn't a refill the printer would do",
          not log, [e["title"] for e in log])

    # A runout with a backup spool: only "switched to backup spool", no
    # "Error: paused" (the printer refills and resumes by itself)
    pn.REFILL_WAIT = 1.5
    for refill in (True, False):
        reset_world()
        log = []
        ntfy = FakeService(log, "ntfy")
        server, c = make({"spoolman_url": "http://spoolman:7912",
                          "filament_low_percent": "0",
                          "filament_low_grams": "0"},
                         {"spool_switch": [("ntfy", ntfy, False)],
                          "error": [("ntfy", ntfy, False)],
                          "resumed": [("ntfy", ntfy, False)]})
        for sid in (10, 20):
            SPOOLS[sid] = {"id": sid, "remaining_weight": 500.0,
                           "initial_weight": 1000,
                           "filament": {"name": "PLA", "vendor": {"name": "X"},
                                        "color_hex": "FF0000", "weight": 1000}}
        META["filament_weight"] = [50.0]
        STATE["print_task_config"] = {
            "extruder_map_table": [0, 0], "filament_spool_id": [10, 20],
            "extruders_used": [True, False], "auto_replenish_filament": True,
            "replenish_ignore_color": False, "filament_exist": [True, True],
            "filament_vendor": ["X", "X"], "filament_type": ["PLA", "PLA"],
            "filament_sub_type": ["", ""],
            "filament_color_rgba": ["FF0000FF"] * 2}
        await start_job(server)
        await parts.pause(0.3)
        ex = {"id": 523, "index": 0, "code": 0,
              "message": "e0_filament runout", "level": 2}
        STATE["print_stats"] = ps("paused", exception=ex)
        c._status["print_stats"]["state"] = "paused"
        await server.handlers["job_state:state_changed"](
            JobEvent.PAUSED, {}, STATE["print_stats"])
        await parts.pause(0.6)
        if refill:
            await c._on_status_update(
                {"print_task_config": {"extruder_map_table": [1, 0]}}, 0)
        await told(log, 1, 2.2)
        titles = [e["title"].split(" ", 2)[2] for e in log]
        if refill:
            check("runout refilled from a backup: no error, just the switch",
                  titles == ["switched to backup spool"], titles)
        else:
            check("runout with no refill: the error after the wait",
                  titles == ["Error: paused"], titles)
    # The same without Spoolman: the hold and the switch still work (the
    # toolhead map and refill settings come from the printer), only the
    # spool names and weights are missing
    for switch_row in (True, False):
        reset_world()
        log = []
        ntfy = FakeService(log, "ntfy")
        rows = {"error": [("ntfy", ntfy, False)]}
        if switch_row:
            rows["spool_switch"] = [("ntfy", ntfy, False)]
        server, c = make({}, rows)
        STATE["print_task_config"] = {
            "extruder_map_table": [0, 0], "filament_spool_id": [0, 0],
            "extruders_used": [True, False], "auto_replenish_filament": True,
            "replenish_ignore_color": False, "filament_exist": [True, True],
            "filament_vendor": ["X", "X"], "filament_type": ["PLA", "PLA"],
            "filament_sub_type": ["", ""],
            "filament_color_rgba": ["FF0000FF"] * 2}
        await start_job(server)
        await parts.pause(0.3)
        STATE["print_stats"] = ps("paused", exception=ex)
        c._status["print_stats"]["state"] = "paused"
        await server.handlers["job_state:state_changed"](
            JobEvent.PAUSED, {}, STATE["print_stats"])
        await parts.pause(0.6)
        await c._on_status_update(
            {"print_task_config": {"extruder_map_table": [1, 0]}}, 0)
        await told(log, 1, 2.2)
        titles = [e["title"].split(" ", 2)[2] for e in log]
        if switch_row:
            check("no Spoolman: a refilled runout is still just the switch",
                  titles == ["switched to backup spool"]
                  and "#0" not in log[0]["body"], (titles, log and log[0]["body"]))
        else:
            check("no Spoolman and no switch row: the runout error is sent "
                  "(never a silent refill)", titles == ["Error: paused"],
                  titles)
    pn.REFILL_WAIT = 150.
    tangle = {"id": 523, "index": 0, "code": 38,
              "message": "detect filament tangled!", "level": 2}
    check("a tangle (same module id) is not held as a runout",
          not c._refill_expected(tangle))


def ace_state(slots, head=3, src_slot=3, mode="head", quad=True,
              quad_first=True, units=1):
    """A multiACE status: `slots` = [(status, material, colour)] of ACE 1
    (other units get the same), head `head` fed from ACE 1 slot `src_slot`."""
    def unit(i):
        return {"idx": i, "connected": True, "status": "ready",
                "slots": [{"index": n, "status": st, "material": mat,
                           "brand": "Generic" if mat else "", "color": col}
                          for n, (st, mat, col) in enumerate(slots)]}
    return {"head_source": {str(h): ({"ace_index": 0, "slot": src_slot,
                                      "type": "PLA", "color": "7A4A1E",
                                      "brand": "Generic"} if h == head
                                     else None) for h in range(4)},
            "aces": [unit(i) for i in range(units)], "mode": mode,
            "head_ace": {"0": 0, "1": 1, "2": 2, "3": 0},
            "quad_replenish": quad, "quad_first": quad_first,
            "swap_in_progress": False}


def ace_plugin(c):
    """A printer set up without an ACE that the test gives one: its
    plugin (plugins/ace), as Klippy ready would have."""
    from pushraker import extensions
    mod = extensions.REGISTRY.module("ace")
    if mod not in c.printer.mmu_mods:
        c.printer.mmu_mods.append(mod)
    c.printer.rows_unavailable = tuple(
        r for r in c.printer.rows_unavailable if r != "slot_empty")
    if c.store is not None:
        c.store.unavailable = tuple(c.printer.rows_unavailable)


ACE_PTC = {
    "extruder_map_table": [3, 0, 1, 2], "filament_spool_id": [0, 0, 0, 10],
    "extruders_used": [False, False, False, True],
    "auto_replenish_filament": False, "replenish_ignore_color": False,
    "filament_exist": [True] * 4, "filament_vendor": ["X"] * 4,
    "filament_type": ["PLA"] * 4, "filament_sub_type": [""] * 4,
    "filament_color_rgba": ["7A4A1EFF"] * 4}
BROWN = [0x7A, 0x4A, 0x1E]


async def test_bmcu_errors():
    print("A BMCU run by AFC: a new error is notified once; the one there at "
          "start isn't")
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({}, {"error": [("ntfy", ntfy, False)]})
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "afc_b", os.path.join(HERE, "..", "plugins", "afc", "__init__.py"))
    afc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(afc)
    c.printer.mmu_mods = [afc]
    c.settle_time = 0.05

    async def says(text, **more):
        now = dict({"message": {"message": text, "type": "error"},
                    "error_state": True}, **more)
        c._status["AFC"] = now
        await c._on_status_update({"AFC": now}, 0)
    await says("lane1 BMCU not connected (/dev/serial/by-id/x)")
    await parts.pause(0.2)
    check("the error already there at start: not notified", log == [], log)
    met = ("lane3 BMCU feed for lane3 met resistance after 1210mm before "
           "reaching the toolhead sensor, check the filament path between "
           "the BMCU and the toolhead")
    await says(met)
    await parts.pause(2.4)
    check("a new one: Error, naming the lane, in plain words",
          len(log) == 1 and "Error: AFC" in log[0]["title"]
          and "lane3: the filament met resistance before it reached the "
          "toolhead" in log[0]["body"], log)
    await says(met, current_load=None)
    await parts.pause(2.4)
    check("...the same error again (something else changed): once",
          len(log) == 1)
    # The U1 raises the same error on its screen: one notification, in
    # plain words
    full = ("lane1 e0 is already occupied by lane4 (BMCU channel 4 reads "
            "LOADED); unload that route before loading another lane.")
    await says(full)
    await server.handlers["snapmaker:exception_notification"](
        {"level": 2, "id": 522, "index": 0, "code": 0, "message": full})
    await parts.pause(2.6)
    check("an MMU error the U1 also raises: sent once",
          len(log) == 2, [e["body"] for e in log])
    check("...in plain words", "Unload lane4 first." in log[-1]["body"],
          log[-1]["body"])
    for text, want in (
            ("lane1 BMCU channel 1 buffer is not calibrated, run "
             "AFC_BMCU_CALIBRATE_BUFFER UNIT=BMCU_1 LANE=lane1 first",
             "lane1: the buffer of BMCU channel 1 isn't"),
            ("lane2 no filament in BMCU channel 2", "lane2: there is no"),
            ("lane1 Filament did not reach the toolhead sensor after 2600mm "
             "for lane1 and met no resistance: the filament is not moving",
             "lane1: the filament didn't reach"),
            ("BMCU BMCU_1: tip past the merger of lane3, lane4, retract "
             "before loading lane1 (see the prompt)",
             "The filament of lane3, lane4 is in the way"),
            ("lane1 filament of lane1 did not return to BMCU channel 1 after "
             "a 1170mm pull-back, check whether", "lane1: the filament "
             "didn't come back"),
            ("lane1 filament of lane1 is still detected at the toolhead "
             "sensor after retracting", "lane1: unloading failed"),
            ("BMCU BMCU_1: lane3 does not get its filament to extruder: the "
             "buffer stayed low (buffer 12%). It ran out, is held at",
             "lane3: the filament isn't moving to the toolhead"),
            ("lane1 BMCU feed failed for lane1: timeout",
             "lane1 BMCU feed failed for lane1: timeout"),
            ("BMCU BMCU_1: could not resume following the extruder for "
             "lane1 after the reconnect: no answer", "BMCU BMCU_1: could")):
        got = afc.console_error("!! " + text)
        check(f"{text[:44]}…: told", got is not None
              and got["message"].startswith(want), got)
    for text in ("Unknown command: AFC_BMCU_STATUSS",
                 "UNIT must be a BMCU unit", "Inner fan fault detected"):
        check(f"{text}: no failure of the BMCU's",
              afc.console_error("!! " + text) is None)
    for t in list(c._tasks):
        t.cancel()


async def test_mmu_errors_out_of_print():
    print("AFC and Happy Hare errors outside a print: Error, once, in "
          "plain words")
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({}, {"error": [("ntfy", ntfy, False)]})
    c.settle_time = 0.05
    import importlib.util

    def plugin(name):
        spec = importlib.util.spec_from_file_location(
            name + "_t2", os.path.join(HERE, "..", "plugins", name,
                                       "__init__.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    afc, hh = plugin("afc"), plugin("happy_hare")
    c.printer.mmu_mods = [afc, hh]
    c._status["AFC"] = {"message": {"message": "", "type": ""},
                        "error_state": False}
    await c._on_status_update({"AFC": c._status["AFC"]}, 0)
    bad = {"message": {"message": "Hub is not clearing, filament may be "
                       "stuck in hub", "type": "error"}, "error_state": True}
    c._status["AFC"] = bad
    await c._on_status_update({"AFC": bad}, 0)
    await parts.pause(2.4)
    check("an AFC failure outside a print: Error, in plain words",
          len(log) == 1 and "The hub isn't clearing" in log[0]["body"], log)
    typo = {"message": {"message": "Cannot eject lane while printer is "
                        "printing", "type": "error"}, "error_state": True}
    c._status["AFC"] = typo
    await c._on_status_update({"AFC": typo}, 0)
    await parts.pause(2.4)
    check("...an AFC answer to a command typed wrong: not sent",
          len(log) == 1, [e["body"] for e in log])
    server.handlers["server:gcode_response"](
        "!! MMU issue: Gate 3 is empty!\nNo alternatives gates available")
    server.handlers["server:gcode_response"](
        "!! MMU issue: Gate 3 is empty!\nNo alternatives gates available")
    await parts.pause(0.3)
    check("a Happy Hare problem outside a print: Error once",
          len(log) == 2 and log[-1]["body"].startswith(
              "Gate 3 is empty! No alternatives"), [e["body"] for e in log])
    for t in list(c._tasks):
        t.cancel()


async def test_ace():
    print("multiACE: Quad Replenish backups, reload hold, slot ran empty")
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({}, {"spool_switch": [("ntfy", ntfy, False)],
                          "slot_empty": [("ntfy", ntfy, False)],
                          "error": [("ntfy", ntfy, False)]})
    STATE["print_task_config"] = dict(ACE_PTC)
    STATE["ace"] = ace_state([("ready", "", [0, 0, 0]),
                              ("ready", "PLA", BROWN),
                              ("ready", "PETG", BROWN),
                              ("ready", "PLA", BROWN)])
    await start_job(server)
    await parts.pause(0.3)
    check("found the ace object", c._ace_on)
    check("head mode: the other slots of the head's ACE with the same "
          "material and colour, in slot order",
          c._ace_candidates(3) == [(0, 1)], c._ace_candidates(3))
    STATE["ace"]["aces"][0]["slots"][2]["material"] = "PLA"
    STATE["ace"]["head_source"]["3"]["type"] = "pla"
    c._status["ace"] = STATE["ace"]
    check("material compared ignoring case; a chain of matches",
          c._ace_candidates(3) == [(0, 1), (0, 2)], c._ace_candidates(3))
    STATE["ace"]["head_source"]["3"]["type"] = "PLA"
    STATE["ace"]["aces"][0]["slots"][1]["status"] = "empty"
    check("a slot without filament at the gate is skipped",
          c._ace_candidates(3) == [(0, 2)], c._ace_candidates(3))
    STATE["ace"]["aces"][0]["slots"][1]["status"] = "ready"
    STATE["ace"]["quad_replenish"] = False
    check("Quad Replenish off: no candidates", c._ace_candidates(3) == [])
    STATE["ace"]["quad_replenish"] = True
    check("a head no ACE feeds has none", c._ace_candidates(0) == [])
    multi = ace_state([("ready", "PLA", BROWN)] * 4, head=1, src_slot=1,
                      mode="multi", units=3)
    c._status["ace"] = multi
    check("multi mode: the same slot of the other ACEs",
          c._ace_candidates(1) == [(1, 1), (2, 1)], c._ace_candidates(1))
    c._status["ace"] = STATE["ace"]
    check("1-based labels", c._ace_label(0, 1) == "ACE 1 slot 2"
          and c._ace_name(0, 1, 3) == "Generic PLA")

    # The slot feeding Toolhead 4 runs empty mid-print
    STATE["ace"]["aces"][0]["slots"][3]["status"] = "empty"
    await c._on_status_update({"ace": {"aces": STATE["ace"]["aces"]}}, 0)
    await told(log, 1, 0.5)
    titles = [e["title"].split(" ", 2)[2] for e in log]
    check("slot ran empty is reported", titles == ["spool in MMU ran out"],
          titles)
    body = log[0]["body"] if log else ""
    check("...naming the slot, the toolhead and the next slots",
          "ACE 1 slot 4 (Generic PLA), feeding Toolhead 4, has run out."
          in body and "Next: ACE 1 slot 2 (Generic PLA), an exact match."
          in body and "Then: ACE 1 slot 3 (Generic PLA)" in body, body)
    check("...with a spool picture", log and log[0].get("attach"))
    await c._on_status_update({"ace": {"aces": STATE["ace"]["aces"]}}, 0)
    await parts.pause(0.3)
    check("...once per slot", len(log) == 1, len(log))

    # Then the runout: held until Quad Replenish reloads the head
    pn.ACE_REFILL_WAIT = 1.5
    log.clear()
    ex = {"id": 523, "index": 3, "code": 0, "level": 2,
          "message": "[multiACE] Runout on Head 4 (ACE 1 / Slot 4) - "
                     "reload filament, then RESUME"}
    STATE["print_stats"] = ps("paused", exception=ex)
    c._status["print_stats"]["state"] = "paused"
    await server.handlers["job_state:state_changed"](
        JobEvent.PAUSED, {}, STATE["print_stats"])
    await parts.pause(0.5)
    check("the runout is held", not log, [e["title"] for e in log])
    STATE["ace"]["head_source"]["3"]["slot"] = 1
    await c._on_status_update(
        {"ace": {"head_source": STATE["ace"]["head_source"]}}, 0)
    await told(log, 1, 1.8)
    titles = [e["title"].split(" ", 2)[2] for e in log]
    check("the reload is the switch, no error",
          titles == ["switched to backup spool"], titles)
    body = log[0]["body"] if log else ""
    check("...from the empty slot to the new one, with what is next",
          "From ACE 1 slot 4 (Generic PLA) on Toolhead 4." in body
          and "To ACE 1 slot 2 (Generic PLA)." in body
          and "Next: ACE 1 slot 3 (Generic PLA), an exact match." in body,
          body)
    # The last slot: nothing after it
    log.clear()
    c._status["print_stats"]["state"] = "printing"
    STATE["ace"]["aces"][0]["slots"][2]["status"] = "empty"
    STATE["ace"]["aces"][0]["slots"][1]["status"] = "empty"
    STATE["ace"]["aces"][0]["slots"][0]["status"] = "empty"
    await c._on_status_update({"ace": {"aces": STATE["ace"]["aces"]}}, 0)
    await told(log, 1, 0.5)
    body = log[0]["body"] if log else ""
    check("the last slot empty: says the print job will pause",
          len(log) == 1 and "No matching slot on ACE 1: the print job will "
          "pause when Toolhead 4 runs out." in body, body)
    # A runout with nothing to reload from: the error after the wait
    log.clear()
    STATE["print_stats"] = ps("paused", exception=ex)
    c._status["print_stats"]["state"] = "paused"
    await server.handlers["job_state:state_changed"](
        JobEvent.PAUSED, {}, STATE["print_stats"])
    await told(log, 1, 0.5)
    titles = [e["title"].split(" ", 2)[2] for e in log]
    check("no slot left: the runout error at once", titles == ["Error: paused"],
          titles)
    # A reload that never comes: the error after the hold
    log.clear()
    STATE["ace"]["aces"][0]["slots"][2]["status"] = "ready"
    c._status["ace"] = STATE["ace"]
    STATE["print_stats"] = ps("paused", exception=ex)
    await server.handlers["job_state:state_changed"](
        JobEvent.PAUSED, {}, STATE["print_stats"])
    await parts.pause(0.5)
    check("held...", not log)
    await told(log, 1, 1.5)
    titles = [e["title"].split(" ", 2)[2] for e in log]
    check("...then the error", titles == ["Error: paused"], titles)
    pn.ACE_REFILL_WAIT = 180.

    # Print-start forecast: the ACE slots come before the toolheads
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({"spoolman_url": "http://spoolman:7912"},
                     {"filament_short": [("ntfy", ntfy, False)]})
    SPOOLS[10] = {"id": 10, "remaining_weight": 20.0, "initial_weight": 1000,
                  "filament": {"name": "PLA", "vendor": {"name": "X"},
                               "color_hex": "7A4A1E", "weight": 1000}}
    SPOOLS[20] = {"id": 20, "remaining_weight": 500.0, "initial_weight": 1000,
                  "filament": {"name": "PLA", "vendor": {"name": "X"},
                               "color_hex": "7A4A1E", "weight": 1000}}
    META["filament_weight"] = [50.0]
    STATE["print_task_config"] = dict(
        ACE_PTC, filament_spool_id=[20, 0, 0, 10], auto_replenish_filament=True)
    for first in (True, False):
        log.clear()
        STATE["ace"] = ace_state([("ready", "PLA", BROWN)] * 4,
                                 quad_first=first)
        await start_job(server)
        await told(log, 1, 0.8)
        body = log[0]["body"] if log else ""
        lines = body.splitlines()
        ace_at = next((i for i, l in enumerate(lines)
                       if l.startswith("Quad Replenish is on: ACE 1 slot 1"
                                       if first else "Then: ACE 1 slot 1")),
                      -1)
        th_at = next((i for i, l in enumerate(lines)
                      if l.startswith("Then: Toolhead 1" if first else
                                      "Refill is on. Next: Toolhead 1")), -1)
        check(f"forecast lists the ACE slots and the toolhead "
              f"(quad_first={first})",
              ace_at >= 0 and th_at >= 0
              and (ace_at < th_at) == first
              and "Together at least 520 g" in body, body)
        check("...with the picture", log and log[0].get("attach"))
    await server.handlers["job_state:state_changed"](
        JobEvent.COMPLETE, {}, ps("complete"))


async def test_file_pauses():
    print("Pauses in the print job's file")
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({}, {"started": [("ntfy", ntfy, False)],
                          "paused": [("ntfy", ntfy, False)]})
    prios = []
    real_at = c._at_priority
    c._at_priority = lambda rid, dests, p, *a: (prios.append((rid, p)),
                                                real_at(rid, dests, p, *a))[1]
    body = ["; start\n", "G28\n"]
    for layer in range(1, 60):
        body.append(";LAYER_CHANGE\n;Z:%d\n" % layer)
        body.append("G1 X10 Y10 E1\n" * 20)
        if layer == 12:
            body.append(";PAUSE_PRINT\nM117 Insert magnet now\nM601\n")
        if layer == 40:
            body.append("PAUSE ; swap to the red spool\n")
        if layer == 55:
            body.append("M600\n")
    text = "".join(body)
    with open(os.path.join(GCODES, "Magnets.gcode"), "w") as f:
        f.write(text)
    offsets = {k: text.index(k) for k in (";PAUSE_PRINT", "PAUSE ;", "M600")}
    await start_job(server, "Magnets.gcode")
    await parts.pause(0.4)
    check("three pauses found, merged marker+M117+M601 as one",
          [(p["layer"], p["message"], p["kind"]) for p in c._job_pauses]
          == [(12, "Insert magnet now", ""), (40, "swap to the red spool", ""),
              (55, "", "filament change")],
          c._job_pauses)
    check("every documented pause command is a pause (M25 too, Bambu's "
          "M400 U1); M250 and a plain M400 aren't",
          all(pn.jobfile.RX_PAUSE_CMD.match(x) for x in (
              b"PAUSE", b"M601", b"M226", b"M0", b"M1", b"M600", b"M25",
              b"M25 ; pause", b"M400 U1"))
          and not any(pn.jobfile.RX_PAUSE_CMD.match(x) for x in (
              b"M250", b"M2500", b"M400", b"M104 S200")))
    # Standalone: a job whose file arrives after it started (its first
    # print there) is read once the download ends
    late = os.path.join(GCODES, "Late.gcode")
    if os.path.exists(late):
        os.remove(late)
    real_job = (c._job_filename, c._job_active, c._job_pauses)
    c._job_filename, c._job_active = "Late.gcode", True
    await c._scan_job_file("Late.gcode", 0)
    none_yet = list(c._job_pauses)
    with open(late, "w") as f:
        f.write(text)
    await c._on_file_ready("Other.gcode")
    other = list(c._job_pauses)
    await c._on_file_ready("Late.gcode")
    check("a file downloaded after its job started: read then (pauses "
          "found), another file's arrival ignored",
          none_yet == [] and other == [] and len(c._job_pauses) == 3,
          (none_yet, other, c._job_pauses))
    os.remove(late)
    c._job_filename, c._job_active, c._job_pauses = real_job
    check("started says so", log and log[0]["body"].endswith(
        "\n\n⏸️ Print job contains 3 pauses (layers 12, 40, 55)."),
        log and log[0]["body"])
    log.clear()
    # The file's pause: file position just past the pause line
    STATE["virtual_sdcard"] = {"file_position": offsets["PAUSE ;"] + 30,
                               "progress": 0.5}
    STATE["print_stats"] = ps("paused", "Magnets.gcode")
    await server.handlers["job_state:state_changed"](
        JobEvent.PAUSED, {}, STATE["print_stats"])
    await parts.pause(3.6)
    check("the file's pause: Print paused, its template setting priority max",
          len(log) == 1 and prios == [("paused", "max")], prios)
    check("the file's pause is told apart from a person's",
          [e["title"] for e in log] == ["👋 U1 paused by the print job"]
          and log[0]["body"] == 'Magnets\nPause 2 of 3 at layer 40, as '
          'planned in the print job. "swap to the red spool"\n'
          'Waiting for you to resume…', log and (log[0]["title"], log[0]["body"]))
    log.clear()
    STATE["virtual_sdcard"]["file_position"] = offsets["M600"] - 5000
    await server.handlers["job_state:state_changed"](
        JobEvent.PAUSED, {}, STATE["print_stats"])
    await parts.pause(3.6)
    check("a pause elsewhere is the normal paused notification, at the "
          "row's priority",
          [e["title"] for e in log] == ["⏸️ U1 print paused"]
          and prios == [("paused", "max")], [e["title"] for e in log])
    log.clear()
    STATE["virtual_sdcard"]["file_position"] = offsets["M600"] + 5
    await server.handlers["job_state:state_changed"](
        JobEvent.PAUSED, {}, STATE["print_stats"])
    await parts.pause(3.6)
    check("M600: a filament change pause",
          log and "Pause 3 of 3 at layer 55 for a filament change, as planned "
          "in the print job." in log[0]["body"], log and log[0]["body"])
    await server.handlers["job_state:state_changed"](
        JobEvent.COMPLETE, {}, ps("complete", "Magnets.gcode"))
    log.clear()
    await start_job(server)
    await parts.pause(0.3)
    check("a file without pauses: nothing added",
          log and "Print job contains" not in log[0]["body"] and not c._job_pauses)
    await server.handlers["job_state:state_changed"](
        JobEvent.COMPLETE, {}, ps("complete"))


async def test_hook_mid_print():
    print("The print hook's line in the middle of a file")
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({}, {"complete": [("ntfy", ntfy, False)]})
    recheck, pn.HOOK_RECHECK = pn.HOOK_RECHECK, (0.2, 0.2)
    try:
        await start_job(server)
        await parts.pause(0.3)
        await c._on_remote("complete")

        async def reads_on():
            pos = 1000
            for _ in range(40):
                pos += 20000
                await c._on_status_update(
                    {"virtual_sdcard": {"file_position": pos}}, 0.)
                await asyncio.sleep(0.03)
        await reads_on()
        check("the print job reads on after the hook: its end is still "
              "to be reported", not c._job_done_sent and c._job_active)
        await parts.pause(3.6)
        await server.handlers["job_state:state_changed"](
            JobEvent.COMPLETE, {}, ps("complete"))
        await parts.pause(3.6)
        check("...and is, when it comes",
              len([e for e in log if "complete" in e["title"]]) == 2,
              [e["title"] for e in log])
        log.clear()
        await start_job(server)
        await parts.pause(0.3)
        await c._on_remote("complete")
        # A long PRINT_END (an unload): the position jumped once, before
        # the first look, then stays while the macro runs
        await c._on_status_update(
            {"virtual_sdcard": {"file_position": 900000}}, 0.)
        await parts.pause(0.8)
        check("a real end (the file stays where it is, even after a jump "
              "before the first look): reported once", c._job_done_sent)
        await server.handlers["job_state:state_changed"](
            JobEvent.COMPLETE, {}, ps("complete"))
        await parts.pause(3.6)
        await c._on_remote("complete")
        check("...by the hook", len([e for e in log if "complete"
                                     in e["title"]]) == 1,
              [e["title"] for e in log])
        # CANCEL_PRINT runs PRINT_END, with macros of any version
        log.clear()
        await start_job(server)
        await parts.pause(0.3)
        await c._on_remote("cancelled")
        await c._on_remote("complete")
        await server.handlers["job_state:state_changed"](
            JobEvent.CANCELLED, {}, ps("cancelled"))
        await parts.pause(3.6)
        check("both hooks in one end: Print cancelled only (off here), no "
              "Print complete", not [e for e in log if "complete"
                                     in e["title"]], log)
    finally:
        pn.HOOK_RECHECK = recheck


async def test_pause_reason():
    print("Print paused: why, when something says so")
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({}, {"paused": [("ntfy", ntfy, False)]})

    async def pause():
        log.clear()
        STATE["print_stats"] = ps("paused")
        await server.handlers["job_state:state_changed"](
            JobEvent.PAUSED, {}, STATE["print_stats"])
        await parts.pause(3.6)
        STATE["print_stats"] = ps("printing")
        await server.handlers["job_state:state_changed"](
            JobEvent.RESUMED, {}, STATE["print_stats"])
        return log[0] if log else {}

    SENSOR = "filament_switch_sensor filament_sensor"
    STATE[SENSOR] = {"filament_detected": True, "enabled": True}
    STATE["AFC"] = {"message": {"message": "", "type": ""},
                    "error_state": False}
    await start_job(server)
    await parts.pause(0.3)
    c._runout_sensors = [SENSOR]

    async def sensor(detected):
        STATE[SENSOR]["filament_detected"] = detected
        await c._on_status_update({SENSOR: {"filament_detected": detected}},
                                  0.)
    await sensor(True)
    e = await pause()
    check("unknown: the plain paused notification, nothing added",
          e.get("title") == "⏸️ U1 print paused" and e.get("body") == "Benchy",
          e)
    server.handlers["server:gcode_response"](
        "notify_pause Lane 2 ran out.")
    check("...a notify_pause line isn't a console event",
          not [x for x in CONSOLE if "Lane 2" in x])
    await sensor(False)
    e = await pause()
    check("a macro said why (notify_pause): first, as said",
          e.get("body") == "Benchy\nWhy: Lane 2 ran out.", e)
    drawn = []
    real_render = c._render_rows

    def render_rows(rows):
        drawn.append(rows)
        return real_render(rows)
    c._render_rows = render_rows
    e = await pause()
    check("...used once; then the runout sensor that just ran out, named",
          e.get("body") == "Benchy\nWhy: Filament ran out "
          "(filament_sensor).", e)
    check("...with the empty spool of the toolhead in use instead of the "
          "camera",
          len(drawn) == 1 and drawn[0][0]["remaining"] == 0.
          and drawn[0][0]["status"] == "red"
          and drawn[0][0]["word"] == "Ran out."
          and drawn[0][0]["toolhead"] == c._toolhead(0), drawn)
    c._render_rows = real_render
    c._runout_at[SENSOR] -= 60
    e = await pause()
    check("a sensor that ran out long before the pause (or empty all "
          "along, as an MMU's sensors are in normal use): unknown",
          e.get("body") == "Benchy", e)
    await sensor(True)
    await sensor(False)
    await sensor(True)
    e = await pause()
    check("...one that ran out and has filament again: unknown",
          e.get("body") == "Benchy", e)
    await sensor(False)
    STATE[SENSOR]["enabled"] = False
    STATE["AFC"] = {"message": {"message": "Runout triggered for lane lane2 "
                                "and runout lane is not setup",
                                "type": "error"}, "error_state": True}
    e = await pause()
    check("AFC's error (in plain words), before a sensor",
          e.get("body") == "Benchy\nWhy: lane2 ran out and has no backup"
          " lane set up.", e)
    STATE["AFC"] = {"message": {"message": "Lane loaded", "type": "info"},
                    "error_state": False}
    e = await pause()
    check("a sensor that is off doesn't count", e.get("body") == "Benchy", e)
    c._hh_on = True
    STATE["mmu"] = {"reason_for_pause": "Clog detected on gate 2",
                    "is_paused": True, "print_state": "pause_locked"}
    STATE[SENSOR]["enabled"] = True
    e = await pause()
    check("Happy Hare's own reason, before a sensor that ran out",
          e.get("body") == "Benchy\nWhy: Clog detected on gate 2.", e)
    import importlib.util

    def plugin(name):
        spec = importlib.util.spec_from_file_location(
            name + "_t", os.path.join(HERE, "..", "plugins", name,
                                      "__init__.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    c.printer.mmu_mods = [plugin("happy_hare"), plugin("afc")]
    STATE["mmu"] = {"reason_for_pause": "Gate 3 is empty!\nNo alternatives"
                    " gates available", "pause_hint": "Load a new spool",
                    "is_paused": True, "print_state": "pause_locked"}
    e = await pause()
    check("Happy Hare's reason with its hint, as sentences",
          e.get("body") == "Benchy\nWhy: Gate 3 is empty! No alternatives"
          " gates available. Load a new spool.", e)
    STATE["mmu"] = {"is_paused": False, "print_state": "printing"}
    STATE["AFC"] = {"message": {"message": "lane3 FAILED TO LOAD, CHECK "
                                "FILAMENT AT TRIGGER\n||==>--||----||\n"
                                "TRG   LOAD   HUB    TOOL",
                                "type": "error"}, "error_state": True}
    e = await pause()
    check("AFC's error in plain words, its diagram left out",
          e.get("body") == "Benchy\nWhy: lane3: the filament didn't load."
          " Check it at the lane's trigger.", e)
    STATE["AFC"] = {"message": {"message": "Lane loaded", "type": "info"},
                    "error_state": False}
    c.printer.mmu_mods = []
    STATE["mmu"] = {"reason_for_pause": "Clog detected on gate 2",
                    "is_paused": True, "print_state": "pause_locked"}
    STATE["mmu"] = {"reason_for_pause": "Old reason", "is_paused": False,
                    "print_state": "printing"}
    c._runout_at.clear()
    server.handlers["server:gcode_response"](
        "!! Move out of range: 10.000 500.000 2.000 [100.000]")
    e = await pause()
    check("...not when Happy Hare isn't paused; AFC's info message doesn't "
          "count; a Klipper error just before",
          e.get("body") == "Benchy\nWhy: Move out of range: 10.000 "
          "500.000 2.000 [100.000].", e)
    c._hh_on = False
    STATE.pop("mmu", None)
    c._console_errors.clear()
    c._console_errors.append((time.monotonic() - 60, "Old error"))
    server.handlers["server:gcode_response"]("notify_pause " + "x" * 400)
    c._pause_said = (time.monotonic() - 120, "too old")
    e = await pause()
    check("an old console error or an old notify_pause: unknown",
          e.get("body") == "Benchy", e)
    server.handlers["server:gcode_response"]("notify_pause " + "x" * 400)
    e = await pause()
    check("...a long reason is cut",
          len(e.get("body", "")) < 340 and "…" in e.get("body", ""), e)
    STATE.pop(SENSOR, None)
    STATE.pop("AFC", None)
    await server.handlers["job_state:state_changed"](
        JobEvent.COMPLETE, {}, ps("complete"))


async def test_upcoming_pause():
    print("Upcoming pause: N layers before each pause in the file")
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({"upcoming_pause_layers": "3"},
                     {"upcoming_pause": [("ntfy", ntfy, False)]})
    body = ["; start\n", "G28\n"]
    for layer in range(1, 60):
        body.append(";LAYER_CHANGE\n;Z:%d\n" % layer)
        body.append("G1 X10 Y10 E1\n" * 5)
        if layer == 2:
            body.append("M601\n")
        if layer == 12:
            body.append(";PAUSE_PRINT\nM117 Insert magnet now\nM601\n")
        if layer == 40:
            body.append("M600\n")
    with open(os.path.join(GCODES, "Magnets.gcode"), "w") as f:
        f.write("".join(body))
    await start_job(server, "Magnets.gcode")
    await parts.pause(0.4)

    async def at(layer):
        STATE["print_stats"] = ps("printing", "Magnets.gcode", info={
            "total_layer": 59, "current_layer": layer})
        await c._on_status_update({"print_stats": {"info": {
            "total_layer": 59, "current_layer": layer}}}, 0.)
        await parts.pause(0.3)
    await at(1)
    check("a pause sooner than 3 layers: sent at layer 1, with the real count",
          [(e["title"], e["body"]) for e in log] == [
              ("🔜 U1 pause in 1 layer",
               "Magnets\nUpcoming pause 1 of 3 at layer 2, in 1 layer.")],
          [(e["title"], e["body"]) for e in log])
    log.clear()
    for n in (2, 3, 4, 5, 6, 8):
        await at(n)
    check("nothing before the window", not log, [e["title"] for e in log])
    await at(9)
    await at(10)
    check("3 layers before: once, no message or kind in the text",
          [(e["title"], e["body"]) for e in log] == [
              ("🔜 U1 pause in 3 layers",
               "Magnets\nUpcoming pause 2 of 3 at layer 12, in 3 layers.")],
          [(e["title"], e["body"]) for e in log])
    log.clear()
    for n in range(11, 37):
        await at(n)
    check("then quiet until the next one", not log, [e["title"] for e in log])
    await at(38)
    check("a layer skipped past the window's start: sent with the real count",
          [e["title"] for e in log] == ["🔜 U1 pause in 2 layers"],
          [e["title"] for e in log])
    # The printer refuses a pause inside an excluded object: said, once
    log.clear()
    c._on_gcode_response("// Cannot pause while in an excluded region")
    c._on_gcode_response("// Cannot pause while in an excluded region")
    await parts.pause(0.2)
    check("a planned pause the printer skipped (inside an excluded "
          "object): said once, in plain words",
          [e["title"] for e in log] == ["⚠️ U1 planned pause skipped"]
          and "didn't happen" in log[0]["body"]
          and "excluded object" in log[0]["body"],
          [(e["title"], e["body"]) for e in log])
    await server.handlers["job_state:state_changed"](
        JobEvent.COMPLETE, {}, ps("complete", "Magnets.gcode"))
    await parts.pause(0.2)
    log.clear()
    # Moonraker restarted at layer 10: the pause at 12 was already had
    STATE["print_stats"] = ps("printing", "Magnets.gcode", info={
        "total_layer": 59, "current_layer": 10})
    STATE["virtual_sdcard"] = {"file_position": 1000, "progress": 0.2}
    server2, c = make({"upcoming_pause_layers": "3"},
                      {"upcoming_pause": [("ntfy", ntfy, False)]})
    await server2.handlers["server:klippy_ready"]()
    await parts.pause(0.4)
    check("joined part-way: the file's pauses read", len(c._job_pauses) == 3,
          c._job_pauses)
    await at(10)
    await at(11)
    check("joined inside a window: not sent again", not log,
          [e["title"] for e in log])
    _, c2 = make({}, {"upcoming_pause": [("ntfy", ntfy, False)]})
    check("default: 3 layers", c2.upcoming_layers == 3, c2.upcoming_layers)


async def test_prep_time():
    print("Preparation allowance: the ETA before printing begins")
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({}, {"started": [("ntfy", ntfy, False)]})
    c.tz = datetime.timezone.utc
    META.update(estimated_time=3600.0)
    with open(os.path.join(GCODES, "Prep.gcode"), "wb") as f:
        f.write(b"G1 X1\n" * 50)

    def eta_minutes(body):
        # After midnight the ETA carries a day ("+1d 00:25")
        m = re.search(r"ETA (~?)(?:\+\d+d )?(\d+):(\d+)", body)
        at = int(m.group(2)) * 60 + int(m.group(3))
        now = datetime.datetime.now(datetime.timezone.utc)
        return m.group(1), (at - (now.hour * 60 + now.minute)) % 1440

    async def start_preparing(profile):
        # A print job that hasn't begun printing (start_job's has)
        STATE["print_stats"] = ps("printing", "Prep.gcode", print_duration=0,
                                  total_duration=0)
        STATE["virtual_sdcard"] = {"file_position": 0, "progress": 0}
        await server.handlers["server:klippy_ready"]()
        c.printer = profile
        log.clear()
        await server.handlers["job_state:state_changed"](
            JobEvent.STARTED, {}, STATE["print_stats"])
        await parts.pause(0.3)

    # prep_minutes (U1 5.0, Hi 8), rounded to the minute
    for profile, minutes in ((_ext("snapmaker_u1").SnapmakerU1([]), 5),
                             (_ext("creality").Creality([]), 8)):
        await start_preparing(profile)
        body = log[-1]["body"] if log else ""
        tilde, ahead = eta_minutes(body)
        check(f"{profile.name}: Print started's ETA is ~, the estimate "
              f"plus {minutes} minutes", tilde == "~"
              and ahead in (60 + minutes - 1, 60 + minutes, 60 + minutes + 1),
              body)
        check("job.time.prep says how much is still to come",
              float(c._job_live()["time"]["prep"]) == minutes * 60.,
              c._job_live()["time"]["prep"])
        # Three minutes into preparing: that much less is added
        await c._on_status_update({"print_stats": {"total_duration": 180.0}},
                                  0.)
        check("less what the print job has already spent preparing",
              float(c._job_live()["time"]["prep"]) == (minutes - 3) * 60.,
              c._job_live()["time"]["prep"])
        # Printing has begun: no allowance, an exact ETA again
        await c._on_status_update({"print_stats": {"print_duration": 30.0}},
                                  0.)
        live = c._job_live()["time"]
        check("none once printing has begun", live["prep"] is None,
              live["prep"])
        await server.handlers["job_state:state_changed"](
            JobEvent.COMPLETE, {}, ps("complete", "Prep.gcode"))
        await parts.pause(0.2)
    # The U1 with bed levelling and flow calibration on two toolheads
    # chosen: 5.0 + (6.5 + 2 x 3.9) x 1.1 = 20.73, rounded: 21
    c._status["print_task_config"] = {
        "auto_bed_leveling": True, "flow_calibrate": True,
        "flow_calib_extruders": [True, True, True, True],
        "extruders_used": [False, False, True, True]}
    await start_preparing(_ext("snapmaker_u1").SnapmakerU1([]))
    check("U1: each chosen calibration's minutes added (bed levelling, "
          "flow calibration once per toolhead used)",
          float(c._job_live()["time"]["prep"]) == 21 * 60.,
          c._job_live()["time"]["prep"])
    check("...all of them timed: Print started says when the first layer "
          "starts", "ETA to start of first layer ~21" in (
              log[-1]["body"] if log else ""), log[-1:] )
    # A calibration chosen that isn't timed (a harness offering input
    # shaping; the U1's doesn't): no first-layer ETA (the print's ETA
    # still allows for what is known)
    await server.handlers["job_state:state_changed"](
        JobEvent.COMPLETE, {}, ps("complete", "Prep.gcode"))
    await parts.pause(0.2)
    c._status["print_task_config"]["shaper_calibrate"] = True
    u1x = _ext("snapmaker_u1").SnapmakerU1([])
    u1x.preprint_calibrations = dict(u1x.preprint_calibrations,
                                     shaper_calibrate="Input shaper")
    await start_preparing(u1x)
    check("one chosen calibration not timed: no first-layer ETA",
          "first layer" not in (log[-1]["body"] if log else "")
          and c._job_live()["time"]["first_layer"] is None
          and float(c._job_live()["time"]["prep"]) == 21 * 60.,
          (log[-1:], c._job_live()["time"]))
    await server.handlers["job_state:state_changed"](
        JobEvent.COMPLETE, {}, ps("complete", "Prep.gcode"))
    await parts.pause(0.2)
    c._status["print_task_config"] = {}
    # A printer that can't tell which calibrations a job chose (the
    # Bambu Lab A1): the ETA allows for its usual start, but no claim
    # about the first layer
    was_printer = c.printer
    c.printer = _ext("bambu_a1").BambuA1([])
    check("A1: no first-layer ETA (its calibrations aren't known), "
          "though its usual start is", not c._prep_known()
          and not c._prep_known(sample=True)
          and c._prep_allowance() == 6 * 60., c._prep_allowance())
    c.printer = was_printer
    # A printer whose preparation time isn't known: as before
    await start_preparing(pn.printers.Printer([]))
    body = log[-1]["body"] if log else ""
    tilde, ahead = eta_minutes(body)
    check("other printers: no allowance, no ~", tilde == ""
          and ahead in (59, 60, 61), body)
    META.clear()


async def test_error_index_default():
    print("Error Index: the printer profile's own, unless the harness "
          "names one")
    reset_world()
    server, c = make({}, {})
    c.printer = _ext("snapmaker_u1").SnapmakerU1([])
    check("Snapmaker U1: its error codes page, with nothing configured",
          c.error_index_url.startswith("https://wiki.snapmaker.com/")
          and (await c._env()).error_index_url == c.error_index_url,
          c.error_index_url)
    c.printer = _ext("elegoo_neptune4").Neptune4([])
    check("a printer without one: no link", c.error_index_url == "",
          c.error_index_url)
    pages = {
        "Creality Hi": _ext("creality").Creality([]),
        "Qidi Q2": _ext("qidi").QidiQ2([]),
        "FLSUN T1": _ext("flsun_t1").FlsunT1([]),
        "Flashforge AD5X": _ext("flashforge").Flashforge(["zmod_ifs"]),
        "Flashforge Creator 5": _ext("flashforge").Flashforge(
            [_ext("flashforge").CREATOR_5]),
        "Flashforge Adventurer 5M": _ext("flashforge").Flashforge([])}
    got = {}
    for name, pr in pages.items():
        c.printer = pr
        c._hostname = "Creality Hi-A1B2" if name == "Creality Hi" else ""
        got[name] = c.error_index_url
    c._hostname = "Creality K2 Plus-12AB"
    c.printer = pages["Creality Hi"]
    check("Creality's page for the Hi is the Hi's only: another Creality "
          "model has none", c.error_index_url == "", c.error_index_url)
    c._hostname = "hi"
    check("...nor one that can't be told to be a Hi (renamed): it may "
          "be another model",
          c.error_index_url == ""
          and not getattr(type(pages["Creality Hi"]), "error_index_url",
                          ""), c.error_index_url)
    kin = _ext("creality").Creality([])
    kin.model_code = lambda: "K1C9"
    c.printer = kin
    c._error_index_for = (None, "")
    check("...a Creality printer whose own model code is read and isn't "
          "the Hi's: none", c.error_index_url == "", c.error_index_url)
    c._error_index_for = ("stale", "https://stale/")
    c._hostname = ""
    check("the makers' own error pages: Creality's for the Hi, Qidi's, "
          "FLSUN's hardware problems, Flashforge's for each model (none "
          "for the Adventurer 5M)",
          got["Creality Hi"] == "https://wiki.creality.com/en/cr-series/"
          "creality-hi" and got["Qidi Q2"] == "https://wiki.qidi3d.com/en/QDC"
          and got["FLSUN T1"].endswith("/MachineHardwareProblems")
          and got["Flashforge AD5X"].endswith("/error_code_list_ad5x")
          and got["Flashforge Creator 5"].endswith("/error_code_creator_5")
          and got["Flashforge Adventurer 5M"] == "", got)
    server = Server()
    server.extra_components = {"webcam": Webcams([]), "spoolman": Spoolman()}
    named = pn.PushNotifications(Config(server, dict(
        name="U1", error_index_url="https://wiki.example.com/errors")))
    named.printer = _ext("snapmaker_u1").SnapmakerU1([])
    check("the harness's own wins", named.error_index_url
          == "https://wiki.example.com/errors", named.error_index_url)
    # Buttons/links: a fault with a code the printer has a page for links
    # that page, in the buttons and the text
    c.printer = _ext("bambu_a1").BambuA1([])
    ev = {"fault": {"code": "HMS_0300_0100_0001_0007"}}
    swap = c._error_swap("error", ev)
    check("Bambu: an HMS code's own wiki page in place of the list",
          swap == ("https://wiki.bambulab.com/en/hms/home",
                   "https://wiki.bambulab.com/en/x1/troubleshooting/hmscode/"
                   "0300_0100_0001_0007"), swap)
    check("...not for a code without one, nor a notification that isn't a "
          "fault", c._error_swap("error", {"fault": {"code": "0300_400C"}})
          is None and c._error_swap("complete", ev) is None)
    c.buttons = {"slots": [["ui", "Handy app", "bambulab://bbl/home"]],
                 "fault": ["error", "Error page",
                           "https://wiki.bambulab.com/en/hms/home"]}
    tok = pn.ERROR_PAGE.set(swap)
    try:
        got = c._links("error")
    finally:
        pn.ERROR_PAGE.reset(tok)
    check("...and in the text's links", got == [
        ("Handy app", "bambulab://bbl/home"), ("Error page", swap[1])], got)
    check("the text's links follow the slots, the fault button only on "
          "faults", c._links("complete") == [
              ("Handy app", "bambulab://bbl/home")], c._links("complete"))


async def test_mainsail_link():
    print("Mainsail's sidebar link to the settings page")
    import json as _json
    import subprocess as _sp
    from pushraker import sidebar as sb
    # sidebar.apply on its own: a plain config folder
    cfg = tempfile.mkdtemp(prefix="sidebar_", dir=WORK)
    navi = os.path.join(cfg, ".theme", "navi.json")
    other = {"title": "Wiki", "href": "https://wiki.example.com",
             "position": 90}
    msg = sb.apply(cfg, True)
    check("no .theme yet: made, with the one entry",
          "added" in msg and _json.load(open(navi)) == [sb.entry()]
          and sb.entry()["href"] == pn.PAGE_ENDPOINT, msg)
    with open(navi, "w") as f:
        _json.dump([other, dict(sb.entry(), title="Old")], f)
    sb.apply(cfg, True)
    check("...merged: the other links kept, ours replaced, not doubled",
          _json.load(open(navi)) == [other, sb.entry()], open(navi).read())
    stamp = os.stat(navi).st_mtime_ns
    check("...again: nothing to do, the file untouched",
          sb.apply(cfg, True) == "" and os.stat(navi).st_mtime_ns == stamp)
    sb.apply(cfg, False)
    check("...hidden: ours taken out, the others kept",
          _json.load(open(navi)) == [other])
    with open(navi, "w") as f:
        f.write("{not json")
    msg = sb.apply(cfg, True)
    check("...a navi.json that can't be read is left as it is",
          "not changed" in msg and open(navi).read() == "{not json", msg)
    os.remove(navi)
    check("...hidden with no navi.json: nothing", sb.apply(cfg, False) == "")
    # .theme is a theme's git checkout (linked into the config folder)
    repo = tempfile.mkdtemp(prefix="theme_", dir=WORK)
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", repo]
    _sp.run(git + ["init", "-q"], check=True)
    cfg2 = tempfile.mkdtemp(prefix="sidebar_", dir=WORK)
    os.symlink(repo, os.path.join(cfg2, ".theme"))
    sb.apply(cfg2, True)
    exclude = open(os.path.join(repo, ".git", "info", "exclude")).read()
    status = _sp.run(git + ["status", "--porcelain"], stdout=_sp.PIPE,
                     universal_newlines=True).stdout
    check("a theme's git checkout: navi.json written, kept out of its git "
          "status", os.path.exists(os.path.join(repo, "navi.json"))
          and "/navi.json" in exclude.splitlines() and status == "",
          (exclude, status))
    sb.apply(cfg2, True)
    check("...the exclude line only once",
          open(os.path.join(repo, ".git", "info", "exclude")).read()
          .count("/navi.json") == 1)
    repo2 = tempfile.mkdtemp(prefix="theme_", dir=WORK)
    git2 = git[:-1] + [repo2]
    _sp.run(git2 + ["init", "-q"], check=True)
    with open(os.path.join(repo2, "navi.json"), "w") as f:
        f.write("[]\n")
    _sp.run(git2 + ["add", "navi.json"], check=True)
    _sp.run(git2 + ["commit", "-qm", "theme"], check=True)
    cfg3 = tempfile.mkdtemp(prefix="sidebar_", dir=WORK)
    os.symlink(repo2, os.path.join(cfg3, ".theme"))
    msg = sb.apply(cfg3, True)
    check("...a theme that ships its own navi.json is left alone",
          "belongs to the theme" in msg
          and open(os.path.join(repo2, "navi.json")).read() == "[]\n", msg)
    # A config folder backed up with git: its repo is left as it is
    cfg4 = tempfile.mkdtemp(prefix="sidebar_", dir=WORK)
    git4 = git[:-1] + [cfg4]
    _sp.run(git4 + ["init", "-q"], check=True)
    sb.apply(cfg4, True)
    ex4 = os.path.join(cfg4, ".git", "info", "exclude")
    check("...a config folder backed up with git: navi.json written, its "
          "repo's exclude untouched",
          os.path.exists(os.path.join(cfg4, ".theme", "navi.json"))
          and "navi.json" not in (open(ex4).read() if os.path.exists(ex4)
                                  else ""))

    # The component: added at Klippy ready, follows the setting
    reset_world()
    conf_dir = os.path.join(WORK, "data", "config")
    os.makedirs(conf_dir, exist_ok=True)
    for name in ("config/pushraker.conf", "pushraker.secrets",
                 "config/.theme/navi.json"):
        try:
            os.remove(os.path.join(WORK, "data", name))
        except OSError:
            pass
    os.makedirs(os.path.join(conf_dir, ".theme"), exist_ok=True)
    cnavi = os.path.join(conf_dir, ".theme", "navi.json")
    with open(cnavi, "w") as f:
        _json.dump([other], f)
    server = Server()
    c = pn.PushNotifications(Config(server, dict(name="U1",
                                                 settle_time="0.1")))
    STATE["print_stats"] = ps("standby")
    await server.handlers["server:klippy_ready"]()
    check("Klippy ready: off by default, navi.json untouched",
          _json.load(open(cnavi)) == [other], open(cnavi).read())
    await server.endpoints["/server/pushraker/config"](
        WebRequest("POST", dict(mainsail_link="shown")))
    check("set to shown on the page: the link in Moonraker's config root, "
          "next to the others", _json.load(open(cnavi)) == [other,
                                                           sb.entry()],
          open(cnavi).read())
    await server.endpoints["/server/pushraker/config"](
        WebRequest("POST", dict(mainsail_link="hidden")))
    check("set to hidden on the page: taken out at once",
          _json.load(open(cnavi)) == [other]
          and "mainsail_link: hidden" in open(
              os.path.join(conf_dir, "pushraker.conf")).read(),
          open(cnavi).read())
    await server.endpoints["/server/pushraker/config"](
        WebRequest("POST", dict(mainsail_link="shown")))
    check("...shown again: back", _json.load(open(cnavi)) == [other,
                                                             sb.entry()])
    # The senders' debug lines (URLs with tokens) never reach the log, also
    # where the log takes everything (standalone's pushraker.log)
    alog = logging.getLogger("pushraker.send")
    was = (pn.SendLog.installed, alog.level, alog.propagate,
           list(alog.handlers), logging.getLogger().level)
    seen = []

    class Seen(logging.Handler):
        def emit(self, record):
            seen.append(record.getMessage())
    catch = Seen(logging.DEBUG)
    try:
        for h in list(alog.handlers):
            alog.removeHandler(h)
        pn.SendLog.installed = None
        alog.setLevel(logging.NOTSET)
        logging.getLogger().setLevel(logging.DEBUG)
        logging.getLogger().addHandler(catch)
        pn.SendLog.install()
        alog.debug("Telegram POST URL: https://api.telegram.org/"
                   "bot123456:SECRET/sendMessage")
        alog.warning("Failed to send")
        check("the senders' debug lines aren't passed on to a log at debug "
              "level, its warnings are", seen == ["Failed to send"], seen)
    finally:
        logging.getLogger().removeHandler(catch)
        logging.getLogger().setLevel(was[4])
        for h in list(alog.handlers):
            alog.removeHandler(h)
        for h in was[3]:
            alog.addHandler(h)
        pn.SendLog.installed = was[0]
        alog.setLevel(was[1])
        alog.propagate = was[2]

    # Every error from an endpoint is Moonraker's own kind (a bare one
    # reads as "Internal Server Error" on the page)
    for what, data in (("a number where a list goes",
                        {"destinations": [{"id": "a", "type": "ntfy",
                                           "forget": 5}]}),
                       ("a number too large", {"driver_temp": 1e999})):
        try:
            await server.endpoints["/server/pushraker/config"](
                WebRequest("POST", data))
            got = "no error"
        except server.error as e:
            got = "own"
        except Exception as e:
            got = repr(e)
        check(f"an endpoint's unexpected error ({what}) is Moonraker's "
              "own kind", got in ("own", "no error"), got)

    page = open(os.path.join(os.path.dirname(pn.__file__), "web",
                             "index.html"), encoding="utf-8").read()
    check("the page: the Mainsail sidebar link setting, loaded and saved",
          'id="nt-mainsail-link"' in page
          and "mainsail_link: el('nt-mainsail-link').value" in page)
    os.remove(cnavi)
    await c.close()


async def test_file_mode():
    print("Settings from pushraker.conf, the page's endpoints, live apply")
    reset_world()
    os.makedirs(os.path.join(WORK, "data", "config"), exist_ok=True)
    for name in ("config/pushraker.conf", "pushraker.secrets"):
        try:
            os.remove(os.path.join(WORK, "data", name))
        except OSError:
            pass
    server = Server()
    server.extra_components = {"webcam": Webcams([
        Webcam("case", "/webcam/snapshot.jpg", "/webcam/webrtc"),
        Webcam("usb", "/webcam2/snapshot.jpg", "/webcam2/webrtc", enabled=False)]),
        "spoolman": Spoolman()}
    c = pn.PushNotifications(Config(server, dict(
        name="U1", settle_time="0.1",
        error_index_url="https://wiki.example.com/errors")))
    served = (await c._ep_page(WebRequest("GET"))).decode("utf-8")
    klingon = (await c._ep_page(WebRequest(
        "GET", {"klingon": ""}))).decode("utf-8")
    lang_set = await c._ep_language(WebRequest("POST", {"language": "tlh"}))
    check("the page as the printer serves it: its texts filled in, in "
          "English; opened with ?klingon, in Klingon that once; Klingon "
          "can't be made the printer's language",
          '<html lang="en" dir="ltr">' in served
          and "Send to Pushraker team" in served and "[[t:" not in served
          and '<html lang="tlh" dir="ltr">' in klingon
          and "Pushraker ghomvaD yIngeH" in klingon
          and lang_set == {"language": "en"}, lang_set)
    check("file mode: endpoints registered, no rows yet",
          set(server.endpoints) == {f"/server/{b}/{p}" for b in (
              "pushraker", "push_notifications")
              for p in ("config", "test", "test_notification", "logging", "agree", "printer", "objects", "preview", "hooks",
                        "preview_image", "codemirror", "codemirror_js",
                        "extensions",
                        "status", "backup", "diagnostics", "language", "screen",
                        "macros", "maintenance",
                        "updates_check", "selfupdate", "history", "universal", "do_not_disturb",
                        "mute", "resources")}
          | {"/server/pushraker/page", "/pushraker", "/server/pushraker/hook",
             "/server/pushraker/mute_print", "/server/pushraker/mute_press",
             "/server/pushraker/stop_reminding"}
          and c.rows == {} and c.store is not None)
    STATE["print_stats"] = ps("standby")
    await server.handlers["server:klippy_ready"]()
    # Pushraker › Printer, on a fresh printer install: nothing downloaded
    # and a plain Klipper printer until the user saves a printer there; the
    # harness that would match only named (from the catalogue)
    for f in (c._printer_set_path, c._harness_path):
        if os.path.exists(f):
            os.remove(f)
    c._prior_settings = False
    await server.handlers["server:klippy_ready"]()
    v = await c._ep_printer(WebRequest("GET", {}))
    check("Printer page, fresh install: needed, the U1 named from the "
          "catalogue, running as a plain Klipper printer meanwhile",
          v["needed"] and v["detected"]["id"] == "snapmaker_u1"
          and not v["detected"]["generic"]
          and c.printer.key in ("moonraker", "generic")
          and "snapmaker_u1" in {h["id"] for h in v["harnesses"]}
          and "moonraker" not in {h["id"] for h in v["harnesses"]}, v)
    left = c._ext_missing(list(STATE))
    check("fresh install: no harness retried in the background either",
          not c._ext_harnesses() and all(
              _extensions.REGISTRY.catalog[i].get("kind") != "harness"
              for i in left), left)
    v = await c._ep_printer(WebRequest("POST", {"harness": "moonraker"}))
    with open(c._harness_path) as f:
        kept = f.read().strip()
    check("Printer page: a choice saved is used at once, kept, and the "
          "page no longer needed", not v["needed"]
          and v["harness"] == "moonraker" and kept == "moonraker"
          and c.printer.key in ("moonraker", "generic"), (v, kept))
    check("Printer page: the console's line for the choice, as standalone's",
          v.get("lines") == ["No harness: the generic Moonraker connector "
                             "(Klipper)"], v.get("lines"))
    try:
        await c._ep_printer(WebRequest("POST", {"harness": "nonsense"}))
        bad = None
    except Exception as e:
        bad = str(e)
    check("Printer page: an unknown harness refused", bool(bad), bad)
    r = await c._ep_printer(WebRequest("POST", {"harness": "moonraker",
                                                "job": True}))
    for _ in range(100):
        j = await c._ep_printer(WebRequest("GET", {"job": "1"}))
        if j["done"]:
            break
        await asyncio.sleep(0.02)
    check("Printer page as a job: started, its lines read while it runs, "
          "then done with the page's view", r == {"started": True}
          and j["done"] and not j["error"] and j["lines"][-1].startswith(
              "No harness") and j["view"]["harness"] == "moonraker", j)
    v = await c._ep_printer(WebRequest("POST", {"harness": ""}))
    check("Printer page: Detect automatically saved: the U1's harness used",
          v["harness"] == "" and c.printer.key == "snapmaker_u1"
          and (v.get("lines") or [""])[-1].startswith("Harness: "), v)
    was = c._status["print_stats"].get("state")
    c._status["print_stats"]["state"] = "printing"
    try:
        await c._ep_diagnostics(WebRequest("POST", {}))
        refused = ""
    except Exception as e:
        refused = str(e)
    c._status["print_stats"]["state"] = was
    check("diagnostics on a printer: refused while it's printing (the load "
          "could hurt the print)", c._on_printer and "Not while printing"
          in refused, refused)
    # One at a time, and stopped when a print starts meanwhile
    _diag = importlib.import_module(_extensions.REGISTRY.module(
        pn.CONNECTOR).__name__ + ".diagnostics")
    _collect, go = _diag.collect, asyncio.Event()

    async def slow_collect(client, extra, version, printer, run, progress,
                           out_path=""):
        progress(10, "gathering")
        await go.wait()
        progress(50, "gathering")
        import zipfile as _z
        with _z.ZipFile(out_path, "w") as z:
            z.writestr("pushraker.json", "{}")
        return "d.zip", out_path
    _diag.collect = slow_collect
    _client = getattr(c.server, "client", None)
    if _client is None:
        c.server.client = object()
    try:
        first = asyncio.ensure_future(
            c._ep_diagnostics(WebRequest("POST", {})))
        await asyncio.sleep(0)
        try:
            await c._ep_diagnostics(WebRequest("POST", {}))
            twice = ""
        except Exception as e:
            twice = str(e)
        go.set()
        r = await first
        check("diagnostics: a second download while one is gathered is "
              "refused, the first finishing", "already" in twice
              and r["name"] == "d.zip" and not c._diag_running, twice)
        # Pushraker only: its summary and its own lines of Moonraker's
        # log, nothing gathered from the printer
        import io as _io
        import zipfile as _zf
        _was_client = c.server.client

        class _LogClient:
            async def download(self, path, dest, limit, tail=False):
                with open(dest, "w") as f:
                    f.write("2026-12-18 10:00:00,000 [x.py:a()] - other\n"
                            "2026-12-18 10:00:01,000 [component.py:b()] - "
                            "[pushraker] sent\n  under it\n"
                            "2026-12-18 10:00:02,000 [x.py:a()] - other\n")
                return True
        c.server.client = _LogClient()
        # (the settings' time zone in its name: the printer's own clock is
        # often UTC)
        was_tz, c.tz = c.tz, datetime.timezone(
            datetime.timedelta(hours=13, minutes=45))
        stamps = [datetime.datetime.now(c.tz)]
        own = await c._ep_diagnostics(WebRequest(
            "POST", {"only": "pushraker"}))
        stamps.append(datetime.datetime.now(c.tz))
        c.tz = was_tz
        c.server.client = _was_client
        check("diagnostics: the file's name in the settings' time zone",
              any(t.strftime("-%Y-%m-%d-%H%M.zip") in own["name"]
                  for t in stamps), (own["name"], stamps))
        with _zf.ZipFile(_io.BytesIO(base64.b64decode(own["data"]))) as z:
            names = z.namelist()
            mine = z.read("logs/moonraker-pushraker-lines.log").decode() \
                if "logs/moonraker-pushraker-lines.log" in names else ""
        check("diagnostics, Pushraker only: its summary and its own log "
              "lines (with what's under them), no printer files",
              "pushraker.json" in names and "[pushraker] sent" in mine
              and "under it" in mine and "other" not in mine
              and not any(n.startswith(("state/", "config/", "gcode/"))
                          for n in names) and not c._diag_running,
              (names, mine))
        go.clear()
        second = asyncio.ensure_future(
            c._ep_diagnostics(WebRequest("POST", {})))
        await asyncio.sleep(0)
        c._status["print_stats"]["state"] = "printing"
        go.set()
        try:
            await second
            stopped = ""
        except Exception as e:
            stopped = str(e)
        c._status["print_stats"]["state"] = was
        check("diagnostics on a printer: stopped when a print starts "
              "meanwhile", "a print started" in stopped
              and not c._diag_running, stopped)
        # In the background (21 Dec): the file in Moonraker's logs folder,
        # kept 24 hours, its link sent (Diagnostics ready)
        go.set()
        logs = tempfile.mkdtemp()
        was_logs = c._logs_dir
        c._logs_dir = logs
        sent = []
        was_ready = c.diagnostics_ready

        async def ready(info, url=""):
            sent.append(info)
            return True
        c.diagnostics_ready = ready
        try:
            r = await c._ep_diagnostics(WebRequest("POST", {"action": "start"}))
            for _ in range(200):
                p = await c._ep_diagnostics(WebRequest(
                    "POST", {"action": "progress"}))
                if not p["running"] and sent:
                    break
                await asyncio.sleep(0.02)
            info = (await c._ep_diagnostics(WebRequest(
                "POST", {"action": "file"})))["file"]
            check("diagnostics in the background: started at once, the "
                  "file in Moonraker's logs folder, its link sent",
                  r == {"started": True} and info
                  and re.fullmatch(r"d-[A-Z2-9]{6}\.zip", info["name"])
                  and os.path.isfile(os.path.join(logs, info["name"]))
                  and info["path"] == "/server/files/logs/" + info["name"]
                  and sent and sent[0]["name"] == info["name"],
                  (r, info, sent))
            with zipfile.ZipFile(os.path.join(logs, info["name"])) as z:
                ident = z.read("identifier.txt").decode().strip()
            check("...its identifier in its name and in the file",
                  info["name"] == f"d-{ident}.zip", (info["name"], ident))
            check("...kept about 24 hours, no part file left",
                  abs(info["until"] - time.time() - 24 * 3600) < 120
                  and not any(n.endswith(".part") for n in os.listdir(logs)),
                  os.listdir(logs))
            # A restart: the file adopted for the rest of its 24 hours,
            # an older one and a cut-short one deleted
            open(os.path.join(logs, c.DIAG_PREFIX + "old.zip"), "w").close()
            os.utime(os.path.join(logs, c.DIAG_PREFIX + "old.zip"),
                     (time.time() - 3600, time.time() - 3600))
            os.rename(os.path.join(logs, info["name"]),
                      os.path.join(logs, c.DIAG_PREFIX + "new.zip"))
            open(os.path.join(logs, c.DIAG_PREFIX + "x.part"), "w").close()
            c._diag_file = None
            c._diag_find()
            left = sorted(os.listdir(logs))
            check("...after a restart: the newest kept, older and cut-short "
                  "ones deleted", left == [c.DIAG_PREFIX + "new.zip"]
                  and c._diag_info()["name"] == c.DIAG_PREFIX + "new.zip",
                  left)
            d = await c._ep_diagnostics(WebRequest("POST",
                                                   {"action": "delete"}))
            check("...Delete: the file gone", d["file"] is None
                  and os.listdir(logs) == [], os.listdir(logs))
            # A run that fails with an earlier file kept: the failure said
            # (not "Ready" with yesterday's file); a cancelled one: nothing
            keep = os.path.join(logs, c.DIAG_PREFIX + "earlier.zip")
            open(keep, "w").close()
            c._diag_adopt(keep)
            was_to_file = c.diag_to_file

            async def fails(*_a, **_k):
                raise RuntimeError("Diagnostics failed: no room")
            c.diag_to_file = fails
            c._diag_cancel = False
            await c._diag_background()
            info = c._diag_info()
            check("...a run that failed: said, the earlier file still "
                  "offered", info.get("error") == "Diagnostics failed: no room"
                  and info.get("name") == c.DIAG_PREFIX + "earlier.zip"
                  and not sent[1:], (info, sent))
            c._diag_cancel = True
            await c._diag_background()
            c._diag_cancel = False
            info = c._diag_info()
            check("...a cancelled run: nothing reported, no notification",
                  "error" not in info and not sent[1:], (info, sent))
            # A new run started (21 Dec: the earlier file went at its
            # start): the earlier one stays until the new one is there,
            # also when the new one is refused or fails
            async def start():
                try:
                    return await c._ep_diagnostics(WebRequest(
                        "POST", {"action": "start"}))
                except Exception as e:
                    return str(e)

            async def over():
                for _ in range(200):
                    p = await c._ep_diagnostics(WebRequest(
                        "POST", {"action": "progress"}))
                    if not p["running"]:
                        return
                    await asyncio.sleep(0.02)
            r = await start()
            await over()
            info = c._diag_info()
            check("a new run that fails: the last file is still there",
                  r == {"started": True} and os.path.isfile(keep)
                  and info.get("error") and info.get("name")
                  == os.path.basename(keep), (r, info))
            c._status["print_stats"]["state"] = "printing"
            r = await start()
            c._status["print_stats"]["state"] = was
            check("...one refused (printing): too", "printing" in r
                  and os.path.isfile(keep), r)
            c.diag_to_file = was_to_file
            real_stamp, seen = pn.diagsend.stamp, []

            def stamping(path):
                seen.append((os.path.isfile(keep), c._diag_pending))
                return real_stamp(path)
            pn.diagsend.stamp = stamping
            try:
                r = await start()
                twice = await start()
                await over()
            finally:
                pn.diagsend.stamp = real_stamp
            info = c._diag_info()
            check("...one that works: the last file goes once the new one "
                  "is made, and until then it's still said to be running",
                  seen == [(True, True)] and not os.path.isfile(keep)
                  and info and not info.get("error")
                  and os.listdir(logs) == [info["name"]]
                  and "already" in twice, (seen, info, os.listdir(logs)))
            # Room for only one of them: the last one goes first, said
            c._diag_drop()
            with open(keep, "wb") as f:
                f.truncate(120 << 20)
            c._diag_adopt(keep)
            was_d = shutil.disk_usage
            shutil.disk_usage = lambda p: types.SimpleNamespace(
                free=(10 << 20) + (0 if os.path.isfile(keep)
                                   else 120 << 20))
            try:
                r = await start()
                await over()
            finally:
                shutil.disk_usage = was_d
            check("...no room for both: the last file deleted first, and "
                  "said so", isinstance(r, dict) and "deleted" in r.get("note", "")
                  and not os.path.isfile(keep)
                  and not c._diag_info().get("error"), (r, c._diag_info()))
            c._diag_drop()
            was_d = shutil.disk_usage
            shutil.disk_usage = lambda p: types.SimpleNamespace(
                free=10 << 20)
            try:
                await c._ep_diagnostics(WebRequest("POST",
                                                   {"action": "start"}))
                low = ""
            except Exception as e:
                low = str(e)
            finally:
                shutil.disk_usage = was_d
            check("...refused when the printer is short of disk",
                  "disk" in low, low)
        finally:
            c.diagnostics_ready = was_ready
            c._logs_dir = was_logs
            shutil.rmtree(logs, ignore_errors=True)
    finally:
        _diag.collect = _collect
        if _client is None:
            del c.server.client
    os.remove(c._harness_path)
    os.remove(c._printer_set_path)
    c._prior_settings = True
    check("an upgrade (settings from before): counted as chosen, Detect "
          "automatically", not (await c._ep_printer(WebRequest("GET", {})))[
              "needed"])
    c._prior_settings = False
    printer_chosen()
    r = await c._ep_extensions(WebRequest("GET", {}))
    check("extensions endpoint: on the printer, every official one listed",
          r["mode"] == "printer" and {"snapmaker_u1", "afc"} <= {
              x["id"] for x in r["extensions"]} and not r["error"], r)
    # A GET does nothing, whatever it carries (a link or a picture
    # address a browser loads by itself must not install or remove)
    r = await c._ep_extensions(WebRequest("GET", {"action": "remove",
                                                  "id": "nonsense"}))
    check("extensions endpoint: an action on a GET is ignored (the list "
          "comes back, nothing is tried)",
          not r["error"] and "extensions" in r, r.get("error"))
    r = await c._ep_extensions(WebRequest("POST", {"action": "remove",
                                                   "id": "nonsense"}))
    check("extensions endpoint: removing what isn't installed is refused",
          "Not installed" in r["error"] and not r["restart"], r)
    # Settings › Automatically check for updates (a plugin's own), as
    # standalone's
    r = await c._ep_extensions(WebRequest("POST", {"action": "auto",
                                                   "id": "afc", "on": False}))
    check("extensions endpoint: a plugin's automatic update check turned "
          "off, and listed so", not r["error"] and r["auto"].get("afc")
          is False and "auto_global" in r, r.get("error"))
    r = await c._ep_extensions(WebRequest("POST", {"action": "auto",
                                                   "id": "afc", "on": True}))
    check("extensions endpoint: and back on", r["auto"].get("afc") is True,
          r.get("auto"))
    # Settings › Web UI: a plugin's web page on this printer
    # (a plugin with a web page on this printer, not answering yet: its
    # Settings still has the link)
    was_mods = getattr(c.printer, "mmu_mods", None)
    c.printer.mmu_mods = [types.SimpleNamespace(
        __name__="pushraker_ext_happy_hare",
        MMU_UI=[{"name": "Box", "port": 8291, "path": "/"}])]
    c._mmu_ui_found = []
    c.env.mmu_ui = []
    r = await c._ep_extensions(WebRequest("GET", {}))
    check("extensions endpoint: each plugin's web page listed (default)",
          set(r["links"].get("happy_hare") or {}) == {"default", "name", "typed"}
          and r["links"]["happy_hare"]["typed"] == ""
          and r["links"]["happy_hare"]["name"] == "MMU"
          and ":8291/" in r["links"]["happy_hare"]["default"], r.get("links"))
    r = await c._ep_extensions(WebRequest("POST", {
        "action": "link", "id": "happy_hare", "url": "http://10.0.0.40/box"}))
    check("extensions endpoint: a typed link saved and used",
          not r["error"] and r["links"]["happy_hare"]["typed"]
          == "http://10.0.0.40/box", r.get("error"))
    r = await c._ep_extensions(WebRequest("POST", {
        "action": "link", "id": "happy_hare", "url": "javascript:x"}))
    check("extensions endpoint: a link that isn't one refused",
          "link must look like" in (r["error"] or ""), r.get("error"))
    r = await c._ep_extensions(WebRequest("POST", {
        "action": "link", "id": "happy_hare", "url": ""}))
    check("extensions endpoint: back to the default",
          not r["error"] and r["links"]["happy_hare"]["typed"] == ""
          and not c.settings.get("plugin_links"), r.get("error"))
    c._mmu_ui_found = []
    c.env.mmu_ui = []
    c.printer.mmu_mods = was_mods
    check("klippy ready without a settings file: defaults, nothing enabled",
          c.rows == {} and c.settings["name"] == "U1"
          and not c.settings["enabled"])
    view = await server.endpoints["/server/pushraker/config"](
        WebRequest("GET"))
    check("GET config: the view with the printer's webcams and defaults",
          view["name"] == "U1" and view["meta"]["cameras"] == {
              "case": {"snapshot": True, "stream": True}}
          and view["meta"]["default_name"] == "U1"
          and view["meta"]["spoolman"] and view["meta"]["summary"]
          == "Notifications disabled", view["meta"])
    check("Spoolman's base URL from Moonraker's [spoolman] (its URL ends in /api)",
          c.env.spoolman_url == "http://spoolman:7912", c.env.spoolman_url)
    try:
        await server.endpoints["/server/pushraker/config"](
            WebRequest("POST", dict(enabled=True, provider="ntfy",
                                    server="https://a\x01b.example",
                                    topic="u1")))
        check("POST config: a bad setting is a 400 with the reason", False)
    except Server.error as e:
        check("POST config: a bad setting is a 400 with the reason",
              e.status_code == 400 and "a tab or another character" in str(e),
              str(e))
    # A save that fails: "Nothing was saved." unless the old secrets
    # couldn't be put back
    real_save = c.store.save
    msgs = []
    for err in (OSError("disk full"),
                pn.cfgmod.SecretsNotRestored("Settings save failed and the "
                                             "previous secrets could not be "
                                             "restored: disk full")):
        def failing(_s, err=err, own_only=False):
            raise err
        c.store.save = failing
        try:
            await server.endpoints["/server/pushraker/config"](
                WebRequest("POST", dict(enabled=True, provider="ntfy",
                                        server="https://ntfy.example.com",
                                        topic="u1")))
            msgs.append(None)
        except Server.error as e:
            msgs.append(str(e))
    c.store.save = real_save
    check("a failed save says Nothing was saved, except when the old "
          "secrets couldn't be restored",
          msgs[0] and "disk full. Nothing was saved." in msgs[0]
          and msgs[1] and "could not be restored" in msgs[1]
          and "Nothing was saved" not in msgs[1], msgs)
    GCODE.clear()
    view = await server.endpoints["/server/pushraker/config"](
        WebRequest("POST", dict(enabled=True, provider="ntfy",
                                server="https://ntfy.example.com", topic="u1",
                                camera="case", printer_url="http://u1",
                                progress_marks="25,75",
                                rows={"progress": {"enabled": True}})))
    check("POST config: saved, applied live (rows, snapshot, links)",
          "started" in c.rows and "progress_25" in c.rows
          and "progress_75" in c.rows and "progress_50" not in c.rows
          and c.snapshot_url == "http://127.0.0.1/webcam/snapshot.jpg"
          and c.name == "U1" and c.error_index_url.endswith("/errors")
          and view["meta"]["summary"] == "Enabled: ntfy", (sorted(c.rows),
                                                            c.snapshot_url))
    await asyncio.sleep(0.05)       # (told behind the save, not in it)
    check("...the Klipper hooks are told what to do",
          any("MACRO=_PUSHRAKER_HOOKS VARIABLE=complete VALUE=2" in g for g in GCODE)
          and any("VARIABLE=fault VALUE=2" in g for g in GCODE), GCODE)
    conf = open(os.path.join(WORK, "data", "config", "pushraker.conf")).read()
    check("...pushraker.conf written as INI",
          "[pushraker]" in conf and "server: https://ntfy.example.com" in conf
          and "progress: on, low, no_email" in conf
          and "progress_marks: 25,75" in conf, conf[:200])
    # Klipper restarts: its macro variables are back at their defaults
    GCODE.clear()
    await server.handlers["server:klippy_ready"]()
    await asyncio.sleep(0.05)
    check("the hooks are set again after a Klipper restart",
          any("VARIABLE=complete VALUE=2" in g for g in GCODE), GCODE)
    # With _PUSHRAKER_HOOKS_SET in Klipper: one line, only for the values
    # Klipper doesn't have already
    real_list = Klippy.get_object_list

    async def with_set(self, default=None):
        return await real_list(self) + ["gcode_macro _PUSHRAKER_HOOKS_SET"]
    Klippy.get_object_list = with_set
    have = dict(c.hook_values)
    STATE["gcode_macro _PUSHRAKER_HOOKS"] = dict(have, complete=0)
    GCODE.clear()
    c.hook_values = {}
    await c._push_hooks()
    check("...in one _PUSHRAKER_HOOKS_SET line, only what Klipper doesn't have",
          GCODE == ["_PUSHRAKER_HOOKS_SET COMPLETE=2"], GCODE)

    # Macros from before version 8, by their names
    async def older(self, default=None):
        return [o.replace("_PUSHRAKER_HOOKS", "_NTFY_HOOKS")
                for o in await with_set(self)]
    Klippy.get_object_list = older
    STATE["gcode_macro _NTFY_HOOKS"] = STATE.pop(
        "gcode_macro _PUSHRAKER_HOOKS")
    GCODE.clear()
    c.hook_values = {}
    await c._push_hooks()
    check("...older macros by their older name",
          GCODE == ["_NTFY_HOOKS_SET COMPLETE=2"], GCODE)

    async def two(self, default=None):
        return await with_set(self) + await older(self)
    Klippy.get_object_list = two
    STATE["gcode_macro _PUSHRAKER_HOOKS"] = dict(have, fault=1)
    GCODE.clear()
    c.hook_values = {}
    await c._push_hooks()
    check("...and both, where a printer has two copies",
          GCODE == ["_PUSHRAKER_HOOKS_SET FAULT=2",
                    "_NTFY_HOOKS_SET COMPLETE=2"], GCODE)
    del STATE["gcode_macro _NTFY_HOOKS"]
    Klippy.get_object_list = with_set
    STATE["gcode_macro _PUSHRAKER_HOOKS"] = have
    GCODE.clear()
    c.hook_values = {}
    await c._push_hooks()
    check("...nothing at all when Klipper has every value", GCODE == [],
          GCODE)
    macros = open(os.path.join(HERE, "..", "harnesses", "moonraker",
                               "pushraker.cfg")).read()
    send = macros[macros.index("[gcode_macro _PUSHRAKER_SEND]"):]
    send = send[:send.index("\n[", 1)]
    check("the hooks report only through the console line",
          'RESPOND PREFIX=pushraker_hook MSG="{params.EVENT}"' in send
          and "action_call_remote_method" not in macros, send)
    # (without a [respond] section, the Creality Hi, it comes as "// ...")
    heard, was = [], c._on_remote
    async def told(event="", **kw):
        heard.append(event)
    c._on_remote = told
    c._on_gcode_response("// pushraker_hook complete")
    c._on_gcode_response("// notify_pause Lane 2 ran out")
    await asyncio.sleep(0.05)
    c._on_remote = was
    check("...read with or without RESPOND", heard == ["complete"] and
          c._pause_said and c._pause_said[1] == "Lane 2 ran out", heard)
    c._pause_said = None
    # Another pushraker on the printer (a standalone one): the console
    # line for both, and what the other set is never lowered
    async def others():
        return ["pushraker-3fa9c1"]
    c._other_pushrakers = others
    STATE["gcode_macro _PUSHRAKER_HOOKS"] = dict(have, complete=2, cancelled=2,
                                            via_console=0)
    mine = pn.cfgmod.hook_values(c.settings, c.env)
    GCODE.clear()
    c.hook_values = {}
    await c._push_hooks()
    check("two pushrakers: hooks through the console line, the other's "
          "lift kept", GCODE and "VIA_CONSOLE=1" in GCODE[0]
          and "CANCELLED=" not in GCODE[0] and "COMPLETE=" not in GCODE[0],
          (GCODE, mine))
    del c._other_pushrakers
    # ...which is gone again: its values come down
    low = next(k for k in ("complete", "cancelled", "fault", "lift_mm")
               if int(mine.get(k) or 0) < 3)
    STATE["gcode_macro _PUSHRAKER_HOOKS"] = dict(have, **{low: 3})
    GCODE.clear()
    await c._push_hooks()
    check("...and brought down once the other one is gone",
          len(GCODE) == 1 and f"{low.upper()}={mine[low]}" in GCODE[0],
          (GCODE, mine))
    STATE["gcode_macro _PUSHRAKER_HOOKS"] = have
    Klippy.get_object_list = real_list
    del STATE["gcode_macro _PUSHRAKER_HOOKS"]
    # A hand edit: picked up by the watcher
    conf_path = os.path.join(WORK, "data", "config", "pushraker.conf")

    def hand_edit(line):
        # Into [pushraker] (the destinations' sections follow it)
        text = open(conf_path).read()
        with open(conf_path, "w") as f:
            f.write(re.sub(r"\nname: .*\n", f"\n{line}\n", text, count=1))
    hand_edit("name: Edited")
    os.utime(os.path.join(WORK, "data", "config", "pushraker.conf"), None)
    pn.SETTINGS_POLL = 0.1
    # A watcher at the short interval now (the component's own may be
    # partway through a 20 s wait)
    fast_watch = asyncio.ensure_future(c._watch_settings())
    await parts.pause(0.5)
    check("a hand edit to pushraker.conf is applied", c.name == "Edited",
          c.name)
    # A hand edit seen first by the page is applied too, not just shown
    text = open(conf_path).read()
    with open(conf_path, "w") as f:
        f.write(text.replace("name: Edited\n", "name: Edited2\n", 1))
    os.utime(os.path.join(WORK, "data", "config", "pushraker.conf"), None)
    fast_watch.cancel()
    pn.SETTINGS_POLL = 20.
    view = await server.endpoints["/server/pushraker/config"](
        WebRequest("GET"))
    check("a hand edit the page reads is applied as well",
          view["name"] == "Edited2" and c.name == "Edited2", c.name)
    pn.SETTINGS_POLL = 0.1
    # A hand edit to a number that isn't allowed: the nearest allowed one
    # is used, said once as a Pushraker error, and the page offers to
    # save it
    with open(conf_path) as f:
        text = f.read()
    was_line = next(ln for ln in text.splitlines()
                    if ln.startswith("# report_interval:"))
    errors = []

    class Catch(logging.Handler):
        def emit(self, record):
            if record.levelno >= logging.ERROR:
                errors.append(record.getMessage())
    catch = Catch()
    logging.getLogger().addHandler(catch)
    with open(conf_path, "w") as f:
        f.write(text.replace(was_line, "report_interval: 3", 1))
    await parts.pause(0.6)
    view = await server.endpoints["/server/pushraker/config"](
        WebRequest("GET"))
    pb = view["meta"]["stored_problem"]
    check("a number that isn't allowed in pushraker.conf: the nearest "
          "allowed one is used", view["report_interval"] == 5
          and "started" in c.rows, view["report_interval"])
    check("...said once, naming the setting",
          len([e for e in errors if e.startswith(
              "[pushraker] pushraker.conf needs attention: "
              "report_interval can't be 3") and "using 5" in e]) == 1,
          errors)
    check("...and the page says what the file has and what is used",
          pb["field"] == "report_interval" and pb["value"] == "3"
          and pb.get("using") == "5"
          and view["meta"]["sending"] == "repaired", pb)
    logging.getLogger().removeHandler(catch)
    with open(conf_path, "w") as f:
        f.write(text)
    await parts.pause(0.6)
    view = await server.endpoints["/server/pushraker/config"](
        WebRequest("GET"))
    check("...put right in the file: nothing more to say",
          not view["meta"]["stored_error"]
          and view["meta"]["sending"] == "current", view["meta"]["sending"])
    # A hand edit that leaves a destination not fully set up: applied,
    # that destination marked (not sent to until fixed), the page told
    with open(conf_path) as f:
        text = f.read()
    head = re.search(r"(?m)^\[pushraker destination .*\]\n", text)
    with open(conf_path, "w") as f:
        f.write(text[:head.end()] + "server: ftp://nope\n" + re.sub(
            r"(?m)^server:.*\n", "", text[head.end():], count=1))
    await parts.pause(0.4)
    view = await server.endpoints["/server/pushraker/config"](
        WebRequest("GET"))
    marked = [d for d in view["destinations"] if d.get("problem")]
    check("a destination broken by a hand edit: marked for the page, not "
          "sent to",
          marked and "Server must look like" in marked[0]["problem"]
          and marked[0]["problem_field"] == "server"
          and not any(pn.cfgmod.view(c.settings, d)["push_enabled"]
                      for d in c.settings["destinations"]
                      if d.get("problem")), marked)
    with open(conf_path, "w") as f:
        f.write(text)
    await parts.pause(0.6)
    status = await server.endpoints["/server/pushraker/status"](
        WebRequest("GET"))
    check("status endpoint", status["enabled"] and "started" in status["rows"]
          and status["cameras"] == ["case"], status)
    # The test endpoint: a stand-in
    sent = []

    class FakeAp:
        def __init__(self):
            self.urls = []

        def add(self, url):
            self.urls.append(url)
            return "nope" not in url

        def __iter__(self):
            return iter([FakeServer()])

        async def async_notify(self, title, body, attach=None, **_kw):
            sent.append((title, body, attach))
            return "fail" not in body
    real = pn.sending.Services
    pn.sending.Services = FakeAp
    try:
        res = await server.endpoints["/server/pushraker/test"](
            WebRequest("POST", dict(provider="ntfy",
                                    server="https://ntfy.example.com",
                                    topic="u1", camera="")))
        check("test endpoint: sends to the push service, reports lines",
              res["ok"] and sent and sent[0][0] == "🔔 Edited2 test"
              # (not the page's own request: without its marks)
              and any(l.startswith("Sent to ")
                      and "https://ntfy.example.com/u1" in l
                      for l in res["lines"])
              and res["lines"][-1] == "Test notification sent.", res)
        # A picture was taken, and the destination got the text alone (Home
        # Assistant's own panel shows none): the window says so
        kept = c._test_out, c._fetch_snapshot_sync, pn.cfgmod.camera
        for pictured in (False, True):
            async def out(*_a, **_k):
                return True, pictured, 1, ""

            def shot(*_a, **_k):
                path = os.path.join(tempfile.mkdtemp(), "shot.jpg")
                with open(path, "wb") as f:
                    f.write(b"x")
                return path
            c._test_out, c._fetch_snapshot_sync = out, shot
            pn.cfgmod.camera = lambda *_a: {"snapshot": "http://10.0.0.9/s"}
            try:
                res = await server.endpoints["/server/pushraker/test"](
                    WebRequest("POST", dict(
                        provider="ntfy", server="https://ntfy.example.com",
                        topic="u1", camera="case")))
            finally:
                c._test_out, c._fetch_snapshot_sync, pn.cfgmod.camera = kept
            check(f"...with its picture: {pictured}, and says so if not",
                  any("sent without the picture" in ln
                      for ln in res["lines"]) is not pictured
                  and "Attaching a camera snapshot" in res["lines"], res)
        kept = c._test_out, c._fetch_snapshot_sync, pn.cfgmod.camera
        c._test_out = out
        pn.cfgmod.camera = lambda *_a: {"snapshot": "http://10.0.0.9/s"}
        try:
            res = await server.endpoints["/server/pushraker/test"](
                WebRequest("POST", dict(
                    provider="gotify", gotify_server="https://g.example.com",
                    secret="AbCdEf123456789", camera="case")))
        finally:
            c._test_out, c._fetch_snapshot_sync, pn.cfgmod.camera = kept
        check("only a destination that can't have a picture: none is taken",
              not any("snapshot" in ln or "picture." in ln
                      for ln in res["lines"]), res)
        # Backup: the saved settings, no secrets; downloaded or sent
        nd = pn.cfgmod.new_destination
        saved_s = dict(c.settings, destinations=[
            dict(nd("ntfy", "push"), server="https://ntfy.example.com", auth="token",
                 topic="u1", secret="tok123",
                 secret_for="ntfy|ntfy.example.com"),
            dict(nd("email", "email"), email_password="pw456",
                 email_host="smtp.example.com", email_from="u1@example.com",
                 email_to="me@example.com", enabled=False),
            dict(nd("webhook", "webhook"),
                 webhook_url="https://hook.example.com/abc789",
                 enabled=False)])
        c.settings = saved_s
        # (a save goes by what is stored)
        c.store.save(json.loads(json.dumps(saved_s)))
        c.store.changed = lambda: False
        bk = await server.endpoints["/server/pushraker/backup"](
            WebRequest("POST", {"how": "download"}))
        text = json.dumps(bk)
        check("backup: the saved settings, without tokens, passwords or "
              "the webhook URL",
              bk["backup"]["pushraker_backup"] == 1
              and bk["backup"]["settings"]["destinations"][0]["topic"]
              == "u1"
              and "custom" in bk["backup"]["settings"]
              and bk["name"].startswith("pushraker-backup-")
              and bk["name"].endswith(".json")
              and not any(x in text for x in
                          ("tok123", "pw456", "abc789", "secret_for")), bk)
        check("backup: read back as settings",
              all(pn.cfgmod.backup_settings(json.loads(text)["backup"])[k]
                  == v for k, v in c.settings.items() if k not in (
                      # (Do not disturb: Pushraker's, not a printer's:
                      # test_do_not_disturb.py)
                      "destinations", "hooks", "camera_none",
                      "do_not_disturb")))
        for bad in ({}, {"pushraker_backup": 1}, {"pushraker_backup": 9,
                                                  "settings": {}}):
            try:
                pn.cfgmod.backup_settings(bad)
                check(f"backup_settings refuses {bad}", False)
            except pn.cfgmod.ConfigError:
                pass
        full = await server.endpoints["/server/pushraker/backup"](
            WebRequest("POST", {"how": "download", "secrets": True}))
        check("a request for the secrets gets none: no endpoint hands them "
              "out", "secrets" not in full["backup"] and not any(
                  x in json.dumps(full) for x in ("tok123", "pw456",
                                                  "abc789")), full.keys())
        oldfile = json.loads(json.dumps(full["backup"]))
        oldfile["secrets"] = {"secret": "filetoken", "email_password": "filepw",
                              "webhook_url": "https://hook.example.com/file"}
        got = await server.endpoints["/server/pushraker/backup"](
            WebRequest("POST", {"how": "restore", "backup": oldfile}))
        check("a file from an earlier build with secrets: restored without "
              "them", "secrets" not in got and "file" not in "".join(
                  str(got["view"].get(k)) for k in pn.cfgmod.SECRET_FIELDS)
              and "filetoken" not in json.dumps(got), list(got))
        notes = await server.endpoints["/server/pushraker/backup"](
            WebRequest("POST", {"how": "inspect", "backup": oldfile}))
        check("...and the Restore dialog says so",
              "Not used by this version: tokens and passwords."
              in notes["notes"], notes["notes"])
        # Reset…: sections back to a new install's, with their secrets
        rs = await server.endpoints["/server/pushraker/backup"](
            WebRequest("POST", {"how": "reset", "sections": ["destinations"]}))
        check("reset destinations: every one, with its secrets, nothing "
              "else", rs["forget"] == [] and rs["view"]["destinations"] == []
              and _no_to(rs["view"]["rows"]) == _no_to(saved_s["rows"]),
              rs["forget"])
        rs = await server.endpoints["/server/pushraker/backup"](
            WebRequest("POST", {"how": "reset", "sections": ["all"]}))
        fresh = pn.cfgmod.defaults(c.store.default_name, c.store.unavailable)
        check("reset all: a new install's settings, every destination gone",
              rs["view"]["destinations"] == []
              and _no_to(rs["view"]["rows"]) == _no_to(fresh["rows"]),
              rs["forget"])
        out, gone, _keys = pn.cfgmod.reset(
            dict(saved_s, custom=[{"name": "x"}], bed_cool_temp=55), fresh,
            ["stock", "custom"])
        check("reset stock and custom: the destinations stay",
              out["custom"] == [] and out["bed_cool_temp"] == 40
              and gone == [] and out["destinations"][0]["secret"] == "tok123",
              gone)
        for bad in ([], ["nope"], "all", None):
            try:
                pn.cfgmod.reset(saved_s, fresh, bad)
                check(f"reset refuses {bad!r}", False)
            except pn.cfgmod.ConfigError:
                pass
        stored = pn.cfgmod.validate({"enabled": False}, saved_s, c.env)
        kept = pn.cfgmod.validate({"enabled": False}, stored, c.env)
        page = [dict(d, secret="", email_password="", webhook_url="")
                for d in stored["destinations"]]
        page[1]["forget"] = ["email_password", "nonsense"]
        dropped = pn.cfgmod.validate(
            {"enabled": False, "destinations": page}, stored, c.env)
        dd = {d["id"]: d for d in dropped["destinations"]}
        check("saving after a reset drops that secret, not the others",
              kept["destinations"][1]["email_password"] == "pw456"
              and dd["email"]["email_password"] == ""
              and dd["email"]["email_password_for"] == ""
              and dd["push"]["secret"] == "tok123"
              and dd["webhook"]["webhook_url"]
              == "https://hook.example.com/abc789", dd)
        # Backup & Reset under Pushraker: several printers, chosen parts,
        # restored or reset at once (no Save & Apply)
        snap = json.loads(json.dumps(c.settings))
        ep = server.endpoints["/server/pushraker/backup"]
        who = await ep(WebRequest("POST", {"how": "who"}))
        check("who: this printer's name and model", who["name"]
              == c.settings["name"] and "model" in who, who)
        ex = await ep(WebRequest("POST", {"how": "export", "parts": [
            "stock", "custom"], "destinations": True}))
        check("export: only the parts chosen, destinations without "
              "secrets", "rows" in ex["printer"]["settings"]
              and "name" not in ex["printer"]["settings"]
              and ex["printer"]["parts"] == ["stock", "custom"]
              and len(ex["destinations"]) == 3
              and not any(x in json.dumps(ex) for x in
                          ("tok123", "pw456", "abc789")), ex["printer"])
        exg = await ep(WebRequest("POST", {"how": "export",
                                           "parts": ["general"]}))
        check("export general: the rest, not the destinations or rows",
              "name" in exg["printer"]["settings"]
              and "rows" not in exg["printer"]["settings"]
              and "destinations" not in exg["printer"]["settings"]
              and "destinations" not in exg, exg["printer"]["settings"])
        two = dict(ex["printer"], name="Other")
        bun = await ep(WebRequest("POST", {
            "how": "bundle", "printers": [ex["printer"], two],
            "destinations": ex["destinations"]}))
        check("bundle: one file, format 2, both printers",
              bun["backup"]["pushraker_backup"] == 2
              and len(bun["backup"]["printers"]) == 2
              and bun["name"].startswith("pushraker-backup-"), bun["name"])
        rd = await ep(WebRequest("POST", {"how": "read",
                                          "backup": bun["backup"]}))
        check("read: format 2 as is", [p["name"] for p in rd["printers"]]
              == [c.settings["name"], "Other"]
              and len(rd["destinations"]) == 3, rd["printers"][1]["parts"])
        rd1 = await ep(WebRequest("POST", {"how": "read",
                                           "backup": bk["backup"]}))
        check("read: a format 1 file is one printer with every part",
              len(rd1["printers"]) == 1 and rd1["printers"][0]["parts"]
              == ["general", "buttons", "stock", "custom"]
              and "destinations" not in rd1["printers"][0]["settings"]
              and len(rd1["destinations"]) == 3, rd1["printers"][0]["parts"])
        mine = json.loads(json.dumps(ex["printer"]))
        mine["settings"]["bed_cool_temp"] = 51
        mine["settings"]["name"] = "Not restored"
        await ep(WebRequest("POST", {"how": "apply", "printer": mine,
                                     "parts": ["stock"]}))
        check("apply: restored and saved at once, only the parts chosen",
              c.settings["bed_cool_temp"] == 51
              and c.settings["name"] == snap["name"]
              and c.store.load()["bed_cool_temp"] == 51
              and c.settings["destinations"][0]["secret"] == "tok123",
              c.settings["bed_cool_temp"])
        # A template edited since the backup: back to the backup's state
        await c._save(dict(c.settings, templates={
            "complete": {"title": "Edited since"}}))
        edited = bool((c.settings.get("templates") or {}).get("complete"))
        mine2 = json.loads(json.dumps(ex["printer"]))
        mine2["settings"]["templates"] = {}
        mine2["settings"]["bed_cool_temp"] = 51
        await ep(WebRequest("POST", {"how": "apply", "printer": mine2,
                                     "parts": ["stock"]}))
        check("apply: a notification edited since the backup goes back "
              "to what the backup has", edited and not (
                  c.settings.get("templates") or {}).get("complete"),
              c.settings.get("templates"))
        # A backup from another install: the same destinations under
        # other ids. Matched by kind and name, so the tokens here stay,
        # and the printer's notifications and channels follow
        swap = {d["id"]: "x" + d["id"] for d in ex["destinations"]}
        theirs = [dict(d, id=swap[d["id"]]) for d in ex["destinations"]]
        first = c.settings["destinations"][0]
        moved = json.loads(json.dumps(ex["printer"]))
        moved["settings"]["rows"]["complete"]["to"] = [swap[first["id"]]]
        moved["settings"]["dest_channels"] = {
            swap[k]: v for k, v in
            (moved["settings"].get("dest_channels") or {}).items()}
        moved["settings"]["dest_channels"][swap[first["id"]]] = "restored"
        was_on = c.settings["enabled"]
        r = await ep(WebRequest("POST", {"how": "apply",
                                         "destinations": theirs}))
        check("apply destinations from another install: matched by kind "
              "and name, ids and tokens here kept, nothing switched off",
              r["ids"] == {v: k for k, v in swap.items()}
              and [d["id"] for d in c.settings["destinations"]]
              == [d["id"] for d in ex["destinations"]]
              and c.settings["destinations"][0]["secret"] == "tok123"
              and c.settings["enabled"] == was_on
              and not any("switched off" in n for n in r["notes"]),
              (r, c.settings["destinations"][0]))
        await ep(WebRequest("POST", {
            "how": "apply", "printer": moved,
            "parts": ["general", "stock"], "ids": r["ids"]}))
        check("...then a printer: its notification's destination and its "
              "channel land on the destination here",
              c.settings["rows"]["complete"]["to"] == [first["id"]]
              and c.settings["dest_channels"].get(first["id"]) == "restored"
              and c.settings["enabled"] == was_on,
              (c.settings["rows"]["complete"],
               c.settings["dest_channels"]))
        m = await ep(WebRequest("POST", {"how": "map", "known": theirs}))
        check("map: the same matching without restoring the destinations",
              m["ids"] == r["ids"], m)
        # A destination of the backup's under another name here: its
        # notifications would go nowhere, so the restore says which
        renamed = [dict(d, name="Elsewhere " + d["name"])
                   if d["id"] == swap[first["id"]] else d for d in theirs]
        m2 = await ep(WebRequest("POST", {"how": "map", "known": renamed}))
        lone = json.loads(json.dumps(moved))
        lone["settings"]["rows"]["complete"]["to"] = [swap[first["id"]]]
        keep_rows = json.loads(json.dumps(c.settings["rows"]))
        keep_ch = dict(c.settings["dest_channels"])
        r2 = await ep(WebRequest("POST", {
            "how": "apply", "printer": lone, "parts": ["stock"],
            "ids": m2["ids"], "known": renamed}))
        check("apply stock, a backup destination with no match here: said "
              "by name",
              swap[first["id"]] not in m2["ids"]
              and any("No destination here matches" in n
                      and "Elsewhere " + first["name"] in n
                      for n in r2["notes"]), (m2, r2["notes"]))
        await c._save(dict(c.settings, rows=keep_rows,
                           dest_channels=keep_ch))
        # A file with the wrong shape inside: refused, not a crash
        try:
            await ep(WebRequest("POST", {
                "how": "apply", "printer": dict(moved, settings=dict(
                    moved["settings"], rows=["x"], custom=5)),
                "parts": ["stock", "custom"], "ids": r["ids"]}))
            bad_shape = "no error"
        except Exception as e:
            bad_shape = (getattr(e, "status_code", None), str(e))
        check("apply a file whose rows aren't rows: refused (400)",
              bad_shape != "no error" and bad_shape[0] == 400, bad_shape)
        # Backed up without the destinations: nothing about them in the
        # file, and a restore leaves each notification going where it
        # goes here
        bare = await ep(WebRequest("POST", {
            "how": "export", "parts": ["general", "stock", "custom"],
            "assignments": False}))
        bs = bare["printer"]["settings"]
        check("export without destinations: no notification's list, no "
              "topics or recipients, and said so in the file",
              bare["printer"].get("assignments") is False
              and "dest_channels" not in bs and "system_channels" not in bs
              and not any("to" in r for r in bs["rows"].values())
              and "destinations" not in bare, sorted(bs)[:8])
        to_was = json.loads(json.dumps(c.settings["rows"]["complete"]))
        ch_was = dict(c.settings["dest_channels"])
        bare["printer"]["settings"]["bed_cool_temp"] = 47
        r = await ep(WebRequest("POST", {
            "how": "apply", "printer": bare["printer"],
            "parts": ["general", "stock"], "ids": {"zz": "zz"}}))
        check("...restored: its settings, the destinations of each "
              "notification and the channels as they were here, said so",
              c.settings["bed_cool_temp"] == 47
              and c.settings["rows"]["complete"].get("to") == to_was.get("to")
              and c.settings["dest_channels"] == ch_was
              and any("no destinations" in n for n in r["notes"]),
              (c.settings["rows"]["complete"], r["notes"]))
        # Incoming webhooks: by name in the General part, never a key;
        # one that isn't here is made again with a new key
        await server.endpoints["/server/pushraker/hooks"](
            WebRequest("POST", {"add": "Doorbell"}))
        key_was = c.settings["hooks"][-1]["key"]
        hk = await ep(WebRequest("POST", {"how": "export",
                                          "parts": ["general"]}))
        check("export general: the incoming webhooks by name, no key",
              "Doorbell" in hk["printer"].get("hooks", [])
              and key_was not in json.dumps(hk), hk["printer"].get("hooks"))
        hk["printer"]["hooks"] = ["Doorbell", "Garage"]
        r = await ep(WebRequest("POST", {
            "how": "apply", "printer": hk["printer"], "parts": ["general"]}))
        names = {h["name"]: h["key"] for h in c.settings["hooks"]}
        check("...restored: the one here keeps its key, the missing one "
              "is made with a new one, and said so",
              names.get("Doorbell") == key_was and len(names.get(
                  "Garage", "")) > 20
              and any("Garage" in n for n in r["notes"]),
              (list(names), r["notes"]))
        # One restored destination with no token here (a new one): only
        # that one is switched off; the rest and the notifications stay on
        extra = ex["destinations"] + [{
            "id": "d9", "type": "webhook", "name": "Hook from elsewhere",
            "enabled": True}]
        on_was = [d["enabled"] for d in c.settings["destinations"]]
        r = await ep(WebRequest("POST", {"how": "apply",
                                         "destinations": extra}))
        # (switched off: kept with its problem, not sent to until fixed)
        got = {d["name"]: not d.get("problem")
               for d in c.settings["destinations"]}
        check("apply destinations, one without its webhook URL here: "
              "that one not sent to until it's entered, the others and "
              "the notifications as they were",
              got.get("Hook from elsewhere") is False
              and [d["enabled"] for d in c.settings["destinations"]
                   if d["name"] != "Hook from elsewhere"] == on_was
              and c.settings["enabled"] == was_on
              # (no line: the window says a backup holds no secret)
              and not any("Hook from elsewhere" in n for n in r["notes"]),
              (got, r["notes"]))
        gone = [dict(d, id="new" + d["id"], name="Other " + d["id"])
                for d in ex["destinations"]]
        r = await ep(WebRequest("POST", {"how": "apply",
                                         "destinations": gone}))
        check("apply destinations without tokens here: restored, not "
              "sent to until their token is entered (no line for it)",
              any(d.get("problem") for d in c.settings["destinations"])
              and not any("Other push" in n for n in r["notes"]),
              r["notes"])
        await c._save(dict(c.settings, bed_cool_temp=51))
        await ep(WebRequest("POST", {"how": "reset_now",
                                     "sections": ["general"]}))
        fresh = pn.cfgmod.defaults(c.store.default_name, c.store.unavailable)
        # Destinations reset with notifications on: all gone (their
        # secrets with them), notifications off, nothing refused
        keep_s = json.loads(json.dumps(c.settings))
        await c._save(dict(c.settings, enabled=True))
        rd2 = await ep(WebRequest("POST", {"how": "reset_now",
                                           "sections": ["destinations"]}))
        check("reset now, destinations, notifications on: none left, "
              "notifications off", not c.settings["destinations"]
              and c.settings["enabled"] is False
              and "tok123" not in json.dumps(c.store.load()), rd2)
        await c._save(keep_s)
        check("reset now: general back to new, saved at once, rows kept",
              c.settings["name"] == fresh["name"]
              and c.settings["bed_cool_temp"] == 51, c.settings["name"])
        # Buttons/links: a part of its own, not General's
        mine = json.loads(json.dumps(c.settings["buttons"]))
        mine["slots"][0] = {"kind": "none"}
        await c._save(dict(c.settings, buttons=mine, name="Mine"))
        await ep(WebRequest("POST", {"how": "reset_now",
                                     "sections": ["general"]}))
        check("reset now, general: the buttons kept",
              c.settings["name"] == fresh["name"]
              and c.settings["buttons"]["slots"][0] == {"kind": "none"},
              c.settings["buttons"])
        # Reset and Restore are whole: addresses and custom buttons they
        # don't have are deleted (23 Dec: a save that leaves them out
        # keeps them, and a Reset's buttons have none)
        full = {"slots": [{"kind": "ui"}, {"kind": "camera"},
                          {"kind": "custom", "id": "c1"}],
                "fault": {"kind": "error"},
                "urls": {"ui": ":4408/",
                         "spoolman": "http://10.0.0.9:7913/"},
                "custom": [{"id": "c1", "name": "Bed",
                            "url": "http://10.0.0.9:9000/"}]}
        before_bt = json.loads(json.dumps(c.settings["buttons"]))
        await c._save(dict(c.settings, buttons=full,
                           plugin_links={"happy_hare": "http://10.0.0.9:8291/"}))
        had = (c.settings["buttons"].get("custom"),
               c.settings.get("plugin_links"))
        await ep(WebRequest("POST", {"how": "reset_now",
                                     "sections": ["buttons"]}))
        check("reset now, Buttons/links: the typed addresses, the custom "
              "buttons and the MMU's typed address all gone, saved so",
              bool(had[0]) and bool(had[1])
              and not c.settings["buttons"].get("urls")
              and not c.settings["buttons"].get("custom")
              and not c.settings.get("plugin_links")
              and not c.store.load()["buttons"].get("custom")
              and [b["kind"] for b in c.settings["buttons"]["slots"]]
              == ["ui", "camera", "auto"], c.settings["buttons"])
        await c._save(dict(c.settings, buttons=full))
        older = {"name": "x", "model": "", "parts": ["buttons"],
                 "settings": {"buttons": {
                     "slots": [{"kind": "ui", "path": ":7125/"},
                               {"kind": "none"},
                               {"kind": "custom", "name": "Old",
                                "url": "http://old.example/"}],
                     "fault": {"kind": "none"}}}}
        await ep(WebRequest("POST", {"how": "apply", "printer": older,
                                     "parts": ["buttons"]}))
        got_bt = c.settings["buttons"]
        check("apply, a backup's buttons from before Button/link URLs: "
              "the backup's port and path and its own button; what it "
              "couldn't hold (Spoolman's address, the custom buttons) stays",
              got_bt.get("urls") == {
                  "ui": ":7125/", "spoolman": "http://10.0.0.9:7913/"}
              and [x["name"] for x in got_bt.get("custom") or []]
              == ["Bed", "Old"],
              got_bt)
        await c._save(dict(c.settings, buttons=full))
        plain = {"name": "x", "model": "", "parts": ["buttons"],
                 "knows": list(pn.cfgmod.BACKUP_KNOWS),
                 "settings": {"buttons": {
                     "slots": [{"kind": "ui"}, {"kind": "camera"},
                               {"kind": "auto"}],
                     "fault": {"kind": "error"}}}}
        await ep(WebRequest("POST", {"how": "apply", "printer": plain,
                                     "parts": ["buttons"]}))
        check("apply, a backup with no addresses or custom buttons: none "
              "after it", not c.settings["buttons"].get("urls")
              and not c.settings["buttons"].get("custom"),
              c.settings["buttons"])
        gen = {"name": "x", "model": "", "parts": ["general"],
               "settings": {"bed_cool_temp": 44, "plugin_links": {
                   "happy_hare": "http://10.0.0.9:8299/"}}}
        rdg = pn.cfgmod.backup_read({"pushraker_backup": 2,
                                     "printers": [gen]})
        await ep(WebRequest("POST", {"how": "apply", "printer": gen,
                                     "parts": ["general"]}))
        check("a General-only backup from when an MMU's typed address "
              "was General's: read as General only, and General restores "
              "the address", rdg["printers"][0]["parts"] == ["general"]
              and c.settings.get("plugin_links")
              == {"happy_hare": "http://10.0.0.9:8299/"},
              (rdg["printers"][0]["parts"], c.settings.get("plugin_links")))
        # General alone, from a file with another remote access name:
        # the buttons are this printer's own, and follow the name
        await c._save(pn.cfgmod.whole_buttons(dict(
            c.settings, remote_host="10.0.0.9",
            printer_url="http://10.0.0.9/", buttons=full,
            plugin_links={"happy_hare": "http://10.0.0.9:8291/"})))
        gen2 = {"name": "x", "model": "", "parts": ["general", "buttons"],
                "settings": {"remote_host": "u1.tail1234.ts.net",
                             "printer_url": "http://u1.tail1234.ts.net/",
                             "buttons": full}}
        await ep(WebRequest("POST", {"how": "apply", "printer": gen2,
                                     "parts": ["general"]}))
        moved_bt = json.loads(json.dumps(c.settings["buttons"]))
        await c._save(pn.cfgmod.whole_buttons(dict(
            c.settings, remote_host="10.0.0.9",
            printer_url="http://10.0.0.9/", buttons=full)))
        await ep(WebRequest("POST", {"how": "apply", "printer": gen2,
                                     "parts": ["general", "buttons"]}))
        check("apply, General alone with another remote access name: "
              "this printer's own addresses follow it; with the file's "
              "Buttons/links too: those as the file has them",
              moved_bt["urls"]["spoolman"] == "http://u1.tail1234.ts.net:7913/"
              and moved_bt["custom"][0]["url"]
              == "http://u1.tail1234.ts.net:9000/"
              and c.settings["remote_host"] == "u1.tail1234.ts.net"
              and c.settings["buttons"]["urls"]["spoolman"]
              == "http://10.0.0.9:7913/",
              (moved_bt, c.settings["buttons"]))
        await c._save(pn.cfgmod.whole_buttons(dict(
            c.settings, buttons=before_bt, plugin_links={},
            remote_host="")))
        # Incoming webhooks, the remote address, the notice: all gone
        await c._ep_hooks(WebRequest("POST", {"add": "Reset me"}))
        await c._save(dict(c.settings, remote_host="u1.tail1234.ts.net"))
        await ep(WebRequest("POST", {"how": "reset_now",
                                     "sections": ["stock"]}))
        kept = len(c.settings["hooks"])
        await ep(WebRequest("POST", {"how": "reset_now",
                                     "sections": ["general"]}))
        check("reset now, general: the incoming webhooks and the remote "
              "access hostname gone (kept by another part's reset)",
              kept == 1 and c.settings["hooks"] == []
              and c.store.load()["hooks"] == []
              and c.settings["remote_host"] == ""
              and c.store.load()["remote_host"] == "",
              (kept, c.settings["hooks"], c.settings["remote_host"],
               c.store.load()["hooks"], c.store.load()["remote_host"],
               c.store.load()["printer_url"]))
        await c._ep_agree(WebRequest("POST", {}))
        yes = (await c._ep_agree(WebRequest("GET", {})))["agreed"]
        no = (await c._ep_agree(WebRequest("POST", {"reset": True})))["agreed"]
        check("the no-warranty notice: asked again after a reset",
              yes and not no, (yes, no))
        check("Automatic by the button's place: Web UI, Live Camera, the "
              "maker's error page on a fault",
              (pn.cfgmod.button(c.settings, {"kind": "auto"}, c.env, 0)
               or ("",))[0] in ("ui", "")
              and pn.cfgmod.AUTO_KINDS == {0: "ui", 1: "camera",
                                           "fault": "error"}, "")
        await ep(WebRequest("POST", {"how": "reset_now",
                                     "sections": ["buttons"]}))
        check("reset now, buttons: as a new install has them",
              c.settings["buttons"] == fresh["buttons"],
              c.settings["buttons"])
        # Pushraker's own notifications: back to new
        uni = server.endpoints["/server/pushraker/universal"]
        row = dict(c.settings["rows"]["pushraker_error"], priority="min")
        await uni(WebRequest("POST", {"rows": {"pushraker_error": row}}))
        was = c.settings["rows"]["pushraker_error"]["priority"]
        await uni(WebRequest("POST", {"reset": True}))
        everywhere = [d["id"] for d in c.settings["destinations"]]
        got = c.settings["rows"]["pushraker_error"]
        check("Pushraker's own notifications reset: as new, on, to every "
              "destination, with this printer's topics and recipients",
              was == "min" and got["enabled"]
              and got["priority"]
              == fresh["rows"]["pushraker_error"]["priority"]
              and got["to"] == everywhere
              and all(c.settings["system_channels"].get(k) == v
                      for k, v in c.settings["dest_channels"].items() if v),
              (got, c.settings.get("system_channels")))
        # As up to 0.4.8: the topic and recipients with the destination
        now, c.settings = c.settings, dict(
            c.settings, dest_channels={}, system_channels={})
        d = await server.endpoints["/server/pushraker/config"](
            WebRequest("GET", {}))
        c.settings = now
        check("...from an earlier version's settings: the page is told what "
              "to fill them in with", any(d["dest_channels"].values())
              and d["meta"]["first_channels"] == d["dest_channels"],
              (d["meta"]["first_channels"], d["dest_channels"]))
        edited = dict(c.settings, templates={"complete": {
            "contents": "My own words {{ job.file }}"}})
        await c._save(edited)
        had = bool(c.settings["templates"].get("complete"))
        await ep(WebRequest("POST", {"how": "reset_now",
                                     "sections": ["stock"]}))
        check("reset now, stock notifications: an edited template back to "
              "its default too", had and not c.settings["templates"]
              .get("complete") and not c.store.load()["templates"]
              .get("complete"), c.settings["templates"])
        await c._save(snap)
        back = await server.endpoints["/server/pushraker/backup"](
            WebRequest("POST", {"how": "restore", "backup": bk["backup"]}))
        check("restore: the backup's settings, checked, for the page; the "
              "secrets' marks are this printer's",
              back["view"]["destinations"][0]["topic"] == "u1"
              and back["view"]["destinations"][0]["has_secret"]
              and not any(x in json.dumps(back["view"]) for x in
                          ("tok123", "pw456", "abc789"))
              and "meta" in back["view"], back["view"].get("destinations"))
        evil = json.loads(json.dumps(bk["backup"]))
        evil["settings"]["bed_cool_temp"] = '"><img src=x onerror=alert(1)>'
        try:
            await server.endpoints["/server/pushraker/backup"](
                WebRequest("POST", {"how": "restore", "backup": evil}))
            check("restore: a file with a value that isn't one is refused",
                  False)
        except Exception as e:
            check("restore: a file with a value that isn't one is refused",
                  "Can't restore" in str(e), e)
        sent.clear()
        res = await server.endpoints["/server/pushraker/backup"](
            WebRequest("POST", {"how": "push"}))
        check("backup sent by push, as a file",
              res["sent"] == "ntfy" and sent and sent[0][2]
              and sent[0][2].endswith(".json")
              and not os.path.exists(sent[0][2]), (res, sent))
        sent.clear()
        res = await server.endpoints["/server/pushraker/backup"](
            WebRequest("POST", {"how": "email", "to": "other@example.com"}))
        check("backup by email to the address given, email notifications "
              "off",
              res["sent"] == "other@example.com" and sent, (res, sent))
        targets = pn.cfgmod.backup_targets(dict(saved_s, destinations=[
            dict(saved_s["destinations"][0], type="gotify",
                 gotify_server="https://g.example.com",
                 secret="AbCdEf123456789")] + saved_s["destinations"][1:]))
        check("backup: Gotify can't send it",
              targets["push"] == "Gotify can't send files"
              and targets["email"] == ""
              and targets["email_to"] == "me@example.com", targets)
        try:
            await server.endpoints["/server/pushraker/backup"](
                WebRequest("POST", {"how": "email", "to": "nope"}))
            check("backup by email: a bad address is refused", False)
        except Exception as e:
            check("backup by email: a bad address is refused",
                  "email address" in str(e), e)
        del c.store.changed
    finally:
        pn.sending.Services = real
    try:
        await server.endpoints["/server/pushraker/test"](
            WebRequest("POST", dict(provider="ntfy", server="", topic="")))
        check("test endpoint: incomplete settings are a 400", False)
    except Server.error as e:
        check("test endpoint: incomplete settings are a 400",
              e.status_code == 400, str(e))
    pn.SETTINGS_POLL = 20.
    for t in list(c._tasks):
        t.cancel()


async def test_generic_printer():
    print("A printer without Snapmaker's objects: its own defaults")
    reset_world()
    STATE.pop("print_task_config", None)
    for name in ("config/pushraker.conf", "pushraker.secrets"):
        try:
            os.remove(os.path.join(WORK, "data", name))
        except OSError:
            pass
    server = Server()
    c = pn.PushNotifications(Config(server, dict(name="Hi", settle_time="0.1")))
    STATE["print_stats"] = ps("standby")
    await server.handlers["server:klippy_ready"]()
    conf = os.path.join(WORK, "data", "config", "pushraker.conf")
    check("generic printer detected, settings file written at first start",
          c.printer.name == "generic" and os.path.exists(conf))
    text = open(conf).read()
    check("...with the rows it can't produce off",
          "\ncalibration: off," in text and "\nwarning: off," in text
          and "\nerror: on," in text, text[-500:])
    view = await server.endpoints["/server/pushraker/config"](
        WebRequest("GET"))
    meta = {m["id"]: m for m in view["meta"]["rows"]}
    check("...and hidden on the page", meta["calibration"]["hidden"]
          and not meta["error"]["hidden"]
          # no heater_generic, purifier or DragonBreath: no chamber rows
          and meta["chamber_waiting"]["hidden"])
    with open(conf, "w") as f:
        f.write(text.replace("\nwarning: off,", "\nwarning: on,"))
    os.utime(conf, None)
    view = await server.endpoints["/server/pushraker/config"](
        WebRequest("GET"))
    meta = {m["id"]: m for m in view["meta"]["rows"]}
    check("turned on in pushraker.conf: shown", not meta["warning"]["hidden"])
    for t in list(c._tasks):
        t.cancel()

    # A harness moving an older setup over: settings imported at first
    # start, the older setup's generated files renamed out of the way
    reset_world()
    data = os.path.join(WORK, "data")
    for name in ("config/pushraker.conf", "pushraker.secrets"):
        try:
            os.remove(os.path.join(data, name))
        except OSError:
            pass
    ext = os.path.join(data, "ext2.cfg")
    with open(ext, "w") as f:
        f.write("[notifications]\nenabled: true\nprovider: ntfy\n"
                "server: https://ntfy.example.com\ntopic: u1x\nname: Martha\n")
    sec = os.path.join(data, "old.secrets")
    open(sec, "w").write("[notifications]\nsecret = tk_x\n")
    old = os.path.join(data, "old-notifications.cfg")
    open(old, "w").write("[push_notifications]\n")
    server = Server()
    c = pn.PushNotifications(Config(server, dict(
        name="U1", settle_time="0.1", import_settings=f"{ext} notifications",
        import_secrets=f"{sec} notifications", retire_files=old)))
    check("an older setup's generated file is renamed at start",
          not os.path.exists(old) and os.path.exists(old + ".old"))
    STATE["print_stats"] = ps("standby")
    await server.handlers["server:klippy_ready"]()
    check("older settings moved over at first start",
          c.settings["name"] == "Martha"
          and c.settings["destinations"][0]["topic"] == "u1x"
          and c.settings["destinations"][0]["secret"] == "tk_x"
          and "started" in c.rows,
          (c.settings["name"], sorted(c.rows)[:3]))
    for t in list(c._tasks):
        t.cancel()


class OldKlippy(Klippy):
    """klippy_apis of an older Moonraker: no subscription callback."""
    subscribed = []

    async def subscribe_objects(self, objs, default=None):
        OldKlippy.subscribed.append(dict(objs))
        return {k: copy.deepcopy(STATE.get(k, {})) for k in objs}


class OldServer(Server):
    """An older, flat Moonraker (the Creality Hi's): moonraker.conf in the
    firmware, the Klippy connection an attribute, not a component."""

    class klippy_connection:
        state = "ready"

    def lookup_component(self, name, default=None):
        if name == "klippy_apis":
            return OldKlippy()
        if name == "klippy_connection":
            raise self.error("no component klippy_connection")
        return super().lookup_component(name, default)

    def register_endpoint(self, path, methods, handler, transports=None,
                          wrap_result=True):
        # Moonraker before 2023: no content_type, no auth_required
        self.endpoints = getattr(self, "endpoints", {})
        self.endpoints[path] = handler
        self.endpoint_kw = getattr(self, "endpoint_kw", {})
        self.endpoint_kw[path] = dict(transports=transports,
                                      wrap_result=wrap_result)

    def get_app_args(self):
        return {"data_path": os.path.join(WORK, "olddata"),
                "config_file": os.path.join(WORK, "firmware", "moonraker",
                                            "moonraker.conf")}


async def test_old_moonraker():
    print("An older Moonraker (no moonraker.common): per-state job events, "
          "status as an event, settings in printer_data/config")
    from pushraker import compat
    reset_world()
    saved = compat.HAS_JOB_EVENT
    compat.HAS_JOB_EVENT = False
    try:
        server = OldServer()
        os.makedirs(os.path.join(WORK, "olddata"), exist_ok=True)
        c = pn.PushNotifications(Config(server, dict(name="Hi",
                                                     settle_time="0.1")))
    finally:
        compat.HAS_JOB_EVENT = saved
    check("old job events listened to, not job_state:state_changed",
          "job_state:started" in server.handlers
          and "job_state:complete" in server.handlers
          and "job_state:state_changed" not in server.handlers,
          sorted(server.handlers))
    check("status updates taken from server:status_update",
          "server:status_update" in server.handlers and not c._status_cb)
    STATE["print_stats"] = ps("standby")
    await server.handlers["server:klippy_ready"]()
    conf = os.path.join(WORK, "olddata", "config", "pushraker.conf")
    check("settings file in <data_path>/config, not next to a "
          "moonraker.conf outside the data path",
          os.path.exists(conf) and not os.path.exists(os.path.join(
              WORK, "firmware", "moonraker", "pushraker.conf")))
    check("subscribed without a callback (old signature)",
          OldKlippy.subscribed and "print_stats" in OldKlippy.subscribed[-1])
    log = []
    ntfy = FakeService(log, "ntfy")
    c.rows = {rid: ("snapshot", [pn.Destination("ntfy", ntfy, False)])
              for rid in ("started", "complete", "progress_50")}

    async def snap(*_a, **_k):
        return snapshot_file()
    c._fetch_snapshot = snap
    c._thumbnail = lambda *_a: None
    STATE["print_stats"] = ps("printing")
    STATE["virtual_sdcard"] = {"file_position": 1000, "progress": 0}
    await server.handlers["job_state:started"]({}, STATE["print_stats"])
    await parts.pause(0.4)
    check("job_state:started sends Started",
          [e["title"] for e in log if e["ok"]][:1]
          and "started" in log[0]["title"], [e["title"] for e in log])
    # 60% through the G-code's bytes (1000..11000): the 50% milestone
    await server.handlers["server:status_update"](
        {"virtual_sdcard": {"file_position": 7000, "progress": 0.6},
         "some_other_object": {"x": 1}})
    await parts.pause(0.4)
    check("server:status_update reaches the component",
          c._status["virtual_sdcard"].get("file_position") == 7000
          and "some_other_object" not in c._status)
    check("...and drives the progress notifications",
          any("50" in e["title"] for e in log), [e["title"] for e in log])
    # Older Moonraker merges every component's subscription into one: the
    # event carries fields and objects pushraker never asked for (job_state
    # and history subscribe all of print_stats; Creality's own fields)
    titles = [e["title"] for e in log]
    await server.handlers["server:status_update"](
        {"print_stats": {"state": "printing", "message": "", "power_loss": 0,
                         "z_pos": 41.2, "total_duration": 700.0,
                         "filament_used": 12.5, "info": {
                             "total_layer": None, "current_layer": None}},
         "virtual_sdcard": {"file_position": 7100, "progress": 0.61,
                            "layer": 3, "layer_count": 240, "run_dis": 1.5,
                            "first_layer_stop": False, "is_active": True},
         "webhooks": {"state": "ready", "state_message": "Printer is ready"},
         "box": {"state": "disconnect", "T1": {"material_type": ["-1"]}}})
    await parts.pause(0.3)
    check("fields and objects nobody here asked for: kept out of the way",
          c._status["print_stats"].get("state") == "printing"
          and c._status["virtual_sdcard"].get("file_position") == 7100
          and "box" not in c._status and "webhooks" not in c._status
          and [e["title"] for e in log] == titles, [e["title"] for e in log])
    n = len(log)
    done = ps("complete")
    await server.handlers["job_state:complete"](STATE["print_stats"], done)
    await parts.pause(0.6)
    check("job_state:complete sends Complete", len(log) > n,
          [e["title"] for e in log])
    check("Klipper state read from server.klippy_connection",
          not c._klippy_shutdown())
    OldServer.klippy_connection.state = "shutdown"
    check("...shutdown seen", c._klippy_shutdown())
    OldServer.klippy_connection.state = "ready"
    kw = server.endpoint_kw["/server/pushraker/page"]
    page = (await server.endpoints["/server/pushraker/page"](
        WebRequest("GET"))).decode("utf-8")
    check("settings page served by an old Moonraker: unwrapped, HTTP only "
          "(tornado sends bytes as text/html)",
          kw == dict(transports=["http"], wrap_result=False)
          and "/server/pushraker/config" in page
          and page.lstrip().lower().startswith("<!doctype html"), kw)
    for t in list(c._tasks):
        t.cancel()


async def test_page_current_moonraker():
    print("Settings page served by current Moonraker")
    reset_world()
    server = Server()
    c = pn.PushNotifications(Config(server, dict(name="Hi",
                                                 settle_time="0.1")))
    kw = server.endpoint_kw["/server/pushraker/page"]
    check("content type and no login for the static page itself",
          kw == dict(transports=["http"], wrap_result=False,
                     content_type="text/html; charset=UTF-8",
                     auth_required=False), kw)
    check("the JSON endpoints still need authorization",
          server.endpoint_kw["/server/pushraker/config"]["auth_required"])
    a = await server.endpoints["/server/pushraker/page"](WebRequest("GET"))
    b = await server.endpoints["/server/pushraker/page"](WebRequest("GET"))
    kept = pn._PAGES["en"]
    check("page read once, then from memory (one copy for every printer, "
          "as UTF-8)", a == b and b"<html" in a.lower() and kept is not None
          and pn._PAGES["en"] is kept and isinstance(kept[1], bytes))
    for t in list(c._tasks):
        t.cancel()


def test_compat_without_moonraker():
    print("pushraker.compat on a flat Moonraker: no moonraker package")
    import subprocess
    flat = tempfile.mkdtemp(prefix="flat_", dir=WORK)
    # The flat Moonraker's own script: must not be imported as a module
    with open(os.path.join(flat, "moonraker.py"), "w") as f:
        f.write("raise SystemExit('moonraker.py imported')\n")
    code = ("import sys; sys.path[:0] = [%r, %r]\n"
            "from pushraker import compat\n"
            "from pushraker.compat import JobEvent, KlippyState\n"
            "assert not compat.HAS_JOB_EVENT\n"
            "assert [e.name for e in JobEvent] == ['STANDBY', 'STARTED', "
            "'PAUSED', 'RESUMED', 'COMPLETE', 'CANCELLED', 'ERROR']\n"
            "assert str(JobEvent.COMPLETE) == 'complete' and "
            "JobEvent.CANCELLED.aborted and JobEvent.RESUMED.is_printing\n"
            "assert KlippyState.SHUTDOWN.value == 5\n"
            "assert sorted(compat.OLD_JOB_EVENTS)[0] == 'job_state:cancelled'\n"
            "import pushraker.component\n"
            "print('ok')\n") % (flat, SRC)
    r = subprocess.run([sys.executable, "-c", code], capture_output=True,
                       text=True, cwd=flat)
    check("fallback JobEvent/KlippyState, component imports, flat "
          "moonraker.py not imported", r.stdout.strip() == "ok",
          (r.stdout + r.stderr)[-600:])
    from pushraker import compat

    class OldKapis:      # Moonraker before 2023 (the Creality Hi's)
        async def subscribe_objects(self, objects, default=None):
            pass

    class NewKapis:      # current Moonraker
        async def subscribe_objects(self, objects, callback=None,
                                    default=None):
            pass
    check("subscribe_objects signature: old takes no callback, current does",
          not compat.takes_status_callback(OldKapis())
          and compat.takes_status_callback(NewKapis())
          and compat.takes_status_callback(Klippy())
          and not compat.takes_status_callback(OldKlippy()))
    data = os.path.join(WORK, "d")
    check("config dir: next to moonraker.conf inside the data path",
          compat.config_dir({"config_file": os.path.join(
              data, "config", "moonraker.conf")}, data)
          == os.path.join(data, "config"))
    check("config dir: <data>/config when moonraker.conf is elsewhere",
          compat.config_dir({"config_file": "/usr/share/moonraker/"
                             "moonraker.conf"}, data)
          == os.path.join(data, "config"))
    check("config dir: <data>/config without a config file",
          compat.config_dir({}, data) == os.path.join(data, "config"))


async def test_layers_turned_on_late():
    print("First layer started and Layer complete turned on mid-print")
    for by_object in (False, True):
        reset_world()
        logs = {rid: [] for rid in ("layer_started", "first_layer")}
        server, c = make({"layers_complete": "2"}, {
            rid: [("ntfy", FakeService(log, "ntfy"), False)]
            for rid, log in logs.items()})
        STATE["print_stats"] = ps("printing", info={"total_layer": 84,
                                                    "current_layer": 0})
        await server.handlers["server:klippy_ready"]()
        await server.handlers["job_state:state_changed"](
            JobEvent.STARTED, {}, STATE["print_stats"])
        await parts.pause(.1)
        rows, c.rows = c.rows, {}
        c._by_object = by_object
        c._objects = lambda: ["a", "b"]

        async def layer(n, cur="a"):
            await c._on_status_update({
                "print_stats": {"info": {"total_layer": 84,
                                         "current_layer": n}},
                "exclude_object": {"current_object": cur}}, 0.)
            await parts.pause(.1)
        for n in (1, 2, 3, 4):
            await layer(n)
        c.rows = rows
        for n in (80, 81):
            await layer(n)
        check("their layers are over: neither is sent"
              + (" (by object)" if by_object else ""),
              not logs["layer_started"] and not logs["first_layer"],
              {k: len(v) for k, v in logs.items()})
        if by_object:
            for n in (82, 83, 84):
                await layer(n, "b")
            check("...the next object's is", len(logs["first_layer"]) == 1,
                  logs["first_layer"])


async def test_creality_layers():
    print("Layers from virtual_sdcard (Creality's Klipper) when "
          "print_stats.info is empty")
    reset_world()
    STATE.pop("print_task_config", None)       # not a Snapmaker U1
    logs = {rid: [] for rid in ("layer_started", "first_layer", "complete")}
    server, c = make({"layers_complete": "2"}, {
        rid: [("ntfy", FakeService(log, "ntfy"), False)]
        for rid, log in logs.items()})
    STATE["print_stats"] = ps("printing", info={"total_layer": None,
                                                "current_layer": None})
    STATE["virtual_sdcard"] = {"file_position": 1000, "progress": 0,
                               "layer": 0, "layer_count": 240}
    await server.handlers["server:klippy_ready"]()
    await server.handlers["job_state:state_changed"](
        JobEvent.STARTED, {}, STATE["print_stats"])
    info = lambda: c._status["print_stats"].get("info")  # noqa: E731
    check("any printer: no printer profile needed",
          c.printer.name == "generic", c.printer.name)
    check("layer fields subscribed and queried", "layer" in (
        c._with_printer_fields({"virtual_sdcard": ["progress"]})
        ["virtual_sdcard"]))
    check("before layer 1: 0 of 240", info() == {"total_layer": 240,
                                                 "current_layer": 0}, info())

    async def vsd(**kw):
        await server.handlers.get("server:status_update", c._on_status_update)(
            {"virtual_sdcard": dict({"file_position": 1500}, **kw)}, 0.)
        await parts.pause(0.3)
    await vsd(layer=1)
    check("layer 1 starts: First layer started sent",
          len(logs["layer_started"]) == 1 and not logs["first_layer"],
          (info(), {k: len(v) for k, v in logs.items()}))
    await vsd(layer=3)
    check("layer 3 starts: 2 layers complete sent",
          len(logs["first_layer"]) == 1 and info()["current_layer"] == 3,
          (info(), {k: len(v) for k, v in logs.items()}))
    # A slicer that writes SET_PRINT_STATS_INFO wins
    await c._on_status_update({"print_stats": {"info": {
        "total_layer": 100, "current_layer": 5}}}, 0.)
    await vsd(layer=50)
    check("the slicer's SET_PRINT_STATS_INFO wins over virtual_sdcard",
          info() == {"total_layer": 100, "current_layer": 5}, info())
    await c._on_status_update({"print_stats": {"info": {
        "total_layer": None, "current_layer": None}}}, 0.)
    await vsd(layer=51)
    check("...back to virtual_sdcard when Klipper's info is reset",
          info() == {"total_layer": 240, "current_layer": 51}, info())
    # Creality zeroes both when the print ends
    await c._on_status_update({"print_stats": {"state": "complete"},
                               "virtual_sdcard": {"layer": 0,
                                                  "layer_count": 0}}, 0.)
    check("print ended (zeroed by the firmware): the job's last layer kept",
          info() == {"total_layer": 240, "current_layer": 51}, info())
    await c._on_status_update({"print_stats": {"state": "printing"}}, 0.)
    check("next print, before its layer count: nothing", info() == {
        "total_layer": None, "current_layer": None}, info())
    for t in list(c._tasks):
        t.cancel()

    # A standard virtual_sdcard (no layer fields): nothing changes
    reset_world()
    STATE.pop("print_task_config", None)
    server, c = make({}, {})
    STATE["print_stats"] = ps("printing", info={"total_layer": None,
                                                "current_layer": None})
    STATE["virtual_sdcard"] = {"file_position": 1000, "progress": 0.1}
    await server.handlers["server:klippy_ready"]()
    await c._on_status_update({"virtual_sdcard": {"progress": 0.2}}, 0.)
    check("standard virtual_sdcard: print_stats.info left as Klipper "
          "sends it", c._status["print_stats"]["info"] == {
              "total_layer": None, "current_layer": None},
          c._status["print_stats"].get("info"))
    for t in list(c._tasks):
        t.cancel()


async def test_missing_hardware_rows():
    print("Rows for hardware the printer doesn't have: hidden, settings kept")
    reset_world()
    STATE.pop("print_task_config", None)
    for name in ("config/pushraker.conf", "pushraker.secrets"):
        try:
            os.remove(os.path.join(WORK, "data", name))
        except OSError:
            pass
    STATE["heater_bed"] = {"temperature": 22}
    server = Server()
    c = pn.PushNotifications(Config(server, dict(name="Hi", settle_time="0.1")))
    STATE["print_stats"] = ps("standby")
    await server.handlers["server:klippy_ready"]()

    async def meta():
        view = await server.endpoints["/server/pushraker/config"](
            WebRequest("GET"))
        return {m["id"]: m for m in view["meta"]["rows"]}, view
    m, view = await meta()
    check("no chamber, no driver temperatures: those rows hidden",
          all(m[r]["hidden"] and not m[r]["available"] for r in (
              "chamber_waiting", "chamber_reached", "chamber_fault",
              "driver_hot")), {r: m[r]["hidden"] for r in m})
    check("...a heated bed: Bed cooled shown", not m["bed_cooled"]["hidden"])
    check("...hidden even though their saved setting is on",
          c.settings["rows"]["chamber_waiting"]["enabled"])
    # The page saves without the hidden rows: their settings stay as saved
    rows = {r: {"enabled": False, "priority": "default", "email": False}
            for r in m if not m[r]["hidden"]}
    await server.endpoints["/server/pushraker/config"](
        WebRequest("POST", {"rows": rows}))
    check("a save from the page leaves hidden rows' settings alone",
          c.settings["rows"]["chamber_waiting"]["enabled"]
          and not c.settings["rows"]["started"]["enabled"],
          (c.settings["rows"]["chamber_waiting"],
           c.settings["rows"]["started"]))
    for t in list(c._tasks):
        t.cancel()

    # The hardware there (a chamber heater, TMC2240 X/Y): shown
    STATE["heater_generic chamber"] = {"temperature": 30, "target": 0}
    STATE["tmc2240 stepper_x"] = {"temperature": 40}
    STATE["tmc2240 stepper_y"] = {"temperature": 41}
    server = Server()
    c = pn.PushNotifications(Config(server, dict(name="Hi", settle_time="0.1")))
    await server.handlers["server:klippy_ready"]()
    m, _ = await meta()
    check("a chamber heater and driver temperatures: their rows shown",
          not any(m[r]["hidden"] for r in ("chamber_waiting",
                                           "chamber_fault", "driver_hot")))
    for k in ("heater_generic chamber", "tmc2240 stepper_x",
              "tmc2240 stepper_y", "heater_bed"):
        STATE.pop(k, None)
    for t in list(c._tasks):
        t.cancel()

    # Happy Hare (the Qidi Box): its dryer isn't a chamber heater, its own
    # sensors aren't the printer's runout sensor
    hh = {"mmu": {}, "mmu_machine": {"num_units": 1, "unit_0": {
              "name": "unit0", "filament_heater":
              "heater_generic unit0_heater"}},
          "heater_generic unit0_heater": {"temperature": 25, "target": 0},
          "filament_switch_sensor extruder": {"filament_detected": True},
          "filament_switch_sensor mmu_entry_0": {"filament_detected": True},
          "filament_switch_sensor filament_tension": {
              "filament_detected": True}}
    STATE.update(hh)
    server = Server()
    c = pn.PushNotifications(Config(server, dict(name="Q", settle_time="0.1")))
    await server.handlers["server:klippy_ready"]()
    m, _ = await meta()
    check("Happy Hare's dryer alone: no chamber rows",
          c._ch_heaters == [] and m["chamber_waiting"]["hidden"],
          c._ch_heaters)
    check("...and only the printer's own runout sensor",
          c._runout_sensors == ["filament_switch_sensor extruder"],
          c._runout_sensors)
    for t in list(c._tasks):
        t.cancel()
    STATE["heater_generic chamber"] = {"temperature": 30, "target": 0}
    STATE["multi_color_controller"] = {}
    STATE["load_cell_probe"] = {}
    server = Server()
    c = pn.PushNotifications(Config(server, dict(name="Q", settle_time="0.1")))
    await server.handlers["server:klippy_ready"]()
    check("a Qidi Q2: its harness, the chamber heater named chamber",
          c.printer.name == "Qidi Q2"
          and c._ch_heaters == ["heater_generic chamber"],
          (c.printer.name, c._ch_heaters))
    for k in list(hh) + ["heater_generic chamber", "multi_color_controller",
                         "load_cell_probe"]:
        STATE.pop(k, None)
    for t in list(c._tasks):
        t.cancel()


async def test_mmus():
    print("MMU: mmu.* and event.mmu (multiACE, AFC, Happy Hare)")
    reset_world()
    STATE.pop("print_task_config", None)
    # The Qidi Box (Happy Hare), as the Q2 reports it
    STATE["mmu"] = {"gate": 1, "num_gates": 4, "gate_status": [2, 1, 0, 0],
                    "gate_material": ["PETG", "PETG", "", ""],
                    "gate_color": ["000000", "ffffff", "", ""],
                    "gate_vendor": ["Deeplee", "Deeplee", "", ""],
                    "gate_filament_name": ["PETG", "PETG", "", ""],
                    "gate_spool_id": [22, 20, -1, -1],
                    "gate_remaining_weight": [327, 949, -1, -1]}
    STATE["mmu_machine"] = {"num_units": 1, "unit_0": {
        "name": "unit0", "display_name": "QIDI-0", "vendor": "QIDI",
        "num_gates": 4, "first_gate": 0,
        "filament_heater": "heater_generic unit0_heater"}}
    server = Server()
    c = pn.PushNotifications(Config(server, dict(name="Q", settle_time="0.1")))
    await server.handlers["server:klippy_ready"]()
    out = await c._render_template(
        "{{ mmu.count }}|{{ mmu.happy_hare.unit0.name }}|"
        "{{ mmu.happy_hare.unit0.slot_count }}|"
        "{{ mmu.happy_hare.unit0.active_slot }}|"
        "{% for s in mmu.happy_hare.unit0.slots %}{{ s.label }}:"
        "{{ s.status }}:{{ s.material }}:{{ s.grams_left }};{% endfor %}")
    check("Happy Hare: each unit by its own name, slots from 1",
          out == "1|QIDI-0|4|2|QIDI-0 gate 0:ready:PETG:327;"
          "QIDI-0 gate 1:loaded:PETG:949;QIDI-0 gate 2:empty::n/a;"
          "QIDI-0 gate 3:empty::n/a;", out)
    ev = c._mmu_event("happy_hare", "unit0", 2)
    check("event.mmu: the unit, with the slot the event is about",
          ev and ev["slot"]["spool_id"] == 20 and ev["slot"]["name"] == "PETG"
          and ev["model"] == "QIDI", ev and ev["slot"])
    check("running low: the spool by its MMU slot, not the toolhead",
          c._low_desc(0, "Deeplee PETG", 20)
          == "QIDI-0 gate 1 (Deeplee PETG, spool #20)",
          c._low_desc(0, "Deeplee PETG", 20))
    for t in list(c._tasks):
        t.cancel()
    for k in ("mmu", "mmu_machine"):
        STATE.pop(k, None)
    # multiACE
    STATE["print_task_config"] = dict(ACE_PTC)
    STATE["ace"] = ace_state([("ready", "PLA", "7A4A1E")] * 4, units=2)
    server = Server()
    c = pn.PushNotifications(Config(server, dict(name="U", settle_time="0.1")))
    await server.handlers["server:klippy_ready"]()
    out = await c._render_template(
        "{{ mmu.count }}|{% for u in mmu.list %}{{ u.name }}:"
        "{{ u.slot_count }};{% endfor %}|{{ mmu.ace['1'].slots[3].status }}"
        "|{{ mmu.ace['1'].slots[3].label }}")
    check("multiACE: ACE 1 and 2, the slot feeding a toolhead loaded",
          out == "2|ACE 1:4;ACE 2:4;|loaded|ACE 1 slot 4", out)
    for t in list(c._tasks):
        t.cancel()
    # AFC
    reset_world()
    STATE.pop("print_task_config", None)
    STATE["AFC"] = {"current_load": "lane2"}
    for i, (col, w) in enumerate((("ff0000", 500), ("00ff00", 120)), 1):
        STATE[f"AFC_lane lane{i}"] = {"status": "Ready", "unit": "Turtle_1",
                                     "material": "PLA", "color": "#" + col,
                                     "spool_id": i, "weight": w, "map": f"T{i-1}"}
    server = Server()
    c = pn.PushNotifications(Config(server, dict(name="V", settle_time="0.1")))
    await server.handlers["server:klippy_ready"]()
    out = await c._render_template(
        "{% for s in mmu.afc.Turtle_1.slots %}{{ s.label }}:{{ s.status }}:"
        "{{ s.color }}:{{ s.grams_left }};{% endfor %}")
    check("AFC: each unit, its lanes by their own names",
          out == "Turtle_1 lane 1:ready:ff0000:500;"
          "Turtle_1 lane 2:loaded:00ff00:120;", out)
    # As AFC has a lane that was unloaded from the toolhead: its status is
    # "None", its filament still there
    for load, prep, raw, want in (
            (True, True, "None", "ready"), (False, True, "None", "ready"),
            (False, False, "None", "empty"), (None, None, "None", "empty"),
            (None, None, "Loaded", "ready")):
        c._status["AFC_lane lane1"] = dict(
            STATE["AFC_lane lane1"], status=raw, load=load, prep=prep)
        out = await c._render_template("{{ mmu.afc.Turtle_1.slots[0].status }}")
        check(f"AFC: load {load}, prep {prep}, status {raw}: {want}",
              out == want, out)
    check("event.mmu for a lane", (c._afc_mmu("AFC_lane lane2") or {})
          .get("slot", {}).get("number") == "lane2")
    for t in list(c._tasks):
        t.cancel()
    reset_world()


async def test_lookup_keeps_saves():
    print("A destination looked up again keeps a save made while it waited")
    reset_world()
    STATE["print_stats"] = ps("standby")
    server = Server()
    os.makedirs(os.path.join(WORK, "data", "config"), exist_ok=True)
    c = pn.PushNotifications(Config(server, dict(name="Martha")))
    await server.handlers["server:klippy_ready"]()
    st = pn.cfgmod
    find = st.telegram_find_chat
    loop = asyncio.get_running_loop()
    was_thread = c.eventloop.run_in_thread

    async def rit(f, *a):
        return await loop.run_in_executor(None, f, *a)
    c.eventloop.run_in_thread = rit

    def no_chat(v):
        if v["provider"] == "telegram" and not v["telegram_chat"]:
            raise st.ConfigError("Send the bot a message first")
        return ""

    def slow_found(v):
        if v["provider"] == "telegram" and not v["telegram_chat"]:
            time.sleep(0.6)
            v["telegram_chat"] = "42"
            return "Chat found"
        return ""
    try:
        st.telegram_find_chat = no_chat
        await c._save({"enabled": True, "provider": "ntfy",
                       "server": "https://ntfy.example.com", "topic": "m"})
        base = [dict(x) for x in c.settings["destinations"]]
        await c._save({"destinations": base + [dict(
            id="tg", type="telegram", enabled=True, name="TG",
            secret="123456:abcdefghijklmnopqrstuvwxyzABCDEFGHI")]})
        st.telegram_find_chat = slow_found
        retry = asyncio.ensure_future(c._retry_lookups())
        await parts.pause(0.15)
        st.telegram_find_chat = no_chat
        await c._save({"name": "Renamed", "countdown": 7})
        await retry
        tg = [x for x in c.settings["destinations"] if x["id"] == "tg"][0]
        disk = c.store.load()
        check("lookup: the chat found is saved",
              tg.get("telegram_chat") == "42" and not tg.get("lookup_failed"),
              tg)
        seen = (await c._view())["meta"]["found"]
        check("lookup: whose chat it is, for the destination's page",
              list(seen) == ["tg"] and seen["tg"], seen)
        check("lookup: the save made while it waited stays, in memory and "
              "on disk", c.settings["name"] == "Renamed"
              and c.settings["countdown"] == 7 and disk["name"] == "Renamed"
              and disk["countdown"] == 7,
              (c.settings["name"], disk["name"], disk["countdown"]))
    finally:
        st.telegram_find_chat = find
        c.eventloop.run_in_thread = was_thread


async def test_restore_enables():
    print("A restore onto a new install turns its notifications on")
    reset_world()
    server = Server()
    c = pn.PushNotifications(Config(server, dict(name="U1",
                                                 settle_time="0.1")))
    STATE["print_stats"] = ps("standby")
    await server.handlers["server:klippy_ready"]()
    ep = server.endpoints["/server/pushraker/backup"]
    nd = pn.cfgmod.new_destination
    fresh = json.loads(json.dumps(c.settings))
    src = dict(c.settings, enabled=True, name="Martha", destinations=[
        dict(nd("ntfy", "push"), server="https://ntfy.example.com",
             auth="token", topic="u1", secret="tok123",
             secret_for="ntfy|ntfy.example.com")])
    c.settings = src
    c.store.save(src)       # (a backup is of what is stored)
    bk = await ep(WebRequest("POST", {"how": "download"}))
    c.settings = fresh
    c.store.save(fresh)
    rd = await ep(WebRequest("POST", {"how": "read", "backup": bk["backup"]}))
    r1 = await ep(WebRequest("POST", {"how": "apply",
                                      "destinations": rd["destinations"]}))
    p = rd["printers"][0]
    await ep(WebRequest("POST", {"how": "apply", "printer": p,
                                      "parts": p["parts"], "ids": r1["ids"],
                                      "known": rd["destinations"]}))
    check("restored: Enable notifications on as in the backup",
          c.settings.get("enabled") is True, c.settings.get("enabled"))
    # Onto a printer of another kind (a new install before its printer
    # is chosen: Moonraker's generic one)
    c.printer = pn.printers.detect([], c._on_printer)
    c.settings = fresh
    c.store.save(fresh)
    r1 = await ep(WebRequest("POST", {"how": "apply",
                                      "destinations": rd["destinations"]}))
    await ep(WebRequest("POST", {"how": "apply", "printer": p,
                                      "parts": p["parts"], "ids": r1["ids"],
                                      "known": rd["destinations"]}))
    check("...onto another kind of printer too",
          c.settings.get("enabled") is True, c.settings.get("enabled"))


async def test_backup_from():
    print("Backups say where they come from; the Restore dialog's notes")
    reset_world()
    STATE.pop("print_task_config", None)
    STATE["filament_rack"] = {"vender": "Creality"}
    server = Server()
    real_info = Klippy.get_klippy_info if hasattr(Klippy, "get_klippy_info") \
        else None

    async def info(self, default=None):
        return {"hostname": "Creality Hi-A1B2", "software_version": "x"}
    Klippy.get_klippy_info = info
    try:
        c = pn.PushNotifications(Config(server, dict(name="Hi",
                                                     settle_time="0.1")))
        STATE["print_stats"] = ps("standby")
        await server.handlers["server:klippy_ready"]()
        got = await server.endpoints["/server/pushraker/backup"](
            WebRequest("POST", {"how": "download"}))
        check("Creality: the model from Klipper's hostname",
              c.printer.name == "creality"
              and got["backup"]["from"] == {"pushraker": pn.__version__,
                                            "printer": "Creality Hi"},
              got["backup"].get("from"))
        u1 = dict(got["backup"], **{"from": {"pushraker": "0.3.6",
                                             "printer": "Snapmaker U1"}})
        u1["settings"] = dict(u1["settings"])
        notes = (await server.endpoints["/server/pushraker/backup"](
            WebRequest("POST", {"how": "inspect", "backup": u1})))["notes"]
        check("inspect: older, another model, rows this printer hides",
              notes[0] == "Backup from Pushraker 0.3.6 (older)."
              and notes[1].startswith("Backup from a Snapmaker U1.")
              and notes[2].startswith("Not available on this printer:")
              and "Driver running hot" in notes[2], notes)
    finally:
        if real_info is None:
            del Klippy.get_klippy_info
        else:
            Klippy.get_klippy_info = real_info
        STATE.pop("filament_rack", None)
    creality = _ext("creality")
    cfgd = tempfile.mkdtemp(prefix="creality_", dir=WORK)
    sysconf = os.path.join(cfgd, "system_config.json")
    with open(sysconf, "w") as f:
        json.dump({"device_info": {"model": 1013, "model_str": "F018"},
                   "user_info": {"host_name": "Workshop"}}, f)
    hi = creality.Creality(["box"])
    hi.system_configs = (os.path.join(cfgd, "missing.json"), sysconf)
    check("Creality: the stock hostname first",
          hi.model("Creality Hi-A1B2") == "Creality Hi"
          and hi.model("Creality K2 Plus-A1B2") == "Creality K2 Plus")
    check("...renamed: the model code",
          hi.model("Workshop") == "Creality Hi")
    with open(sysconf, "w") as f:
        json.dump({"device_info": {"model_str": "F999"}}, f)
    check("...renamed, code not in the table: a plain name",
          hi.model("my-printer") == "Creality printer")
    for t in list(c._tasks):
        t.cancel()


async def test_discovered_cameras():
    print("Cameras Moonraker doesn't list: found at Klippy ready, offered")
    reset_world()
    STATE.pop("print_task_config", None)
    DISCOVERED.clear()
    DISCOVERED.update({
        "Camera (port 8080)": {"snapshot": "http://127.0.0.1:8080/?action="
                               "snapshot", "stream": ":8080/?action=stream"},
        "Camera (/webcam/)": {"snapshot": "http://127.0.0.1/webcam/?action="
                              "snapshot", "stream": "/webcam/?action=stream"}})
    server = Server()
    # Moonraker already has the /webcam/ one, under its own name
    server.extra_components = {"webcam": Webcams([
        Webcam("case", "/webcam/?action=snapshot", "/webcam/?action=stream")])}
    try:
        c = pn.PushNotifications(Config(server, dict(name="Hi",
                                                     settle_time="0.1")))
        STATE["print_stats"] = ps("standby")
        await server.handlers["server:klippy_ready"]()
        await parts.pause(0.2)
        view = await server.endpoints["/server/pushraker/config"](
            WebRequest("GET"))
        cams = view["meta"]["cameras"]
        check("a camera server Moonraker doesn't list is offered",
              "Camera (port 8080)" in cams and "case" in cams, sorted(cams))
        check("...but not again when Moonraker has the same address",
              "Camera (/webcam/)" not in cams, sorted(cams))
        check("...and never chosen for the user: Moonraker's own camera is",
              c.settings["camera"] == "case", c.settings["camera"])
        check("the notifications see it too",
              "Camera (port 8080)" in c.env.cameras)
    finally:
        DISCOVERED.clear()
    for t in list(c._tasks):
        t.cancel()


async def test_notification_files():
    print("One notification in a file: export, inspect, import")
    reset_world()
    STATE.pop("print_task_config", None)       # a plain Klipper printer
    STATE["bed_mesh"] = {"profile_name": "default"}
    server = Server()
    sent = []

    class FakeAp:
        def add(self, url):
            return True

        def __iter__(self):
            return iter([FakeServer()])

        async def async_notify(self, title, body, attach=None, **_kw):
            with open(attach, encoding="utf-8") as f:
                sent.append((title, os.path.basename(attach), json.load(f)))
            return True
    real = pn.sending.Services
    try:
        c = pn.PushNotifications(Config(server, dict(name="Hi",
                                                     settle_time="0.1")))
        STATE["print_stats"] = ps("standby")
        await server.handlers["server:klippy_ready"]()
        await parts.pause(0.2)
        ep = server.endpoints["/server/pushraker/backup"]

        async def call(how, **kw):
            return await ep(WebRequest("POST", dict(how=how, **kw)))

        def stock(rid, **n):
            return {"pushraker_notification": 1, "kind": "stock", "id": rid,
                    "notification": n}
        # Every stock notification: its file imports back to the same
        bad = []
        for rid in pn.cfgmod.TEMPLATE:
            row = c.settings["rows"][rid]
            out = await call("notification", via="download",
                             notification=stock(rid, **{
                                 k: v for k, v in row.items() if k != "to"}))
            back = await call("notification_import", file=out["file"])
            row = {k: v for k, v in row.items() if k != "to"}
            if back["row"] != row or back["template"] is not None or \
                    out["name"] != f"pushraker-{rid}.json":
                bad.append(rid)
        check("every stock notification: exported and imported back the "
              "same", not bad, bad)
        f = (await call("notification", via="download", notification=stock(
            "complete", enabled=False, priority="high", email=True,
            title="Done {{ job.file }}", topic="secret_topic",
            complete_objects="once")))["file"]
        check("a file: from, kind, id, the settings; never a topic",
              f["from"]["printer"] == "generic" and f["kind"] == "stock"
              and f["id"] == "complete" and f["notification"] == dict(
                  {k: v for k, v in pn.cfgmod.template_default(
                      "complete").items() if k != "topic"},
                  enabled=False, priority="high", email=True,
                  title="Done {{ job.file }}", complete_objects="once"), f)
        back = await call("notification_import", file=f)
        check("...imported: row, template edits, the row's own options",
              back["row"] == {"enabled": False, "priority": "high",
                              "email": True}
              and back["template"] == {"title": "Done {{ job.file }}"}
              and back["options"] == {"complete_objects": "once"}, back)
        # Replacing: what the file leaves out is the default again
        c.settings["templates"]["complete"] = {"contents": "mine"}
        back = await call("notification_import", file=stock("complete"))
        check("a stock one is replaced: what the file leaves out is the "
              "default", back["template"] is None
              and back["row"]["enabled"] is True, back)
        # Custom
        custom = {"pushraker_notification": 1, "kind": "custom",
                  "name": "Every5th", "notification": {
                      "evaluate": "layer", "when": "job.layer % 5 == 0",
                      "title": "Layer {{ job.layer }}", "image": "camera"}}
        back = await call("notification_import", file=custom)
        check("a custom one: checked, its defaults filled in",
              back["kind"] == "custom" and back["custom"]["name"] == "Every5th"
              and back["custom"]["evaluate"] == "layer"
              and back["custom"]["repeat"] == "change", back)
        out = await call("notification", via="download", notification=dict(
            custom, notification=dict(back["custom"], topic="t1")))
        check("...exported: its name, no topic, a file named after it",
              out["name"] == "pushraker-Every5th.json"
              and out["file"]["name"] == "Every5th"
              and "topic" not in out["file"]["notification"]
              and "name" not in out["file"]["notification"], out)
        first = await call("notification_import", file=custom)
        whole = (await call("notification", via="download", notification=dict(
            custom, notification=dict(first["custom"]))))["file"]
        check("an exported custom one is complete: every setting but its "
              "name, topic and destinations", set(whole["notification"]) == set(
                  pn.cfgmod.CUSTOM_DEFAULT) - {"topic", "to"}, whole["notification"])
        again = await call("notification_import", file=whole)
        whole2 = (await call("notification", via="download",
                             notification=dict(custom, notification=dict(
                                 again["custom"]))))["file"]
        check("...imported back it is the same settings, and exports the "
              "same file", again["custom"] == first["custom"]
              and whole2 == whole, (again, whole2))
        plain = (await call("notification", via="download",
                            notification=stock("complete")))["file"]
        d = pn.cfgmod.template_default("complete")
        check("a stock one is complete too: its text, image, camera and "
              "options as they are, even at today's default",
              all(plain["notification"].get(k) == d[k] for k in (
                  "title", "contents", "image", "camera", "remaining"))
              and "complete_objects" in plain["notification"]
              and "topic" not in plain["notification"], plain["notification"])
        back = await call("notification_import", file=plain)
        check("...imported, text equal to the default isn't an edit",
              back["template"] is None, back["template"])
        changed = json.loads(json.dumps(plain))
        changed["notification"]["title"] = "Mine"
        back = await call("notification_import", file=changed)
        check("...text that differs is", back["template"] == {"title": "Mine"},
              back["template"])
        # The camera: only one this printer has
        here = ((c.settings.get("templates") or {}).get("paused")
                or {}).get("camera", "")
        back = await call("notification_import", file=stock(
            "paused", camera="case"))
        check("a camera this printer doesn't have: the one here stays",
              (back["template"] or {}).get("camera", "") == here,
              (back, here))
        # The topic: private, in neither direction
        c.settings["templates"]["paused"] = dict(
            c.settings["templates"].get("paused") or {}, topic="mine")
        back = await call("notification_import", file=stock(
            "paused", topic="theirs"))
        check("a topic in a file is ignored: the one here stays",
              back["template"].get("topic") == "mine", back)
        out = await call("notification", via="download", notification=stock(
            "paused", enabled=True))
        check("...and never exported, though this one has a topic",
              "topic" not in out["file"]["notification"], out["file"])
        r = await call("notification_inspect", file=stock(
            "paused", topic="theirs"))
        check("...named under Not used",
              "Not used by this version: topic." in r["notes"], r["notes"])
        c.settings["custom"] = [dict(pn.cfgmod.CUSTOM_DEFAULT,
                                     name="Every5th", topic="mine2")]
        back = await call("notification_import", file=dict(
            custom, notification=dict(custom["notification"],
                                      topic="theirs")))
        check("...a custom one of the same name keeps its own",
              back["custom"]["topic"] == "mine2", back)
        back = await call("notification_import", file=dict(
            custom, name="Brand_new", notification=dict(
                custom["notification"], topic="theirs")))
        check("...a new one has none", back["custom"]["topic"] == "", back)
        c.settings["custom"] = []
        c.settings["templates"].pop("paused", None)
        # Refused, with why
        for what, file, why in (
                ("no kind", {"pushraker_notification": 1, "notification": {}},
                 "kind"),
                ("an unknown id", stock("nope"), "No stock notification"),
                ("a bad template", stock("complete", title="{{ x "),
                 "Print complete"),
                ("a bad priority", stock("complete", priority="loud"),
                 "priority"),
                ("not one", {"pushraker_backup": 1}, "Not a Pushraker"),
                ("a newer format", dict(stock("complete"),
                                        pushraker_notification=9), "newer")):
            try:
                await call("notification_import", file=file)
                check(f"refused: {what}", False)
            except Exception as e:
                check(f"refused: {what}", why in str(e), e)
        # Inspect: only the notices that apply
        r = await call("notification_inspect", file=stock("complete"))
        check("inspect: a plain file has no notices", r["notes"] == []
              and r["label"] == "Print complete", r)
        r = await call("notification_inspect", file=dict(stock(
            "warning", title="{{ job.nonsense }} {{ extruders.colors }} "
            "{{ printer.nothing.x }} {{ job.file }}", flavour=1),
            **{"from": {"pushraker": "0.3.6", "printer": "Snapmaker U1"}}))
        notes = r["notes"]
        check("inspect: older, another model, not available here, values "
              "this printer lacks and this version doesn't know, unused "
              "keys", notes == [
                  "From Pushraker 0.3.6 (older).",
                  "From a Snapmaker U1. Some settings may not apply here.",
                  "Not available on this printer: Warning.",
                  "Uses values this printer doesn't have: "
                  "extruders.colors, printer.nothing.x.",
                  "Uses values this version doesn't know: job.nonsense.",
                  "Not used by this version: flavour."], notes)
        r = await call("notification_inspect", file=dict(
            stock("complete"), **{"from": {"pushraker": "9.0"}}))
        check("...newer", r["notes"] == ["From Pushraker 9.0 (newer)."],
              r["notes"])
        r = await call("notification_inspect", file=dict(custom, notification=dict(
            custom["notification"], when="job.flux > 1")))
        check("...a custom one's condition is read too", any(
            "job.flux" in n for n in r["notes"]), r["notes"])
        # The docs' files import as they are
        doc = open(os.path.join(os.path.dirname(pn.__file__), "..", "..",
                                "docs", "notification-files.md"),
                   encoding="utf-8").read()
        blocks = re.findall(r"```json\n(.*?)```", doc, re.S)
        bad = []
        for b in blocks:
            try:
                await call("notification_import", file=json.loads(b))
                r = await call("notification_inspect", file=json.loads(b))
                if any("doesn't know" in n or "Not used" in n
                       for n in r["notes"]):
                    bad.append((b[:60], r["notes"]))
            except Exception as e:
                bad.append((b[:60], str(e)))
        check("docs/notification-files.md: every example imports, with no "
              "unknown values or keys", len(blocks) >= 8 and not bad, bad)
        prompt = re.search(r"```text\n(.*?)```", doc, re.S).group(1)
        check("...the prompt to paste: short, plain, the three raw links",
              len(prompt.split()) <= 150 and all(
                  "https://raw.githubusercontent.com/noon92/pushraker/main/"
                  f"docs/{d}.md" in prompt for d in (
                      "notification-files", "values", "values-by-printer"))
              and "`" not in prompt and "**" not in prompt,
              len(prompt.split()))
        # A user's example, for real: Wednesdays, layer 35, PLA, render, once
        ex = json.loads(blocks[-1])
        today = datetime.datetime.now().isoweekday()
        ex["notification"]["when"] = ex["notification"]["when"].replace(
            "weekday_number == 3", f"weekday_number == {today}")
        made = (await call("notification_import", file=ex))["custom"]
        log = []
        ntfy = FakeService(log, "ntfy")
        rid = pn.cfgmod.custom_rid(made["name"])
        keep_s, keep_r = c.settings, c.rows
        c.store.changed = lambda: False
        await start_job(server)
        await parts.pause(0.1)
        c.settings = dict(c.settings, custom=[made])
        c.rows = {rid: ("render", [pn.Destination("ntfy", ntfy, False)])}
        c._job_slicer = {"filament_type": "PLA;PETG",
                         "filament used [g]": "10.69, 0.00"}
        for layer in (34, 35, 35):
            c._custom_sent.pop(made["name"], None)   # past the 10 s gap
            c._custom_fire("layer", {"layer": layer,
                                     "previous_layer": layer - 1})
            await parts.pause(0.15)
        check("a user's example: sent at layer 35 only, once per print job",
              len(log) == 1 and "layer 35" in log[0]["title"],
              [e["title"] for e in log])
        log.clear()
        c._job_number += 1
        made2 = dict(made, name=made["name"], when=made["when"].replace(
            '"PLA"', '"PETG"'))
        c.settings = dict(c.settings, custom=[made2])
        c._custom_sent.pop(made["name"], None)
        c._custom_fire("layer", {"layer": 35, "previous_layer": 34})
        await parts.pause(0.15)
        check("...a filament in the project but not printed doesn't count",
              not log, [e["title"] for e in log])
        c.settings, c.rows = keep_s, keep_r
        c._job_active = False
        STATE["print_stats"] = ps("standby")
        del c.store.changed
        # Sent by push / email, the backup's way
        pn.sending.Services = FakeAp
        c.settings = dict(c.settings, destinations=push_dest(
            server="https://ntfy.example.com", topic="t") + [dict(
                pn.cfgmod.new_destination("email", "email"), enabled=False,
                email_host="smtp.example.com", email_from="a@example.com",
                email_to="b@example.com")])
        c.store.changed = lambda: False
        res = await call("notification", via="push",
                         notification=stock("complete"))
        check("sent by push, as its file", res["sent"] == "ntfy" and sent
              and sent[-1][1] == "pushraker-complete.json"
              and sent[-1][2]["id"] == "complete", (res, sent))
        res = await call("notification", via="email", to="x@example.com",
                         notification=stock("complete"))
        check("...by email to the address given", res["sent"] ==
              "x@example.com", res)
        try:
            await call("notification", via="email", to="nope",
                       notification=stock("complete"))
            check("...a bad address refused", False)
        except Exception as e:
            check("...a bad address refused", "notification" in str(e), e)
        del c.store.changed
        m = c._machine()
        check("machine.model: the profile's model (the backups' name)",
              m["model"] == c.printer.model(c._hostname) == "generic", m)
    finally:
        pn.sending.Services = real
        STATE.pop("bed_mesh", None)
    for t in list(c._tasks):
        t.cancel()


async def test_live_api_key():
    print("Moonraker's API key, read at each request (issue 26)")
    import importlib.util
    # (the harness's own package, under a name of its own: the tests'
    # stand-in Moonraker is "moonraker")
    where = os.path.join(HERE, "..", "harnesses", "moonraker")
    spec = importlib.util.spec_from_file_location(
        "harness_moonraker", os.path.join(where, "__init__.py"),
        submodule_search_locations=[where])
    pkg = importlib.util.module_from_spec(spec)
    sys.modules["harness_moonraker"] = pkg
    spec.loader.exec_module(pkg)
    client = importlib.import_module("harness_moonraker.client")

    class Auth:
        api_key = "stand-in, loaded first"
    c = pn._live_key(client.MoonrakerClient)("http://127.0.0.1:7125", "")
    c._key_from = Auth
    Auth.api_key = "the real one, loaded later"
    check("the key Moonraker has now, not the one it had at load",
          c.headers() == {"X-Api-Key": "the real one, loaded later"},
          c.headers())
    c._key_from = None
    check("...no authorization component: no key", c.headers() == {})


async def test_review_fixes():
    print("Review findings: a template can't change what's shared; the "
          "filament rows; JPEG ends")
    jj = pn.jj
    shared = {"printer": {"x": {"list": [1]}}, "event": {"a": 1}}
    jj.render("{% set _ = printer.x.list.append(2) %}"
              "{% set _ = event.update({'b': 2}) %}", shared)
    check("a template changes its own copy, never the values others read",
          shared == {"printer": {"x": {"list": [1]}}, "event": {"a": 1}},
          shared)
    # The filament rows (only sent through _send_parts)
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({}, {"filament_low": [("ntfy", ntfy, False)]})
    c.rows["filament_low"] = ("snapshot", c.rows["filament_low"][1])

    async def no_picture(*_a, **_k):
        return pn.SnapshotProblem("", "the camera is off")
    c._fetch_snapshot = no_picture
    attached = []
    real_deliver = c._deliver

    async def spy(rid, d, t, msgs, *args, **kwargs):
        attached.extend(m[2] for m in msgs)
        return await real_deliver(rid, d, t, msgs, *args, **kwargs)
    c._deliver = spy

    async def no_parity(*_a, **_k):
        return None
    c._parity = no_parity
    ok = await c._send_parts("filament_low", [("Low", "Spool 1", [])])
    check("a filament row with a failing camera: sent, says why, no empty "
          "attachment", ok and log and log[-1]["ok"]
          and "Error sending camera image: the camera is off"
          in log[-1]["body"] and attached == [None],
          (ok, [e["body"] for e in log], attached))
    st = c._sent.get("filament_low") or {}
    check("the filament rows count in pushraker.<row>.fired and "
          "pushraker.last", st.get("count") == 1 and not st.get("failed")
          and c._sent_last == "filament_low", st)
    for t in list(c._tasks):
        t.cancel()
    # Restore: a saved token never goes to a backup's other server
    reset_world()
    for name in ("config/pushraker.conf", "pushraker.secrets"):
        try:
            os.remove(os.path.join(WORK, "data", name))
        except OSError:
            pass
    server = Server()
    c = pn.PushNotifications(Config(server, dict(name="Hi",
                                                 settle_time="0.1")))
    STATE["print_stats"] = ps("standby")
    await server.handlers["server:klippy_ready"]()
    cfg = server.endpoints["/server/pushraker/config"]
    ep = server.endpoints["/server/pushraker/backup"]
    await cfg(WebRequest("POST", dict(
        enabled=True, provider="ntfy", server="https://ntfy.example.com",
        topic="t1", auth="token", secret="tk_mine")))
    bk = (await ep(WebRequest("POST", {"how": "download"})))["backup"]
    same = await ep(WebRequest("POST", {"how": "restore", "backup": bk}))
    check("restore, the same host: the token stays",
          same["view"]["destinations"][0]["has_secret"] is True,
          same["view"]["destinations"])
    other = json.loads(json.dumps(bk))
    other["settings"]["destinations"][0]["server"] = \
        "https://evil.example.net"
    got = await ep(WebRequest("POST", {"how": "restore", "backup": other}))
    gd = got["view"]["destinations"][0]
    check("restore, another host: its server, without the token, off",
          gd["server"] == "https://evil.example.net"
          and gd["has_secret"] is False
          and (not gd["enabled"] or gd.get("problem")), gd)
    check("...and the token here is untouched until Save",
          c.settings["destinations"][0]["secret"] == "tk_mine")
    for t in list(c._tasks):
        t.cancel()
    # JPEG: an EXIF thumbnail has an end marker of its own
    import io
    from PIL import Image
    thumb = io.BytesIO()
    Image.new("RGB", (8, 8), (9, 200, 9)).save(thumb, "JPEG")
    main = io.BytesIO()
    Image.effect_noise((64, 64), 40).convert("RGB").save(main, "JPEG")
    t, m = thumb.getvalue(), main.getvalue()
    app1 = b"Exif\0\0" + t
    jpeg = m[:2] + b"\xff\xe1" + (len(app1) + 2).to_bytes(2, "big") + app1 \
        + m[2:]
    check("jpeg_end: past the EXIF thumbnail, to the real end",
          pn.jpeg_end(jpeg, 0) == len(jpeg))
    check("...not yet when the picture is incomplete",
          pn.jpeg_end(jpeg[:len(app1) + 20], 0) is None)
    import threading
    from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
    part = b"--f\r\nContent-Type: image/jpeg\r\n\r\n" + jpeg + b"\r\n"

    class Cam(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            if self.path == "/s":
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(len(jpeg)))
                self.end_headers()
                self.wfile.write(jpeg)
                return
            self.send_header("Content-Type",
                             "multipart/x-mixed-replace;boundary=f")
            self.end_headers()
            try:
                for _ in range(5):
                    self.wfile.write(part)
                    self.wfile.flush()
                    time.sleep(0.05)
            except OSError:
                pass

        def log_message(self, *a):
            pass
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Cam)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    got, why = pn.PushNotifications._read_picture(base + "/s")
    check("a snapshot with an EXIF thumbnail arrives whole", got == jpeg,
          (len(got or b""), len(jpeg), why))
    got, why = pn.PushNotifications._read_picture(base + "/m")
    check("...and from an MJPEG stream, one whole frame", got == jpeg,
          (len(got or b""), len(jpeg), why))
    httpd.shutdown()


async def test_unusable_webcams():
    print("Moonraker webcams that can't give a picture: not offered unless "
          "chosen")
    reset_world()
    STATE.pop("print_task_config", None)
    BAD_SNAPSHOTS.clear()
    BAD_SNAPSHOTS.add("http://127.0.0.1/webcam/?action=snapshot")
    server = Server()
    server.extra_components = {"webcam": Webcams([
        # The Hi, after one was added in Fluidd: the live page as an iframe
        Webcam("Camera", "/webcam/?action=snapshot", "http://192.0.2.41:8000",
               service="iframe"),
        Webcam("Broken", "/webcam/?action=snapshot", "/webcam/?action=stream"),
        Webcam("Good", "http://127.0.0.1:8081/snap.jpg", "/s")])}
    try:
        c = pn.PushNotifications(Config(server, dict(name="Hi",
                                                     settle_time="0.1")))
        STATE["print_stats"] = ps("standby")
        await server.handlers["server:klippy_ready"]()
        await parts.pause(0.2)
        view = await server.endpoints["/server/pushraker/config"](
            WebRequest("GET"))
        cams = view["meta"]["cameras"]
        check("an iframe webcam and one whose snapshot gives no picture are "
              "not offered; a working one is", "Camera" not in cams
              and "Broken" not in cams and "Good" in cams, sorted(cams))
        check("...the bad snapshot found at Klippy ready",
              c._bad_webcams == {"Camera", "Broken"}, c._bad_webcams)
        await server.endpoints["/server/pushraker/config"](
            WebRequest("POST", {"camera": "Good",
                                "templates": {"paused": {"camera": "Good"}}}))
        c.settings["camera"] = "Camera"
        c.settings.setdefault("templates", {})["paused"] = {"camera": "Broken"}
        env = await c._env()
        check("...but kept when already chosen (default or per notification)",
              "Camera" in env.cameras and "Broken" in env.cameras,
              sorted(env.cameras))
    finally:
        BAD_SNAPSHOTS.clear()
    for t in list(c._tasks):
        t.cancel()


async def test_web_pages():
    print("The printer's web pages, for the UI link's Fill in")
    reset_world()
    STATE.pop("print_task_config", None)
    STATE["box"] = {}           # a Creality: its camera's live page on 8000
    WEB_PAGES[:] = [{"port": 4408, "name": "Fluidd"}]
    WEB_SKIPS.clear()
    _cr = _ext("creality")
    real_cams = _cr.Creality.cameras
    _cr.Creality.cameras = lambda self: {"Printer camera": {
        "snapshot": "printer:camera", "stream": ":8000/"}}
    server = Server()
    try:
        c = pn.PushNotifications(Config(server, dict(name="Hi",
                                                     settle_time="0.1")))
        STATE["print_stats"] = ps("standby")
        await server.handlers["server:klippy_ready"]()
        await parts.pause(0.2)
        view = await server.endpoints["/server/pushraker/config"](
            WebRequest("GET"))
        check("found at Klippy ready, given to the page",
              view["meta"].get("web_pages") == [{"port": 4408,
                                                 "name": "Fluidd"}],
              view["meta"].get("web_pages"))
        check("...never asking Moonraker's port or the camera's",
              WEB_SKIPS and 7125 in WEB_SKIPS[-1] and 8000 in WEB_SKIPS[-1],
              WEB_SKIPS)
        check("the printer profile's own web page, for the page (the Hi: "
              "Fluidd on 4408)", view["meta"].get("web_page")
              == {"url": "http://{host}:4408/", "name": "Fluidd"},
              view["meta"].get("web_page"))
        # Restore from another model with no UI link here: the page is
        # told, to fill in the profile's web page
        bk = await server.endpoints["/server/pushraker/backup"](
            WebRequest("POST", {"how": "download"}))
        u1 = json.loads(json.dumps(bk["backup"]))
        u1.setdefault("from", {})["printer"] = "Snapmaker U1"
        u1["settings"]["printer_url"] = "http://snapmaker-u1"
        res = await server.endpoints["/server/pushraker/backup"](
            WebRequest("POST", {"how": "restore", "backup": u1}))
        check("restore from another model: flagged, its UI link left "
              "out (empty here), the profile's web page given",
              res["view"]["meta"].get("other_model") is True
              and res["view"]["printer_url"] == ""
              and res["view"]["meta"].get("web_page", {}).get("url")
              == "http://{host}:4408/", (res["view"]["meta"].get(
                  "other_model"), res["view"]["printer_url"]))
        same = json.loads(json.dumps(bk["backup"]))
        res = await server.endpoints["/server/pushraker/backup"](
            WebRequest("POST", {"how": "restore", "backup": same}))
        check("...the same model's: not flagged",
              res["view"]["meta"].get("other_model") is False)
    finally:
        _cr.Creality.cameras = real_cams
        STATE.pop("box", None)
        WEB_PAGES.clear()
    page = open(os.path.join(os.path.dirname(pn.__file__), "web",
                             "index.html"), encoding="utf-8").read()
    check("the page: served by Moonraker, the web pages instead of its "
          "own address", "viaMoonraker()" in page
          and "data.meta.web_pages" in page)
    check("...the profile's web page first, as placeholder and filled in "
          "on first setup and after another model's restore",
          "data.meta.web_page" in page and "otherModel" in page
          and ".placeholder = profilePage" in page)
    from pushraker import i18n
    check("...the status card in the editor: after Topic and Priority, "
          "beside At most one every, greyed out with why when neither "
          "Discord nor email is on, a sample picture in its tooltip, saved "
          "with the notification",
          page.index('id="pr-topicwrap"') < page.index('id="pr-priowrap"')
          < page.index('id="pr-cardwrap"')
          < page.index('class="pr-limitwrap"')
          and "wrap.classList.toggle('off', !on);\n        box.disabled = !on;"
          in page and "T('edit.js1.card.off')" in page
          and i18n.t("edit.js1.card.off", "en") == "Discord and email only."
          and "data-img=\"card\"" in page
          and "card: 'data:image/jpeg;base64," in page
          and "'remaining', 'card', 'topic'" in page)
    check("...the printer's name in the page header and the browser tab",
          "'Pushraker' + (n ? ' - ' + n : '')" in page
          and "document.title = n ?" in page)
    from pushraker import printers as _pr
    check("printer profiles: the Hi's Fluidd, the U1's web UI, none for "
          "a generic printer",
          _cr.Creality.web_page == "http://{host}:4408/"
          and _ext("snapmaker_u1").SnapmakerU1.web_page == "http://{host}/"
          and _pr.Printer.web_page == "")
    for t in list(c._tasks):
        t.cancel()


async def test_header_thumbnail():
    print("Render from the file's own thumbnail when Moonraker has none")
    import base64 as b64
    import io as _io
    from PIL import Image
    from pushraker import thumbs

    def img(fmt, size):
        buf = _io.BytesIO()
        Image.new("RGB", size, (200, 80, 40)).save(buf, fmt)
        return buf.getvalue()

    def block(tag, data, w, h, width=76):
        text = b64.b64encode(data).decode()
        lines = [text[i:i + width] for i in range(0, len(text), width)]
        return (f"; {tag} begin {w}x{h} {len(text)}\n"
                + "".join(f"; {ln}\n" for ln in lines)
                + f"; {tag.split()[0]} end\n")
    png_small, png_big = img("PNG", (96, 96)), img("PNG", (300, 300))
    jpg = img("JPEG", (200, 200))
    path = os.path.join(GCODES, "orca_benchy.gcode")
    with open(path, "w") as f:
        f.write("; HEADER_BLOCK_START\n; generated by Snapmaker Orca 2.3.5\n"
                "; HEADER_BLOCK_END\n\n; THUMBNAIL_BLOCK_START\n"
                + block("thumbnail", png_small, 96, 96)
                + "; THUMBNAIL_BLOCK_END\n; THUMBNAIL_BLOCK_START\n"
                + block("thumbnail", png_big, 300, 300)
                + block("thumbnail_JPG", jpg, 200, 200)
                + "; thumbnail_QOI begin 400x400 12\n; cW9pZg==\n"
                  "; thumbnail_QOI end\n"
                + "; THUMBNAIL_BLOCK_END\nG28\nG1 X10\n")
    got = thumbs.extract(path)
    check("the largest PNG or JPEG (QOI skipped: Pillow 8.2 can't read it)",
          got is not None and got[1] == ".png" and got[0] == png_big,
          got and (got[1], len(got[0])))
    bad = os.path.join(GCODES, "bad.gcode")
    with open(bad, "w") as f:
        f.write("; thumbnail begin 96x96 10\n; !!!notbase64***\n"
                "; thumbnail end\nG28\n")
    check("broken or missing thumbnails: none", thumbs.extract(bad) is None
          and thumbs.extract(os.path.join(GCODES, "nothing.gcode")) is None)
    reset_world()
    META.clear()          # Moonraker's metadata: slicer Unknown, no thumbs
    server, c = make({}, {})
    # make() stubs the render out for the other tests: the real one here
    c._thumbnail = pn.PushNotifications._thumbnail.__get__(c)
    first = c._thumbnail("orca_benchy.gcode")
    check("no thumbnails in Moonraker's metadata: the file's own",
          first is not None and open(first, "rb").read() == png_big
          and os.path.dirname(first).endswith(
              os.path.join("pushraker", "thumbs")), first)
    check("...read once per version of the file",
          first is not None and c._thumbnail("orca_benchy.gcode") == first)
    check("the render is that image",
          first is not None and await c._image(
              "render", "orca_benchy.gcode", None, False) == first)
    for t in list(c._tasks):
        t.cancel()


async def test_file_metadata():
    print("Metadata from the file's own comments when Moonraker has none")
    from pushraker import gmeta, thumbs
    fx = os.path.join(HERE, "fixtures")
    orca = gmeta.from_file(os.path.join(fx, "snapmaker-orca-benchy.gcode"))
    check("Snapmaker Orca (the Hi's Benchy): time, layers, filament",
          orca.get("estimated_time") == 41 * 60 + 1
          and orca.get("layer_count") == 240
          and orca.get("filament_total") == 3583.01
          and orca.get("filament_weight") == [10.69, 0.0]
          and orca.get("filament_weight_total") == 10.69
          and orca.get("filament_type") == "PLA;PETG"
          and orca.get("slicer") == "Snapmaker Orca"
          and orca.get("slicer_version") == "2.3.5"
          and orca.get("object_height") == 48.0, orca)
    cp = gmeta.from_file(os.path.join(fx, "creality-print-baseplate.gcode"))
    check("Creality Print V7: the header's layer number (22, not the end "
          "block's 23)", cp.get("estimated_time") == 3600 + 25 * 60 + 13
          and cp.get("layer_count") == 22
          and cp.get("filament_weight_total") == 41.84
          and cp.get("filament_type") == "PETG"
          and cp.get("slicer") == "Creality Print"
          and cp.get("slicer_version") == "7.2.0.5225", cp)
    check("durations", gmeta.duration("2d 3h 4m 5s") == 183845
          and gmeta.duration("10s") == 10 and gmeta.duration("soon") is None)
    for name in ("snapmaker-orca-benchy.gcode",
                 "creality-print-baseplate.gcode"):
        got = thumbs.extract(os.path.join(fx, name))
        check(f"real thumbnail block ({name}): a 96x96 PNG",
              got is not None and got[1] == ".png"
              and got[0].startswith(b"\x89PNG"))
    # Through the component: only what Moonraker lacks
    reset_world()
    shutil.copy(os.path.join(fx, "snapmaker-orca-benchy.gcode"),
                os.path.join(GCODES, "benchy_orca.gcode"))
    META.clear()
    META.update(slicer="Unknown", gcode_start_byte=1000,
                gcode_end_byte=11000)
    server, c = make({}, {})
    c._read_meta("benchy_orca.gcode")       # (as at the job's start)
    check("Moonraker's metadata empty: the file's estimate is used",
          c._estimated_time("benchy_orca.gcode") == 2461.0
          and c._filament_total("benchy_orca.gcode") == 3583.01)
    m = c._meta("benchy_orca.gcode")
    check("...Moonraker's own values never replaced; its 'Unknown' is",
          m["gcode_end_byte"] == 11000 and m["slicer"] == "Snapmaker Orca")
    META.update(estimated_time=3000.0)
    check("Moonraker has an estimate: that one",
          c._estimated_time("benchy_orca.gcode") == 3000.0)
    for t in list(c._tasks):
        t.cancel()


async def test_printer_camera_route():
    print("A printer's own camera: printer:<name> goes to its profile")
    reset_world()
    server, c = make({}, {})
    seen = []
    c.printer.snapshot = lambda name, ctx: (seen.append((name, ctx)) or
                                            (b"\xff\xd8\xffcam", ""))
    c._status["print_stats"]["state"] = "printing"
    data, why = c._picture("printer:camera")
    check("the profile answers, with the print state",
          data == b"\xff\xd8\xffcam" and seen[0][0] == "camera"
          and seen[0][1]["state"] == "printing")
    c.printer.snapshot = lambda name, ctx: (_ for _ in ()).throw(
        OSError("boom"))
    data, why = c._picture("printer:camera")
    check("...a failing one says why, nothing raised",
          data is None and "boom" in why)
    for t in list(c._tasks):
        t.cancel()


async def test_camera_error_line():
    print("A camera picture that fails: sent all the same, the text says why")
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    mail = FakeService(log, "email")
    server, c = make({}, {"paused": [("ntfy", ntfy, False),
                                     ("email", mail, True)],
                          "started": [("ntfy", ntfy, False)]})
    # A camera that can't give a picture (as the Hi's does within 10
    # minutes of a print's end)
    c.printer.snapshot = lambda name, ctx: (
        None, "the printer is making its timelapse video (about 10 minutes "
              "after a print)")
    c.snapshot_url = "printer:camera"
    c._fetch_snapshot = pn.PushNotifications._fetch_snapshot.__get__(c)
    await c._send_unchecked("paused", "⏸️ Hi paused", "Benchy.gcode")
    await parts.pause(0.3)
    want = ("Benchy.gcode\n\nError sending camera image: the printer is "
            "making its timelapse video (about 10 minutes after a print)")
    push = [e for e in log if e["channel"] == "ntfy"]
    email = [e for e in log if e["channel"] == "email"]
    check("push: sent, the reason after a blank line",
          push and push[-1]["ok"] and push[-1]["body"] == want,
          push and push[-1]["body"])
    check("...no stand-in picture (no print file: no render either)",
          push[-1]["attach"] is None, push[-1]["attach"])
    check("email: the same line", email and email[-1]["ok"]
          and "Error sending camera image: the printer is making its "
              "timelapse video" in email[-1]["body"],
          email and email[-1]["body"][:300])
    log.clear()
    # With a print file: its render instead of the camera's picture
    from PIL import Image
    thumb_dir = tempfile.mkdtemp(dir=WORK)
    thumb = os.path.join(thumb_dir, "render.png")
    Image.new("RGB", (32, 32), (9, 9, 9)).save(thumb)
    c._thumbnail = lambda *_a: thumb
    await c._send_unchecked("paused", "⏸️ Hi paused", "Benchy.gcode",
                            filename="Benchy.gcode")
    await parts.pause(0.3)
    push = [e for e in log if e["channel"] == "ntfy"]
    check("camera failed, the job has a render: that one is attached, the "
          "text says why", push and push[-1]["attach"]
          and push[-1]["attach"].endswith(".png")
          and "Error sending camera image" in push[-1]["body"],
          push and (push[-1]["attach"], push[-1]["body"]))
    check("...and the render's own file is left alone",
          os.path.exists(thumb))
    c._thumbnail = lambda *_a: None
    log.clear()
    # No camera chosen: nothing asked for, no line
    c.snapshot_url = None
    await c._send_unchecked("paused", "⏸️ Hi paused", "Benchy.gcode")
    await parts.pause(0.3)
    check("no camera chosen: no error line",
          log and all("Error sending camera image" not in e["body"]
                      for e in log), [e["body"] for e in log])
    log.clear()
    # The camera works: no line
    c.snapshot_url = "printer:camera"
    c.printer.snapshot = lambda name, ctx: (b"\xff\xd8\xff\xe0" + b"\0" * 64,
                                            "")
    await c._send_unchecked("paused", "⏸️ Hi paused", "Benchy.gcode")
    await parts.pause(0.3)
    check("a picture taken: no error line, the picture attached",
          log and all("Error sending" not in e["body"] and e["attach"]
                      for e in log), [(e["body"], e["attach"]) for e in log])
    log.clear()
    # The printer's own picture, taken earlier (printers.Frame): how old,
    # when over a minute
    from pushraker.printers import Frame
    jpeg = b"\xff\xd8\xff\xe0" + b"\0" * 64
    c.printer.snapshot = lambda name, ctx: (Frame(jpeg, time.time() - 74.4),
                                            "")
    await c._send_unchecked("paused", "⏸️ Hi paused", "Benchy.gcode")
    await parts.pause(0.3)
    push = [e for e in log if e["channel"] == "ntfy"]
    email = [e for e in log if e["channel"] == "email"]
    check("an old picture: attached, its age after a blank line",
          push and push[-1]["attach"] and push[-1]["body"]
          == "Benchy.gcode\n\nCamera image from 74 s ago.",
          push and push[-1]["body"])
    check("...email too", email and "Camera image from 74 s ago."
          in email[-1]["body"], email and email[-1]["body"][:300])
    log.clear()
    c.printer.frame_note = "Creality takes one per layer"
    c.printer.snapshot = lambda name, ctx: (Frame(jpeg, time.time() - 250),
                                            "")
    await c._send_unchecked("paused", "⏸️ Hi paused", "Benchy.gcode")
    await parts.pause(0.3)
    push = [e for e in log if e["channel"] == "ntfy"]
    check("...minutes from 2 minutes on, the printer profile's reason",
          push and push[-1]["body"] == "Benchy.gcode\n\nCamera image from "
          "4 min ago: Creality takes one per layer.",
          push and push[-1]["body"])
    log.clear()
    c.printer.snapshot = lambda name, ctx: (Frame(jpeg, time.time() - 30),
                                            "")
    await c._send_unchecked("paused", "⏸️ Hi paused", "Benchy.gcode")
    await parts.pause(0.3)
    check("...under a minute old: no line",
          log and all("Camera image from" not in e["body"] and e["attach"]
                      for e in log), [e["body"] for e in log])
    check("age wording: seconds under 2 minutes, minutes above",
          pn.camera_age_line(60) == "" and pn.camera_age_line(None) == ""
          and pn.camera_age_line(61) == "Camera image from 61 s ago."
          and pn.camera_age_line(119.9) == "Camera image from 119 s ago."
          and pn.camera_age_line(120, "x") == "Camera image from 2 min "
          "ago: x."
          and pn.camera_age_line(3599) == "Camera image from 59 min ago.",
          [pn.camera_age_line(a) for a in (60, 61, 119.9, 120, 3599)])
    for t in list(c._tasks):
        t.cancel()
    # Send Test with that camera chosen
    reset_world()
    STATE.pop("print_task_config", None)
    for name in ("config/pushraker.conf", "pushraker.secrets"):
        try:
            os.remove(os.path.join(WORK, "data", name))
        except OSError:
            pass
    server = Server()
    c2 = pn.PushNotifications(Config(server, dict(name="Hi",
                                                  settle_time="0.1")))
    STATE["print_stats"] = ps("standby")
    await server.handlers["server:klippy_ready"]()
    c2.printer.cameras = lambda: {"Printer camera": {
        "snapshot": "printer:camera", "stream": ""}}
    c2.printer.snapshot = lambda name, ctx: (None, "the camera took no "
                                                   "picture")
    sent = []

    class FakeAp:
        def add(self, url):
            return True

        def __iter__(self):
            return iter([FakeServer()])

        async def async_notify(self, title, body, attach=None, **_kw):
            sent.append(body)
            return True
    real = pn.sending.Services
    pn.sending.Services = FakeAp
    try:
        res = await server.endpoints["/server/pushraker/test"](
            WebRequest("POST", dict(provider="ntfy",
                                    server="https://ntfy.example.com",
                                    topic="hi_x9", camera="Printer camera")))
    finally:
        pn.sending.Services = real
    check("Send Test: sent, with the camera's error in the text and the "
          "console", sent and sent[0].endswith(
              "\n\nError sending camera image: the camera took no picture")
          and "Error sending camera image: the camera took no picture"
          in res["lines"], (sent, res.get("lines")))
    from pushraker.printers import Frame
    c2.printer.snapshot = lambda name, ctx: (
        Frame(b"\xff\xd8\xff\xe0" + b"\0" * 64, time.time() - 74.4), "")
    c2.printer.frame_note = "Creality takes one per layer"
    sent.clear()
    pn.sending.Services = FakeAp
    try:
        res = await server.endpoints["/server/pushraker/test"](
            WebRequest("POST", dict(provider="ntfy",
                                    server="https://ntfy.example.com",
                                    topic="hi_x9", camera="Printer camera")))
    finally:
        pn.sending.Services = real
    age = "Camera image from 74 s ago: Creality takes one per layer."
    check("Send Test: an old picture's age in the text and the console",
          sent and sent[0].endswith("\n\n" + age) and age in res["lines"]
          and "Attaching a camera snapshot" in res["lines"],
          (sent, res.get("lines")))
    for t in list(c2._tasks):
        t.cancel()
    # The printer's own camera is the default when none is set
    reset_world()
    STATE.pop("print_task_config", None)
    STATE["box"] = {}
    for name in ("config/pushraker.conf", "pushraker.secrets"):
        try:
            os.remove(os.path.join(WORK, "data", name))
        except OSError:
            pass
    _cr = _ext("creality")
    real_cams = _cr.Creality.cameras
    _cr.Creality.cameras = lambda self: {"Printer camera": {
        "snapshot": "printer:camera", "stream": ""}}
    try:
        server = Server()
        c3 = pn.PushNotifications(Config(server, dict(name="Hi",
                                                      settle_time="0.1")))
        STATE["print_stats"] = ps("standby")
        await server.handlers["server:klippy_ready"]()
        check("fresh install: the printer's own camera is the default",
              c3.printer.name == "creality"
              and c3.settings["camera"] == "Printer camera",
              c3.settings.get("camera"))
        view = await server.endpoints["/server/pushraker/config"](
            WebRequest("POST", {"camera": ""}))
        check("None chosen on the page stays none",
              c3.settings["camera"] == "" and c3.settings["camera_none"],
              c3.settings["camera"])
        text = open(c3.store.settings_path).read()
        check("...saved readably", "\ncamera: none\n" in text)
        await server.handlers["server:klippy_ready"]()
        again = await server.endpoints["/server/pushraker/config"](
            WebRequest("GET"))
        check("...and survives a reload", again["camera"] == ""
              and c3.settings["camera"] == "", again["camera"])
        await server.endpoints["/server/pushraker/config"](
            WebRequest("POST", {"camera": "Printer camera"}))
        check("...until another is chosen", c3.settings["camera"]
              == "Printer camera" and not c3.settings["camera_none"])
        # Restore: a camera this printer doesn't have keeps the one here
        bk = await server.endpoints["/server/pushraker/backup"](
            WebRequest("POST", {"how": "download"}))
        other = json.loads(json.dumps(bk["backup"]))
        other["settings"]["camera"] = "case"
        other["settings"].setdefault("templates", {})["paused"] = {
            "camera": "case"}
        res = await server.endpoints["/server/pushraker/backup"](
            WebRequest("POST", {"how": "restore", "backup": other}))
        tpl = (res["view"].get("templates") or {}).get("paused") or {}
        check("restore: another printer's camera names are ignored, this "
              "printer's camera stays", res["view"]["camera"]
              == "Printer camera" and tpl.get("camera", "") in ("", None),
              (res["view"]["camera"], tpl))
        own = json.loads(json.dumps(bk["backup"]))
        own["settings"]["camera"] = "Printer camera"
        res = await server.endpoints["/server/pushraker/backup"](
            WebRequest("POST", {"how": "restore", "backup": own}))
        check("...a camera this printer has is used",
              res["view"]["camera"] == "Printer camera")
        # UI link: another model's backup leaves it out, the same
        # model's restores it
        await server.endpoints["/server/pushraker/config"](
            WebRequest("POST", {"printer_url": "http://192.0.2.41"}))
        u1 = json.loads(json.dumps(bk["backup"]))
        u1["from"]["printer"] = "Snapmaker U1"
        u1["settings"]["printer_url"] = "http://snapmaker-u1"
        res = await server.endpoints["/server/pushraker/backup"](
            WebRequest("POST", {"how": "restore", "backup": u1}))
        check("restore: another model's UI link is left out, this "
              "printer's stays",
              res["view"]["printer_url"] == "http://192.0.2.41",
              res["view"]["printer_url"])
        old_u1 = json.loads(json.dumps(u1))
        del old_u1["from"]
        res = await server.endpoints["/server/pushraker/backup"](
            WebRequest("POST", {"how": "restore", "backup": old_u1}))
        check("...also from a backup older than \"from\" (only U1s made "
              "those)", res["view"]["printer_url"] == "http://192.0.2.41",
              res["view"]["printer_url"])
        same = json.loads(json.dumps(bk["backup"]))
        same["settings"]["printer_url"] = "http://creality-hi.lan"
        res = await server.endpoints["/server/pushraker/backup"](
            WebRequest("POST", {"how": "restore", "backup": same}))
        check("...the same model's UI link is restored",
              res["view"]["printer_url"] == "http://creality-hi.lan",
              (res["view"]["printer_url"], same.get("from")))
        for t in list(c3._tasks):
            t.cancel()
    finally:
        _cr.Creality.cameras = real_cams
        STATE.pop("box", None)
    check("with_camera_error leaves other paths alone",
          pn.with_camera_error("x", "/tmp/snap.jpg") == "x"
          and pn.with_camera_error("x", None) == "x"
          and pn.with_camera_error("x", pn.SnapshotProblem("", "why"))
          == "x\n\nError sending camera image: why")


async def test_status_report():
    print("Status report every N minutes of print time")
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({"report_interval": "30"},
                     {"status_report": [("ntfy", ntfy, False)],
                      "paused": [("ntfy", ntfy, False)],
                      "resumed": [("ntfy", ntfy, False)]})
    await start_job(server)
    META["gcode_start_byte"], META["gcode_end_byte"] = 0, 10000
    c._gcode_bytes = (0, 10000)
    check("the interval is read (minutes)", c.report_interval == 30.)

    async def at(duration, position, layer=None):
        STATE["print_stats"]["print_duration"] = duration
        info = {"current_layer": layer, "total_layer": 285} if layer else {}
        await c._on_status_update(
            {"print_stats": {"print_duration": duration, "info": info},
             "virtual_sdcard": {"file_position": position,
                                "progress": position / 10000}}, 0)
        await parts.pause(0.3)
    await at(10, 100)
    await at(1500, 2000, 60)
    titles = lambda: [e["title"].split(" ", 2)[2] for e in log]
    check("nothing before the first interval of print time", not log, titles())
    await at(1810, 4200, 120)
    check("the first report one interval in, with progress, layer and time left",
          titles() == ["status report"] and log[0]["body"].startswith(
              "Benchy\n42% complete, layer 120 of 285.\n~") and "left" in
          log[0]["body"], log and log[0]["body"])
    check("...with the camera snapshot", log and log[0]["attach"])
    # A pause: print_duration stops, so nothing comes while paused
    log.clear()
    STATE["print_stats"] = ps("paused", print_duration=1900)
    c._status["print_stats"]["state"] = "paused"
    await server.handlers["job_state:state_changed"](
        JobEvent.PAUSED, {}, STATE["print_stats"])
    await parts.pause(0.4)
    c._status["print_stats"]["state"] = "paused"
    for _ in range(3):
        await c._on_status_update({"print_stats": {"print_duration": 1900}}, 0)
    await parts.pause(0.3)
    check("paused: the clock stops, no report",
          titles() == ["print paused"], titles())
    STATE["print_stats"] = ps("printing", print_duration=1900)
    c._status["print_stats"]["state"] = "printing"
    await server.handlers["job_state:state_changed"](
        JobEvent.RESUMED, {}, STATE["print_stats"])
    await parts.pause(0.4)
    log.clear()
    await at(3500, 6000, 200)
    check("the second report an interval of print time after the first",
          not log, titles())
    await at(3620, 6500, 210)
    check("...then it comes", titles() == ["status report"]
          and "65% complete, layer 210 of 285." in log[0]["body"],
          log and log[0]["body"])
    await server.handlers["job_state:state_changed"](
        JobEvent.COMPLETE, {}, ps("complete"))


async def test_time_left():
    print("Time left: the methods, the setting, the job.time tokens")
    reset_world()
    # A row that this test never triggers (it moves the clock between a
    # notification being built and sent)
    server, c = make({}, {"paused": [("ntfy", FakeService([], "ntfy"),
                                      False)]})
    c.time_left_method = "m73"
    with open(os.path.join(GCODES, "Benchy.gcode"), "wb") as f:
        # M73 markers: 60 min left at the start, 30 at the middle, 0 at the end
        body = b"G1 X1\n" * 1000
        f.write(b"M73 P0 R60\n" + body + b"M73 P50 R30\n" + body + b"M73 P100 R0\n")
    META["filament_total"] = 1000.
    await start_job(server)          # estimated_time 3600, print_duration 600
    await asyncio.sleep(0.05)        # (the file searched for M73)
    c.time_left_method = ""
    check("the test printer (a U1) defaults to its own snapmaker method",
          c._time_method() == "snapmaker" and "blend" in c._time_methods())
    c.time_left_method = "blend"

    async def at(pos, pd=600, layer=None, used=None):
        info = {"current_layer": layer} if layer else {}
        ps = {"print_duration": pd, "info": info}
        if used is not None:
            ps["filament_used"] = used
        await c._on_status_update({"virtual_sdcard": {"file_position": pos},
                                   "print_stats": ps}, 0)
        return {m: c._left_seconds(m) for m in c._time_methods()}
    m = await at(1000 + 200)                               # 2 % of the file
    check("early: blend is the slicer's estimate minus time printed",
          round(m["blend"]) == 3000 and round(m["slicer"]) == 3000, m)
    check("file: pace so far, extrapolated", round(m["file"]) == 29400, m)
    m = await at(1000 + 500, pd=650, layer=1)              # layer 1 begins
    m = await at(1000 + 5000, pd=2400, layer=40, used=500.)   # 50 %
    check("first layer: the slicer's clock starts at layer 1",
          round(m["slicer"]) == 1200 and round(m["slicer_first_layer"]) == 1850, m)
    check("filament: by filament used", round(m["filament"]) == 2400, m)
    check("blend at 50 %: weighted slicer (from layer 1), filament and file",
          1900 < m["blend"] < 2200, m)
    check("m73: the file's own markers, interpolated by position",
          m["m73"] is not None and abs(m["m73"] - 30 * 60) < 60, m)
    m = await at(1000 + 200, pd=4000, layer=1)   # early, slower than the slicer said
    check("early but already past the estimate: the pace, never 0 left",
          m["blend"] > 0 and c._time_left().startswith("~"), m)
    # Exactly at 30 % with no slicer estimate: nothing to weigh, and no
    # error (it stopped every notification composed at that moment)
    real_est, real_p = c._estimated_time, c._progress
    c._estimated_time, c._progress = (lambda f: 0.), (lambda: pn.BLEND_ABOVE)
    try:
        left, crashed = c._left_seconds("blend"), ""
    except ZeroDivisionError as e:
        left, crashed = None, repr(e)
    finally:
        c._estimated_time, c._progress = real_est, real_p
    check("blend at exactly 30 % with no slicer estimate: the pace, no "
          "error", not crashed and left and left > 0, crashed or left)
    # The setting picks the method; job.time tokens
    c.time_left_method = "file"
    m = await at(1000 + 5000, pd=2400)
    left = c._time_left()
    check("the setting picks the method (file)",
          c._time_method() == "file" and left.startswith("~40m left"), left)
    c.tz = datetime.timezone.utc       # the ETA needs a time zone
    job = c._job_values()
    check("job.time.remaining / .remaining.<m> / .eta / .elapsed",
          pn.tp.fmt_value(job(["time", "remaining"]), "") == "40m"
          and pn.tp.fmt_value(job(["time", "remaining"]), "H:MM") == "0:40"
          and pn.tp.fmt_value(job(["time", "remaining", "slicer"]), "M")
          == "20"
          and pn.tp.fmt_value(job(["time", "remaining", "default"]), "")
          == "40m"
          and pn.tp.fmt_value(job(["time", "elapsed"]), "HH:MM") == "00:40"
          and job(["time", "eta"]) is not None,
          (job(["time", "remaining"]), job(["time", "remaining", "slicer"])))
    c.time_left_method = "nope"
    check("an unknown setting falls back to the printer's default",
          c._time_method() == "snapmaker")
    check("snapmaker: the slicer's estimate scaled by the file left",
          round(m["snapmaker"]) == 3600, m)   # raw sd progress 0 in the test
    META.pop("filament_total", None)


async def test_calibration():
    print("Manual calibrations: complete, and user intervention needed")
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({}, {"calibration": [("ntfy", ntfy, False)]})
    STATE["print_stats"] = ps("standby")
    await server.handlers["server:klippy_ready"]()
    nc_hold = sys.modules[type(c).__module__]
    nc_hold.INTERVENTION_HOLD = 0.4   # gaps between steps below: 0.1

    async def msm(state, action=0):
        await c._on_status_update(
            {"machine_state_manager": {"main_state": state,
                                       "action_code": action}}, 0)
    titles = lambda: [e["title"] for e in log]
    await msm(3, 257)              # bed levelling from the touchscreen
    await msm(3, 258)
    await msm(3, 256)
    await msm(0)                   # back to idle
    await parts.pause(0.8)
    check("a touchscreen calibration ending in idle is reported, by name",
          titles() == ["📐 U1 Bed levelling complete"], titles())
    log.clear()
    await msm(14, 896)             # motor vibration (Snapmaker, Dec 2026)
    await msm(0)
    await msm(15, 960)             # one Snapmaker adds later: no name yet
    await msm(0)
    await msm(9, 576)              # an auto load: no calibration
    await msm(0)
    await msm(6)                   # a firmware upgrade: neither
    await msm(0)
    await parts.pause(0.8)
    check("a newer calibration by name, an unknown one still reported, "
          "loads and upgrades not", titles() == [
              "📐 U1 Motor vibration calibration complete",
              "📐 U1 Calibration complete"], titles())
    log.clear()
    # Klipper says "ready" again while one runs (the U1 does, during its
    # motor vibration calibration): still running, so its end is told
    await msm(14, 896)
    STATE["machine_state_manager"] = {"main_state": 14, "action_code": 896}
    await server.handlers["server:klippy_ready"]()
    await msm(0)
    await parts.pause(0.8)
    check("a calibration still running when Klipper says ready again: "
          "its end is told", titles() == [
              "📐 U1 Motor vibration calibration complete"], titles())
    # ...and one cut short by a restart (idle when ready): nothing
    await msm(14, 896)
    STATE["machine_state_manager"] = {"main_state": 0, "action_code": 0}
    await server.handlers["server:klippy_ready"]()
    await msm(0)
    await parts.pause(0.5)
    check("a calibration ended by a restart: not called complete",
          len(titles()) == 1, titles())
    STATE.pop("machine_state_manager", None)
    log.clear()
    await msm(2, 1)                # XYZ offset: homing
    await msm(2, 200)              # auto clean
    await msm(2, 192)              # brush toolhead 1
    await msm(2, 201)              # cooling
    await msm(2, 0)                # the screen waits for a tap
    await parts.pause(0.8)
    await msm(2, 196)              # probing
    await parts.pause(0.1)
    await msm(2, 0)                # a short gap between machine steps
    await msm(2, 197)
    await parts.pause(0.8)
    check("manual clean and a held idle are user intervention; short gaps "
          "aren't", titles() == ["👋 U1 user intervention needed"] * 2
          and "Brush the nozzle of Toolhead 1" in log[0]["body"]
          and "waiting for you" in log[1]["body"], (titles(), [e["body"] for e in log]))
    log.clear()
    # Action IDLE while Klipper is busy (picking up and heating the next
    # toolhead, 18 s in the logs) is not the screen waiting: the count
    # only runs while Klipper is idle
    await msm(2, 201)
    await c._on_status_update({"idle_timeout": {"state": "Printing"}}, 0)
    await msm(2, 0)                # park, pick, heat: Klipper busy
    await parts.pause(0.6)
    check("idle action while Klipper is busy: nothing", log == [], titles())
    await c._on_status_update({"idle_timeout": {"state": "Ready"}}, 0)
    await parts.pause(0.2)
    check("...not yet once Klipper went idle", log == [], titles())
    await parts.pause(0.5)
    check("...then user intervention after the hold from when it went idle",
          titles() == ["👋 U1 user intervention needed"], titles())
    log.clear()
    await msm(2, 200)              # auto clean: a step, no hold
    await msm(5, 384)              # queued: straight into input shaper
    await msm(0)
    await parts.pause(0.8)
    check("a queued calibration completes the previous one",
          titles() == ["📐 U1 XYZ offset calibration complete",
                       "📐 U1 Input shaper calibration complete"]
          and "Input shaper calibration starts next" in log[0]["body"],
          titles())
    log.clear()
    await msm(5, 384)
    await msm(9)                   # ends somewhere other than idle
    await parts.pause(0.8)
    check("one that doesn't end in idle isn't reported", log == [])
    await msm(0)
    await msm(4, 320)
    await msm(7)                   # ABNORMAL
    await parts.pause(0.8)
    check("one that ends abnormal is reported as failed",
          titles() == ["📐 U1 Flow calibration failed"], titles())
    log.clear()
    await msm(0)
    await start_job(server)        # the start routine's bed mesh
    await msm(3, 257)
    await msm(3, 0)
    await parts.pause(0.8)
    await msm(1)                   # back to printing
    await parts.pause(0.3)
    check("nothing during a print job", log == [], titles())


async def test_gotify():
    print("Gotify: Markdown text, links, never an image")
    reset_world()
    log = []
    gotify, ntfy = FakeService(log, "gotify"), FakeService(log, "ntfy")
    server, c = make({"web_ui_url": "http://u1/"},
                     {"paused": [("gotify", gotify, False),
                                 ("ntfy", ntfy, False)]})
    await start_job(server, "my_part_v2.gcode")
    await server.handlers["job_state:state_changed"](
        JobEvent.PAUSED, {}, ps("paused", "my_part_v2.gcode"))
    await parts.pause(3.6)
    g = [e for e in log if e["channel"] == "gotify"]
    n = [e for e in log if e["channel"] == "ntfy"]
    check("Gotify gets no attachment while ntfy does",
          g and g[0]["attach"] is None and n and n[0]["attach"], log)
    check("Gotify text is escaped Markdown with the links",
          g and "my\\_part\\_v2" in g[0]["body"]
          and "[Web UI](http://u1/)" in g[0]["body"],
          g and g[0]["body"])


async def test_image_names():
    print("Picture file names: time, printer, notification, file")
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({"name": "U1-martha"},
                     {"progress_50": [("ntfy", ntfy, False)]})
    await start_job(server, "sub dir/My Part (v2).gcode")
    await c._send_unchecked("progress_50", "⏳ U1-martha 50%", "x",
                  filename="sub dir/My Part (v2).gcode")
    name = os.path.basename(log[0]["attach"]) if log else ""
    check("named like 2026-10-22_17-05-03_U1-martha_50pct_sub-dir-My-Part-v2.jpg",
          re.fullmatch(r"\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d_U1-martha_50pct_"
                       r"sub-dir-My-Part-v2\.jpg", name) is not None, name)
    check("the named copy is cleaned up after sending",
          log and not os.path.exists(log[0]["attach"]))


async def test_fault_emoji():
    print("Fault emoji before the error code")
    cases = [((532, 0, 2), "🍝 "), ((523, 1, 2), "🌡️ "), ((523, 3, 42), "🔧 "),
             ((525, 2, 32), "🧵 "), ((530, 0, 4), "📐 "), ((531, 0, 9), "💾 "),
             ((531, 0, 7), "☁️ "), ((523, 0, 6), ""), ((523, 0, 38), ""),
             ((532, 0, 1), "")]
    got = [(pn.describe(dict(level=2, id=m, index=i, code=c, message="x"))
            .split("\n")[0]) for (m, i, c), _ in cases]
    check("emoji by code, none for the rest",
          all(g.startswith(e + "000") if e else g.startswith("000")
              for g, (_, e) in zip(got, cases)), got)


async def test_fault_texts_per_printer():
    print("Fault texts: each printer's own (standalone runs several)")
    u1 = (os.path.join(HERE, "..", "harnesses", "snapmaker_u1",
                       "exception_en-GB.json"),)
    ex = dict(level=1, id=525, index=2, code=11,
              message="preload fail: motor_speed")
    before = pn.describe(ex, u1)
    pn.exception_text(())            # another printer, with none
    pn.exception_text(("/nonexistent.json",))
    after = pn.describe(ex, u1)
    check("the U1's text stays the U1's after other printers look theirs up",
          "Filament Pre-loading Anomaly" in before and after == before,
          (before, after))
    check("a printer without texts: the firmware's message",
          pn.describe(ex).endswith("preload fail: motor_speed"),
          pn.describe(ex))


async def test_send_gap():
    print("ntfy: sends at least the gap apart (second-resolution order)")
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    pn.SEND_GAP = {"ntfy": 0.5}
    try:
        server, c = make({}, {"started": [("ntfy", ntfy, False)],
                              "progress_25": [("ntfy", ntfy, False)]})
        c._spawn(c._send_unchecked("started", "▶️ U1 started", "x"))
        c._spawn(c._send_unchecked("progress_25", "⏳ U1 25%", "x"))
        await parts.pause(1.2)
        t = [e["t"] for e in log]
        check("second send waits for the gap, order kept",
              [e["title"] for e in log] == ["▶️ U1 started", "⏳ U1 25%"]
              and len(t) == 2 and t[1] - t[0] >= 0.45, t)
    finally:
        pn.SEND_GAP = {}


async def test_macro_notify():
    print("Notifications from macros: RESPOND PREFIX=notify")
    reset_world()
    log = []
    fakes = {p: FakeService(log, p) for p in ("default", "high")}
    server, c = make({}, {f"macro_{p}": [("ntfy", f, False)]
                          for p, f in fakes.items()})
    c.rows = {k: ("none", v[1]) for k, v in c.rows.items()}
    h = server.handlers["server:gcode_response"]
    h("echo: something else")
    h("notify Print ejection complete || Ejected a||b.gcode")
    h("notify Print ejection failed || Plate occupied || HIGH")
    h("notify  || no title")
    h("notify Only a title")
    await parts.pause(0.4)
    got = [(e["channel"], e["title"], e["body"]) for e in log]
    check("title, message (with || inside), optional priority",
          got == [("default", "📣 U1 Print ejection complete",
                   "Ejected a||b.gcode"),
                  ("high", "📣 U1 Print ejection failed", "Plate occupied"),
                  ("default", "📣 U1 Only a title", "📣 U1 Only a title")],
          got)
    # A console message is plain text, never a template (it may come from
    # a file someone shared): \\n a line, {% %} sent as written
    log.clear()
    h('notify Lines || one\\ntwo{% set priority = "high" %}')
    h('notify T\\nU || {% if 1 > 2 %}no{% else %}yes{% endif %}')
    await parts.pause(0.4)
    got = [(e["channel"], e["title"], e["body"]) for e in log]
    check("a console message is never run as a template: {% set %} and "
          "{% if %} are sent as written; \\n breaks the message (a space "
          "in the title)",
          got == [("default", "📣 U1 Lines",
                   'one\ntwo{% set priority = "high" %}'),
                  ("default", "📣 U1 T U",
                   "{% if 1 > 2 %}no{% else %}yes{% endif %}")], got)


async def test_incoming_webhooks():
    """External notifications: incoming webhooks (a secret URL per
    program) and the switch for G-code and macros."""
    print("External notifications: incoming webhooks, G-code switch")
    reset_world()
    log = []
    fakes = {p: FakeService(log, p) for p in ("default", "high")}
    server, c = make({}, {f"macro_{p}": [("ntfy", f, False)]
                          for p, f in fakes.items()})
    c.rows = {k: ("none", v[1]) for k, v in c.rows.items()}
    work = tempfile.mkdtemp()
    for d in ("config", "data"):
        os.makedirs(os.path.join(work, d))
    c.store = pn.cfgmod.Store(os.path.join(work, "config"),
                              os.path.join(work, "data"), "U1")
    c.settings = c.store.load()
    # Made and deleted from the page; kept in pushraker.secrets
    as_made = dict(vars(c))
    r = await c._ep_hooks(WebRequest("POST", {"add": "Obico"}))
    hook = r["hooks"][0]
    # (applied as any save is: the stand-in's services and texts again)
    vars(c).update(as_made, settings=c.settings)
    conf = open(c.store.settings_path).read() \
        if os.path.exists(c.store.settings_path) else ""
    secrets_text = open(c.store.secrets_path).read()
    check("added: a name and a long random key, in pushraker.secrets only",
          hook["name"] == "Obico" and len(hook["key"]) >= 40
          and r["path"] == "/server/pushraker/hook"
          and hook["key"] in secrets_text and hook["key"] not in conf
          and oct(os.stat(c.store.secrets_path).st_mode & 0o777) == "0o600"
          and c.store.load()["hooks"] == [hook], (r, conf))
    for name, why in (("obico", "already"), ("gcode", "already"),
                      ("", "Nothing"), ("x" * 41, "letters"),
                      ("a/b", "letters")):
        try:
            await c._ep_hooks(WebRequest("POST", {"add": name}))
            check(f"refused: {name[:12]!r}", False)
        except server.error as e:
            check(f"refused: {name[:12]!r} ({why})", why in str(e), str(e))
    view = pn.cfgmod.public_view(c.settings, c.env or pn.cfgmod.Env(),
                                 False, "x")
    check("...not in the settings the page gets, nor in a backup",
          "hooks" not in view and "hooks" not in json.dumps(
              pn.cfgmod.backup(c.settings, "0", "now")), view.keys())
    ep = c._ep_hook
    try:
        await ep(WebRequest("POST", {"key": "nope" * 10, "title": "x"}))
        check("a wrong key: refused", False)
    except server.error as e:
        check("a wrong key: refused", "unknown key" in str(e))
    try:
        await ep(WebRequest("POST", {"title": "x"}))
        check("no key: refused", False)
    except server.error as e:
        check("no key: refused", "unknown key" in str(e))
    seen = []
    real_send = c._send
    real_rate = pn.HOOK_RATE
    pn.HOOK_RATE = 1000      # (the limit is checked on its own, below)

    async def capture(*a, **k):
        seen.append(k.get("event"))
        return await real_send(*a, **k)
    c._send = capture
    # From a webhook, plain text: never run as a template
    log.clear()
    await ep(WebRequest("POST", {"key": hook["key"],
                                 "title": "{{ machine.name }} odd",
                                 "message": "{% for x in range(3) %}x"
                                            "{% endfor %}"}))
    await parts.pause(0.4)
    check("a webhook's title and message: plain text, not a template",
          log and "{{ machine.name }} odd" in log[-1]["title"]
          and "{% for x" in log[-1]["body"], log[-1:] if log else log)
    log.clear()
    seen.clear()
    r1 = await ep(WebRequest("POST", {"key": hook["key"],
                                      "title": "Possible spaghetti",
                                      "message": "Box Riser, layer 352",
                                      "priority": "high"}))
    await parts.pause(0.4)
    got = [(e["channel"], e["title"], e["body"]) for e in log]
    check("sent as an external notification; event.source is its name, "
          "event.webhook yes",
          got == [("high", "📣 U1 Possible spaghetti",
                   "Box Riser, layer 352")]
          and r1 == {"queued": True, "notification": "macro_high"}
          and seen[-1]["source"] == "Obico" and seen[-1]["webhook"] is True,
          (got, r1, seen))
    for args, want in (({}, "a title is required"),
                       ({"title": "x", "priority": "urgent"}, "priority"),
                       ({"title": "x", "image": "not a picture!"}, "image")):
        try:
            await ep(WebRequest("POST", dict(args, key=hook["key"])))
            check(f"refused: {want}", False)
        except server.error as e:
            check(f"refused: {want}", want in str(e), str(e))
    # A small file can hold a huge picture: refused before it's opened
    # whole (hundreds of MB of the printer's memory)
    from PIL import Image as _Image
    _buf = io.BytesIO()
    _Image.new("1", (6000, 4000)).save(_buf, "PNG")
    r2 = await ep(WebRequest("POST", {
        "key": hook["key"], "title": "x",
        "image": base64.b64encode(_buf.getvalue()).decode()}))
    check("a picture of too many pixels (a few kB of PNG): sent without it, "
          "never opened whole", r2["queued"] and "too large" in r2["note"],
          r2)
    await asyncio.sleep(.3)
    try:
        pn._jpeg_of(_buf.getvalue())
        check("...from a camera too", False)
    except pn.images.TooLarge as e:
        check("...from a camera too", "too large" in str(e))
    r = await ep(WebRequest("POST", {"key": hook["key"], "title": "x",
                                     "priority": "max"}))
    check("notifications disabled: not queued, and why",
          r["queued"] is False
          and r["why"] == "Not sent: notifications are disabled", r)
    c.settings["enabled"] = True
    r = await ep(WebRequest("POST", {"key": hook["key"], "title": "x",
                                     "priority": "max"}))
    check("no destination ticked for it: not queued, and why",
          r["queued"] is False and r["why"] == "Not sent: no destination "
          "ticked for Incoming (external) notifications", r)
    # Its own picture, as base64 (PNG): sent as the picture, then deleted
    from PIL import Image
    import io as _io
    buf = _io.BytesIO()
    Image.new("RGB", (32, 24), (200, 40, 40)).save(buf, "PNG")
    b64 = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    log.clear()
    shots = []

    async def capture2(*a, **k):
        shots.append(k.get("snapshot"))
        if k.get("snapshot"):
            shots.append(open(k["snapshot"], "rb").read()[:2])
        return await real_send(*a, **k)
    c._send = capture2
    await ep(WebRequest("POST", {"key": hook["key"], "title": "Spaghetti",
                                 "image": b64}))
    await parts.pause(0.4)
    c._send = real_send
    check("a base64 picture: saved as a JPEG, attached, then deleted",
          len(shots) == 2 and shots[1] == b"\xff\xd8"
          and log and log[0]["attach"]
          and not os.path.exists(os.path.dirname(shots[0])), (shots, log))
    # G-code: event.source gcode; off: nothing from G-code at all
    log.clear()
    seen.clear()
    c._send = capture
    server.handlers["server:gcode_response"]("notify Bed ready || 60 °C")
    await parts.pause(0.4)
    check("from G-code: event.source gcode, event.webhook no",
          [e["title"] for e in log] == ["📣 U1 Bed ready"]
          and seen[-1]["source"] == "gcode" and seen[-1]["webhook"] is False,
          (log, seen))
    log.clear()
    c.external_gcode = False
    server.handlers["server:gcode_response"]("notify Bed ready || 60 °C")
    server.handlers["server:gcode_response"](
        "notify_custom pushraker.nobody")
    await ep(WebRequest("POST", {"key": hook["key"], "title": "Still"}))
    await parts.pause(0.4)
    check("Allow from G-code and macros off: G-code ignored (custom calls "
          "too); incoming webhooks still work",
          [e["title"] for e in log] == ["📣 U1 Still"], log)
    c.external_gcode = True
    # A custom notification by name: it instead of the external one;
    # an unknown name: the external one, titled with the name
    log.clear()
    ntfy = FakeService(log, "ntfy")
    c.rows["custom_spaghetti"] = ("none", [pn.Destination("ntfy", ntfy,
                                                          False)])
    c.settings = dict(c.settings, custom=pn.cfgmod.clean_custom([{
        "name": "spaghetti", "when": "",
        "title": "🍝 {{ machine.name }} {{ event.name }}",
        "contents": "{{ event.trigger }} from {{ event.source }}: "
                    "{{ event.where }}"}]))
    r = await ep(WebRequest("POST", {"key": hook["key"],
                                     "notification": "Spaghetti",
                                     "values": {"where": "Box Riser"}}))
    r2 = await ep(WebRequest("POST", {"key": hook["key"],
                                      "notification": "nobody"}))
    server.handlers["server:gcode_response"](
        "notify_custom pushraker.nobody")
    await parts.pause(0.4)
    got = sorted((e["title"], e["body"]) for e in log)
    check("a custom notification by name (any case), with values and "
          "event.source; an unknown name (webhook or G-code): the external "
          "notification, titled with it",
          r == {"queued": True, "notification": "custom_spaghetti"}
          and r2 == {"queued": True, "notification": "macro_default"}
          and got == sorted([("🍝 U1 spaghetti", "webhook from Obico: Box Riser"),
                             ("📣 U1 nobody", "📣 U1 nobody"),
                             ("📣 U1 nobody", "📣 U1 nobody")]), (r, r2, got))
    c._send = real_send
    # At most HOOK_RATE a minute from one webhook
    pn.HOOK_RATE = real_rate
    c._hook_times.clear()
    codes = []
    for i in range(pn.HOOK_RATE + 2):
        try:
            await ep(WebRequest("POST", {"key": hook["key"],
                                         "title": f"n{i}"}))
            codes.append(200)
        except server.error as e:
            codes.append(429 if "a minute" in str(e) else 0)
    await parts.pause(0.4)
    check(f"at most {pn.HOOK_RATE} a minute from one webhook, the rest "
          "refused", codes == [200] * pn.HOOK_RATE + [429, 429], codes)
    # Deleted: its URL stops working at once
    await c._ep_hooks(WebRequest("POST", {"delete": "OBICO"}))
    try:
        await ep(WebRequest("POST", {"key": hook["key"], "title": "x"}))
        check("deleted: its key no longer works", False)
    except server.error as e:
        check("deleted: its key no longer works, and it's gone from "
              "pushraker.secrets", "unknown key" in str(e)
              and c.store.load()["hooks"] == [])
    shutil.rmtree(work, ignore_errors=True)


async def test_two_destinations():
    """Two push destinations: two sends for a row, each at its own address
    for another priority or topic."""
    print("destinations: several")
    reset_world()
    server, c = make({}, {})
    s = pn.cfgmod.defaults("U1")
    s.update(enabled=True, destinations=[
        dict(pn.cfgmod.new_destination("ntfy", "a"),
             server="https://ntfy.example.com", topic="one"),
        dict(pn.cfgmod.new_destination("ntfy", "b", "Two"),
             server="https://n2.example.com", topic="two")])
    c.settings = s
    real = pn.sending.Services
    added = []

    class Ap:
        def __init__(self):
            self.urls = []

        def add(self, url):
            self.urls.append(url)
            added.append(url)
            return True

        def __iter__(self):
            return iter([FakeServer()])
    pn.sending.Services = Ap
    try:
        c._apply_options(pn.cfgmod.render_options(s, c.env))
        dests = c.rows["complete"][1]
        check("a row has a destination for each", len(dests) == 2
              and all(d.channel == "ntfy" for d in dests), dests)
        hi = c._at_priority("complete", dests, "max", "elsewhere")
        urls = [d.ap.urls[0] for d in hi]
        check("another priority and topic: each its own address",
              len(hi) == 2 and hi[0] is not dests[0]
              and "ntfy.example.com/elsewhere" in urls[0]
              and "n2.example.com/elsewhere" in urls[1]
              and all("priority=max" in u for u in urls), urls)
    finally:
        pn.sending.Services = real
    for t in list(c._tasks):
        t.cancel()


async def test_send_reasons_apart():
    """Two destinations of one kind sending at once each read their own
    failure, not the other's."""
    print("Send failures: each destination's own reason")
    import threading
    log = pn.SendLog.install()
    gate = threading.Barrier(2, timeout=5)

    class Srv:
        def __init__(self, say):
            self.say = say

        def send(self, **_kw):
            gate.wait()
            logging.getLogger("pushraker.send").warning(self.say)
            time.sleep(0.05)
            return False

    a, b = Srv("Connection timed out"), Srv("401 Unauthorized")
    mine_a, mine_b = pn.SendLog.tag([a]), pn.SendLog.tag([b])
    ts = [threading.Thread(target=s.send) for s in (a, b)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    got_a, got_b = log.take(mine_a), log.take(mine_b)
    check("two sends at once in two threads: each has its own messages",
          got_a == ["Connection timed out"] and got_b == ["401 Unauthorized"],
          (got_a, got_b))
    gate = threading.Barrier(1)
    wrapped = a.send
    again = pn.SendLog.tag([a])
    check("tagged again: its send() isn't wrapped a second time",
          a.send is wrapped)
    a.send()
    check("the next send of the same destination: its own list, wrapped "
          "once", log.take(again) == ["Connection timed out"]
          and not mine_a, (again, mine_a))
    logging.getLogger("pushraker.send").warning("outside any send")
    check("a message outside any send is nobody's",
          not again and not mine_b, (again, mine_b))


async def test_macro_topic():
    """Nothing set from a G-code message (no topic, priority or camera):
    it's never run as a template."""
    print("G-code messages: nothing set from them")
    reset_world()
    server, c = make({}, {"macro_default": [("ntfy", FakeService([], "ntfy"),
                                             False)]})
    sent = []

    async def capture(*a, **k):
        sent.append((a[2], k.get("sets")))
    c._send = capture
    await c._macro("macro_default", "T",
                   "{% set topic = 'elsewhere' %}x", "default")
    check("a topic set in G-code: not set, the text sent as written",
          sent == [("{% set topic = 'elsewhere' %}x", {})], sent)


async def test_queue_line():
    print("Job queue: prints remaining, with total time")
    reset_world()

    class Job:
        def __init__(self, f):
            self.f = f

        def __str__(self):
            return self.f

    class Queue:
        queue_state = "starting"
        queued_jobs = {}
    q = Queue()
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({}, {"started": [("ntfy", ntfy, False)]})
    server.extra_components = {"job_queue": q}
    # The queue is starting Benchy and hasn't taken it off its list yet
    q.queued_jobs = {"1": Job("Benchy.gcode"), "2": Job("A.gcode"),
                     "3": Job("B.gcode")}
    check("at start: the prints waiting after the one that just started",
          c._queue_line("Benchy.gcode", starting=True)
          == "2 more prints in queue (total 2h 00m)",
          c._queue_line("Benchy.gcode", starting=True))
    q.queue_state, q.queued_jobs = "ready", {"2": Job("A.gcode"),
                                             "3": Job("B.gcode")}
    check("at start, after the queue took it off: the same",
          c._queue_line("Benchy.gcode", starting=True)
          == "2 more prints in queue (total 2h 00m)")
    end = c._queue_line("Benchy.gcode", starting=False)
    check("at the end: what is still queued, its totals, the next job",
          end == "2 prints remaining in queue (Estimated print time: "
          "2h 00m)\nNext job: A", end)
    q.queued_jobs = {"2": Job("A.gcode")}
    end = c._queue_line("Benchy.gcode", starting=False)
    check("...one left: no totals", end == "1 print remaining in queue"
          "\nNext job: A", end)
    real_qv = c._queue_values
    c._queue_values = lambda f, left: c._queue_summary(
        [c._queue_item("A", 3600., 12.4, 4., ["PLA"], 0.),
         c._queue_item("B", 1800., 30.2, 10., ["PETG", "PLA"], 3600.)],
        None)
    q.queued_jobs = {"2": Job("A.gcode"), "3": Job("B.gcode")}
    end = c._queue_line("Benchy.gcode", starting=False)
    check("...materials once each, grams rounded", end ==
          "2 prints remaining in queue (Estimated print time: 1h 30m, "
          "Materials: PLA/PETG, Filament: 43 g)\nNext job: A", end)
    c._queue_values = real_qv
    q.queued_jobs = {}
    check("empty queue: nothing",
          c._queue_line("Benchy.gcode", starting=True) == ""
          and c._queue_line("Benchy.gcode", starting=False) == "")
    server.extra_components = {}
    check("no job queue component: nothing",
          c._queue_line("Benchy.gcode", starting=True) == "")


async def test_chamber():
    print("Chamber temperature: waiting, reached, faults")
    nc_mod = None
    DB = "heater_generic dragonbreath"

    async def setup(extra):
        nonlocal nc_mod
        reset_world()
        STATE.update(extra)
        log = []
        ntfy = FakeService(log, "ntfy")
        server, c = make({}, {r: [("ntfy", ntfy, False)] for r in
                              ("chamber_waiting", "chamber_reached",
                               "chamber_fault")})
        nc_mod = sys.modules[type(c).__module__]
        nc_mod.CHAMBER_WAIT_MIN = 0.15
        await start_job(server)
        return log, c

    async def upd(c, layer=0, **objs):
        names = {"db": DB, "cav": "temperature_sensor cavity"}
        data = {names.get(k, k): v for k, v in objs.items()}
        data["print_stats"] = ps("printing", info={"current_layer": layer})
        await c._on_status_update(data, 0)
    out = lambda log: [(e["title"], e["body"]) for e in log]

    # DragonBreath: M191 S45 waits, releases within 5 °C, first layer
    log, c = await setup({DB: {"temperature": 25, "target": 0},
                          "dragonbreath": {"connected": True, "fault": False}})
    await upd(c, db={"temperature": 30, "target": 45})
    await came(lambda: log)        # the wait counts after CHAMBER_WAIT_MIN
    await upd(c, db={"temperature": 38})
    await upd(c, db={"temperature": 41})
    await upd(c, layer=1, db={"temperature": 42})
    await came(lambda: len(log) > 1)
    await parts.pause(0.4)
    check("waiting, then reached when the first layer starts within 5 °C",
          out(log) == [("🌡️ U1 waiting for chamber temperature",
                        "Benchy\nChamber 30 °C, target 45 °C.\nPrinter waiting…"),
                       ("🌡️ U1 chamber temperature reached",
                        "Benchy\nChamber 42 °C, target 45 °C.\nPrinting…")],
          out(log))
    log.clear()
    await upd(c, layer=2, dragonbreath={"fault": True,
                                         "fault_reason": "PTC element over-temp"},
              db={"temperature": 43})
    await upd(c, layer=2, dragonbreath={"fault": True,
                                         "fault_reason": "PTC element over-temp"})
    await upd(c, layer=3, dragonbreath={"connected": False})
    await came(lambda: len(log) > 1)
    await parts.pause(0.4)
    check("a fault while printing (once), and losing DragonBreath",
          out(log) == [("⚠️ U1 chamber heater fault",
                        "Benchy\nDragonBreath heater fault: PTC element "
                        "over-temp.\nPrint job continuing, chamber 43 °C…"),
                       ("⚠️ U1 chamber heater disconnected",
                        "Benchy\nDragonBreath heater not responding, should "
                        "shut off when disconnected from printer.\nPrint job "
                        "continuing, chamber 43 °C…")], out(log))

    # Not printing (drying, a preheat): its faults at any time; losing it
    # only matters while it heats
    log, c = await setup({DB: {"temperature": 25, "target": 0},
                          "dragonbreath": {"connected": True, "fault": False}})
    c._job_active = False
    c._status["print_stats"].update(state="standby", filename="")

    async def idle(**objs):
        names = {"db": DB}
        await c._on_status_update(
            {names.get(k, k): v for k, v in objs.items()}, 0)
    await idle(dragonbreath={"connected": True, "fault": False},
               db={"temperature": 25, "target": 0})
    await idle(dragonbreath={"connected": False})
    await idle(dragonbreath={"connected": True})
    await idle(db={"temperature": 50, "target": 60})
    await idle(dragonbreath={"fault": True, "fault_reason": "PTC element "
                                                            "over-temp"})
    await idle(dragonbreath={"fault": True, "fault_reason": "PTC element "
                                                            "over-temp"})
    await idle(dragonbreath={"connected": False})
    await came(lambda: len(log) > 1)
    await parts.pause(0.4)
    check("not printing: a fault (once), and losing it while it heats; "
          "not losing it while it's off",
          out(log) == [("⚠️ U1 chamber heater fault",
                        "DragonBreath heater fault: PTC element over-temp."
                        "\nNot printing, heater 50 °C."),
                       ("⚠️ U1 chamber heater disconnected",
                        "DragonBreath heater not responding, should shut "
                        "off when disconnected from printer.\nNot printing, "
                        "heater 50 °C.")], out(log))

    # Waiting: not heating, a fault, and timed out at the first layer
    log, c = await setup({DB: {"temperature": 25, "target": 0},
                          "dragonbreath": {"connected": True, "fault": False}})
    nc_mod.CHAMBER_STALL_TIME = 0.1
    await upd(c, db={"temperature": 33, "target": 45})
    await came(lambda: log)
    await parts.pause(0.1)
    await upd(c, db={"temperature": 33.5})
    await came(lambda: len(log) > 1)
    await upd(c, db={"temperature": 33.6})
    await upd(c, db={"temperature": 33.6})
    await upd(c, dragonbreath={"fault": True, "fault_reason": "chamber over-temp"})
    await upd(c, layer=1, db={"temperature": 34})
    await came(lambda: len(log) > 3)
    await parts.pause(0.4)
    nc_mod.CHAMBER_STALL_TIME = 600.
    bodies = [b for _t, b in out(log)]
    check("not heating (once), a fault while waiting, then timed out",
          [t for t, _b in out(log)] == [
              "🌡️ U1 waiting for chamber temperature",
              "⚠️ U1 chamber not heating",
              "⚠️ U1 chamber heater fault",
              "⚠️ U1 timed out waiting for chamber temperature, printing anyway"]
          and bodies[1] == "Benchy\nNo rise in 0m.\nPrinter still waiting "
          "for 45 °C (currently 34 °C)…", out(log))
    check("...with these texts",
          len(bodies) == 4
          and bodies[2] == "Benchy\nDragonBreath heater fault: chamber "
          "over-temp.\nPrinter still waiting for 45 °C (currently 34 °C)…"
          and bodies[3] == "Benchy\nChamber 34 °C, target 45 °C.\nPrinting "
          "below target chamber temperature…", bodies)

    # Snapmaker's own wait (purifier connected): reached, and given up
    for final, title in ((45.2, "🌡️ U1 chamber temperature reached"),
                         (41, "⚠️ U1 timed out waiting for chamber "
                              "temperature, printing anyway")):
        log, c = await setup({
            "purifier": {"power_detected": True, "desired_chamber_temp": 45},
            "temperature_sensor cavity": {"temperature": 30},
            "machine_state_manager": {"main_state": 1, "action_code": 0}})
        await upd(c, machine_state_manager={"action_code": 3},
                  cav={"temperature": 32})
        await came(lambda: log)    # minutes apart on a printer
        await upd(c, cav={"temperature": final})
        await upd(c, machine_state_manager={"action_code": 0})
        await upd(c, layer=1)
        await came(lambda: len(log) > 1)
        await parts.pause(0.4)
        check(f"Snapmaker's chamber wait ending at {final} °C",
              [t for t, _b in out(log)] == [
                  "🌡️ U1 waiting for chamber temperature", title], out(log))

    # The printer's wait that ends within seconds (keep-warm mode asking
    # for 45 °C, lid off): not a wait anyone needs to hear about
    log, c = await setup({
        "purifier": {"power_detected": True, "desired_chamber_temp": 45},
        "temperature_sensor cavity": {"temperature": 30},
        "machine_state_manager": {"main_state": 1, "action_code": 0}})
    await upd(c, machine_state_manager={"action_code": 3},
              cav={"temperature": 31})
    await upd(c, machine_state_manager={"action_code": 0})
    await upd(c, layer=1)
    await parts.pause(0.5)
    check("a chamber wait over in seconds sends nothing", log == [],
          out(log))

    # No target from anywhere (bed only; purifier not connected): nothing
    log, c = await setup({
        "purifier": {"power_detected": False, "desired_chamber_temp": 45},
        "temperature_sensor cavity": {"temperature": 30},
        "machine_state_manager": {"main_state": 1, "action_code": 0}})
    await upd(c, cav={"temperature": 31})
    await upd(c, layer=1, cav={"temperature": 32})
    await parts.pause(0.4)
    check("no chamber target: no chamber notifications", log == [], out(log))


async def test_backup_order():
    print("Backup spools: the printer's rule, in the order it uses them")
    reset_world()
    _server, c = make({}, {})
    c.printer = _ext("snapmaker_u1").SnapmakerU1(["print_task_config"])
    B = c._backups
    for n, e in enumerate(c.printer.extruders):
        c._status[e] = {"nozzle_diameter": 0.4, "nozzle_volume_type": "std"}
    ptc = dict(auto_replenish_filament=True, replenish_ignore_color=True,
               filament_spool_id=[1, 2, 3, 4], filament_exist=[1, 1, 1, 1],
               filament_type=["PLA"] * 4, filament_vendor=["Elegoo"] * 4,
               filament_sub_type=["Basic"] * 4,
               filament_color_rgba=["0000FFFF", "3030F0FF", "0000FFFF",
                                    "FF0000FF"])
    check("exact colour first (even past a closer index), then nearest",
          B(ptc, 0) == [2, 1, 3], B(ptc, 0))
    check("colour not ignored: exact matches only, in toolhead order",
          B(dict(ptc, replenish_ignore_color=False), 0) == [2],
          B(dict(ptc, replenish_ignore_color=False), 0))
    check("other vendor/type is never used",
          B(dict(ptc, filament_type=["PLA", "PETG", "PLA", "PLA"]), 0)
          == [2, 3])
    check("refill off: none", B(dict(ptc, auto_replenish_filament=False), 0)
          == [])
    # What the printer refuses: vendor NONE, another nozzle, multi-colour
    none = dict(ptc, filament_vendor=["NONE", "NONE", "Elegoo", "Elegoo"])
    check("vendor NONE is never a backup (even NONE for NONE)",
          B(none, 0) == [] and B(none, 2) == [3], (B(none, 0), B(none, 2)))
    c._status["extruder1"] = {"nozzle_diameter": 0.6,
                              "nozzle_volume_type": "std"}
    check("another nozzle is skipped", B(ptc, 0) == [2, 3], B(ptc, 0))
    c._status["extruder1"] = {"nozzle_diameter": 0.4,
                              "nozzle_volume_type": "std"}
    multi = dict(ptc, filament_color_multi=[
        {"nums": 2, "colors": ["0000FF", "FFFFFF"]},
        {"nums": 1, "colors": ["0000FF"]},
        {"nums": 2, "colors": ["0000FF", "FFFFFF"]},
        {"nums": 1, "colors": ["FF0000"]}], replenish_ignore_color=False)
    check("exact colour compares the whole multi-colour set",
          B(multi, 0) == [2], B(multi, 0))
    check("a different sub-type says both, blank as none",
          c._refill_blockers(dict(ptc, filament_sub_type=["", "Dual Color",
                                                          "Basic", "Basic"]), 0)
          == [(1, "different sub-type (Dual Color vs none)"),
              (2, "different sub-type (Basic vs none)"),
              (3, "different sub-type (Basic vs none)")],
          c._refill_blockers(dict(ptc, filament_sub_type=["", "Dual Color",
                                                          "Basic", "Basic"]), 0))
    c._status["print_task_config"] = dict(ptc)
    check("multi-colour: Spoolman's list, else one colour, else the printer's",
          c._spool_colour({"filament": {"multi_color_hexes": "9C20D9,000000"}}, 0)
          == [(0x9C, 0x20, 0xD9), (0, 0, 0)]
          and c._spool_colour({"filament": {"color_hex": "FF0000"}}, 0)
          == (255, 0, 0)
          and c._spool_colour(None, 1) == (0x30, 0x30, 0xF0),
          (c._spool_colour({"filament": {"multi_color_hexes": "9C20D9,000000"}}, 0),
           c._spool_colour(None, 1)))
    c._status["print_task_config"] = dict(
        multi, filament_color_multi=[{"colors": ["9C20D9", "000000"]}] + [{}] * 3)
    check("...the printer's multi-colour list when there's no spool",
          c._spool_colour(None, 0) == [(0x9C, 0x20, 0xD9), (0, 0, 0)],
          c._spool_colour(None, 0))
    c._status["print_task_config"] = {}
    from pushraker import drawing as im2
    img = im2.spool(1.0, [(230, 60, 60), (50, 120, 220)])
    check("a two-colour spool draws both colours",
          img.getpixel((img.width // 2 - 25, img.height // 2 - 30))[:3] != 
          img.getpixel((img.width // 2 - 25, img.height // 2 + 30))[:3])
    check("blockers: same material but not refillable, with why",
          c._refill_blockers(dict(ptc, replenish_ignore_color=False,
                                  filament_vendor=["Elegoo", "NONE",
                                                   "Elegoo", "Elegoo"]), 0)
          == [(1, "no filament info set on the printer (vendor NONE)"),
              (3, "colour differs (refill needs an exact match)")],
          c._refill_blockers(dict(ptc, replenish_ignore_color=False,
                                  filament_vendor=["Elegoo", "NONE",
                                                   "Elegoo", "Elegoo"]), 0))


async def test_console():
    print("Console: what was sent where, and failed attempts")
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    email = FakeService(log, "email", fail=9, why="Socket Exception: "
                        "HTTPSConnectionPool: Read timed out.")
    hook = FakeService(log, "webhook", fail=9, why="Socket Exception: "
                       "Read timed out. (read timeout=10)")
    server, c = make({}, {"complete": [("ntfy", ntfy, False),
                                       ("email", email, True),
                                       ("webhook", hook, False)]})
    CONSOLE.clear()
    await c._send_unchecked("complete", "✅ U1 complete", "Benchy")
    await parts.pause(0.3)
    check("sent where it went; each failed attempt, same causes joined; "
          "then the final failure", CONSOLE == [
              '!! Failed to send notification "✅ U1 complete" to email, '
              'webhook (timed out), attempt 1/5, will retry in 0.2 seconds',
              '!! Failed to send notification "✅ U1 complete" to email, '
              'webhook (timed out), attempt 2/5, will retry in 0.2 seconds',
              '!! Failed to send notification "✅ U1 complete" to email, '
              'webhook (timed out), attempt 3/5, will retry in 0.2 seconds',
              '!! Failed to send notification "✅ U1 complete" to email, '
              'webhook (timed out), attempt 4/5, will retry in 0.2 seconds',
              'Sent notification "✅ U1 complete" to ntfy, with picture',
              '!! Failed to send notification "✅ U1 complete" to email, '
              'webhook (timed out), attempt 5/5'], CONSOLE)
    # A delivery that crashes (bug, or a sender raising) is a failure, not
    # a success, and is logged and shown
    class Boom(FakeService):
        async def async_notify(self, *a, **k):
            raise RuntimeError("boom")
    log2 = []
    server, c = make({}, {"complete": [("ntfy", Boom(log2, "ntfy"), False),
                                       ("email", FakeService(log2, "email"),
                                        True)]})
    CONSOLE.clear()
    ok = await c._send_unchecked("complete", "✅ U1 complete", "Benchy")
    await parts.pause(0.3)
    check("a crashed delivery counts as failed and is reported (the "
          "notification went out: another destination has it)",
          ok is True and c._sent["complete"]["failed"] and CONSOLE == [
              'Sent notification "✅ U1 complete" to email, with picture',
              '!! Failed to send notification "✅ U1 complete" to ntfy '
              '(error: RuntimeError), attempt 5/5'], (ok, CONSOLE))
    # The Klipper console setting: only the failures, or nothing
    for mode, want in (("failures", [
            '!! Failed to send notification "✅ U1 complete" to ntfy '
            '(error: RuntimeError), attempt 5/5']), ("none", [])):
        log3 = []
        server, c = make({"console": mode}, {"complete": [
            ("ntfy", Boom(log3, "ntfy"), False),
            ("email", FakeService(log3, "email"), True)]})
        CONSOLE.clear()
        await c._send_unchecked("complete", "✅ U1 complete", "Benchy")
        await parts.pause(0.3)
        check(f"console: {mode}: " + ("only the failed sends"
                                      if want else "no lines at all"),
              CONSOLE == want, CONSOLE)
    check("short causes", [pn.short_cause([m]) for m in (
        "Failed to send ntfy notification to topic 'u1': Unauthorized, "
        "error=401.", "Socket Exception: (535, b'5.7.8 Username and "
        "Password not accepted')", "Socket Exception: [SSL: "
        "CERTIFICATE_VERIFY_FAILED]", "Socket Exception: Failed to "
        "resolve 'ntfy.example'", "A Connection error occurred")] == [
        "401 Unauthorized", "535 login rejected", "SSL error",
        "server not found", "could not connect"])


async def test_hh_changes():
    print("Happy Hare: filament change started / complete, loads")
    reset_world()
    STATE.pop("print_task_config", None)
    log = []
    ntfy = FakeService(log, "ntfy")
    # As the Qidi Q2 recording had it (Dec 2026): QIDI-0, T3 in gate 3
    STATE["mmu"] = {"gate": 3, "tool": 3, "next_tool": -1, "num_gates": 4,
                    "operation": "", "filament": "Loaded",
                    "num_toolchanges": 1, "print_state": "printing",
                    "ttg_map": [0, 1, 2, 3],
                    "slicer_tool_map": {"total_toolchanges": 8},
                    "gate_status": [0, 2, 2, 1],
                    "gate_material": ["", "PETG", "TPU", "TPU"],
                    "gate_color": ["", "ffffff", "ffffff", "000000"],
                    "gate_vendor": ["", "Sunlu", "Imea", "Hobby Lobby"],
                    "gate_filament_name": ["", "PETG", "TPU White",
                                           "95A TPU"],
                    "gate_spool_id": [-1, 20, 24, 1],
                    "gate_remaining_weight": [-1, 900, 450, 300],
                    "gate_initial_weight": [-1, 1000, 1000, 1000]}
    STATE["mmu_machine"] = {"num_units": 1, "unit_0": {
        "name": "unit0", "display_name": "QIDI-0", "vendor": "QIDI",
        "num_gates": 4, "first_gate": 0}}
    server, c = make({}, {"mmu_change": [("ntfy", ntfy, False)],
                          "filament_change": [("ntfy", ntfy, False)]})
    await server.handlers["server:klippy_ready"]()
    await start_job(server)
    await parts.pause(0.2)
    check("Happy Hare reports filament changes: the row is offered",
          "mmu_change" not in c.printer.rows_unavailable,
          c.printer.rows_unavailable)
    log.clear()

    async def mmu(**kw):
        await c._on_status_update({"mmu": kw}, 0)
        await asyncio.sleep(0.05)
    # The recorded sequence, field by field
    await mmu(next_tool=2, operation="toolchange")
    await mmu(action="Unloading")
    await mmu(filament="Unknown")
    await mmu(filament="Unloaded", gate_status=[0, 2, 2, 2])
    await mmu(gate=2, tool=2, action="Loading")
    await mmu(filament="Unknown")
    await mmu(filament="Loaded", action="Purging")
    await mmu(next_tool=-1, num_toolchanges=2, operation="")
    await parts.pause(0.3)
    got = [(e["title"], e["body"]) for e in log]
    check("started, then complete; no loaded / unloaded during the job",
          len(got) == 2
          and got[0] == ("🔀 U1 filament change T3 → T2",
                         "QIDI-0 gate 3 (95A TPU) → QIDI-0 gate 2 "
                         "(TPU White).\nChange 2 of 8.")
          and got[1][0] == "🔀 U1 filament change done: T2"
          and got[1][1].startswith("Now QIDI-0 gate 2: TPU White. Took ")
          and got[1][1].endswith("Change 2 of 8."), got)

    # An MMU pause in the middle: no "complete" (the pause says why)
    log.clear()
    await mmu(next_tool=3, operation="toolchange")
    await mmu(next_tool=-1, num_toolchanges=3, operation="pause",
              print_state="pause_locked")
    await parts.pause(0.3)
    check("a filament change that ends in an MMU pause: started only",
          [e["title"] for e in log] == ["🔀 U1 filament change T2 → T3"],
          [e["title"] for e in log])

    # Outside a print job: an unload, then a load
    log.clear()
    await mmu(operation="", print_state="ready")
    STATE["print_stats"] = ps("standby")
    await c._on_status_update({"print_stats": {"state": "standby"}}, 0)
    c._job_active = False
    await mmu(filament="Unknown")
    await mmu(filament="Unloaded")
    await mmu(gate=1, filament="Unknown")
    await mmu(filament="Loaded")
    await parts.pause(0.3)
    got = [(e["title"], e["body"]) for e in log]
    check("outside a print job: unloaded (the slot it came from), then "
          "loaded (the new slot, its spool)",
          got == [("🧵 U1 filament unloaded",
                   "QIDI-0 gate 2: TPU White\n450/1000 g left"),
                  ("🧵 U1 filament loaded",
                   "QIDI-0 gate 1: PETG\n900/1000 g left")], got)


async def test_afc():
    print("AFC: loaded / unloaded, backup lane")
    reset_world()
    STATE.pop("print_task_config", None)
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({}, {"filament_change": [("ntfy", ntfy, False)],
                          "spool_switch": [("ntfy", ntfy, False)]})
    STATE["print_stats"] = ps("standby")
    STATE["AFC"] = {"current_load": None}
    STATE["AFC_lane lane1"] = {"status": "Ready", "map": "T0",
                               "extruder": "extruder", "material": "PLA",
                               "color": "#FF0000", "spool_id": 0,
                               "weight": 820.}
    STATE["AFC_lane lane2"] = {"status": "Ready", "map": "T1",
                               "extruder": "extruder", "material": "PETG",
                               "color": "#0000FF", "spool_id": 0,
                               "weight": 0}
    await server.handlers["server:klippy_ready"]()
    await parts.pause(0.3)
    check("found the AFC lanes; its rows are available on a generic "
          "printer", c._afc_lanes == ["AFC_lane lane1", "AFC_lane lane2"]
          and not {"filament_change", "spool_switch"}
          & set(c.printer.rows_unavailable)
          and "slot_empty" in c.printer.rows_unavailable,
          c.printer.rows_unavailable)
    check("nothing at start (the state is only seeded)", log == [])

    async def afc(**kw):
        await c._on_status_update({"AFC": kw}, 0)
        await parts.pause(0.3)
    await afc(current_load="lane1")
    check("loaded outside a print job: the lane, its tool and filament",
          [(e["title"], e["body"]) for e in log]
          == [("🧵 U1 filament loaded", "lane1 (T0): PLA\n820 g left")],
          [(e["title"], e["body"]) for e in log])
    check("...with a spool picture", log and log[0].get("attach"))
    log.clear()
    await afc(current_load=None)
    check("unloaded", [(e["title"], e["body"]) for e in log]
          == [("🧵 U1 filament unloaded", "lane1 (T0): PLA\n820 g left")],
          [(e["title"], e["body"]) for e in log])
    log.clear()
    c.filament_change_events = {"unloaded"}
    await afc(current_load="lane2")
    check("only the ticked events are sent", log == [])
    c.filament_change_events = {"loaded", "unloaded"}

    await start_job(server)
    await parts.pause(0.3)
    log.clear()
    await afc(current_load="lane1")
    check("filament changes during a print job aren't reported", log == [])

    # lane1 runs out, lane2 is its backup: AFC marks lane2 Infinite Runout
    await c._on_status_update(
        {"AFC_lane lane2": {"status": "Infinite Runout"}}, 0)
    await parts.pause(0.3)
    check("backup lane taking over: Switched to backup spool",
          [(e["title"], e["body"]) for e in log]
          == [("🔄 U1 switched to backup spool",
               "Benchy\nFrom lane1 (T0) (PLA).\nTo lane2 (T1) (PETG).")],
          [(e["title"], e["body"]) for e in log])
    log.clear()
    await c._on_status_update(
        {"AFC_lane lane2": {"status": "Infinite Runout"}}, 0)
    await parts.pause(0.2)
    check("...once", log == [])

    for t in list(c._tasks):
        t.cancel()


async def test_filament_change():
    print("Filament loaded / unloaded")
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({}, {"filament_change": [("ntfy", ntfy, False)]})
    sys.modules[type(c).__module__].FILAMENT_CHANGE_SETTLE = 0.2
    STATE["print_stats"] = ps("standby")
    STATE["print_task_config"] = {
        "filament_exist": [True, False, True, True],
        "filament_vendor": ["Elegoo", "NONE", "Elegoo", "Elegoo"],
        "filament_type": ["PLA", "NONE", "PETG", "PLA"]}
    await server.handlers["server:klippy_ready"]()
    await parts.pause(0.4)
    check("nothing at start (the state is only seeded)", log == [])

    async def exist(*e):
        await c._on_status_update(
            {"print_task_config": {"filament_exist": list(e)}}, 0)
    await exist(True, True, True, True)
    await c._on_status_update({"print_task_config": {
        "filament_vendor": ["Elegoo", "Sunlu", "Elegoo", "Elegoo"],
        "filament_type": ["PLA", "TPU", "PETG", "PLA"]}}, 0)
    await parts.pause(0.5)
    check("loaded, named once the printer knows the filament",
          [(e["title"], e["body"]) for e in log]
          == [("🧵 U1 filament loaded", "Toolhead 2: Sunlu TPU")],
          [(e["title"], e["body"]) for e in log])
    check("...with a spool picture (no Spoolman: no amount)",
          log and log[0]["attach"] and log[0]["attach"].endswith(".jpg"),
          log and log[0]["attach"])
    log.clear()
    await exist(True, True, False, True)
    await exist(True, True, True, True)      # flicker while feeding
    await parts.pause(0.5)
    check("a change that doesn't hold isn't reported", log == [])
    await exist(True, True, False, True)
    await parts.pause(0.5)
    check("unloaded, named by what it had",
          [(e["title"], e["body"]) for e in log]
          == [("🧵 U1 filament unloaded", "Toolhead 3: Elegoo PETG")],
          [(e["title"], e["body"]) for e in log])
    log.clear()
    c.filament_change_events = {"loaded"}
    await exist(True, True, True, True)
    await exist(True, False, True, True)
    await parts.pause(0.5)
    check("only the ticked events are sent",
          [e["title"] for e in log] == ["🧵 U1 filament loaded"],
          [e["title"] for e in log])
    log.clear()
    await start_job(server)
    await exist(True, True, True, True)
    await parts.pause(0.5)
    check("nothing during a print job", log == [])

    # The U1 unloading or loading from the screen: filament_exist stays
    # true (the filament is still in the inlet); the feeder's
    # channel_state ends in unload_finish / load_finish
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({}, {"filament_change": [("ntfy", ntfy, False)]})
    sys.modules[type(c).__module__].FILAMENT_CHANGE_SETTLE = 0.2
    STATE["print_stats"] = ps("standby")
    STATE["print_task_config"] = {
        "filament_exist": [True, True, True, True],
        "filament_vendor": ["Elegoo", "Sunlu", "Elegoo", "Elegoo"],
        "filament_type": ["PLA", "TPU", "PETG", "PLA"]}

    def feed(e0, e1):
        return {"extruder0": {"channel_state": e0,
                              "channel_action_state": e0},
                "extruder1": {"channel_state": e1,
                              "channel_action_state": e1}}
    STATE["filament_feed left"] = feed("load_finish", "load_finish")
    STATE["filament_feed right"] = {
        "extruder2": {"channel_state": "load_finish"},
        "extruder3": {"channel_state": "load_finish"}}
    await server.handlers["server:klippy_ready"]()
    await parts.pause(0.4)
    check("feeders: subscribed, nothing at start",
          "filament_feed left" in c._feeds and log == [], c._feeds)
    for st in ("unload_homing", "unload_finish"):
        await c._on_status_update(
            {"filament_feed left": feed("load_finish", st)}, 0)
    await parts.pause(0.5)
    check("unloaded from the screen: sent when it finishes",
          [(e["title"], e["body"]) for e in log]
          == [("🧵 U1 filament unloaded", "Toolhead 2: Sunlu TPU")],
          [(e["title"], e["body"]) for e in log])
    log.clear()
    for st in ("load_homing", "load_finish"):
        await c._on_status_update(
            {"filament_feed left": feed("load_finish", st)}, 0)
    await parts.pause(0.5)
    check("loaded from the screen",
          [e["title"] for e in log] == ["🧵 U1 filament loaded"],
          [e["title"] for e in log])
    log.clear()
    # Changing a spool, with trouble feeding the new one: the old one is
    # unloaded, then the new one goes into and back out of the feeder a few
    # times (the inlet sensor with it) before it is loaded. Only the
    # unload and the load into the extruder are reported, and the new one
    # is never called by the old one's name
    for st in ("unload_homing", "unload_doing", "unload_finish"):
        await c._on_status_update(
            {"filament_feed left": feed("load_finish", st)}, 0)
    await parts.pause(0.5)
    await c._on_status_update({"print_task_config": {
        "filament_vendor": ["Elegoo", "NONE", "Elegoo", "Elegoo"],
        "filament_type": ["PLA", "NONE", "PETG", "PLA"]}}, 0)
    log.clear()
    for st, there in (("preload_finish", False), ("wait_insert", False),
                      ("preload_prepare", True), ("preload_feeding", True),
                      ("preload_finish", True), ("wait_insert", False),
                      ("preload_prepare", True), ("preload_feeding", True),
                      ("preload_fail", True), ("wait_insert", False),
                      ("preload_prepare", True), ("preload_feeding", True),
                      ("preload_finish", True)):
        await c._on_status_update(
            {"print_task_config": {"filament_exist": [True, there, True,
                                                      True]}}, 0)
        await c._on_status_update(
            {"filament_feed left": feed("load_finish", st)}, 0)
        await parts.pause(0.3)
    check("into and out of the feeder: neither loaded nor unloaded",
          log == [], [(e["title"], e["body"]) for e in log])
    for st in ("load_picking", "load_feeding", "load_flushing",
               "load_finish"):
        await c._on_status_update(
            {"filament_feed left": feed("load_finish", st)}, 0)
    await parts.pause(0.5)
    check("loaded into the extruder: once, not by the last one's name "
          "(nothing known about it: an unknown spool)",
          [(e["title"], e["body"]) for e in log]
          == [("🧵 U1 unknown spool loaded", "Toolhead 2")],
          [(e["title"], e["body"]) for e in log])
    await c._on_status_update({"print_task_config": {
        "filament_vendor": ["Elegoo", "Sunlu", "Elegoo", "Elegoo"],
        "filament_type": ["PLA", "TPU", "PETG", "PLA"]}}, 0)
    log.clear()
    # Unloaded with the filament pulled out at once: the feeder never
    # shows unload_finish, it goes from unload_doing to wait_insert
    for st in ("unload_homing", "unload_heating", "unload_doing",
               "wait_insert"):
        await c._on_status_update(
            {"filament_feed left": feed("load_finish", st)}, 0)
    await c._on_status_update(
        {"print_task_config": {"filament_exist": [True, False, True,
                                                  True]}}, 0)
    await parts.pause(0.6)
    check("unloaded and pulled straight out (no unload_finish): sent once",
          [(e["title"], e["body"]) for e in log]
          == [("🧵 U1 filament unloaded", "Toolhead 2: Sunlu TPU")],
          [(e["title"], e["body"]) for e in log])
    log.clear()
    for st, there in (("preload_prepare", True), ("preload_finish", True),
                      ("load_picking", True), ("load_finish", True)):
        await c._on_status_update(
            {"print_task_config": {"filament_exist": [True, there, True,
                                                      True]}}, 0)
        await c._on_status_update(
            {"filament_feed left": feed("load_finish", st)}, 0)
    await parts.pause(0.6)
    log.clear()
    # Pulled out by hand: the sensor and the feeder both see it, once sent
    await c._on_status_update(
        {"print_task_config": {"filament_exist": [True, False, True,
                                                  True]}}, 0)
    await c._on_status_update(
        {"filament_feed left": feed("load_finish", "unload_finish")}, 0)
    await parts.pause(0.6)
    check("the sensor and the feeder: one notification",
          [e["title"] for e in log] == ["🧵 U1 filament unloaded"],
          [e["title"] for e in log])


async def test_low_at_job_start():
    print("Spool running low: again at the start of every print job")
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({"spoolman_url": "http://spoolman:7912",
                      "filament_low_percent": "10",
                      "filament_low_grams": "50"},
                     {"filament_short": [("ntfy", ntfy, False)],
                      "filament_low": [("ntfy", ntfy, False)]})

    def spool(sid, rem, name="PLA"):
        SPOOLS[sid] = {"id": sid, "remaining_weight": rem,
                       "initial_weight": 1000,
                       "filament": {"name": name, "vendor": {"name": "X"},
                                    "color_hex": "FF0000", "weight": 1000}}
    # Reported weeks ago; the spool hasn't been printed with since
    with open(c._low_path, "w") as f:
        json.dump({"low_sent": {"30": 123.0}}, f)
    c._low_sent = None
    META["filament_weight"] = [5.0, 200.0]
    STATE["print_task_config"] = {
        "extruder_map_table": [0, 1], "filament_spool_id": [30, 40],
        "extruders_used": [True, True],
        "auto_replenish_filament": False, "replenish_ignore_color": False,
        "filament_exist": [True, True], "filament_vendor": ["X"] * 2,
        "filament_type": ["PLA"] * 2, "filament_sub_type": [""] * 2,
        "filament_color_rgba": ["FF0000FF"] * 2}
    spool(30, 34.0)
    spool(40, 40.0)
    STATE["print_stats"] = ps("standby")
    await server.handlers["server:klippy_ready"]()
    STATE["print_stats"] = ps("printing")
    STATE["virtual_sdcard"] = {"file_position": 1000, "progress": 0}
    await server.handlers["job_state:state_changed"](
        JobEvent.STARTED, {}, STATE["print_stats"])
    await parts.pause(0.5)
    low = [e for e in log if "running low" in e["title"]]
    short = [e for e in log if "not enough" in e["title"]]
    check("a spool reported before is reported again at print job start",
          len(low) == 1 and "spool #30" in low[0]["body"]
          and "34 of 1000 g left" in low[0]["body"],
          [(e["title"], e["body"]) for e in log])
    check("...not one the same start already said isn't enough",
          len(short) == 1 and "spool #40" in short[0]["body"]
          and "spool #40" not in low[0]["body"],
          [(e["title"], e["body"]) for e in log])
    log.clear()
    track = {0: dict(sid=30, reported=0), 1: dict(sid=40, reported=2)}
    spool(30, 33.0)
    await c._poll_spools("Benchy.gcode", track)
    await parts.pause(0.3)
    check("...and not again during that print job",
          not [e for e in log if "running low" in e["title"]],
          [e["title"] for e in log])


async def test_dryer():
    print("Filament dryer (ff-vds): drying done, faults, connection, "
          "humidity")
    reset_world()
    from pushraker import dryers as dr
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({}, {rid: [("ntfy", ntfy, False)]
                          for rid in dr.DRYER_ROWS})
    await server.handlers["server:klippy_ready"]()
    check("no dryer: the Dryer rows aren't offered, nothing watched",
          set(dr.DRYER_ROWS) <= set(c.printer.rows_unavailable)
          and c._dryers == [], c.printer.rows_unavailable)

    def ch(drying=False, paused=False, rem=0, hum=30, temp=25,
           faults=(), codes=()):
        return {"state": "paused" if paused else "drying" if drying
                else "idle", "drying": drying, "paused": paused,
                "dehumidifying": False, "humidity": hum,
                "temperature": temp, "remaining_minutes": rem,
                "humidity_mode": False, "total_drying_minutes": 150,
                "faults": list(faults), "fault_codes": list(codes),
                "control_state": 3 if paused else 0, "raw": []}
    vds = {"connected": True, "comm_fault": False, "bootloader": False,
           "error": None, "chamber_a": ch(), "chamber_b": ch(
               faults=["fan"], codes=["E009"])}
    STATE["ff_vds"] = copy.deepcopy(vds)
    await server.handlers["server:klippy_ready"]()
    check("a VDS (ff_vds): the Dryer rows are offered, one dryer watched",
          not set(dr.DRYER_ROWS) & set(c.printer.rows_unavailable)
          and len(c._dryers) == 1, c.printer.rows_unavailable)

    async def upd(**kw):
        for k, v in kw.items():
            vds[k] = v
        await c._on_status_update({"ff_vds": copy.deepcopy(vds)}, 0)
        await asyncio.sleep(0.05)

    def sent(word):
        return [e for e in log if word in e["title"]]
    await upd(chamber_a=ch(drying=True, rem=5, temp=55, hum=24))
    await upd(chamber_a=ch(drying=True, rem=1, temp=55, hum=20))
    await upd(chamber_a=ch(temp=54, hum=20))
    await parts.pause(0.2)
    done = sent("done drying")
    check("a timed dry that ran out: Drying done, once, with the reading",
          len(done) == 1 and done[0]["title"] ==
          "💨 U1 VDS chamber A done drying"
          and done[0]["body"] == "Chamber A: 54 °C, 20 % humidity.",
          [(e["title"], e["body"]) for e in done])
    check("...a fault there at the first reading isn't news",
          not sent("fault"), [e["title"] for e in log])
    await upd(chamber_b=ch(drying=True, rem=120, temp=50, hum=30))
    await upd(chamber_b=ch(temp=48, hum=30))
    await upd(chamber_a=ch(drying=True, rem=60, temp=55, hum=25))
    await upd(chamber_a=ch(paused=True, rem=60, temp=50, hum=25))
    await upd(chamber_a=ch(drying=True, rem=59, temp=55, hum=25))
    await parts.pause(0.2)
    check("stopped with time left, or paused and resumed: not done",
          len(sent("done drying")) == 1,
          [e["title"] for e in sent("done drying")])
    await upd(chamber_a=ch(drying=True, rem=58, temp=92, hum=12,
                           faults=["over_temperature"], codes=["E004"]))
    await upd(chamber_a=ch(drying=True, rem=57, temp=93, hum=12,
                           faults=["over_temperature"], codes=["E004"]))
    await parts.pause(0.2)
    f = sent("fault")
    check("a new fault: Dryer faults, once, with the dryer's code",
          len(f) == 1 and f[0]["title"] == "⚠️ U1 VDS fault"
          and f[0]["body"] == "Chamber A: over temperature (E004).",
          [(e["title"], e["body"]) for e in f])
    await upd(chamber_a=ch(drying=True, rem=56, temp=60, hum=12))
    await upd(chamber_a=ch(drying=True, rem=55, temp=93, hum=12,
                           faults=["over_temperature"], codes=["E004"]))
    await parts.pause(0.2)
    check("...again after it cleared and came back", len(sent("fault")) == 2)
    # Humidity: limit 40 %, again only after 5 points below
    await upd(chamber_a=ch(temp=30, hum=20),
              chamber_b=ch(temp=24, hum=46))
    await upd(chamber_b=ch(temp=24, hum=48))
    await upd(chamber_b=ch(temp=24, hum=37))
    await upd(chamber_b=ch(temp=24, hum=42))
    await parts.pause(0.2)
    h = sent("humidity")
    check("humidity at or over the limit: once per rise",
          len(h) == 1 and h[0]["title"] == "💧 U1 VDS chamber B humidity 46 %"
          and h[0]["body"] == "At or over the 40 % limit, not drying.",
          [(e["title"], e["body"]) for e in h])
    await upd(chamber_b=ch(temp=24, hum=34))
    await upd(chamber_b=ch(drying=True, rem=200, temp=50, hum=60))
    await parts.pause(0.2)
    check("...not while drying", len(sent("humidity")) == 1)
    await upd(chamber_b=ch(temp=24, hum=41))
    await parts.pause(0.2)
    check("...again after it fell 5 points below", len(sent("humidity")) == 2)
    # The connection: after LOST_WAIT, and back
    real_wait = dr.LOST_WAIT
    dr.LOST_WAIT = 0.1
    try:
        await upd(connected=False)
        await upd(connected=True)
        await parts.pause(0.3)
        check("a short drop (back within the wait): nothing",
              not sent("responding"), [e["title"] for e in log])
        await upd(comm_fault=True)
        await parts.pause(0.3)
        lost = sent("not responding")
        check("no answer for the wait: Dryer not responding, with why",
              len(lost) == 1 and lost[0]["title"] == "🔌 U1 VDS not responding"
              and lost[0]["body"] ==
              "No answer for 0 s: it reports a communication fault.",
              [(e["title"], e["body"]) for e in lost])
        await upd(comm_fault=False)
        await parts.pause(0.2)
        back = sent("responding again")
        check("...and when it answers again",
              len(back) == 1 and back[0]["title"] ==
              "🔌 U1 VDS responding again"
              and back[0]["body"] == "The VDS answers again.",
              [(e["title"], e["body"]) for e in back])
    finally:
        dr.LOST_WAIT = real_wait
    STATE.pop("ff_vds", None)
    from pushraker import extensions
    a = extensions.REGISTRY.module("ff_vds").FFVDS()
    check("the adapter: ff-vds' fault names said in words, codes kept",
          a.chambers({"chamber_a": ch(faults=["humidity_sensor", "fan"],
                                      codes=["E002", "E005"])})["A"]
          ["faults"] == [("humidity sensor fault", "E002"),
                         ("fan fault", "E005")]
          and a.connected({}) is None and a.connected(
              {"connected": True, "bootloader": True}) is False)

    # The Qidi Box's dryer (Happy Hare): one chamber, done when it says so
    reset_world()
    STATE.update({
        "mmu": {"drying": [None], "drying_state": ["", "", "", ""],
                "gate": -1, "num_gates": 4},
        "mmu_machine": {"num_units": 1, "unit_0": {
            "name": "unit0", "display_name": "QIDI-0", "num_gates": 4,
            "first_gate": 0,
            "filament_heater": "heater_generic unit0_heater"}},
        "heater_generic unit0_heater": {"temperature": 25., "target": 0.},
        "aht10 unit0_Env": {"temperature": 25., "humidity": 35.}})
    log.clear()
    server, c = make({}, {rid: [("ntfy", ntfy, False)]
                          for rid in dr.DRYER_ROWS})
    await server.handlers["server:klippy_ready"]()
    check("Happy Hare's dryer: watched, its rows offered",
          len(c._dryers) == 1
          and not set(dr.DRYER_ROWS) & set(c.printer.rows_unavailable),
          (c._dryers, c.printer.rows_unavailable))

    async def box(**kw):
        for k, v in kw.items():
            c._status.setdefault(k, {}).update(v)
        await c._on_status_update(kw, 0.)
        await parts.pause(0.3)
    await box(mmu={"drying": [{"temp": 60., "time": 720.}],
                   "drying_state": ["active"] * 4},
              **{"heater_generic unit0_heater": {"temperature": 60.},
                 "aht10 unit0_Env": {"humidity": 20.}})
    await box(mmu={"drying": [None], "drying_state": ["complete"] * 4})
    done = [e for e in log if "done drying" in e["title"]]
    check("...done drying when Happy Hare says complete, no chamber said",
          len(done) == 1 and done[0]["title"] == "💨 U1 QIDI-0 done drying"
          and done[0]["body"] == "60 °C, 20 % humidity.",
          [(e["title"], e["body"]) for e in log])
    for t in list(c._tasks):
        t.cancel()
    reset_world()


async def test_driver_hot():
    print("Driver temperature: once per print job, again after a pause")
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({"driver_temp": "105"},
                     {"driver_hot": [("ntfy", ntfy, False)],
                      "paused": [("ntfy", ntfy, False)],
                      "resumed": [("ntfy", ntfy, False)]})
    # The drivers are found from Klipper's object list
    STATE["tmc2240 stepper_x"] = {"temperature": 40}
    STATE["tmc2240 stepper_y"] = {"temperature": 40}
    await start_job(server)
    check("the X and Y drivers are found from the object list",
          c.printer.drivers == {"tmc2240 stepper_x": "X",
                                "tmc2240 stepper_y": "Y"}
          and c.printer.name == "Snapmaker U1", c.printer.drivers)
    delta = pn.printers.Printer(
        ["tmc5160 stepper_a", "tmc5160 stepper_b", "tmc5160 stepper_c",
         "tmc2209 extruder", "tmc5160 stepper_z"])
    check("a delta's A, B and C drivers are found, not Z or others",
          delta.drivers == {"tmc5160 stepper_a": "A",
                            "tmc5160 stepper_b": "B",
                            "tmc5160 stepper_c": "C"}, delta.drivers)
    events = server.handlers["job_state:state_changed"]

    async def temps(x, y):
        await c._on_status_update(
            {"tmc2240 stepper_x": {"temperature": x},
             "tmc2240 stepper_y": {"temperature": y}}, 0)
    await temps(98, 101)
    await temps(104, 106)
    await temps(107, 108)
    await temps(104, 104)
    await temps(106, 103)
    await parts.pause(0.4)
    hot = [e for e in log if "driver" in e["title"]]
    check("one alert per print job, when either driver reaches the limit",
          len(hot) == 1 and "Y driver: 106 °C (alert at 105 °C)" in hot[0]["body"]
          and "X driver: 104 °C\n" in hot[0]["body"], [e["body"] for e in hot])
    STATE["print_stats"] = ps("paused")
    await events(JobEvent.PAUSED, {}, STATE["print_stats"])
    # (a pause that is told: one over within moments, with nothing saying
    # why, starts nothing afresh. test_send_path.py's timelapse)
    for _ in range(100):
        if c._pause_rec is None or c._pause_rec["told"] is not None:
            break
        await asyncio.sleep(0.05)
    STATE["print_stats"] = ps("printing")
    await events(JobEvent.RESUMED, {}, STATE["print_stats"])
    await parts.pause(0.1)
    await temps(109, 100)
    await parts.pause(0.4)
    hot = [e for e in log if "driver" in e["title"]]
    check("after a pause it can warn again", len(hot) == 2
          and "X driver: 109 °C (alert" in hot[1]["body"], len(hot))
    # Not printing (a calibration, a macro): watched all the same; again
    # only after cooling 10 °C below the limit
    STATE["print_stats"] = ps("standby")
    await events(JobEvent.COMPLETE, {}, STATE["print_stats"])
    c._job_active = False
    c._status["print_stats"].update(state="standby", filename="")
    c._driver_hot_sent = False
    log.clear()
    await temps(118, 100)
    await temps(116, 100)
    await temps(100, 100)
    await temps(110, 100)
    await parts.pause(0.4)
    hot = [e for e in log if "driver" in e["title"]]
    check("outside a print job too (no file name), once while hot",
          len(hot) == 1 and "X driver: 118 °C (alert" in hot[0]["body"]
          and "Benchy" not in hot[0]["body"], [e["body"] for e in hot])
    await temps(94, 90)
    await temps(107, 90)
    await parts.pause(0.4)
    hot = [e for e in log if "driver" in e["title"]]
    check("...and again after cooling 10 °C below the limit",
          len(hot) == 2, len(hot))


async def test_printer_on():
    print("Printer on (once per boot), Klipper restarted")
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    rows = {"printer_on": [("ntfy", ntfy, False)],
            "klipper_restart": [("ntfy", ntfy, False)]}
    try:
        set_boot(75.)
        server, c = make({}, rows)
        ready = server.handlers["server:klippy_ready"]
        await ready()
        await parts.pause(0.3)
        check("first Klipper ready after boot: Printer on, with the uptime",
              [(e["title"], e["body"]) for e in log]
              == [("🟢 U1 is on", "The printer booted 1 min 15 s ago.")],
              log)
        log.clear()
        await ready()
        await parts.pause(0.3)
        check("a later ready (Klipper restarted): Klipper restarted",
              [(e["title"], e["body"]) for e in log]
              == [("🔄 U1 firmware restarted", "Printer ready again.")],
              log)
        # Moonraker restarts soon after boot: the same boot, no second one
        log.clear()
        server2, c2 = make({}, rows)
        with open(c._low_path, "w") as f:
            json.dump({"boot": "boot-1"}, f)
        await server2.handlers["server:klippy_ready"]()
        await parts.pause(0.3)
        check("...not again when Moonraker restarts in the same boot",
              log == [], log)
        # A new boot: sent again, and the boot is remembered
        set_boot(40., "boot-2")
        server3, c3 = make({}, rows)
        await server3.handlers["server:klippy_ready"]()
        await parts.pause(0.3)
        saved = json.load(open(c3._low_path))
        check("...after the next boot it comes again (40 s)",
              [e["body"] for e in log] == ["The printer booted 40 s ago."]
              and saved.get("boot") == "boot-2", (log, saved))
        # Moonraker started long after boot (an update): nothing
        log.clear()
        set_boot(5000., "boot-3")
        server4, c4 = make({}, rows)
        await server4.handlers["server:klippy_ready"]()
        await parts.pause(0.3)
        check("...nothing when Moonraker starts long after boot", log == [],
              log)
        # Row off: the boot is still remembered (no late notice when it is
        # turned on)
        set_boot(30., "boot-4")
        server5, c5 = make({}, {})
        await server5.handlers["server:klippy_ready"]()
        await parts.pause(0.3)
        check("...row off: nothing sent, the boot remembered", log == []
              and json.load(open(c5._low_path)).get("boot") == "boot-4", log)
    finally:
        set_boot(100000.)


async def test_bed_cooled():
    print("Bed cooled: after a print ends, once the bed is below the limit")
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({"bed_cool_temp": "40"},
                     {"bed_cooled": [("ntfy", ntfy, False)]})
    poll = pn.BED_COOL_POLL
    pn.BED_COOL_POLL = 0.1
    events = server.handlers["job_state:state_changed"]
    try:
        STATE["heater_bed"] = {"temperature": 60.0, "target": 60.0}
        await start_job(server)
        STATE["print_stats"] = ps("complete")
        await events(JobEvent.COMPLETE, {}, STATE["print_stats"])
        STATE["heater_bed"] = {"temperature": 52.0, "target": 0.0}
        await parts.pause(0.3)
        check("not while the bed is over 40 °C", not log, log)
        # Cools after job.* stopped describing the print (5 min after it)
        keep = pn.JOB_KEEP
        pn.JOB_KEEP = 0.
        await c._on_status_update({"print_stats": {"state": "complete"}}, 0.)
        check("(job.* no longer has the print)",
              not c._job_on(False), c._job_on(False))
        STATE["heater_bed"] = {"temperature": 39.4, "target": 0.0}
        await parts.pause(0.4)
        pn.JOB_KEEP = keep
        check("sent once below 40 °C, with the file and how it ended "
              "(also after job.* has let go of the print)",
              len(log) == 1 and log[0]["title"].endswith(
                  "bed cooled to 40 °C")
              and log[0]["body"].startswith("Benchy\n")
              and "Bed 39 °C," in log[0]["body"]
              and "after the print finished" in log[0]["body"],
              [(e["title"], e["body"]) for e in log])
        log.clear()
        # Cancelled, then a new print job starts before it cools
        STATE["heater_bed"] = {"temperature": 60.0, "target": 60.0}
        await start_job(server)
        STATE["print_stats"] = ps("cancelled")
        await events(JobEvent.CANCELLED, {}, STATE["print_stats"])
        await parts.pause(0.2)
        await start_job(server)
        STATE["heater_bed"] = {"temperature": 30.0, "target": 0.0}
        await parts.pause(0.4)
        check("not when a new print job starts first", not log, log)
        # A bed already below the limit when the print ends: nothing
        STATE["print_stats"] = ps("cancelled")
        await events(JobEvent.CANCELLED, {}, STATE["print_stats"])
        await parts.pause(0.4)
        check("not when the bed was already below it", not log, log)
        # Failed
        STATE["heater_bed"] = {"temperature": 70.0, "target": 70.0}
        await start_job(server)
        STATE["print_stats"] = ps("error")
        await events(JobEvent.ERROR, {}, STATE["print_stats"])
        await parts.pause(0.2)
        STATE["heater_bed"] = {"temperature": 35.0, "target": 0.0}
        await parts.pause(0.4)
        check("after a failed print too",
              [e for e in log if "bed cooled" in e["title"]]
              and "after the print failed" in [
                  e for e in log if "bed cooled" in e["title"]][0]["body"],
              [(e["title"], e["body"]) for e in log])
        # Moonraker restarted after a print ended (an update): the watch is
        # resumed from Moonraker's job history, once
        await parts.pause(0.3)
        log.clear()
        STATE["print_stats"] = ps("complete")
        c._status["print_stats"] = dict(STATE["print_stats"])
        fname = STATE["print_stats"].get("filename") or ""
        ended = {"end_time": time.time() - 600, "filename": fname,
                 "status": "completed"}

        class Hist:
            cached_job_ids = ["000007"]

            async def get_job(self, job_id):
                return dict(ended) if job_id == "000007" else None
        server.extra_components = {"history": Hist()}
        STATE["heater_bed"] = {"temperature": 55.0, "target": 0.0}
        c._spawn(c._resume_bed_watch())
        await parts.pause(0.25)
        await c._resume_bed_watch()        # a second Klippy ready: no double
        check("after a restart: resumed, not sent while the bed is hot",
              c._bed_watching and not log, (c._bed_watching, log))
        STATE["heater_bed"] = {"temperature": 38.0, "target": 0.0}
        await parts.pause(0.4)
        cooled = [e for e in log if "bed cooled" in e["title"]]
        check("...sent once when cool, timed from the print's end",
              len(cooled) == 1
              and "10m after the print finished" in cooled[0]["body"],
              [(e["title"], e["body"]) for e in log])
        log.clear()
        STATE["heater_bed"] = {"temperature": 55.0, "target": 0.0}
        ended["end_time"] = time.time() - pn.BED_COOL_MAX - 60
        await c._resume_bed_watch()
        ended["end_time"] = time.time() - 60
        ended["filename"] = "another.gcode"
        await c._resume_bed_watch()
        STATE["print_stats"] = ps("printing")
        c._status["print_stats"] = dict(STATE["print_stats"])
        ended["filename"] = fname
        await c._resume_bed_watch()
        check("...not for an old end, another file, or while printing",
              not c._bed_watching and not log, (c._bed_watching, log))
        # Today's Moonraker (since 2024) keeps its job history in a table:
        # no list of ids, the ids are numbers
        STATE["print_stats"] = ps("complete")
        c._status["print_stats"] = dict(STATE["print_stats"])
        ended.update(end_time=time.time() - 600, filename=fname)
        asked = []

        class Cursor:
            async def fetchone(self):
                return (7,)

        class Table:
            async def execute(self, sql, params=()):
                asked.append((sql, tuple(params)))
                return Cursor()

        class HistNow:
            history_table = Table()

            async def get_job(self, job_id):
                if isinstance(job_id, str):
                    job_id = int(job_id, 16)
                return dict(ended) if job_id == 7 else None
        server.extra_components = {"history": HistNow()}
        STATE["heater_bed"] = {"temperature": 55.0, "target": 0.0}
        c._spawn(c._resume_bed_watch())
        await parts.pause(0.25)
        check("after a restart, today's Moonraker: resumed too",
              c._bed_watching and not log, (c._bed_watching, log, asked))
        STATE["heater_bed"] = {"temperature": 38.0, "target": 0.0}
        await parts.pause(0.4)
        cooled = [e for e in log if "bed cooled" in e["title"]]
        check("...and sent once when cool",
              len(cooled) == 1
              and "10m after the print finished" in cooled[0]["body"],
              [(e["title"], e["body"]) for e in log])
        log.clear()
        server.extra_components = {}
    finally:
        pn.BED_COOL_POLL = poll


async def test_pushraker_values():
    """pushraker.*: settings and what each notification sent; job.state,
    job.pause; Print complete says Bed cooled will follow."""
    print("pushraker.* values")
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({}, {"complete": [("ntfy", ntfy, False)],
                          "bed_cooled": [("ntfy", ntfy, False)],
                          "paused": [("ntfy", ntfy, False)]})
    s = pn.cfgmod.defaults("U1")
    s.update(enabled=True, destinations=push_dest(
        server="https://ntfy.sh", topic="u1_test_topic"))
    s["rows"]["bed_cooled"].update(enabled=True, email=False)
    s["custom"] = pn.cfgmod.clean_custom([
        {"name": "benchy", "when": "1 == 1", "title": "b", "contents": ""}])
    c.settings = s

    async def r(text):
        ctx = await c._template_context([text])
        return pn.jj.render(text, ctx)
    check("before anything is sent",
          await r("{{ pushraker.complete.fired }} {{ pushraker.complete.count }}"
                  " {{ pushraker.complete.push }} {{ pushraker.complete.email }}"
                  " {{ pushraker.push.service }} {{ pushraker.enabled }}")
          == "no 0 yes yes ntfy yes")
    await start_job(server)
    STATE["print_stats"] = ps("complete")
    # (still hot: a bed below its temperature already gets no Bed cooled,
    # and none is announced, tests/test_restarts.py)
    STATE["heater_bed"] = {"temperature": 60.0, "target": 0.0}
    events = server.handlers["job_state:state_changed"]
    await events(JobEvent.COMPLETE, {}, STATE["print_stats"])
    await parts.pause(0.4)
    done = [e for e in log if "complete" in e["title"].lower()]
    check("Print complete says Bed cooled follows, by push",
          done and done[0]["body"].endswith(
              "\n\nNotification will be sent via push when bed has cooled"),
          [e["body"] for e in done])
    out = await r("{{ pushraker.complete.fired }}|{{ pushraker.complete.count }}"
                  "|{{ pushraker.complete.fired.ago < 5 }}"
                  "|{{ pushraker.complete.fired.time.date }}"
                  "|{{ pushraker.complete.failed }}"
                  "|{{ pushraker.complete.failed.count }}"
                  "|{{ pushraker.last }}|{{ pushraker.failed.count }}")
    check("after Print complete: fired, when, count, not failed; the last",
          out.startswith("yes|1|yes|20") and out.endswith("|no|0|complete|0"),
          out)
    check("a custom one by its name, its When",
          await r("{{ pushraker.benchy.when }}|{{ pushraker.benchy.fired }}"
                  "|{{ pushraker.benchy.evaluate }}")
          == "1 == 1|no|poll")
    c._custom_state["benchy"] = True
    check("...and its state", await r("{{ pushraker.benchy.when.state }}")
          == "yes")
    await c._on_status_update({"print_stats": {"state": "complete"}}, 0)
    js = await r("{{ job.state }}")
    check("job.state: Klipper's", js == "complete", js)
    c._pause_now = {"planned": True, "number": 1, "layer": 12}
    check("job.pause", await r("{{ job.pause.planned }} {{ job.pause.layer }}")
          == "yes 12")
    c._pause_now = None
    check("job.pause: nothing when not paused",
          await r("{{ job.pause.planned|default('none') }}") == "none")
    try:
        pn.cfgmod.clean_custom([{"name": "bed_cooled"}], strict=True)
        check("a custom name pushraker uses is refused", False)
    except pn.cfgmod.ConfigError as e:
        check("a custom name pushraker uses is refused", "taken" in str(e))
    s["rows"]["bed_cooled"].update(enabled=False, email=False)
    check("Bed cooled off: no line", c._bed_cooled_via() == "")
    c._mark_sent("progress_25", time.time(), False)
    c._mark_sent("custom_benchy", time.time(), True)
    check("progress_25 counts as Progress; a failed one; the last by name",
          await r("{{ pushraker.progress.count }} {{ pushraker.progress.failed }}"
                  " {{ pushraker.failed.count }} {{ pushraker.last }}"
                  " {{ pushraker.benchy.fired }}") == "1 yes 1 benchy yes")


async def test_print_by_object():
    print("Print by object: layer and object notifications")
    reset_world()
    objects = [f"Assembly_id_{i}_copy_0" for i in range(3)]
    STATE["exclude_object"] = {"objects": [{"name": o} for o in objects],
                               "current_object": None,
                               "excluded_objects": []}
    # Layers run on across the objects, as Orca writes them: 81 each
    tail = "; CONFIG_BLOCK_START\n; print_sequence = by object\n; x = 1\n"
    with open(os.path.join(GCODES, "Assembly.gcode"), "w") as f:
        f.write("; gcode\nG28\n" * 2000 + tail)
    with open(os.path.join(GCODES, "Benchy.gcode"), "w") as f:
        f.write("; gcode\n" + tail.replace("by object", "by layer"))

    async def run(filename, mode, sends):
        log = []
        ntfy = FakeService(log, "ntfy")
        server, c = make({"first_layer_objects": mode},
                         {"first_layer": [("ntfy", ntfy, False)],
                          "layer_started": [("ntfy", ntfy, False)],
                          "complete": [("ntfy", ntfy, False)]})
        await start_job(server, filename)
        for layer in range(1, 244):
            # The layer line comes just before the object marker, and the
            # two may arrive in one update or separately
            obj = objects[(layer - 1) // 81]
            STATE["print_stats"]["info"] = {"current_layer": layer}
            await c._on_status_update(
                {"virtual_sdcard": {"file_position": 1000 + 41 * layer}}, 0)
            if layer % 2:
                await c._on_status_update(
                    {"print_stats": {"info": {"current_layer": layer}}}, 0)
                await c._on_status_update(
                    {"exclude_object": {"current_object": obj}}, 0)
            else:
                await c._on_status_update(
                    {"print_stats": {"info": {"current_layer": layer}},
                     "exclude_object": {"current_object": obj}}, 0)
            await c._on_status_update(
                {"exclude_object": {"current_object": None}}, 0)
        await came(lambda: len(log) >= sends)
        await parts.pause(0.3)       # (and nothing more)
        return c, [(e["title"].split(" ", 2)[2], e["body"]) for e in log]

    c, sent = await run("Assembly.gcode", "each", 6)
    check("by-object print job is recognised", c._by_object)
    check("first layer started: once, when layer 1 begins",
          [t for t, _ in sent if t == "first layer started"]
          == ["first layer started"] and sent[0][0] == "first layer started")
    layers = [b for t, b in sent if t.startswith("2nd layer")]
    check("layer complete once per object, from the object's own layers",
          len(layers) == 3 and "Object 2 of 3: Assembly #2" in layers[1],
          layers)
    done = [b for t, b in sent if t == "object complete"]
    check("object complete for each finished object, not the last",
          len(done) == 2 and "Object 1 of 3: Assembly #1" in done[0]
          and "Object 2 of 3" in done[1], done)
    check("object complete says how long is left",
          done and "left" in done[0], done[:1])
    c, sent = await run("Assembly.gcode", "once", 4)
    check("or once per print job",
          [t for t, _ in sent if t.startswith("2nd")] == ["2nd layer complete"]
          and len([t for t, _ in sent if t == "object complete"]) == 2)
    c, sent = await run("Benchy.gcode", "each", 2)
    check("a by-layer print job ignores the object markers",
          not c._by_object and [t for t, _ in sent]
          == ["first layer started", "2nd layer complete"], sent)
    # The printer couldn't be reached while an object's first layers
    # went by: over, as in a by-layer print (_mark_past)
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({"first_layer_objects": "each"},
                     {"first_layer": [("ntfy", ntfy, False)]})
    await start_job(server, "Assembly.gcode")
    STATE["print_stats"]["info"] = {"current_layer": 1}
    await c._on_status_update(
        {"print_stats": {"info": {"current_layer": 1}},
         "exclude_object": {"current_object": objects[0]}}, 0)
    STATE["print_stats"]["info"] = {"current_layer": 50}
    c._status["print_stats"]["info"] = {"current_layer": 50}
    c._mark_past()
    await c._on_status_update(
        {"virtual_sdcard": {"file_position": 3000}}, 0)
    await parts.pause(0.3)
    check("an object's first layers passed while the printer couldn't "
          "be reached aren't told late", log == [],
          [e["title"] for e in log])
    STATE["print_stats"]["info"] = {"current_layer": 85}
    await c._on_status_update(
        {"print_stats": {"info": {"current_layer": 82}},
         "exclude_object": {"current_object": objects[1]}}, 0)
    await c._on_status_update(
        {"print_stats": {"info": {"current_layer": 85}}}, 0)
    await came(lambda: len(log) >= 1)
    check("the next object's are", len(log) == 1
          and "Object 2 of 3" in log[0]["body"], log)


async def test_no_secrets_in_logs():
    print("No tokens in the log")
    import logging
    from pushraker import web
    import pushraker.discord as dc
    token = "SECRET_webhook_token_0123456789abcdef"

    class Capture(logging.Handler):
        lines = []

        def emit(self, record):
            Capture.lines.append(record.getMessage())
    h = Capture()
    logging.getLogger("pushraker.send").addHandler(h)
    real_post, real_get = web.post, web.get

    def boom(url, **_kw):
        raise web.ConnectionError(
            f"HTTPSConnectionPool(host='discord.com'): Max retries exceeded "
            f"with url: {url}")
    web.post = web.get = boom
    try:
        dc.send_webhook("text", "title", "info", None,
                        {"host": "1234567890", "fullpath": "/" + token,
                         "qsd": {}})
        dc.send_dm("text", "title", "info", None,
                   {"user": token, "host": "555", "qsd": {}})
        _, why = dc.bot_info(token)
    finally:
        web.post, web.get = real_post, real_get
        logging.getLogger("pushraker.send").removeHandler(h)
    logged = "\n".join(Capture.lines) + "\n" + why
    check("a failed Discord request is logged", "could not connect" in logged,
          logged)
    check("without the webhook or bot token", token not in logged, logged)


async def test_config_lines():
    print("Config lines the component reads")
    reset_world()
    c = pn.PushNotifications(Config(Server(), dict(
        name="U1", complete="snapshot, ntfys://ntfy.example.com/u1",
        complete_email="snapshot, mailtos://u:p@smtp.example.com:587?"
                       "from=a@example.com&to=b@example.com",
        complete_webhook="snapshot, jsons://hooks.example.com/x?:event=complete")))
    channels = [d.channel for d in c.rows["complete"][1]]
    check("push, email and webhook for one notification",
          channels == ["ntfy", "email", "webhook"], channels)
    SECRETS.update(push_token="tk_real", webhook="jsons://u:p@h.example.com/x")
    c = pn.PushNotifications(Config(Server(), dict(
        name="U1",
        complete="snapshot, ntfys://ntfy.example.com/u1?priority=default"
                 "&token={secrets.notifications.push_token}",
        complete_webhook="snapshot, {secrets.notifications.webhook}"
                         "?:event=complete")))
    urls = [list(d.ap)[0].url
            for d in c.rows["complete"][1]]
    check("secrets templates are rendered from Moonraker's secrets file",
          "tk_real" in urls[0] and "h.example.com" in urls[1], urls)
    SECRETS.clear()


async def test_preprint():
    print("Pre-print calibrations: listed at the start, then complete")
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({}, {"started": [("ntfy", ntfy, False)],
                          "preprint_done": [("ntfy", ntfy, False)]})
    STATE["print_task_config"] = dict(
        auto_bed_leveling=True, flow_calibrate=True, shaper_calibrate=False,
        flow_calib_extruders=[True] * 4,
        extruders_used=[False, False, False, True])

    async def msm(action):
        await c._on_status_update(
            {"machine_state_manager": {"main_state": 1,
                                       "action_code": action}}, 0)
    await start_job(server)
    await came(lambda: log)
    check("Print started lists the chosen calibrations",
          len(log) == 1 and "Pre-print calibrations selected: Bed levelling, "
          "Extrusion flow calibration (pressure advance)." in log[0]["body"],
          [e["body"] for e in log])
    log.clear()
    for a in (136, 0, 2, 0, 257, 258, 256, 0):   # as logged on a U1
        await msm(a)
    await parts.pause(0.3)
    check("not complete while a chosen one (T4's flow) is still to run",
          log == [], [e["title"] for e in log])
    await msm(323)
    await msm(0)
    await came(lambda: log)
    check("complete once the last one is back to idle",
          [e["title"] for e in log] ==
          ["📐 U1 pre-print calibrations complete"]
          and "Bed levelling, Extrusion flow calibration (pressure advance) done"
          in log[0]["body"], [(e["title"], e["body"]) for e in log])
    log.clear()
    await c._on_status_update({"print_stats": {"info": {"current_layer": 1}}}, 0)
    await parts.pause(0.2)
    check("sent once", log == [], [e["title"] for e in log])
    # A chosen flow calibration that doesn't run (that toolhead already
    # calibrated): layer 1 ends the wait
    STATE["print_task_config"].update(auto_bed_leveling=False)
    STATE["print_stats"] = ps("complete")
    await server.handlers["job_state:state_changed"](
        JobEvent.COMPLETE, {}, STATE["print_stats"])
    await parts.pause(0.2)
    log.clear()
    await start_job(server)
    await parts.pause(0.2)
    log.clear()
    STATE["print_stats"]["info"] = {"current_layer": 1}
    await c._on_status_update({"print_stats": {"info": {"current_layer": 1}}}, 0)
    await parts.pause(0.3)
    check("a skipped one: complete when layer 1 begins",
          [e["title"] for e in log] == ["📐 U1 pre-print calibrations complete"],
          [e["title"] for e in log])
    log.clear()
    # None chosen: no line, no notification
    STATE["print_task_config"].update(flow_calibrate=False)
    STATE["print_stats"] = ps("complete")
    await server.handlers["job_state:state_changed"](
        JobEvent.COMPLETE, {}, STATE["print_stats"])
    await parts.pause(0.2)
    log.clear()
    await start_job(server)
    await parts.pause(0.3)
    await c._on_status_update({"print_stats": {"info": {"current_layer": 1}}}, 0)
    await parts.pause(0.2)
    check("none chosen: no line and no notification",
          len(log) == 1 and "Pre-print" not in log[0]["body"],
          [(e["title"], e["body"]) for e in log])


async def test_preprint_generic():
    print("Pre-print calibrations on a plain Klipper printer (stock "
          "messages), the U1's own detection untouched")
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({}, {"started": [("ntfy", ntfy, False)],
                          "preprint_done": [("ntfy", ntfy, False)]})
    # A plain Klipper printer (no U1 objects) with a mesh and Z tilt
    STATE.pop("print_task_config", None)
    STATE["bed_mesh"] = {"profile_name": "default"}
    STATE["z_tilt"] = {"applied": False}
    await server.handlers["server:klippy_ready"]()
    check("a printer with bed_mesh/z_tilt gets the generic watch, and the "
          "row", c.printer.name == "generic" and c.printer.generic_preprint
          and "preprint_done" not in c.printer.rows_unavailable,
          (c.printer.name, getattr(c.printer, "generic_preprint", None)))
    env = await c._env()
    check("...and the settings offer the row (Env.preprint), so a saved "
          "\"on\" is sent (missed on the Hi with .3f-.3l)",
          env.preprint and "preprint_done" in pn.cfgmod.available_rows(
              env), env.preprint)
    title, contents = pn.dflt.default("preprint_done")
    out = await c._ep_preview(WebRequest("POST", {
        "key": "preprint_done", "title": title, "contents": contents}))
    check("...and its preview (and Test) names a calibration",
          "Bed mesh done." in out["text"] and "n/a" not in out["text"], out)
    check("...the U1 doesn't (its own detection stays)",
          not _ext("snapmaker_u1").SnapmakerU1(["bed_mesh", "z_tilt"])
          .generic_preprint)
    await start_job(server)
    await parts.pause(0.3)
    check("started lists nothing: what runs isn't known in advance",
          len(log) == 1 and "Pre-print" not in log[0]["body"],
          [e["body"] for e in log])
    log.clear()
    await c._on_status_update({"bed_mesh": {"profile_name": ""}}, 0)
    c._on_gcode_response("// probe at 10.000,10.000 is z=0.12")
    c._on_gcode_response("// Mesh Bed Leveling Complete")
    c._on_gcode_response("// probe at 10.000,10.000 is z=0.12")
    c._on_gcode_response("// Making the following Z adjustments:")
    c._on_gcode_response("// Retries: 1/5 Probed points range: 0.0010 "
                         "tolerance: 0.0075")
    await parts.pause(0.2)
    check("nothing before the first layer", log == [],
          [e["title"] for e in log])
    STATE["print_stats"]["info"] = {"current_layer": 1}
    await c._on_status_update(
        {"print_stats": {"info": {"current_layer": 1}}}, 0)
    await parts.pause(0.3)
    titles = [e["title"] for e in log]
    body = log[0]["body"] if log else ""
    check("at the first layer: complete, with what ran and how long",
          "📐 U1 pre-print calibrations complete" in titles
          and "Bed mesh (0 s), Z tilt (0 s) done. Starting the print job."
          in body, (titles, body))
    log.clear()
    await c._on_status_update(
        {"print_stats": {"info": {"current_layer": 2}}}, 0)
    await parts.pause(0.2)
    check("sent once", "📐 U1 pre-print calibrations complete"
          not in [e["title"] for e in log], [e["title"] for e in log])
    # Nothing ran: no notification
    STATE["print_stats"] = ps("complete")
    await server.handlers["job_state:state_changed"](
        JobEvent.COMPLETE, {}, STATE["print_stats"])
    await parts.pause(0.2)
    await start_job(server)
    await parts.pause(0.3)
    log.clear()
    STATE["print_stats"]["info"] = {"current_layer": 1}
    await c._on_status_update(
        {"print_stats": {"info": {"current_layer": 1}}}, 0)
    await parts.pause(0.3)
    check("nothing ran: no notification",
          "📐 U1 pre-print calibrations complete"
          not in [e["title"] for e in log], [e["title"] for e in log])


async def server_ready(c):
    await c.server.handlers["server:klippy_ready"]()


async def test_preprint_ahead():
    print("Print started lists the calibrations the start macro runs")
    with open(os.path.join(HERE, "fixtures", "start-macros.json"),
              encoding="utf-8") as f:
        real = {k: v["config"] for k, v in json.load(f).items()}
    path = os.path.join(GCODES, "Ahead.gcode")

    async def prints(name, line, objs, late=False):
        """(the component, what it sent) with a print of this begun"""
        reset_world()
        log = []
        server, c = make({}, {r: [("ntfy", FakeService(log, "ntfy"), False)]
                              for r in ("started", "preprint_done")})
        STATE.pop("print_task_config", None)
        STATE.update(objs)
        STATE["configfile"] = {"config": dict(
            {k: {} for k in objs if " " not in k}, **real[name])}
        for k in real[name]:
            if k.startswith("gcode_macro "):
                STATE.setdefault(k, {})
        if os.path.exists(path + ".part"):
            os.unlink(path + ".part")
        with open(path, "w", encoding="utf-8") as f:
            f.write(f"; HEADER\nM73 P0 R9\n{line}\n;LAYER_CHANGE\nG1 X1\n")
        await server.handlers["server:klippy_ready"]()
        await came(lambda: c._start_macros is not None, 5)
        STATE["print_stats"] = ps("printing", "Ahead.gcode")
        STATE["virtual_sdcard"] = {"file_position": 1000, "progress": 0}
        if late:                # (standalone: the file is still on its way)
            os.rename(path, path + ".part")
        await server.handlers["job_state:state_changed"](
            JobEvent.STARTED, {}, STATE["print_stats"])
        await came(lambda: log, 5)
        return c, log

    orca = "START_PRINT EXTRUDER_TEMP=220 BED_TEMP=60"
    mesh = {"bed_mesh": {"profile_name": "default"}}
    for name, prepare, listed in (
            ("creality-hi", 0, True), ("creality-hi", 1, False),
            ("creality-hi", None, False), ("creality-k2-plus", 0, False),
            ("creality-k1-max", 0, False)):
        c, log = await prints(name, orca, dict(mesh, box={}, **{
            "gcode_macro START_PRINT": {} if prepare is None
            else {"prepare": prepare}}))
        text = log[0]["body"] if log else ""
        check(f"{name}, prepare {prepare}: "
              f"{'the bed mesh' if listed else 'nothing'}",
              c.printer.key == "creality" and len(log) == 1
              and ("Pre-print calibrations selected: Bed mesh." in text)
              == listed and ("calibrations" in text) == listed,
              (c.printer.key, text))
        if not listed:
            continue
        # START_PRINT sets it back while it runs; what ran is still timed.
        # (Its Z motors lined up, by homing: no calibration)
        c._on_gcode_response("// ZDOWN end")
        c._on_gcode_response("// Making the following Z adjustments:\n"
                             "// stepper_z = 0.000000")
        await c._on_status_update({"bed_mesh": {"profile_name": ""}}, 0)
        c._on_gcode_response("// Mesh Bed Leveling Complete")
        STATE["print_stats"]["info"] = {"current_layer": 1}
        await c._on_status_update(
            {"print_stats": {"info": {"current_layer": 1}}}, 0)
        await came(lambda: len(log) > 1, 5)
        check("...and at the first layer what ran, with its time",
              [e for e in log[1:] if "\nBed mesh (0 s) done." in e["body"]],
              [e["body"] for e in log[1:]])
        # The same without a mesh: nothing to tell
        c, log = await prints(name, "G28", dict(mesh, box={}, z_tilt={
            "applied": False}))
        c._on_gcode_response("// Making the following Z adjustments:\n"
                             "// stepper_z = 0.000000")
        STATE["print_stats"]["info"] = {"current_layer": 1}
        await c._on_status_update(
            {"print_stats": {"info": {"current_layer": 1}}}, 0)
        await parts.pause(.3)
        check("...the Z alignment of its homing alone: no notification",
              len(log) == 1 and c._pp_sent, [e["title"] for e in log])

    # A Qidi's own bed levelling switch, asked for as the print starts; and
    # a printer without a harness
    for k, want in ((1, "Z tilt, Bed mesh."), (0, "Z tilt.")):
        c, log = await prints(
            "qidi-plus4", "PRINT_START BED=60 HOTEND=220",
            dict(mesh, z_tilt={"applied": True},
                 **{"gcode_macro G29": {"k": k}}))
        check(f"a Qidi Plus 4, bed levelling {k}: {want}",
              log and f"calibrations selected: {want}\n" in
              log[0]["body"] + "\n", [e["body"] for e in log])
    check("...the meshes themselves aren't kept",
          "profiles" not in c._status["bed_mesh"], c._status["bed_mesh"])
    # Klipper restarted during the print: read once it is over
    await server_ready(c)
    check("the macros aren't read under a print", c._start_macros is None)
    STATE["print_stats"] = ps("complete", "Ahead.gcode")
    await c._on_job_event(JobEvent.COMPLETE, ps("printing"),
                          STATE["print_stats"])
    await came(lambda: c._start_macros is not None, 5)
    check("...but after it", c._start_macros is not None)

    c, log = await prints("sovol-sv08-max", "START_PRINT", dict(
        mesh, quad_gantry_level={"applied": False}), late=True)
    was = list(c._pp_names)
    os.rename(path + ".part", path)
    await c._file_arrived("Ahead.gcode")
    check("a file that came after the print began: known from then on",
          was == [] and c._pp_names == ["Gantry level", "Bed mesh"],
          (was, c._pp_names))

    # A slow printer: Print started doesn't wait for the macros to be read
    limit, pn.START_READ_WAIT = pn.START_READ_WAIT, .05
    real_read = pn.PushNotifications._start_read

    async def slow(self, *a):
        await parts.pause(.6)
        return await real_read(self, *a)
    pn.PushNotifications._start_read = slow
    try:
        began = time.monotonic()
        c, log = await prints("sovol-sv08-max", "START_PRINT", dict(
            mesh, quad_gantry_level={"applied": False}))
        took = time.monotonic() - began
        text = log[0]["body"] if log else ""
        await came(lambda: c._pp_names, 5)
        check("macros that take long: Print started goes out without them",
              took < .6 and text and "calibrations" not in text
              and c._pp_names == ["Gantry level", "Bed mesh"],
              (took, text, c._pp_names))
    finally:
        pn.START_READ_WAIT = limit
        pn.PushNotifications._start_read = real_read

    # From Creality's app: its program prepares before the print starts, and
    # "prepare" is back at 0 when it does (a Hi's console, 26 Dec 2026)
    reset_world()
    STATE["box"] = {}
    server, c = make({}, {})
    await server.handlers["server:klippy_ready"]()
    said = c.printer.error_words
    check("Creality's errors in words, others as they are",
          said('{"code":"key22", "msg":"No trigger on y after full movement",'
               ' "values": ["y"]}')
          == "No trigger on y after full movement (key22)"
          and said('{"code":"key61, "msg":"Unknown command:RESPOND", '
                   '"values": ["RESPOND"]}') == "Unknown command:RESPOND (key61)"
          and said("Must home axis first") == "Must home axis first")
    down = ('{"code":"key1", "msg":"MCU mcu shutdown: Timer too close\\n'
            'Once the underlying issue is corrected"}')
    check("...a shutdown's, and a line that was cut",
          said(down).split("\n")[0]
          == "MCU mcu shutdown: Timer too close (key1)"
          and said('{"code":"key112", "msg":"Move exceeds maximum extrusion')
          == "Move exceeds maximum extrusion (key112)", said(down))
    for line in ("// print prepared 111", "// print prepared"):
        c.printer.preprint_console(line)
    c.printer._prep_at -= 600.
    check("a print prepared long ago isn't the one that starts now",
          c.printer.preprint_before() is None)
    log = []
    c.rows = dict(c.rows)
    server2, c2 = make({}, {"shutdown": [("ntfy", FakeService(log, "ntfy"),
                                          False)]})
    STATE["webhooks"] = {"state": "ready", "state_message": ""}
    await server2.handlers["server:klippy_ready"]()
    STATE["webhooks"] = {"state": "shutdown", "state_message": down}
    await c2._handle_shutdown()
    check("Klipper shutdown says it in words",
          log and "Timer too close (key1)" in log[0]["body"]
          and "{" not in log[0]["body"], log)
    STATE.pop("webhooks", None)
    called = []

    class Calls:
        async def call(self, method, params=None):
            called.append(method)
            return {"status": {}}
    from pushraker import macros as mac
    mac.UP_AGAIN = (.01, .01, 40)
    await mac.restart(Calls(), c.printer)
    await mac.restart(Calls(), pn.printers.Printer([]))
    await mac.restart(Calls())
    check("Klipper is restarted so that the Hi can still home",
          [x for x in called if x != "printer.info"] == [
              "printer.firmware_restart", "printer.restart",
                     "printer.restart"], called)
    for said, times in (("Can not update MCU rpi config as it is shutdown", 2),
                        ("Option 'x' in section 'y' must be specified", 1),
                        ("Printer is ready", 1)):
        class Down:
            calls: list = []

            async def call(self, method, params=None):
                self.calls.append(method)
                return {"state": "ready" if said.endswith("ready")
                        else "error", "state_message": said}
        Down.calls = []
        await mac.restart(Down(), c.printer)
        await parts.pause(.15)
        check(f"...once more when a board wasn't back: {said}",
              Down.calls.count("printer.firmware_restart") == times,
              Down.calls)
    mesh = "// [G29_TIME]Execution time: 44.127 seconds, Time spent at " \
        "each point: 0.5"
    for calibrate in (True, False):
        reset_world()
        log = []
        server, c = make({}, {r: [("ntfy", FakeService(log, "ntfy"), False)]
                              for r in ("started", "preprint_done")})
        STATE.pop("print_task_config", None)
        STATE["box"] = {}
        STATE["bed_mesh"] = {"profile_name": "default"}
        STATE["gcode_macro START_PRINT"] = {"prepare": 0}
        await server.handlers["server:klippy_ready"]()
        # (one done by hand earlier isn't this print's)
        for line in [mesh, "// print prepared 111"] + \
                (["// print prepared 111", mesh] if calibrate else []) + \
                ["// print prepared", "// print prepared 222"]:
            c._on_gcode_response(line)
        STATE["print_stats"] = ps("printing", "Benchy.gcode")
        STATE["virtual_sdcard"] = {"file_position": 1000, "progress": 0}
        await server.handlers["job_state:state_changed"](
            JobEvent.STARTED, {}, STATE["print_stats"])
        await came(lambda: log, 5)
        text = log[0]["body"] if log else ""
        check(f"prepared by Creality's program, calibration {calibrate}",
              len(log) == 1 and
              ("Pre-print calibrations selected: Bed mesh." in text)
              == calibrate, text)
        STATE["print_stats"]["info"] = {"current_layer": 1}
        await c._on_status_update(
            {"print_stats": {"info": {"current_layer": 1}}}, 0)
        await came(lambda: len(log) > 1, 5 if calibrate else 1)
        check("...and at the first layer",
              ("Bed mesh (44 s) done." in log[1]["body"] if len(log) > 1
               else False) == calibrate, [e["body"] for e in log[1:]])
        check("...the ETA allows for the minute left, not the 8 before",
              c._prep_allowance() == 60., c._prep_allowance())
        check("...told once: the next print is asked afresh",
              c.printer.preprint_before() is None)


async def test_old_names():
    """0.1's names keep working: the remote method, the low-spool memory."""
    data = os.path.join(WORK, "data")
    server, c = make({}, {})
    check("remote method answered under both names",
          "pushraker" in server.remote and "push_notification" in server.remote,
          sorted(server.remote))
    old = os.path.join(data, ".push_notifications.json")
    with open(old, "w") as f:
        json.dump({"low_sent": {"7": 123.0}}, f)
    c._low_sent = None
    got = c._low_load()
    check("0.1's low-spool memory is moved to .pushraker.json",
          got == {"7": 123.0} and not os.path.exists(old)
          and os.path.exists(os.path.join(data, ".pushraker.json")), got)


async def test_two_fixes():
    # A shutdown while idle: print_stats still holds the last file's name,
    # but no print job was interrupted, so it isn't named
    reset_world()
    log = []
    server, c = make({}, {"shutdown": [("ntfy", FakeService(log, "ntfy"),
                                        False)]})
    STATE["print_stats"] = ps("complete", filename="Old_job.gcode")
    STATE["webhooks"] = {"state": "shutdown",
                         "state_message": "MCU 'mcu' shutdown: Timer too close"}
    await c._handle_shutdown()
    body = log[0]["body"] if log else ""
    check("shutdown while idle doesn't name the last print job's file",
          log and "Old_job" not in body and "Timer too close" in body, log)
    log.clear()
    STATE["print_stats"] = ps("printing", filename="Live_job.gcode")
    c._last_fault_send = 0.
    await c._handle_shutdown()
    body = log[0]["body"] if log else ""
    check("...and does while printing", "Live_job" in body, body)
    STATE.pop("webhooks", None)
    # Spool running low with a multiACE slot as the backup: named as the
    # slot (Quad Replenish), as Not enough filament does
    it = dict(ch=0, name="X PLA", sid=10, rem=40., full=1000., need=0.,
              refill_on=False, exact=True, blockers=[],
              backups=[dict(ace=(0, 1), ch=0, name="X PLA")])
    # job.* values: kept 5 minutes after the print job ends, then n/a
    STATE["print_stats"] = ps("complete", filename="Done_job.gcode")
    c._job_active, c._job_filename = False, "Done_job.gcode"
    c._job_ended = time.monotonic() - 60
    kept = await c._render_template("{{ job.file }}")
    c._job_ended = time.monotonic() - 400
    gone = await c._render_template("{{ job.file }}")
    check("job values stay 5 minutes after the print job ends",
          kept == "Done_job" and gone == "n/a", (kept, gone))
    check("one duration style: hours, no days, seconds dropped",
          pn.format_duration(27 * 3600 + 12 * 60 + 50) == "27h 12m"
          and pn.tp.fmt_value(pn.tp.Duration(27 * 3600 + 12 * 60 + 50), "")
          == "27h 12m"
          and pn.tp.fmt_value(pn.tp.Duration(27 * 3600 + 12 * 60 + 50),
                              'D"d" H"h" MM"m"') == "1d 3h 12m", "")
    text = c._low_text(it, None)
    check("spool running low: a multiACE backup is its ACE slot",
          "Quad Replenish is on: ACE 1 slot 2 (X PLA) is an exact match."
          in text and "Toolhead 1 (X PLA)" not in text.split("\n", 1)[1],
          text)


async def test_more_notifications():
    """Print complete (from the print hook), a warning, power loss: sent
    the way the printer sends them, so each default template is checked
    against them too."""
    print("Complete, warning, power loss")
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({}, {r: [("ntfy", ntfy, False)] for r in (
        "complete", "warning", "power_loss", "error")})
    await start_job(server)
    STATE["print_stats"] = ps("printing", print_duration=5400)
    await server.remote["pushraker"](event="complete")
    await parts.pause(0.3)
    check("complete from the print hook", log and log[-1]["title"]
          == "✅ U1 print complete" and "Print time: 1h 30m" in log[-1]["body"],
          log and log[-1])
    # A level-1 fault: a warning, with the file while printing
    log.clear()
    STATE["webhooks"] = {"state": "ready"}
    ex = {"level": 1, "id": 523, "index": 0, "code": 7,
          "message": "nozzle wipe"}
    await server.handlers["snapmaker:exception_notification"](ex)
    await parts.pause(0.5)
    check("a warning", log and log[-1]["title"] == "⚠️ U1 Warning",
          log and log[-1])
    # Power loss: the interrupted file from the printer's env file
    log.clear()
    env = os.path.join(WORK, "pl_env.json")
    with open(env, "w") as f:
        json.dump({"file_path": "/home/lava/gcodes/Big_part.gcode"}, f)
    c.printer.power_loss_env_paths = [env]
    STATE["virtual_sdcard"] = {"pl_env_valid": True}
    pn.PL_CAMERA_WAIT = 0.
    await c._check_power_loss()
    check("power loss names the interrupted print job",
          log and log[-1]["title"] == "🔌 U1 power loss"
          and log[-1]["body"].startswith("Big_part\nPrint interrupted"),
          log and log[-1])
    check("...and how to resume it; how far it was isn't known here",
          "Resume is available on the touchscreen." in log[-1]["body"]
          and " at Z" not in log[-1]["body"]
          and " after" not in log[-1]["body"], log[-1]["body"])
    # Standalone: it saw how far the print was until then
    log.clear()
    STATE["gcode_move"] = {"gcode_position": [1., 2., 12.4, 0.]}
    await c._pl_look({"filename": "sub/Big_part.gcode",
                      "print_duration": 3900.})
    STATE["gcode_move"] = {}
    await c._pl_look({"filename": "sub/Big_part.gcode",
                      "print_duration": 3930.})
    c._pl_file = ""
    was_told, c._pl_told = c._pl_told, lambda: False
    await c._check_power_loss()
    c._pl_told = was_told
    check("...the height and the print time, as last seen", log and
          "at Z 12.40 mm after 1h 05m. Resume is available on the "
          "touchscreen." in log[-1]["body"], log and log[-1]["body"])
    log.clear()
    with open(env, "w") as f:
        json.dump({"file_path": "/home/lava/gcodes/Other.gcode"}, f)
    c._pl_told = lambda: False
    await c._check_power_loss()
    c._pl_told = was_told
    check("...not another print's", log and " at Z" not in log[-1]["body"],
          log and log[-1]["body"])
    # Looked for only when nothing is printing: Moonraker restarted soon
    # after the printer was switched on, during a print job, isn't a
    # power loss (Zmod's record is there during every print job)
    looked = []

    async def looking():
        looked.append(1)
    real = (c._check_power_loss, c._check_interrupted, c._uptime,
            c._ready_once, STATE.get("print_stats"), dict(c.rows))
    c._check_power_loss = c._check_interrupted = looking
    c._uptime = lambda: 60.
    c.rows.setdefault("power_loss", {})
    try:
        for state, want in (("printing", 0), ("paused", 0), ("standby", 1)):
            del looked[:]
            STATE["print_stats"] = ps(state)
            c._ready_once = False
            await c._on_klippy_ready()
            await parts.pause(0.2)
            check(f"power loss looked for at start-up, print_stats {state}: "
                  + ("yes" if want else "no"), len(looked) == want, looked)
    finally:
        (c._check_power_loss, c._check_interrupted, c._uptime,
         c._ready_once) = real[:4]
        STATE["print_stats"] = real[4]
        c.rows.clear()
        c.rows.update(real[5])
        c._job_active = False
    # Klipper ready again mid-print (a FIRMWARE_RESTART of an MCU, a
    # reconnect): the same job's tracking carries on
    real_ps, real_once = STATE.get("print_stats"), c._ready_once
    c._ready_once = True
    try:
        STATE["print_stats"] = {"state": "printing",
                                "filename": "same_job.gcode", "info": {}}
        c._job_active, c._job_filename = True, "same_job.gcode"
        c._job_pauses = [{"at": 1.}, {"at": 2.}]
        n = c._job_number
        await c._on_klippy_ready()
        await parts.pause(0.2)
        check("Klipper ready again during the same job: still tracked "
              "(job number and pauses kept)", c._job_number == n
              and len(c._job_pauses) == 2 and c._job_active,
              (n, c._job_number, c._job_pauses))
        STATE["print_stats"] = {"state": "printing",
                                "filename": "other_job.gcode", "info": {}}
        await c._on_klippy_ready()
        await parts.pause(0.2)
        check("...another file printing: tracked as a new job",
              c._job_number == n + 1 and c._job_filename == "other_job.gcode",
              (n, c._job_number, c._job_filename))
        # The job ended while the printer couldn't be reached (standalone):
        # reported when it answers again, saying so
        for state, title in (("complete", "complete"),
                             ("cancelled", "cancelled"), ("error", "error")):
            log.clear()
            STATE["print_stats"] = {"state": state, "message": "Oops",
                                    "filename": "other_job.gcode",
                                    "print_duration": 600, "info": {}}
            c._job_active, c._job_done_sent = True, False
            had = c.rows.get(state)
            c.rows[state] = had or c.rows["complete"]
            await c._on_klippy_ready()
            # (the job is over once its end is told)
            await came(lambda: not c._job_active)
            if had is None:
                del c.rows[state]
            got = [x for x in log if title in x["title"].lower()]
            check(f"ended while unreachable ({state}): reported on "
                  "reconnect, saying so", got and "while Pushraker couldn't "
                  "reach the printer" in got[-1]["body"] and
                  not c._job_active, log)
        log.clear()
        STATE["print_stats"] = {"state": "complete",
                                "filename": "other_job.gcode", "info": {}}
        c._job_active, c._job_done_sent = True, True
        await c._on_klippy_ready()
        await parts.pause(0.3)
        check("...already reported (the print hook): not again",
              not [x for x in log if "complete" in x["title"].lower()], log)
    finally:
        STATE["print_stats"] = real_ps
        c._ready_once = real_once
        c._job_active = False
    log.clear()
    STATE.pop("webhooks", None)


async def test_dave_printers():
    print("Flashforge and FLSUN T1 harnesses (DIEHARDave's printers)")
    def fx(name):
        with open(os.path.join(HERE, "fixtures",
                               f"objects-{name}.json")) as f:
            return json.load(f)
    for fixture, model, host in (
            ("flashforge-ad5x-zmod", "Flashforge AD5X", "flashforge"),
            ("flashforge-ad5x-kiln", "Flashforge AD5X", "ad5x"),
            ("flashforge-creator5-zmod", "Flashforge Creator 5",
             "flashforge"),
            ("flsun-t1-pro", "FLSUN T1 Pro", "FLSunT1Pro")):
        p = pn.printers.detect(fx(fixture))
        check(f"{fixture}: {model}", p.model(host) == model,
              (p.name, p.model(host)))
    u1 = pn.printers.detect([o for o in fx("snapmaker-u1") if o != "ace"])
    check("U1 without multiACE: no Spool in MMU ran out; filament loaded "
          "and unloaded stay", "slot_empty" in u1.rows_unavailable
          and "filament_change" not in u1.rows_unavailable,
          u1.rows_unavailable)
    # The U1 on the printer: every address, Tailscale's too (Moonraker
    # lists only wlan0 there)
    import subprocess as sp
    real_run = sp.run

    class R:
        stdout = json.dumps([
            {"ifname": "lo", "addr_info": [{"local": "127.0.0.1"}]},
            {"ifname": "eth0", "addr_info": [{"local": "192.0.2.51"}]},
            {"ifname": "wlan0", "addr_info": [{"local": "192.0.2.214"}]},
            {"ifname": "tailscale0", "addr_info": [{"local": "100.64.1.2"}]},
        ]).encode()
    sp.run = lambda *a, **k: R()
    try:
        got = pn.printers.detect(fx("snapmaker-u1")).own_addresses()
    finally:
        sp.run = real_run
    check("U1 on the printer: its own addresses, Tailscale's included",
          got == [{"name": "eth0", "address": "192.0.2.51"},
                  {"name": "wlan0", "address": "192.0.2.214"},
                  {"name": "tailscale0", "address": "100.64.1.2"}], got)
    c5 = pn.printers.detect(fx("flashforge-creator5-zmod"))
    check("Creator 5: four toolheads, its chamber heater",
          c5.extruders == ["extruder", "extruder1", "extruder2",
                           "extruder3"]
          and c5.chamber_heaters() == ["heater_generic chamber_heater"],
          (c5.extruders, c5.chamber_heaters()))
    check("Flashforge: its ADC readings aren't offered as temperatures",
          "temperature_sensor motor_value" in c5.hidden_objects)
    n4 = pn.printers.detect(fx("elegoo-neptune4pro-opennept4une"))
    gen = pn.printers.Printer(fx("elegoo-neptune4pro-opennept4une"))
    check("Neptune 4 Pro: its outer bed zone isn't a chamber heater (the "
          "generic printer takes it for one)", n4.key == "elegoo_neptune4"
          and n4.chamber_heaters() == []
          and gen.chamber_heaters() == ["heater_generic heater_bed_outer"],
          (n4.key, n4.chamber_heaters()))
    q2 = pn.printers.detect(fx("qidi-q2-happy-hare"))
    check("Qidi Q2 (its real object list): the Q2 harness, the chamber "
          "heater only (not the Box's dryer), no runout sensors (the Box's "
          "gate, exit and tension sensors aren't), Filament change started "
          "/ complete offered (Happy Hare)", q2.key == "qidi"
          and q2.chamber_heaters() == ["heater_generic chamber"]
          and q2.runout_sensors() == []
          and "mmu_change" not in q2.rows_unavailable,
          (q2.key, q2.chamber_heaters(), q2.runout_sensors()))
    check("...a printer without an MMU plugin: Filament change started / "
          "complete not offered",
          "mmu_change" in pn.printers.detect(
              fx("flsun-t1-pro")).rows_unavailable)
    t1 = pn.printers.detect(fx("flsun-t1-pro"))
    check("FLSUN T1: the A, B and C towers' drivers for Driver running "
          "hot", t1.drivers == {"tmc5160 stepper_a": "A",
                                "tmc5160 stepper_b": "B",
                                "tmc5160 stepper_c": "C"}, t1.drivers)


async def test_harness_download():
    """On a printer (no repository checkout): the harness downloaded at
    Klippy ready; without network the printer is generic, the download is
    tried again in the background, and when it arrives the printer is
    picked again without a Klipper restarted notification."""
    print("Harness downloaded at Klippy ready")
    import urllib.error
    ex = pn.extensions
    saved, retry, dl_retry = ex.REGISTRY, pn.EXT_RETRY, ex.DL_RETRY
    tmp = tempfile.mkdtemp()
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    try:
        up = {"ok": False}
        files = {}
        u1dir = os.path.join(os.path.dirname(SRC), "harnesses",
                             "snapmaker_u1")
        for name in pn.extensions.load_catalog()["snapmaker_u1"]["files"]:
            with open(os.path.join(u1dir, name), "rb") as f:
                files[name] = f.read()

        class R(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def opener(url, timeout=None):
            if not up["ok"]:
                raise urllib.error.URLError("network unreachable")
            return R(files[url.split("/harnesses/snapmaker_u1/", 1)[1]])

        # (both a minute or more: a failed download isn't tried again sooner)
        pn.EXT_RETRY, ex.DL_RETRY = (0.2, 0.2), 0.1
        server, c = make({}, {"klipper_restart": [("ntfy", ntfy, False)]})
        pn.extensions.REGISTRY = pn.extensions.Registry(tmp, dev=False,
                                                        opener=opener)
        STATE["print_stats"] = ps("standby")
        STATE["print_task_config"] = {}
        await server.handlers["server:klippy_ready"]()
        check("offline at Klippy ready: a generic printer for now",
              type(c.printer) is pn.printers.Printer and c._ext_retrying)
        up["ok"] = True
        for _ in range(40):
            await parts.pause(0.1)
            if type(c.printer).__name__ == "SnapmakerU1":
                break
        check("the harness arrives in the background: the U1 picked again",
              type(c.printer).__name__ == "SnapmakerU1"
              and not c._ext_retrying, type(c.printer).__name__)
        await parts.pause(0.3)
        check("...and no Klipper restarted for it",
              not any("restarted" in str(x) for x in log), log)
        # An upgrade without network: this version's copy can't be had;
        # the one installed before is used
        folder = os.path.join(tmp, "snapmaker_u1")
        init = os.path.join(folder, "__init__.py")
        noted = os.path.join(folder, ex.AS_INSTALLED)
        with open(init, "a") as f:
            f.write("\n# an earlier version\n")
        with open(noted) as f:
            sums = json.load(f)
        with open(init, "rb") as f:
            sums["__init__.py"] = hashlib.sha256(f.read()).hexdigest()

        async def ready_again(note):
            """Klippy ready with this note of the checksums at install."""
            if note is None:
                os.remove(noted)
            else:
                with open(noted, "w") as f:
                    json.dump(note, f)
            ex.REGISTRY.forget("snapmaker_u1")
            ex.REGISTRY._stale.clear()
            await server.handlers["server:klippy_ready"]()
            return type(c.printer).__name__
        up["ok"] = False
        # (both kinds of earlier copy: 0.5.0b1 and b2 noted no checksums)
        for how, note in (("", sums), (" (from before checksums were "
                                        "noted)", None)):
            got = await ready_again(note)
            check(f"upgraded offline: the earlier version's harness still "
                  f"used{how}", got == "SnapmakerU1"
                  and ex.REGISTRY.stale("snapmaker_u1"), got)
        got = await ready_again(dict(sums, **{"__init__.py": "0" * 64}))
        check("...but not one whose files changed since it was installed",
              got == "Printer", got)
    finally:
        ex.REGISTRY, pn.EXT_RETRY, ex.DL_RETRY = saved, retry, dl_retry
        STATE.pop("print_task_config", None)
        shutil.rmtree(tmp, ignore_errors=True)


async def test_repick_waits():
    """What a print must never see: the printer picked again under it (its
    runout sensors, macro values and MMU state start over). A harness or
    plugin that arrives during one waits for the print to end (24 Dec)."""
    print("A harness or plugin that arrives during a print")
    reset_world()
    server, c = make({}, {"paused": [("ntfy", FakeService([], "ntfy"),
                                      False)]})
    STATE["print_stats"] = ps("standby")
    await server.handlers["server:klippy_ready"]()
    picked = []
    real, poll = c._on_klippy_ready, getattr(pn, "REPICK_POLL", None)

    async def ready():
        picked.append((c._ps_state(), c._quiet_ready))
        await real()
    c._on_klippy_ready = ready
    pn.REPICK_POLL = .05
    reg, retry = pn.extensions.REGISTRY, pn.EXT_RETRY

    def state(name):
        STATE["print_stats"] = ps(name)
        c._status["print_stats"].update(STATE["print_stats"])
    try:
        for how in ("a plugin change", "a late download", "a retry",
                    "another printer's download"):
            for busy in ("printing", "paused"):
                picked.clear()
                state(busy)
                c.hook_values = {"kept": 1}
                if how == "a plugin change":
                    done = await c._repick()
                    check("a plugin change during a print: not applied yet",
                          done is False)
                elif how == "a late download":
                    fut = asyncio.get_running_loop().create_future()
                    fut.set_result(["snapmaker_u1"])
                    c._late_extensions(fut)
                else:
                    pn.EXT_RETRY = (.01,)
                    pn.extensions.REGISTRY = types.SimpleNamespace(
                        # (another printer's: nothing left to do here, but
                        # this printer hasn't been picked with it yet)
                        ensure=lambda *a, _how=how, **k:
                        ["snapmaker_u1"] if _how == "a retry" else [],
                        missing=lambda *a: [], stale=lambda i: False,
                        catalog=reg.catalog)
                    await c._retry_extensions([])
                    pn.extensions.REGISTRY = reg
                await parts.pause(.3)
                check(f"{how} while {busy}: the printer isn't picked again",
                      not picked and c.hook_values == {"kept": 1}, picked)
                state("complete")
                await parts.pause(.4)
                check("...once, quietly, when the print is over",
                      picked == [("complete", True)], picked)
        picked.clear()
        state("standby")
        # (standalone, a printer that is switched off: it has nothing then)
        told = pn.compat.klippy_state
        pn.compat.klippy_state = lambda server: "disconnected"
        try:
            off = await c._repick()
        finally:
            pn.compat.klippy_state = told
        check("the printer is off: left as it was known, until it is back",
              off is False and not picked, (off, picked))
        picked.clear()
        check("no print: at once", await c._repick() is True
              and len(picked) == 1, picked)
        # On the printer, a plugin's settings are saved during a print too:
        # no plugin changed, so nothing is picked again, then or later
        picked.clear()
        saved = []
        reg.set_auto = lambda *a: saved.append(a)
        out = await c._ep_extensions(types.SimpleNamespace(
            get_args=lambda: {"action": "auto", "id": "happy_hare", "on": True},
            get_action=lambda: "POST"))
        check("a plugin's settings saved: the printer isn't picked again",
              saved and not out.get("error") and not picked,
              (out.get("error"), picked))
    finally:
        reg.__dict__.pop("set_auto", None)
        pn.extensions.REGISTRY, pn.EXT_RETRY = reg, retry
        if poll is not None:
            pn.REPICK_POLL = poll


async def test_print_recovery():
    """Power loss recovery on firmwares with their own record of the
    interrupted print job: Kiln OS (ad5x_resume), the FLSUN T1
    (save_variables), Zmod (klipper_data.json)."""
    print("Print recovery: Kiln OS, FLSUN T1, Zmod")
    rc = _ext("flashforge")
    Flashforge, FlsunT1 = rc.Flashforge, _ext("flsun_t1").FlsunT1
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({}, {"power_loss": [("ntfy", ntfy, False)]})
    pn.PL_CAMERA_WAIT = 0.
    real_zmod = rc.ZMOD_RESTORE
    zdir = os.path.join(WORK, "mod_data")
    rc.ZMOD_RESTORE = os.path.join(zdir, "klipper_data.json")
    try:
        # A plain printer: none, the row stays unavailable
        c.printer = pn.printers.Printer(["print_stats", "save_variables"])
        STATE["save_variables"] = {"variables": {"other": 1}}
        await c.printer.find_recovery(c._query)
        check("a plain printer: no recovery, Power loss recovery "
              "unavailable", c.printer.recovery == ""
              and "power_loss" in c.printer.rows_unavailable,
              c.printer.recovery)
        # Kiln OS
        c.printer = Flashforge(["print_stats", "ad5x_resume",
                                "ad5x_config"])
        await c.printer.find_recovery(c._query)
        check("Kiln OS: found by its ad5x_resume object, the row available",
              c.printer.recovery == "kiln"
              and "power_loss" not in c.printer.rows_unavailable,
              c.printer.recovery)
        STATE["ad5x_resume"] = {"available": False}
        log.clear()
        await c._check_interrupted()
        check("...nothing when there is nothing to resume", not log, log)
        STATE["ad5x_resume"] = {"available": True, "z": 12.4,
                                "file": "/data/gcodes/Big_part.gcode"}
        await c._check_interrupted()
        check("...the file, the height and RESUME_INTERRUPTED",
              log and log[-1]["title"] == "🔌 U1 power loss"
              and log[-1]["body"] == "Big_part\nPrint interrupted by power "
              "loss or a crash at Z 12.40 mm. Resume it with "
              "RESUME_INTERRUPTED CONFIRM=1. Avoid moving the bed or "
              "toolhead.", log and log[-1])
        # Once for each time the printer is switched on: the record is
        # still there when Moonraker restarts
        log.clear()
        await c._check_interrupted()
        check("...not again before the printer is switched off", not log, log)
        set_boot(100., "boot-2")
        await c._check_interrupted()
        check("...the next power loss is told", len(log) == 1, log)
        STATE.pop("ad5x_resume")
        # The Creality Hi: print_stats.power_loss, 1 once its screen asks
        set_boot(100., "boot-hi")
        cr = _ext("creality")
        c.printer = cr.PRINTER(["print_stats", "box"])
        c.printer.plr_wait = 3.
        check("a printer not reached yet: its row is there, and says how to "
              "resume", "power_loss" not in c.printer.rows_unavailable
              and "screen" in c.printer.recovery_resume())

        async def silent(_objects):
            return {}
        await c.printer.find_recovery(silent)
        check("...and stays when the printer didn't answer",
              "power_loss" not in c.printer.rows_unavailable)
        STATE["print_stats"] = ps("standby", "")
        await c.printer.find_recovery(c._query)
        check("another Creality without it: none", c.printer.recovery == ""
              and "power_loss" in c.printer.rows_unavailable,
              c.printer.recovery)
        STATE["print_stats"]["power_loss"] = 0
        await c.printer.find_recovery(c._query)
        check("Creality Hi: found by print_stats.power_loss, the row "
              "available", c.printer.recovery == "creality"
              and "power_loss" not in c.printer.rows_unavailable)
        real_plr = cr.PLR_RECORD
        cr.PLR_RECORD = (os.path.join(WORK, "print_file_name.json"),)
        with open(cr.PLR_RECORD[0], "w") as f:
            json.dump({"file_path": "/mnt/UDISK/printer_data/gcodes/"
                       "Boat.gcode", "last_print_duration": 3900.4}, f)
        log.clear()
        c.printer.plr_wait = .1
        await c._check_interrupted()
        check("...nothing when its screen has nothing to resume", not log,
              log)
        c.printer.plr_wait = 5.
        task = asyncio.ensure_future(c._check_interrupted())
        await asyncio.sleep(.2)
        STATE["print_stats"]["power_loss"] = 1
        await task
        check("...told once the screen asks: the file, the print time, how "
              "to resume", log and log[-1]["body"] == "Boat\nPrint "
              "interrupted by power loss or a crash after 1h 05m. The "
              "printer's screen offers to resume it. Avoid moving the bed "
              "or toolhead.", log and log[-1])
        cr.PLR_RECORD = real_plr
        check("...the print it goes on with, as recorded on a Hi: known by "
              "its print time and power_loss; a new print, before or after, "
              "isn't", [c.printer.went_on(s) for s in (
                  {"power_loss": 1, "print_duration": 74.18},
                  {"power_loss": 1, "print_duration": 0.},
                  {"power_loss": 0, "print_duration": 74.18},
                  {"print_duration": 74.18}, {})] ==
              [True, False, False, False, False])
        set_boot(100., "boot-3")
        # The FLSUN T1: was_interrupted in save_variables
        c.printer = FlsunT1(["print_stats", "save_variables",
                             "t1_power_loss"])
        STATE["save_variables"] = {"variables": {
            "was_interrupted": False, "sd_filename": "", "z_pos": 0}}
        await c.printer.find_recovery(c._query)
        check("FLSUN T1: found by was_interrupted in save_variables",
              c.printer.recovery == "flsun", c.printer.recovery)
        log.clear()
        await c._check_interrupted()
        check("...nothing when it wasn't interrupted", not log, log)
        STATE["save_variables"] = {"variables": {
            "was_interrupted": True, "sd_filename": "/gcodes/Vase.gcode",
            "z_pos": 50.123, "print_duration": 3900.}}
        await c._check_interrupted()
        check("...the file, the height, the print time and the screen",
              log and log[-1]["body"] == "Vase\nPrint interrupted by power "
              "loss or a crash at Z 50.12 mm after 1h 05m. The printer's "
              "screen offers to resume it. Avoid moving the bed or "
              "toolhead.", log and log[-1])
        STATE.pop("save_variables")
        set_boot(100., "boot-4")
        # Zmod: its mod_data folder, the record only after a cut-off print
        os.makedirs(zdir, exist_ok=True)
        c.printer = Flashforge(["print_stats", "zmod_color"])
        await c.printer.find_recovery(c._query)
        check("Zmod: found by its mod_data folder",
              c.printer.recovery == "zmod", c.printer.recovery)
        log.clear()
        await c._check_interrupted()
        check("...nothing without klipper_data.json (the print ended)",
              not log, log)
        with open(rc.ZMOD_RESTORE, "w") as f:
            json.dump({"file_params": {"file_path": "/data/Cube.gcode"},
                       "position": [100, 100, 3.2]}, f)
        await c._check_interrupted()
        check("...the file, the height and ZRESTORE",
              log and log[-1]["body"] == "Cube\nPrint interrupted by power "
              "loss or a crash at Z 3.20 mm. Resume it with ZRESTORE (or "
              "the prompt on the screen). Avoid moving the bed or "
              "toolhead.", log and log[-1])
        with open(rc.ZMOD_RESTORE, "w") as f:
            f.write("not json")
        log.clear()
        await c._check_interrupted()
        check("...an unreadable record: nothing sent", not log, log)
        # A profile with its own (the U1): left as it is
        u1 = _ext("snapmaker_u1").SnapmakerU1(["print_stats", "ad5x_resume"])
        await u1.find_recovery(c._query)
        check("the U1 keeps its own recovery", u1.recovery == ""
              and "power_loss" not in u1.rows_unavailable, u1.recovery)
    finally:
        rc.ZMOD_RESTORE = real_zmod
        set_boot(100000.)
        shutil.rmtree(zdir, ignore_errors=True)


async def test_template_variants():
    """Each notification's variants, so the default templates are checked
    against all of them (the other tests reach most; these the rest)."""
    print("Template variants")
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    rows = ("started", "resumed", "paused", "complete",
            "cancelled", "error", "filament_short", "filament_low",
            "spool_switch", "slot_empty", "filament_change")
    server, c = make({}, {r: [("ntfy", ntfy, False)] for r in rows})

    class Job:
        def __init__(self, f):
            self.f = f

        def __str__(self):
            return self.f

    class Queue:
        queue_state = "ready"
        queued_jobs = {"2": Job("A.gcode"), "3": Job("B.gcode")}
    server.extra_components = {"job_queue": Queue()}
    c.tz = datetime.timezone.utc
    # Started: the queue line, one pause, an ETA
    with open(os.path.join(GCODES, "One.gcode"), "wb") as f:
        f.write(b";LAYER_CHANGE\n;Z:0.2\nG1 X1\n" * 5
                + b"M600\n" + b"G1 X1\n" * 100)
    await start_job(server, "One.gcode")
    await parts.pause(0.3)
    body = log and log[-1]["body"]
    check("started: queue line, one pause, ETA",
          body and "2 more prints in queue (total 2h 00m)" in body
          and "contains a pause" in body and ", ETA " in body, body)
    # The file's pause, one of several
    with open(os.path.join(GCODES, "Two.gcode"), "wb") as f:
        f.write(b"G1 X1\n" * 10 + b"PAUSE\n" + b"G1 X1\n" * 1000
                + b"M600\n" + b"G1 X1\n" * 1000)
    await start_job(server, "Two.gcode")
    await parts.pause(0.3)
    log.clear()
    pos = c._job_pauses[0]["offset"] + 10
    STATE["virtual_sdcard"] = {"file_position": pos}
    STATE["print_stats"] = ps("paused", "Two.gcode")
    await server.handlers["job_state:state_changed"](
        JobEvent.PAUSED, {}, STATE["print_stats"])
    await parts.pause(0.5)
    check("file pause: 1 of 2", log and "Pause 1 of 2" in log[-1]["body"],
          log and log[-1])
    # Complete with the queue still holding print jobs
    log.clear()
    STATE["print_stats"] = ps("printing", "Two.gcode")
    await server.remote["pushraker"](event="complete")
    await parts.pause(0.3)
    check("complete: what's left in the queue", log
          and "2 prints remaining in queue" in log[-1]["body"],
          log and log[-1])
    # Errors: ending the job (coded, and Klipper's message), a fault-cancel
    for ex, msg in ((dict(level=2, id=532, index=0, code=9,
                          message="noodle"), ""),
                    (None, "Move out of range")):
        log.clear()
        c._job_done_sent = False
        c._faults_sent.clear()
        await start_job(server)
        await came(lambda: log)        # (Print started)
        st = ps("error", message=msg, **({"exception": ex} if ex else {}))
        STATE["print_stats"] = st
        await server.handlers["job_state:state_changed"](
            JobEvent.ERROR, {}, st)
        await came(lambda: len(log) > 1)
        check(f"error ending the job ({'coded' if ex else 'message'})",
              any(e["title"] == "⚠️ U1 error" for e in log),
              [e["title"] for e in log])
    log.clear()
    c._job_done_sent = False
    c._faults_sent.clear()
    ex = dict(level=2, id=532, index=0, code=11, message="clog")
    STATE["print_stats"] = ps("cancelled", exception=ex)
    await c._report_end("cancelled", STATE["print_stats"], from_hook=True)
    check("error: cancelled by a fault", log
          and log[-1]["title"] == "⚠️ U1 Error: cancelled", log and log[-1])
    # Print complete with a camera of its own: that camera's picture
    asked = []
    real_sync, real_row = c._fetch_snapshot_sync, c.rows.get("complete")
    real_fetch = c._fetch_snapshot
    c._fetch_snapshot = pn.PushNotifications._fetch_snapshot.__get__(c)
    c._fetch_snapshot_sync = lambda quiet=False, url=None: asked.append(url)
    c.rows["complete"] = ("snapshot", list((real_row or ("", []))[1]))
    c.snapshot_urls["complete"] = "http://own.camera/snapshot"
    c._job_done_sent = False
    try:
        await c._report_end("complete", ps("complete"), from_hook=True)
    finally:
        c._fetch_snapshot_sync = real_sync
        c._fetch_snapshot = real_fetch
        c.snapshot_urls.pop("complete", None)
        if real_row is None:
            c.rows.pop("complete", None)
        else:
            c.rows["complete"] = real_row
    check("print complete with its own camera: that camera is asked",
          asked[:1] == ["http://own.camera/snapshot"], asked)
    log.clear()
    STATE["print_stats"] = ps("printing")
    ex = dict(level=2, id=523, index=0, code=12, message="heater")
    await server.handlers["snapmaker:exception_notification"](ex)
    await parts.pause(0.5)
    check("error: a fault", log and log[-1]["title"] == "⚠️ U1 Error: fault",
          log and log[-1])
    # Resumed after power loss
    log.clear()
    c.printer.power_loss_env_paths = ["/nonexistent"]
    STATE["print_stats"] = ps("printing", print_duration=4000)
    STATE["virtual_sdcard"] = {"file_position": 6000, "progress": 0.5}
    await server.handlers["job_state:state_changed"](
        JobEvent.STARTED, {}, STATE["print_stats"])
    await parts.pause(0.3)
    check("resumed after power loss", log
          and log[0]["title"] == "▶️ U1 resumed after power loss", log)
    c.printer.power_loss_env_paths = []
    # Not enough filament / running low: the less common lines
    def issue(ch, **kw):
        it = dict(ch=ch, name="Elegoo PETG", sid=10 + ch, rem=40., full=1000.,
                  need=120., colour=None, status="red", backups=[],
                  refill_on=True, exact=True, blockers=[],
                  together="red", unknown_backup=False, total=40.)
        it.update(kw)
        return it
    back = dict(ch=2, sid=22, name="Elegoo PETG", rem=0., full=1000.,
                colour=None, own=0., exact=True)
    STATE["ace"] = ace_state([("ready", "PLA", BROWN)] * 4, head=1,
                             src_slot=1, quad=False)
    c._status["ace"] = STATE["ace"]
    c._ace_on = True
    ace_plugin(c)
    log.clear()
    await c._short_alert("Big.gcode", [
        issue(0, backups=[back], unknown_backup=True, together="orange"),
        issue(1, refill_on=True, exact=False,
              blockers=[(3, "nozzle 0.4 vs 0.6 mm")]),
        issue(2, refill_on=False)])
    STATE["ace"]["quad_replenish"] = True
    c._status["ace"] = STATE["ace"]
    await c._short_alert("Big.gcode", [issue(1, refill_on=False)])
    await c._low_alert([issue(0, need=0., backups=[dict(back, ace=(0, 2),
                                                        rem=None)]),
                        issue(1, need=0.)])
    check("filament: unknown together, blockers, Quad Replenish off and "
          "on, several running low with an ACE backup", len(log) == 3,
          [e["title"] for e in log])
    # Quad Replenish switch with nothing next; from an empty slot
    log.clear()
    STATE["ace"] = ace_state([("ready", "PLA", BROWN)] * 4, head=1,
                             src_slot=1)
    c._status["ace"] = STATE["ace"]
    await c._ace_switch_alert(1, None, (0, 1))
    check("switch: from an empty slot, nothing next", log
          and "an empty slot" in log[-1]["body"]
          and "pause when it runs out" in log[-1]["body"], log and log[-1])
    # Filament loaded, with Spoolman's weight left
    log.clear()
    c._job_active = False
    SPOOLS[33] = {"id": 33, "remaining_weight": 512.,
                  "filament": {"name": "PLA Basic", "material": "PLA",
                               "vendor": {"name": "Bambu"}}}
    c.spoolman_url = "http://spoolman"
    STATE["print_task_config"] = {"filament_spool_id": [33, 0, 0, 0],
                                  "filament_exist": [True, False, False,
                                                     False]}
    c._status["print_task_config"] = STATE["print_task_config"]
    c._exist_seen = [False, False, False, False]
    c._exist_gen += 1
    pn.FILAMENT_CHANGE_SETTLE = 0.
    await c._filament_change(0, True, c._exist_gen)
    check("filament loaded with grams left", log
          and "512 g left" in log[-1]["body"], log and log[-1])
    log.clear()
    SPOOLS[33]["initial_weight"] = 1000.
    c._exist_seen = [False, False, False, False]
    c._fil_said.clear()
    c._exist_gen += 1
    await c._filament_change(0, True, c._exist_gen)
    check("...of the spool's full weight, when known", log
          and "512/1000 g left" in log[-1]["body"], log and log[-1])


async def test_templates_sending():
    """Notifications are written from their templates: an edited one is
    sent; one that fails sends the default's text and says why; each
    notification's image and camera; the spool picture without amounts."""
    print("Templates: sending")
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({}, {"paused": [("ntfy", ntfy, False)],
                          "resumed": [("ntfy", ntfy, False)],
                          "filament_change": [("ntfy", ntfy, False)]})
    t, b, sets = await c._render_pair(
        "{% if 1 %}\nA\n{% endif %}\nB",
        '{% if 1 %}\n{% set priority = "MAX" %}\n{% set image = "render" %}'
        '\n{% endif %}{% set image2 = "x" %}text', {})
    check("a template sets the priority and the image; the title is one "
          "line", (t, b, sets) == ("A B", "text", {"priority": "max",
                                                    "image": "render"}),
          (t, b, sets))
    t, b, sets = await c._render_pair(
        "", '{% set priority = "urgent" %}{% set image = "photo" %}x', {})
    check("...only to what exists", sets == {}, sets)
    # {% set camera = "..." %}: one of the printer's cameras, by name
    real_env = c.env
    c.env = types.SimpleNamespace(cameras={
        "Main": {"snapshot": "http://cam/main.jpg"},
        "Nozzle": {"snapshot": "http://cam/nozzle.jpg"}})
    t, b, sets = await c._render_pair(
        "", '{% set camera = "Nozzle" %}x', {})
    t2, b2, sets2 = await c._render_pair(
        "", '{% set camera = "Garage" %}x', {})
    check("a template picks a camera by name; one the printer doesn't "
          "have is ignored", sets.get("camera") == "Nozzle"
          and "camera" not in sets2, (sets, sets2))
    m = c._machine()
    check("machine.cameras lists them", m.get("cameras") == ["Main",
                                                             "Nozzle"],
          m.get("cameras"))
    c.env = real_env
    import datetime as dt

    class Zone:
        def __str__(self):
            return str(c._zone())
    real_tz = c.tz
    c.tz = dt.timezone.utc
    t, b, sets = await c._render_pair(
        "", '{% set timezone = "Asia/Tokyo" %}{{ zone }}', {"zone": Zone()})
    t2, b2, _s = await c._render_pair(
        "", '{% set timezone = "Nowhere/Never" %}{{ zone }}', {"zone": Zone()})
    c.tz = real_tz
    check("a template sets its time zone (the ETAs in it follow); an "
          "unknown one keeps the setting", (b, b2) == ("Asia/Tokyo", "UTC"),
          (b, b2))
    t, b, sets = await c._render_pair(
        "", '{% set topic = "u1-errors" %}x', {})
    check("a template sets the topic", sets == {"topic": "u1-errors"}, sets)
    c.priority_urls = dict(c.priority_urls, started="ntfys://ntfy.sh/u1"
                           "?priority=default",
                           **{"started@high": "ntfys://ntfy.sh/u1"
                              "?priority=high"})
    push = pn.Destination("ntfy", object(), False)
    mail = pn.Destination("email", object(), True)
    moved = c._at_priority("started", [push, mail], "high", "u1-errors")
    urls = [srv.url for srv in moved[0].ap]
    check("...the push address goes to that topic at that priority; email "
          "stays", moved[1] is mail and len(urls) == 1
          and "/u1-errors" in urls[0] and "priority=high" in urls[0], urls)
    check("...an unknown topic (or service) keeps the default",
          c._at_priority("started", [push], None, "bad topic")[0] is push)
    c.settings = dict(c.settings, templates={
        "paused": {"title": "⏸ {{ machine.name }} on hold",
                   "contents": "{{ job.file }} paused\n"
                   "{# not sent #}\n\nBed "
                   "{{ printer.heater_bed.target|round|int }}°C"},
        "resumed": {"contents": "{{ job.file }}\n{{ 1 / 0 }}"}})
    STATE["heater_bed"] = {"temperature": 59.0, "target": 60.0}
    await start_job(server)
    STATE["print_stats"] = ps("paused")
    STATE["virtual_sdcard"] = {"file_position": 6000, "progress": 0.5}
    await server.handlers["job_state:state_changed"](
        JobEvent.PAUSED, {}, STATE["print_stats"])
    await parts.pause(0.6)
    check("an edited template is what's sent: its title, its text, its "
          "blank line, no comment",
          log and log[-1]["title"] == "⏸ U1 on hold"
          and log[-1]["body"] == "Benchy paused\n\nBed 60°C", log and log[-1])
    log.clear()
    STATE["print_stats"] = ps("printing")
    await server.handlers["job_state:state_changed"](
        JobEvent.RESUMED, {}, STATE["print_stats"])
    await parts.pause(0.5)
    body = log and log[-1]["body"]
    check("an edited template that fails: the default's text, and why",
          log and log[-1]["title"] == "▶️ U1 print resumed"
          and body.startswith("Benchy\n")
          and "⚠️ Template error (sent the default): line 2: ZeroDivisionError" in body,
          log and log[-1])
    # Images: the template's choice reaches the destinations
    base = pn.cfgmod.defaults("U1")
    opts = pn.cfgmod.render_options(dict(
        base, enabled=True, destinations=push_dest(
            server="https://ntfy.example.com", topic="t"),
        rows=dict(base["rows"], paused=dict(
            base["rows"]["paused"], enabled=True)),
        templates={"paused": {"image": "render"},
                   "complete": {"image": "none"}}),
        pn.cfgmod.Env(cameras={"case": {"snapshot": "http://c/snap"},
                               "nozzle": {"snapshot": "http://n/snap"}}))
    check("each notification's image: Paused render, Complete none",
          opts.get("paused", "").startswith("render, ")
          and opts.get("complete", "").startswith("none, "), opts)
    opts = pn.cfgmod.render_options(dict(
        base, enabled=True, destinations=push_dest(
            server="https://ntfy.example.com", topic="t"), camera="case",
        rows=dict(base["rows"], paused=dict(
            base["rows"]["paused"], enabled=True)),
        templates={"paused": {"camera": "nozzle"}}),
        pn.cfgmod.Env(cameras={"case": {"snapshot": "http://c/snap"},
                               "nozzle": {"snapshot": "http://n/snap"}}))
    check("a notification's own camera", opts.get("snapshot_url_paused")
          == "http://n/snap" and opts.get("snapshot_url") == "http://c/snap",
          opts)
    # G-code: RESPOND PREFIX=notify naming values (Klipper passed the
    # braces on): filled in. Anything worked out: left as written
    log.clear()
    c.rows["macro_default"] = c.rows["paused"]
    c._on_gcode_response(
        "notify Bed {{ printer.heater_bed.target }} {{ 9 * 9 }}"
        " || {{ job.file }} {{job.file|upper}} {{ 'x' * 99999 }}"
        " {% if job.file %}it{% endif %} {{ job.file.upper() }}")
    await parts.pause(0.5)
    check("values named in a G-code notification are filled in; a "
          "filter, a sum, a call or {% if %} is left as written",
          log and log[-1]["title"] == "📣 U1 Bed 60 {{ 9 * 9 }}"
          and log[-1]["body"] == "Benchy {{job.file|upper}} "
          "{{ 'x' * 99999 }} {% if job.file %}it{% endif %} "
          "{{ job.file.upper() }}", log and log[-1])
    log.clear()
    c._on_gcode_response(
        "notify Names || {{ range }} {{ self }} {{ job }} "
        "{{ printer.configfile }} {{ job.file.upper }} {{ job.file }}")
    await parts.pause(0.5)
    check("...only pushraker's own values by name: not Jinja's names, a "
          "whole object or a method (left as written)",
          log and log[-1]["body"] == "{{ range }} {{ self }} {{ job }} "
          "{{ printer.configfile }} {{ job.file.upper }} Benchy",
          log and log[-1])
    # {% set camera %} at send: that camera's picture (not the default's)
    asked = []
    real_env, real_url = c.env, c.snapshot_url

    real_sync = c._fetch_snapshot

    async def fetch(quiet=False, key="", url=None):
        asked.append(url or c.snapshot_url)
        return None
    c._fetch_snapshot = fetch
    c.snapshot_url = "http://c/snap"
    c.env = types.SimpleNamespace(cameras={
        "case": {"snapshot": "http://c/snap"},
        "nozzle": {"snapshot": "http://n/snap"}})
    log.clear()
    c._on_gcode_response('notify Look {% set camera = "nozzle" %}'
                         '{% set image = "snapshot" %}')
    await parts.pause(0.5)
    check("a camera chosen in G-code isn't: nothing is set from it",
          "http://n/snap" not in asked, asked)
    c._fetch_snapshot, c.env, c.snapshot_url = (real_sync, real_env,
                                                 real_url)
    rows = [dict(toolhead="Toolhead 1", status="red", remaining=12.,
                 full=1000., needs="Needs ~80 g", name="PLA",
                 refills=[dict(toolhead="Toolhead 2", status="green",
                               remaining=500., full=1000., name="PLA")])]
    plain = pn.PushNotifications._no_amounts(rows)
    check("filament remaining off: no amounts, no colours, no needs",
          plain[0]["remaining"] is None and plain[0]["status"] == "ink"
          and not plain[0]["needs"]
          and plain[0]["refills"][0]["remaining"] is None
          and rows[0]["remaining"] == 12., plain)


async def test_custom_notifications():
    """Notifications of the user's own: sent when their condition turns
    true (not when it already was), not again within a minute, once per
    print job when asked; from G-code by name; stored in their own
    sections of pushraker.conf."""
    print("Custom notifications")
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({}, {"custom_bed_cool": [("ntfy", ntfy, False)]})
    await server.handlers["server:klippy_ready"]()
    cust = pn.cfgmod.clean_custom([{
        "name": "bed_cool", "when": "printer.heater_bed.temperature < 40",
        "title": "🛏️ {{ machine.name }} {{ event.name }}",
        "contents": "Bed {{ printer.heater_bed.temperature|round|int }}°C"
                    "{% if event.trigger == 'gcode' %} (asked){% endif %}"}])
    c.settings = dict(c.settings or pn.cfgmod.defaults("U1"), custom=cust)
    STATE["heater_bed"] = {"temperature": 30., "target": 0.}
    await c._custom_check()
    await parts.pause(0.2)
    check("a condition already true at the start isn't news", not log, log)
    STATE["heater_bed"]["temperature"] = 60.
    await c._custom_check()
    STATE["heater_bed"]["temperature"] = 35.
    await c._custom_check()
    await parts.pause(0.3)
    check("sent when it turns true, from its template",
          [(e["title"], e["body"]) for e in log]
          == [("🛏️ U1 bed_cool", "Bed 35°C")], log)
    log.clear()
    STATE["heater_bed"]["temperature"] = 60.
    await c._custom_check()
    STATE["heater_bed"]["temperature"] = 35.
    await c._custom_check()
    await parts.pause(0.2)
    check("not again within a minute", not log, log)
    c._custom_sent["bed_cool"] -= 120
    STATE["heater_bed"]["temperature"] = 60.
    await c._custom_check()
    STATE["heater_bed"]["temperature"] = 35.
    await c._custom_check()
    await parts.pause(0.2)
    check("...after that, again", len(log) == 1, log)
    log.clear()
    cust[0]["repeat"] = "job"
    c._custom_sent["bed_cool"] -= 120
    STATE["heater_bed"]["temperature"] = 60.
    await c._custom_check()
    STATE["heater_bed"]["temperature"] = 35.
    await c._custom_check()
    await parts.pause(0.2)
    check("once per print job: not twice in one", not log, log)
    c._custom_sent["bed_cool"] -= 120
    c._filament_job += 1        # what a print job ending does
    check("...nor after the print job ends", not c._custom_due(cust[0]))
    c._job_number += 1          # the next print job starts
    check("...the next print job: again", c._custom_due(cust[0]))
    c._job_number -= 1
    cust[0]["repeat"] = "job_pause"
    c._custom_sent["bed_cool"] -= 120
    check("once per print job, again after a pause: not before one",
          not c._custom_due(cust[0]))
    c._resumes_told += 1
    check("...and after one, again", c._custom_due(cust[0]))
    cust[0]["repeat"] = "change"
    c._on_gcode_response("notify_custom bed_cool")
    c._on_gcode_response("notify_custom pushraker.nobody")
    await parts.pause(0.3)
    check("from G-code: a plain name doesn't set it off", not log, log)
    c._on_gcode_response("notify_custom pushraker.Bed_Cool")
    await parts.pause(0.3)
    check("pushraker.<name>, whatever the condition and the case",
          [e["body"] for e in log] == ["Bed 35°C (asked)"], log)
    log.clear()
    c._custom_sent.clear()
    c._on_gcode_response("notify_custom pushraker.bed_cool Layer "
                         "{{ 3 * 4 }}\\nnext{% set priority = 'high' %}")
    await parts.pause(0.3)
    check("...with text added at the end: put there as written (never "
          "run as a template), \\n a line break",
          [e["body"] for e in log] == [
              "Bed 35°C (asked)\nLayer {{ 3 * 4 }}\nnext"
              "{% set priority = 'high' %}"], log)
    log.clear()
    c._custom_sent.clear()
    c._on_gcode_response("notify_custom pushraker.bed_cool Bed at "
                         "{{ printer.heater_bed.temperature }}")
    await parts.pause(0.3)
    check("...a value named in it is filled in",
          [e["body"] for e in log] == ["Bed 35°C (asked)\nBed at 35"], log)
    sent = []
    real_send = c._send

    async def capture(*a, **k):
        sent.append((k.get("sets"), k.get("append")))
    c._send = capture
    c.settings = dict(c.settings, destinations=push_dest(
        server="https://ntfy.sh"))
    await c._send_custom(cust[0], "gcode",
                         "{% set topic = 'elsewhere' %}{% set priority = "
                         "'high' %}x")
    check("...and nothing is set from it (no topic, no priority)",
          sent == [({}, "{% set topic = 'elsewhere' %}{% set priority = "
                    "'high' %}x")], sent)
    c._send = real_send
    log.clear()
    cust[0]["when"] = "printer.heater_bed.temperature <"
    await c._custom_check()
    check("a condition that can't be read is logged, nothing sent",
          not log and "bed_cool" in c._custom_err, c._custom_err)

    # Stored in their own sections, read back the same
    st = pn.cfgmod
    s = st.defaults("U1")
    s["custom"] = st.clean_custom([{"name": "Bed_cool", "when": "x > 1\nand y",
                                    "repeat": "minutes",
                                    "repeat_minutes": 15,
                                    "priority": "high", "email": True}])
    text = "".join(st.section_lines(s))
    check("its own section in pushraker.conf",
          "[pushraker custom Bed_cool]" in text
          and "notification: on, high, email" in text
          and "when: x > 1\\nand y" in text and "repeat: 15" in text, text)
    path = os.path.join(WORK, "custom-test.conf")
    with open(path, "w") as f:
        f.write(text)
    back = st.parse_custom(st.read_ini(path))
    check("...and read back the same", back == s["custom"],
          (back, s["custom"]))
    s.update(enabled=True, destinations=push_dest(
        server="https://ntfy.example.com", topic="t"))
    opts = st.render_options(s, st.Env())
    check("its destinations, like a row's, at each priority",
          opts["custom_Bed_cool"].startswith("none, pntfy://")
          and "custom_Bed_cool@max" in opts
          and "custom_Bed_cool_email" not in opts, sorted(
              k for k in opts if k.startswith("custom")))
    for bad, what in (([{"name": "bed cool"}], "the name"),
                      ([{"name": "a"}, {"name": "A"}], "Two custom"),
                      ([{"name": "a", "when": "1 +"}], "When"),
                      ([{"name": "a", "contents": "{% if %}"}], "contents")):
        try:
            st.clean_custom(bad, strict=True)
            check(f"refuses {what}", False)
        except st.ConfigError as e:
            check(f"refuses {what}", what in str(e), str(e))


async def test_custom_events():
    """Custom notifications evaluated at an event: layer change, tool
    change, an excluded object, 1% of progress, a console line; sent each
    time When is true then (empty: always), with the event's values, not
    again within 10 seconds."""
    print("Custom notifications at events")
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    names = ("every5", "tpu", "gone", "tenth", "probe")
    server, c = make({}, {f"custom_{n}": [("ntfy", ntfy, False)]
                          for n in names})
    STATE["toolhead"] = {"extruder": "extruder"}
    STATE["exclude_object"] = {"objects": [], "excluded_objects": []}
    cust = pn.cfgmod.clean_custom([
        {"name": "every5", "evaluate": "layer", "when": "job.layer % 5 == 0",
         "title": "L{{ event.layer }}", "contents": ""},
        {"name": "tpu", "evaluate": "tool", "when": "",
         "title": "{{ event.previous_toolhead }}>{{ event.toolhead }}",
         "contents": ""},
        {"name": "gone", "evaluate": "excluded", "when": "",
         "title": "X {{ event.object.name }}", "contents": ""},
        {"name": "tenth", "evaluate": "progress",
         "when": "event.progress % 10 == 0",
         "title": "P{{ event.progress }}", "contents": ""},
        {"name": "probe", "evaluate": "console",
         "when": "'Probe' in event.message",
         "title": "{{ event.trigger }}: {{ event.message }}",
         "contents": ""}])
    check("evaluate is kept, poll by default",
          [x["evaluate"] for x in cust]
          == ["layer", "tool", "excluded", "progress", "console"]
          and pn.cfgmod.clean_custom([{"name": "a"}])[0]["evaluate"]
          == "poll", cust)
    await start_job(server)
    c.settings = dict(c.settings or pn.cfgmod.defaults("U1"), custom=cust)
    await parts.pause(0.3)
    log.clear()

    async def layer(n):
        c._status["print_stats"]["info"] = {"current_layer": n}
        await c._on_status_update(
            {"print_stats": {"info": {"current_layer": n}}}, 0)
        await parts.pause(0.15)

    for n in (4, 5, 6):
        await layer(n)
    check("at each layer change, when true: layer 5 only",
          [e["title"] for e in log] == ["L5"], [e["title"] for e in log])
    log.clear()
    c._custom_sent["every5"] -= 20
    for n in range(7, 11):
        await layer(n)
    check("...again on layer 10", [e["title"] for e in log] == ["L10"],
          [e["title"] for e in log])
    log.clear()
    await layer(15)
    check("...not within 10 seconds of the last", not log,
          [e["title"] for e in log])
    await c._on_status_update({"toolhead": {"extruder": "extruder2"}}, 0)
    await parts.pause(0.2)
    check("at each tool change, empty When: always, with both toolheads",
          [e["title"] for e in log] == ["extruder>extruder2"],
          [e["title"] for e in log])
    log.clear()
    c._status["print_stats"]["state"] = "paused"
    await c._on_status_update(
        {"exclude_object": {"excluded_objects": ["BENCHY_ID_1"]}}, 0)
    await parts.pause(0.2)
    check("an object excluded, even while paused",
          [e["title"] for e in log] and
          log[0]["title"].startswith("X "), [e["title"] for e in log])
    c._status["exclude_object"]["excluded_objects"] = []
    check("Print complete's values say how many objects were excluded, "
          "also once Klipper has forgotten them",
          c._objects_values()["excluded"] == 1, c._objects_values())
    log.clear()
    await c._on_status_update({"toolhead": {"extruder": "extruder"}}, 0)
    c._status["print_stats"]["state"] = "printing"
    await parts.pause(0.2)
    check("...a tool change while paused isn't evaluated", not log,
          [e["title"] for e in log])
    c._status["virtual_sdcard"]["file_position"] = 1000 + 1000
    await c._on_status_update({"virtual_sdcard": {"file_position": 2000}},
                              0)
    c._status["virtual_sdcard"]["file_position"] = 1000 + 1100
    await c._on_status_update({"virtual_sdcard": {"file_position": 2100}},
                              0)
    await parts.pause(0.2)
    check("at each 1% of progress, when true: 10% only",
          [e["title"] for e in log] == ["P10"], [e["title"] for e in log])
    log.clear()
    c._on_gcode_response("// Probe triggered at z=0.012")
    c._on_gcode_response("echo: hello")
    await parts.pause(0.2)
    check("at each console line, when true",
          [e["title"] for e in log]
          == ["console: // Probe triggered at z=0.012"],
          [e["title"] for e in log])
    log.clear()
    # pushraker's own console lines aren't console messages to evaluate at
    c._custom_sent["probe"] -= 20
    c._console("Probe: pushraker's own line")
    c._on_gcode_response("Probe: pushraker's own line")
    await parts.pause(0.2)
    check("pushraker's own console lines don't count", not log,
          [e["title"] for e in log])
    c._on_gcode_response("Probe: someone else's line")
    await parts.pause(0.2)
    check("...the same line from elsewhere does", len(log) == 1,
          [e["title"] for e in log])
    log.clear()
    c._ev_busy = pn.CUSTOM_EVENT_PENDING
    c._custom_sent["probe"] -= 20
    c._on_gcode_response("Probe again")
    await parts.pause(0.2)
    check("a flood: events past the limit are skipped", not log,
          [e["title"] for e in log])
    c._ev_busy = 0
    cust.append(pn.cfgmod.clean_custom([
        {"name": "last", "evaluate": "object",
         "when": "event.object.number == event.object.count",
         "title": "{{ event.previous_object.name }}>{{ event.object.name }}",
         "contents": ""}])[0])
    c.rows["custom_last"] = c.rows["custom_probe"]
    c._by_object = True
    c._status["exclude_object"].update(
        objects=[{"name": "CUBE"}, {"name": "BENCHY"}], excluded_objects=[])
    for obj in ("CUBE", "BENCHY", "CUBE"):
        c._status["exclude_object"]["current_object"] = obj
        c._track_objects("Benchy.gcode")
    await parts.pause(0.2)
    check("at each object (by object), when true: the last one, once",
          [e["title"] for e in log] == ["CUBE>BENCHY"],
          [e["title"] for e in log])
    log.clear()
    await c._custom_check()
    check("event ones aren't polled", not c._custom_was, c._custom_was)
    st = pn.cfgmod
    s = st.defaults("U1")
    s["custom"] = cust
    text = "".join(st.section_lines(s))
    path = os.path.join(WORK, "custom-events.conf")
    with open(path, "w") as f:
        f.write(text)
    check("evaluate: in pushraker.conf, read back the same",
          "evaluate: layer" in text
          and st.parse_custom(st.read_ini(path)) == cust, text)
    c._by_object = False


async def test_template_limits():
    """A template (maybe from a shared G-code file) can't hold up
    Moonraker or use up memory: the render stops itself, and what it can
    build is limited."""
    print("Template limits")
    jj = pn.jj
    refused = {
        "string * n": "{{ 'x' * 999999999 }}",
        "list * n": "{{ [1] * 999999999 }}",
        "a method's number": "{{ 'x'.ljust(999999999) }}",
        "a filter's number": "{{ 'a'|center(999999999) }}",
        "% width": "{{ '%999999999d' % 1 }}",
        "format() width": "{{ '{:9999999}'.format(1) }}",
        "|format width": "{{ '%99999999d'|format(1) }}",
        "a growing namespace": "{% set ns = namespace(s='ab') %}"
        "{% for i in range(40) %}{% set ns.s = ns.s ~ ns.s %}{% endfor %}",
        "huge powers": "{{ ((10 ** 100) ** 100) ** 100 }}",
        "a list growing without end": "{% set l = [1] %}{% for i in "
        "range(30) %}{% set _ = l.extend(l) %}{% endfor %}",
        "appending past the limit": "{% set l = [0] * 99999 %}"
        "{% for i in range(9) %}{% set _ = l.append(i) %}{% endfor %}",
        "a dict growing without end": "{% set d = {} %}{% for i in "
        "range(1000) %}{% for j in range(1000) %}"
        "{% set _ = d.update({i * 1000 + j: 1}) %}{% endfor %}{% endfor %}",
        "replace blowing up": "{{ ('x' * 90000).replace('x', 'y' * 90000) }}",
        "|replace blowing up": "{{ ('x' * 90000)|replace('x', 'y' * 90000) }}",
        "join blowing up": "{{ ''.join(['x' * 90000] * 90000) }}",
        "|join blowing up": "{{ ['x' * 90000] * 90000|join }}",
        "indent": "{{ 'a'|indent(999999999) }}",
        "zfill": "{{ '1'.zfill(999999999) }}",
        "lipsum": "{{ lipsum(n=1000) }}",
        # Joined to itself a few times over: 100 MB
        "~ blowing up": "{% set a = 'x' * 90000 %}{% set b = a~a~a~a %}"
                        "{{ b|length }}",
        "+ blowing up": "{% set a = 'x' * 90000 %}{{ (a + a)|length }}",
        "list + blowing up": "{% set a = [0] * 90000 %}{{ (a + a)|length }}",
        "%*d": "{{ '%*d' % (200000000, 1) }}",
        "|format %*d": "{{ '%*d'|format(200000000, 1) }}",
        "pct decimals": "{{ 0.5|pct(100000000) }}",
        "a filter's result": "{{ (['x' * 9000] * 20)|string|length }}",
    }
    bad = []
    for what, text in refused.items():
        try:
            jj.render(text, {})
            bad.append(what)
        except jj.TemplateError:
            pass
    check("refused: " + ", ".join(refused), not bad, bad)
    fine = {"{{ 'x' * 3 }}": "xxx", "{{ '%5.1f' % 2.25 }}": "  2.2",
            "{{ '{:>4}'.format(7) }}": "   7", "{{ 2 ** 10 }}": "1024",
            "{% set ns = namespace(n=0) %}{% for i in range(5) %}"
            "{% set ns.n = ns.n + i %}{% endfor %}{{ ns.n }}": "10",
            "{{ 'a'|center(5) }}|": "  a  |",
            # Large numbers passed to a call are fine (review finding 3)
            "{{ '%d'|format(1795282110) }}": "1795282110",
            "{{ 'a' ~ 1 ~ none ~ 2.5 }}|{{ 'a' + 'b' }}{{ 1 + 2 }}"
            "{{ [1] + [2] }}": "a1None2.5|ab31, 2",
            "{{ 0.425|pct(1) }}": "42.5%",
            "{{ '{:,}'.format(1795282110) }}": "1,795,282,110",
            "{% macro m(s) %}{{ s + 1 }}{% endmacro %}{{ m(200000) }}":
            "200001",
            "{{ '%.0f mm'|format(250000.4) }}": "250000 mm",
            "{{ 1795282110|string|length }}": "10",
            # A template's own lists and dicts (finding 4)
            "{% set xs = [] %}{% for i in range(3) %}"
            "{% set _ = xs.append(i) %}{% endfor %}{{ xs|join(',') }}":
            "0,1,2",
            "{% set d = {'a': 1} %}{% set _ = d.update({'b': 2}) %}"
            "{{ d.pop('a') }}{{ d.setdefault('c', 3) }}{{ d|length }}": "132"}
    got = {t: jj.render(t, {}) for t in fine}
    check("...ordinary use still works", got == fine, got)
    t0 = time.thread_time()        # (the processor's, as the limit is)
    try:
        jj.render("{% for a in range(1000) %}{% for b in range(1000) %}"
                  "{% for c in range(1000) %}{% endfor %}{% endfor %}"
                  "{% endfor %}", {}, seconds=0.3)
        stopped = False
    except jj.TemplateTimeout:
        stopped = True
    check("a loop that runs too long stops itself",
          stopped and time.thread_time() - t0 < 1. and sys.gettrace() is None,
          time.thread_time() - t0)
    # The limit counts the processor's time, not the clock's: a template
    # that waits (a slow, busy computer: here, a filter that sleeps past
    # the limit) isn't stopped for it
    def nap(v):
        time.sleep(0.5)
        return v
    try:
        waited = jj.render("{{ nap(1) }}{% for i in range(3) %}{{ i }}"
                           "{% endfor %}", {"nap": nap}, seconds=0.3)
    except jj.TemplateError as e:
        waited = repr(e)
    check("...waiting isn't work: a render that only waits past the limit "
          "finishes", waited == "1012", waited)
    big = {
        "a list of lists printed": "{% set x=[1]*20000 %}"
                                   "{% set y=[x]*3000 %}{{ y }}",
        "...joined to a text": '{% set y = [[0]*100000]*400 %}'
                               '{% set z = y ~ "" %}{{ z|length }}',
        "...built by a loop": "{% set y=[] %}{% for i in range(1000) %}"
                              "{% set _=y.append([0]*90000) %}{% endfor %}",
        "a width after a name": '{{ ("%(a)30000000d" % {"a":1})|length }}',
        "a width from a value": '{{ "{:>{}}".format("x", 30000000) }}',
        "...lists written inside lists": "{% set a=['xxxxxxxxxx']*9000 %}"
        "{% set b=[a,a,a,a,a,a,a,a,a,a] %}{% set c=[b,b,b,b,b,b,b,b,b,b] %}"
        "{% set d=[c,c,c,c,c,c,c,c,c,c] %}{{ (d|string)|length }}",
        "...joined by a text's method": "{% set a=['xxxxxxxxxx']*9000 %}"
        "{% set b=[a,a,a,a,a,a,a,a,a,a] %}{% set c=[b,b,b,b,b,b,b,b,b,b] %}"
        "{{ ','.join(c|map('string'))|length }}",
        "a format text of thousands of %(": '{{ ("%(" * 50000) % 1 }}',
        "a width behind an odd name": "{{ ('%(a%b)300000000d' % "
                                      "{'a%b': 5})|length }}",
        "big texts added in a loop": "{% set l=[] %}"
        "{% for i in range(1000) %}{% for j in range(1000) %}"
        "{% set _ = l.append('x'*99000 ~ i ~ j) %}{% endfor %}{% endfor %}",
        "...a namespace's list grown by +": "{% set ns=namespace(a=[]) %}"
        "{% for i in range(1000) %}{% set ns.a = ns.a + ['x'*99000 ~ i] %}"
        "{% endfor %}",
        "...one big text per item under |map": "{{ (('x,'*50000).split(',')"
        "|map('center', 9000)|list)|length }}",
        "...handed to .format": "{% set a=['xxxxxxxxxx']*9000 %}"
        "{% set b=[a,a,a,a,a,a,a,a,a,a] %}{% set c=[b,b,b,b,b,b,b,b,b,b] %}"
        "{{ '{}'.format(c)|length }}",
    }
    for what, text in big.items():
        t0 = time.thread_time()
        try:
            jj.render(text, {})
            refused = False
        except jj.TemplateError:
            refused = True
        check(f"too big, refused before it's built: {what}",
              refused and time.thread_time() - t0 < 3.,
              time.thread_time() - t0)
    # The limits are for what a template builds, not what it reads: the
    # printer's own values are as big as they are
    conf = {f"s{i}": {"gcode": "x" * 1000, "n": i} for i in range(150)}
    ctx = {"printer": {"configfile": {"settings": conf}}}
    try:
        got = jj.render(
            "{{ printer.configfile.settings.get('s3').n }} "
            "{{ printer.configfile.settings.keys()|list|length }} "
            "{% set ns = namespace(c=printer.configfile.settings) %}"
            "{{ ns.c.s5.n }} {{ printer.configfile.settings|length }}", ctx)
    except jj.TemplateError as e:
        got = repr(e)
    check("a big value of the printer's is read as ever (.get, .keys, "
          "kept in a namespace)", got == "3 150 5 150", got)
    try:
        got = jj.render('{{ \'{"a": "%s", "b": {"c": %d}}\'|format("x", 3) }}',
                        {})
    except jj.TemplateError as e:
        got = repr(e)
    check("a JSON body through |format: its braces are only text",
          got == '{"a": "x", "b": {"c": 3}}', got)
    # The fourth review round: one call the render can't interrupt, lists
    # nested by doubling, results as big as count times size, bytes, what
    # a block or a chain of filters builds, what Jinja works out as it
    # reads the template
    S = '{% set s = "x"*90000 %}'
    NEST = ('{% set ns=namespace(a=[1],b=[1]) %}{% for i in range(N) %}'
            '{% set ns.a=[ns.a,ns.a] %}{% set ns.b=[ns.b,ns.b] %}'
            '{% endfor %}')
    more = {
        "round's places": '{{ 1|round(30000000,"ceil") }}',
        "...negative": '{{ 5|round(-100000000) }}',
        "...by name": '{{ 5|round(precision=-100000000) }}',
        "lists doubled, compared": NEST.replace("N", "40")
        + '{{ ns.a==ns.b }}',
        "...printed in their namespace": NEST.replace("N", "26")
        + '{{ ns }}',
        "...written in the template": "{% set a=[1] %}"
        + "{% set a=[a,a] %}" * 40 + "{% set b=[1] %}"
        + "{% set b=[b,b] %}" * 40 + "{{ a==b }}",
        "...as tuples": "{% set a=(1,) %}" + "{% set a=(a,a) %}" * 40
        + "{% set b=(1,) %}" + "{% set b=(b,b) %}" * 40 + "{{ a==b }}",
        "a % format naming one text 9000 times":
        S + '{{ (("%(a)s"*9000) % {"a": s})|length }}',
        "...and .format": S + '{{ ("{0}"*9000).format(s)|length }}',
        "a text joined letter by letter":
        '{{ ("x"*5000).join("y"*99000)|length }}',
        "...by the filter": '{{ ("y"*99000)|join("x"*5000)|length }}',
        "replace by name":
        '{{ ("x"*99000)|replace(old="x",new="y"*5000)|length }}',
        "replace of a number": '{{ ("1"*99000)|replace(1,"y"*5000)|length }}',
        "translate": '{{ ("x"*99000).translate({120:"y"*5000})|length }}',
        "expandtabs": '{{ ("\\t"*5000).expandtabs(99999)|length }}',
        "indent of many lines":
        '{{ ("\\n"*5000)|indent(99999,blank=true)|length }}',
        "tojson's indent": '{{ ([1]*5000)|tojson(indent=99999)|length }}',
        "wordwrap's own text":
        '{{ ("x "*40000)|wordwrap(1,wrapstring="y"*5000)|length }}',
        "a padded text per item": '{{ ([1]*99000)|map("center",999)'
                                  '|join|length }}',
        "bytes": '{{ ("x".encode()*500000000)|length }}',
        "...from a number": '{{ (1).to_bytes(500000000,"big")|length }}',
        "a {% set %} block of big texts": S + '{% set x %}'
        '{% for i in range(1000) %}{% for j in range(1000) %}{{ s ~ j }}'
        '{% endfor %}{% endfor %}{% endset %}{{ x|length }}',
        "lists made by a chain of filters":
        '{{ ([range(1000)]*50000)|map("list")|list|length }}',
        "...by |batch": '{{ range(1000)|batch(1)|map("batch",99999,0)'
                        '|map("list")|list|length }}',
        "...taken in by |sort": '{{ range(1000)|batch(1)'
        '|map("batch",99999,0)|map("list")|sort|length }}',
        "texts just under a thousand characters": "{% set l=[] %}"
        "{% for i in range(1000) %}{% for j in range(90) %}"
        '{% set _=l.append("😀"*999 ~ i ~ j) %}{% endfor %}{% endfor %}',
        "worked out as the template is read":
        '{% set a="x"|center(99999)|list %}' * 40,
        "brackets 300 deep": "{{ " + "(" * 300 + "1" + ")" * 300 + " }}",
        "a format of a hundred thousand zeros":
        '{% set f = "%" ~ "0"*99998 %}{{ f % 1 }}',
    }
    more.update({
        "a sum of lists": '{% set l=[] %}{% set o=[l]*50000 %}'
        '{% set _=l.extend([1]*90000) %}{{ o|sum(start=[])|length }}',
        "a slow test per item, a hundred thousand times":
        '{{ ([1]*99999)|reject("in",[2]*99999)|list|length }}',
        "a name of a hundred thousand parts":
        '{{ ([1]*2000)|map(attribute="a."*49999)|list|length }}',
        "a list extended by |batch's fill": '{% set l=[] %}'
        '{% for i in range(1000) %}'
        '{% set _=l.extend([1]|batch(99999,0)) %}{% endfor %}',
        "a split kept at every depth of a macro": '{% set s="😀,"*49999 %}'
        '{% macro m(n) %}{% set x=s.split(",") %}{% if n %}{{ m(n-1) }}'
        '{% endif %}{% endmacro %}{{ m(150) }}',
        "220 numbers added in one line": "{{ " + "+".join(["1"] * 220)
        + " }}",
        "101 ifs inside each other": "{% if 1 %}" * 101 + "x"
        + "{% endif %}" * 101,
        "big texts kept at every depth of a macro": '{% macro m(n) %}'
        '{% set x = "😀"*99990 %}' + "".join(
            '{%% set y%d = x ~ "%d" %%}' % (i, i) for i in range(12))
        + '{% if n %}{{ m(n-1) }}{% endif %}{% endmacro %}{{ m(150) }}',
        "splits of a text just under the longest message, kept at "
        "every depth of a macro": '{% set x = "😀"*9990 ~ "z" ~ "😀"*9990 %}'
        '{% macro m(n) %}' + "".join(
            '{%% set y%d = x.split("z") %%}' % i for i in range(100))
        + '{% if n %}{{ m(n-1) }}{% endif %}{% endmacro %}{{ m(150) }}',
        "a name of ninety thousand parts in sort's own place":
        '{{ range(100)|sort(false,false,"a,"*45000)|list|length }}',
        "...in join's": '{{ ([1]*100)|join(",","a."*45000)|length }}',
        "...in unique's": '{{ ([1]*100)|unique(false,"a."*45000)|list'
                          '|length }}',
        "...in max's": '{{ ([1]*100)|max(false,"a."*45000) }}',
        "...in sum's": '{{ ([1]*100)|sum("a."*45000) }}',
        "short texts by the million": '{% set l=[] %}'
        '{% for i in range(1000) %}{% set m=[] %}{% set _=l.append(m) %}'
        '{% for j in range(1000) %}{% set _=m.append("😀"*199) %}'
        '{% endfor %}{% endfor %}',
    })
    for what, text in more.items():
        t0 = time.thread_time()
        try:
            jj.render(text, {})
            refused = False
        except jj.TemplateError:
            refused = True
        check(f"refused, quickly: {what}",
              # (3 seconds of work; GitHub's computers look up later)
              refused and time.thread_time() - t0 < (
                  6 if os.environ.get("CI") else 3.5),
              time.thread_time() - t0)
    ctx = {"job": {"file": "a.gcode", "progress": 42, "history": [
        {"filename": "f%d.gcode" % i, "blob": "z" * 3000}
        for i in range(50)]},
        "settings": {"k%d" % i: {"g": "x" * 1000} for i in range(100)}}
    body = '{"chat_id": 123456789, "text": "a.gcode"}'
    fine = {
        '{{ \'{"chat_id": 123456789, "text": "%s"}\' % job.file }}': body,
        '{{ \'{"chat_id": 123456789, "text": "%s"}\'|format(job.file) }}':
        body,
        '{{ "**%d%%** done" % job.progress }}': "**42%** done",
        '{{ "{}% *left*".format(3) }}': "3% *left*",
        '{{ "%d%% 2026-12-22" % 5 }} {{ "%d%% 1200 g" % 5 }}':
        "5% 2026-12-22 5% 1200 g",
        '{{ "%d%%(50%% off)" % 5 }}': "5%(50% off)",
        '{{ job.history|join(", ", attribute="filename")|length }}': "538",
        '{% for i in range(64) %}{% set v = settings.get("k1", settings) %}'
        '{% set d = dict(settings) %}{% endfor %}ok': "ok",
        '{% set ns = namespace(t="", l=[]) %}{% for i in range(300) %}'
        '{% set ns.t = ns.t ~ "line %d of the message, eighty characters '
        'long or so ..............................\\n" % i %}'
        '{% set ns.l = ns.l + [i] %}{% endfor %}{{ ns.l|length }}': "300",
        '{{ 3.14159|round(2) }} {{ 1234.5|round(-2) }} {{ 7|round }}':
        "3.14 1200 7",
        '{{ job.history|map(attribute="filename")|list|length }} '
        '{{ job.history|map(attribute="filename")|sort|first }} '
        '{{ range(5)|map("string")|join("-") }}': "50 f0.gcode 0-1-2-3-4",
        '{% set x %}{% for i in range(3) %}{{ i }},{% endfor %}{% endset %}'
        '{{ x }}': "0,1,2,",
        '{% macro m(a) %}[{{ a }}]{% endmacro %}{{ m(1) }}{{ m("b") }}':
        "[1][b]",
        '{{ [[1,2],[3,4]]|map("sum")|list }} {{ {"a":[1,2]}.a|last }} '
        '{{ (1,2)|sum }}': "3, 7 2 3",
        '{{ "%(n)s is %(p)d%%" % {"n": "x", "p": 5} }} '
        '{{ "{a:>5}|{:03d}".format(7, a="q") }}': "x is 5%     q|007",
        '{% for k, v in {"a":1}.items() %}{{ k }}{{ v }}{% endfor %}'
        '{% set a, b = 1, 2 %}{{ a + b }}': "a13",
    }
    fine.update({
        # What the render was given is kept by reference: counted as one
        '{% set ns=namespace(l=[]) %}{% for i in range(1000) %}'
        '{% set ns.l=ns.l+[{"i":i,"n":"name %d"%i,"t":"a","m":"PLA",'
        '"c":[1,2]}] %}{% endfor %}{{ ns.l|length }}': "1000",
        '{% for i in range(40) %}{% for name, d in [("a", settings), '
        '("b", {})] %}{% endfor %}{% endfor %}ok': "ok",
        '{% for i in range(40) %}{% set x = settings.values()'
        '|selectattr("g")|list %}{% set y = settings.values()'
        '|map(attribute="g")|list %}{% endfor %}ok': "ok",
        '{% set ns=namespace(l=[]) %}{% for i in range(20) %}'
        '{% for h in job.history %}{% set ns.l = ns.l + [h] %}{% endfor %}'
        '{% endfor %}{{ ns.l|length }}': "1000",
        '{% set l=[1] %}{% set _=l.extend(l|select) %}{{ l|length }}': "2",
        # A long text given to a filter isn't a name (only a.b.c is)
        '{% set long = "x" * 250 %}{{ ["a","x"]|select("in", long)|list }} '
        '{{ ["a","b"]|join(long)|length }} '
        '{{ job.history|selectattr("filename", "equalto", long)|list|length }}':
        "x 252 0",
        '{{ [[1,2],[3]]|sum(start=[]) }} '
        '{{ [{"w":[1]},{"w":[2,3]}]|map(attribute="w")|sum(start=[])|length }}':
        "1, 2, 3 3",
        '{% set m = "word " * 1000 %}{% for i in range(200) %}'
        '{{ m.split(" ")[i]|length }}{% endfor %}': "4" * 200,
        '{% set l=[] %}{% set _=l.append(l) %}hi': "hi",
        '{{ [1,2,3]|sum }} {{ [1.5,2]|sum(start=1) }} '
        '{{ "a,b".split(",")|length }} {{ {"a":1}.copy().a }} '
        '{{ [3,1,2]|select("odd")|list }} {{ [1,2]|reject("in",[2])|first }}':
        "6 4.5 2 1 3, 1 1",
    })
    t0 = time.thread_time()
    got = {}
    for t in fine:
        try:
            got[t] = jj.render(t, ctx)
        except jj.TemplateError as e:
            got[t] = repr(e)
    wrong = {t: got[t] for t in fine if got[t] != fine[t]}
    check("...in no time (a namespace's list grown a thousand times "
          "isn't counted over from the start each time)",
          time.thread_time() - t0 < 1.5, time.thread_time() - t0)
    check("...and ordinary templates on big values still work (JSON "
          "bodies, %% beside other signs, join by attribute, .get and "
          "dict() in a loop, a message built in a namespace, blocks, "
          "macros)", not wrong, wrong)
    seen = []
    view = jj.View(lambda p: seen.append(1) or 5, lambda p: False,
                   lambda p: None, [], "job")
    try:
        jj.render("{% for a in range(1000) %}{% for b in range(1000) %}"
                  "{% if job.layer %}{% endif %}{% endfor %}{% endfor %}",
                  {"job": view})
        stopped = False
    except jj.TemplateError:
        stopped = True
    got = jj.render("{% for a in range(500) %}{{ job.layer }}{% endfor %}",
                    {"job": view})
    check("a loop reading one of pushraker's values without end stops at "
          f"{jj.MAX_LOOKS} (each is worked out on Moonraker's thread); "
          "500 reads are fine", stopped and len(seen) <= jj.MAX_LOOKS + 600
          and got == "5" * 500, (stopped, len(seen)))
    out, kept = jj.render_vars(
        NEST.replace("N", "16") + '{% set priority = ns.a %}'
        '{% set topic = "t" %}hi', {})
    check("a variable set to a list of lists isn't handed on as a setting "
          "(the others are)", out == "hi" and kept.get("topic") == "t"
          and "priority" not in kept, list(kept))
    t0 = time.thread_time()
    try:
        got = jj.render("{% set o=[] %}{% for i in range(1000) %}"
                        "{% set _=o.append(i) %}{% endfor %}{{ o|length }}",
                        {})
    except jj.TemplateError as e:
        got = repr(e)
    fine2 = {
        "{{ 'a' ~ nope.x }}": "an/a",
        "{% set ns=namespace(t='') %}{% for i in range(1000) %}"
        "{% for j in range(2) %}{% set ns.t = ns.t ~ 'item ' ~ i ~ ';' %}"
        "{% endfor %}{% endfor %}{{ ns.t|length > 15000 }}": "yes",
        "{% set ns=namespace(a=[]) %}{% for i in range(500) %}"
        "{% set ns.a = ns.a + ['line ' ~ i] %}{% endfor %}"
        "{{ ns.a|length }}": "500"}
    got2 = {}
    for t in fine2:
        try:
            got2[t] = jj.render(t, {})
        except jj.TemplateError as e:
            got2[t] = repr(e)
    check("~ writes a value as it writes itself (n/a for nothing); a long "
          "text or list built up line by line is fine", got2 == fine2, got2)
    check("a thousand appends: as quick as ever", got == "1000"
          and time.thread_time() - t0 < 0.5, (got, time.thread_time() - t0))
    check("a render that never got its turn isn't a template that ran too "
          "long", not issubclass(jj.TemplateBusy, jj.TemplateTimeout)
          and issubclass(jj.TemplateBusy, jj.TemplateError))
    # Inside one line too: filters over a long list never reach the next
    # line of the template, where the tracer looks
    t0 = time.thread_time()
    try:
        jj.render("{% set a = ['a'] * 50000 %}{{ a" + "|map('upper')"
                  "|map('lower')" * 40 + "|map('length')|sum }}", {},
                  seconds=0.3)
        stopped = False
    except jj.TemplateTimeout:
        stopped = True
    check("...filters over a long list too", stopped
          and time.thread_time() - t0 < 1.5, time.thread_time() - t0)
    # A format text of "{" and colons: read once, not once per colon (a
    # search nothing can stop, so Moonraker itself waited for it)
    t0 = time.monotonic()
    try:
        jj.render("{{ ('{' ~ ':' * 60000)|format }}", {})
    except jj.TemplateError:
        pass
    check("a format text of thousands of colons is checked at once",
          time.monotonic() - t0 < 1., time.monotonic() - t0)

    # A When that runs too long: not checked again until it's changed
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    loop_when = "printer.extruder.temperature > 0"
    server, c = make({}, {"custom_slow": [("ntfy", ntfy, False)]})
    c.settings = dict(c.settings or {}, custom=[dict(
        pn.cfgmod.CUSTOM_DEFAULT, name="slow", when=loop_when)])
    calls = []
    real = c._render

    async def slow_render(text, ctx):
        calls.append(text)
        raise jj.TemplateTimeout("took longer than 1.5 seconds")
    c._render = slow_render
    await c._custom_check()
    await c._custom_check()
    check("a When that timed out isn't checked again", len(calls) == 1,
          len(calls))
    c.settings["custom"][0]["when"] = "true"
    c._render = real
    await c._custom_check()
    check("...until it's changed", "slow" in c._custom_was,
          c._custom_was)

    # One the computer was too busy for: not looked at every 5 seconds
    # again, but later, twice as long each time; at once when changed
    calls.clear()
    c._custom_was["slow"] = False
    clock = [1000.]
    real_time = pn.time
    pn.time = types.SimpleNamespace(**{k: getattr(time, k) for k in dir(time)
                                 if not k.startswith("__")})
    pn.time.monotonic = lambda: clock[0]
    asked = []

    async def busy_render(text, ctx):
        asked.append(clock[0] - 1000.)
        raise jj.TemplateBusy("wasn't done in 20 seconds")
    c._render = busy_render
    try:
        for _ in range(240):            # 20 minutes, every 5 seconds
            await c._custom_check()
            clock[0] += 5.
        check("a When the computer was too busy for: looked at after 30 "
              "seconds, a minute, two... at most every 5 minutes",
              asked[:5] == [0., 30., 90., 210., 450.] and len(asked) == 7
              and asked[-1] - asked[-2] == 300., asked)
        check("...what it was before is kept (turning true meanwhile is "
              "still news)", c._custom_was.get("slow") is False,
              c._custom_was)
        n = len(asked)
        c.settings["custom"][0]["when"] = "1 == 1"
        await c._custom_check()
        check("...changed: looked at right away", len(asked) == n + 1,
              asked)
        c._render = real
        clock[0] += 31.
        await c._custom_check()
        check("...worked out again: every look counts as before",
              not c._custom_wait and c._custom_was.get("slow") is True,
              (c._custom_wait, c._custom_was))
    finally:
        pn.time = real_time
        c._render = real


async def test_render_thread():
    """A template renders in a worker thread; the print job's values are
    read on the event loop (never half updated), in the template's time
    zone. {% raw %} blocks are kept as written."""
    print("Templates: rendering off the loop")
    reset_world()
    server, c = make({}, {"paused": [("ntfy", FakeService([], "ntfy"),
                                      False)]})
    loop = asyncio.get_running_loop()

    async def in_thread(fn, *args):
        return await loop.run_in_executor(None, fn, *args)
    c.eventloop.run_in_thread = in_thread
    where = []
    real = c._job_base

    def spy(sample):
        where.append(threading.get_ident())
        return real(sample)
    c._job_base = spy
    text = "{{ job.file }}|{% for f in job.filaments %}x{% endfor %}"
    ctx = await c._template_context([text], True)
    got, _sets = await c._render_vars(text, ctx)
    check("job values read on the loop while rendering in a thread",
          got.startswith(pn.SAMPLE_FILE) and where
          and set(where) == {threading.get_ident()}, (got, where))
    # The loop's work for a template counts as the template's: one that
    # keeps the loop busy stops at its 3 seconds of work, like any other
    looks = []

    def heavy(path):
        looks.append(threading.get_ident())
        end = time.thread_time() + .05
        while time.thread_time() < end:
            pass
        return 5
    view = c._live_view(heavy, lambda p: False, lambda p: None, "job")
    t0 = time.thread_time()
    try:
        await c._render_vars("{% for i in range(200) %}{{ job.layer }}"
                             "{% endfor %}", {"job": view})
        ended = "rendered"
    except pn.jj.TemplateTimeout:
        ended = "too long"
    spent = time.thread_time() - t0
    check("values that take long to work out on the loop: the render "
          "stops at its 3 seconds of work", ended == "too long"
          and spent < 5. and set(looks) == {threading.get_ident()},
          (ended, round(spent, 1), len(looks)))
    raw = "a\n{% raw %}\n{% if x %}\n{{ y }}\n{% endraw %}\n" \
        "{% if 1 %}\nb\n{% endif %}"
    check("{% raw %}: kept as written, no blank lines from its tags",
          pn.jj.render(raw, {}) == "a\n{% if x %}\n{{ y }}\nb",
          pn.jj.render(raw, {}))


async def test_current_extruder():
    """extruders.current: the toolhead in use, with all its values;
    grams_full and percent_left from Spoolman."""
    print("extruders.current, grams_full, percent_left")
    reset_world()
    server, c = make({"spoolman_url": "http://spoolman:7912"},
                     {"paused": [("ntfy", FakeService([], "ntfy"), False)]})
    SPOOLS[20] = {"id": 20, "remaining_weight": 640., "initial_weight": 2000,
                  "filament": {"name": "PETG HF", "material": "PETG",
                               "vendor": {"name": "X"}, "weight": 2000}}
    ptc = {"filament_spool_id": [0, 20, 0, 0],
           "filament_type": ["PLA", "PETG", "PLA", "PLA"],
           "filament_exist": [True, True, True, True]}
    STATE["print_task_config"] = ptc
    c._status["print_task_config"] = dict(ptc)
    STATE["toolhead"] = {"extruder": "extruder1"}
    STATE["extruder1"] = {"temperature": 215.0, "target": 215.0}
    await server.handlers["server:klippy_ready"]()
    c._status["print_task_config"] = dict(ptc)
    tpl = ("{{ extruders.current }}|{{ extruders.current.temperature|int }}|"
           "{{ extruders.current.filament.material }}|"
           "{{ extruders.current.filament.material == "
           "extruders.extruder1.filament.material }}|"
           "{{ extruders.current.filament.grams_left|int }}|"
           "{{ extruders.current.filament.grams_full|int }}|"
           "{{ extruders.current.filament.percent_left }}|"
           "{% if extruders.current.filament.percent_left < 50 %}low"
           "{% endif %}")
    out = await c._render_template(tpl)
    check("current: the toolhead in use, its Klipper values and filament; "
          "grams_full and percent_left",
          out == "extruder1|215|PETG|yes|640|2000|32|low", out)
    STATE["toolhead"] = {"extruder": "extruder"}
    out = await c._render_template("{{ extruders.current }}|"
                                   "{{ extruders.current.filament.material }}")
    named = await c._render_template("{{ extruders.current|toolhead }}")
    check("...it follows a tool change; |toolhead names it",
          out == "extruder|PLA" and named == "Toolhead 1", (out, named))
    out = await c._render_template("{{ extruders.percent_left }}")
    check("extruders.percent_left: every toolhead (none without a spool)",
          "32" in out, out)


async def test_now_values():
    """now.*: the time of sending, in the notification's time zone."""
    print("now.*")
    reset_world()
    server, c = make({}, {"paused": [("ntfy", FakeService([], "ntfy"),
                                      False)]})
    import zoneinfo
    c.tz = zoneinfo.ZoneInfo("Europe/Athens")
    text = "{{ event.time }}|{{ event.time.weekday }}|" \
        "{{ event.time.weekday_number }}|{{ event.time.day }}|" \
        "{% if event.time.hour < 24 %}ok{% endif %}"
    ctx = await c._template_context([text])
    got = pn.jj.render(text, ctx)
    at = datetime.datetime.now(c.tz)
    check("event.time: the time, weekday, its number, day, compares as a "
          "number",
          got is not None and got.split("|")[1:] == [
              at.strftime("%A"), str(at.isoweekday()), str(at.day), "ok"]
          and re.fullmatch(r"\d\d:\d\d", got.split("|")[0]), got)
    # The moment it was set off, not when the template reads it
    then = time.time() - 3 * 3600
    ctx = await c._template_context(["{{ event.time }}"],
                                    event={"_at": then})
    want = datetime.datetime.fromtimestamp(then, c.tz).strftime("%H:%M")
    check("event.time: when the notification was set off",
          pn.jj.render("{{ event.time }}", ctx) == want
          and pn.jj.render("{{ event.time.timestamp }}", ctx)
          == str(int(then)))
    check("now.* is gone (event.time)",
          pn.jj.render("{{ now }}", ctx) in ("", "n/a"))


async def test_job_moments():
    """job.time.started (Moonraker's job history, else back from the
    total time) and job.time.sliced (the file's header: PrusaSlicer's in
    UTC, Orca's as written); a past day shows its date."""
    print("job.time.started / sliced")
    reset_world()
    server, c = make({}, {"paused": [("ntfy", FakeService([], "ntfy"),
                                      False)]})
    import zoneinfo
    c.tz = zoneinfo.ZoneInfo("Europe/Athens")
    for name, head in (("orca.gcode", "; HEADER_BLOCK_START\n; generated "
                        "by OrcaSlicer 2.3.0 on 2025-03-20 at 15:39:31\n"),
                       ("prusa.gcode", "; generated by PrusaSlicer 2.8.1+"
                        "linux-x64 on 2025-03-20 at 13:39:31 UTC\n"),
                       ("cura.gcode", ";FLAVOR:Marlin\n;Generated with "
                        "Cura_SteamEngine 5.7.0\n")):
        with open(os.path.join(GCODES, name), "w") as f:
            f.write(head + "G28\n")
    got = {n: c._sliced_at(n) for n in ("orca.gcode", "prusa.gcode",
                                        "cura.gcode")}
    check("sliced: Orca as written, PrusaSlicer in UTC, Cura: none",
          got["orca.gcode"] == datetime.datetime(2025, 3, 20, 15, 39, 31)
          and got["prusa.gcode"] == datetime.datetime(
              2025, 3, 20, 13, 39, 31, tzinfo=datetime.timezone.utc)
          and got["cura.gcode"] is None, got)
    fmt = pn.tp.fmt_value
    check("...a past day shows its date (Prusa's UTC in the time zone)",
          fmt(c._clock_at(got["orca.gcode"]), "") == "2025-03-20 15:39"
          and fmt(c._clock_at(got["prusa.gcode"]), "") == "2025-03-20 15:39",
          (fmt(c._clock_at(got["orca.gcode"]), ""),
           fmt(c._clock_at(got["prusa.gcode"]), "")))
    c._status["print_stats"]["total_duration"] = 3600.
    started = c._started_at()
    check("started: back from the total time without job history",
          started and abs(time.time() - 3600 - started) < 5)

    class Hist:
        class current_job:
            start_time = 1700000000.
    server.extra_components = {"history": Hist()}
    check("...Moonraker's job history when there is one",
          c._started_at() == 1700000000.)
    server.extra_components = {}
    today = c._clock_at(time.time() - 60)
    check("...today: just the time", re.fullmatch(r"\d\d:\d\d",
                                                    fmt(today, "")),
          fmt(today, ""))


async def test_history_table():
    """Today's Moonraker (since 2024) keeps its job history in a table:
    no list of ids, the ids are numbers, a text is read as hexadecimal."""
    print("Job history: today's Moonraker, a table and no list of ids")
    reset_world()
    server, c = make({}, {})
    now = time.time()
    jobs = {n: {"filename": "old.gcode", "status": "completed",
                "start_time": now - 9000 + n, "end_time": now - 8000 + n}
            for n in range(1, 16)}
    jobs[16] = {"filename": "part.gcode", "status": "cancelled",
                "start_time": now - 700, "end_time": now - 600}
    jobs[17] = {"filename": "part.gcode", "status": "completed",
                "start_time": now - 500, "end_time": now - 120}

    class Cursor:
        def __init__(self, rows):
            self.rows = rows

        async def fetchone(self):
            return self.rows[0] if self.rows else None

        async def fetchall(self):
            return list(self.rows)

    class Table:
        async def execute(self, sql, params=()):
            n = int(params[0]) if params else 1
            return Cursor([(i,) for i in sorted(jobs, reverse=True)[:n]])

    class HistNow:
        history_table = Table()
        current_job_id = None

        async def get_job(self, job_id):
            if isinstance(job_id, str):
                job_id = int(job_id, 16)
            return dict(jobs[job_id]) if job_id in jobs else None
    server.extra_components = {"history": HistNow()}
    try:
        check("the file of the last job", await c._last_job_file()
              == "part.gcode", await c._last_job_file())
        job = await c._history_end("", "part.gcode")
        check("a print's end without its id: the newest of that file "
              "(job 17 isn't read as 0x17)",
              job and job["status"] == "completed", job)
        job = await c._history_end("", "part.gcode", second=True)
        check("...and the one before it",
              job and job["status"] == "cancelled", job)
        check("...by its id as before",
              (await c._history_end("000010", "part.gcode") or {}).get(
                  "status") == "cancelled")
        check("the newest job's id isn't known before it is read",
              c._history_id(True) == "", c._history_id(True))
        await c._history_look()
        check("...and is once read, as get_job takes it",
              c._history_id(True) == "000011", c._history_id(True))
        check("...never for a print in progress", c._history_id() == "")
        HistNow.current_job_id = 18
        check("a job in progress: its own id", c._history_id() == "000012"
              and c._history_id(True) == "000012", c._history_id(True))
        HistNow.current_job_id = None
        check("...which stays the newest once it is over",
              c._history_id(True) == "000012", c._history_id(True))
        told = []

        async def unseen(ps_, ago):
            told.append(ago)
        c._report_unseen = unseen
        await c._report_unseen_end({"state": "complete",
                                    "filename": "part.gcode"})
        check("a print that ended unseen: how long ago, from the table",
              len(told) == 1 and told[0] is not None
              and 100 < told[0] < 140, told)
    finally:
        server.extra_components = {}


async def test_camera_pictures():
    """A camera's picture: a snapshot, the first frame of an MJPEG stream,
    or a PNG converted; something else says what it was."""
    print("Camera pictures")
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), (200, 10, 10)).save(buf, "JPEG")
    jpeg = buf.getvalue()
    png = io.BytesIO()
    Image.new("RGB", (8, 8), (10, 200, 10)).save(png, "PNG")
    stream = (b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + jpeg +
              b"\r\n--frame\r\nContent-Type: image/jpeg\r\n\r\n" + jpeg)
    files = {}
    for name, data in (("snap.jpg", jpeg), ("stream.mjpg", stream),
                       ("pic.png", png.getvalue()),
                       ("page.html", b"<html>404</html>")):
        files[name] = os.path.join(WORK, name)
        with open(files[name], "wb") as f:
            f.write(data)
    # The camera: a small web server (cameras are read over http(s) only)
    import threading
    from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
    served = {n: open(p, "rb").read() for n, p in files.items()}

    class Cam(BaseHTTPRequestHandler):
        def do_GET(self):
            name = self.path.lstrip("/")
            self.send_response(200)
            self.end_headers()
            if name == "slow":
                # A stream that trickles a byte at a time, never a picture
                try:
                    for _ in range(200):
                        self.wfile.write(b"x")
                        self.wfile.flush()
                        time.sleep(0.05)
                except OSError:
                    pass
                return
            self.wfile.write(served.get(name, b""))

        def log_message(self, *a):
            pass
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Cam)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}/"
    got = {n: pn.PushNotifications._read_picture(base + n) for n in files}
    check("a snapshot as it is", got["snap.jpg"][0] == jpeg)
    check("a stream: its first frame", got["stream.mjpg"][0] == jpeg)
    check("a PNG: converted", (got["pic.png"][0] or b"")[:2] == b"\xff\xd8")
    check("something else: what it starts with", got["page.html"][0] is None
          and "<html>404" in got["page.html"][1], got["page.html"])
    # A notification's camera picture that can't be read: no stand-in
    # picture, the reason for the text
    reset_world()
    server, c = make({}, {"paused": [("ntfy", FakeService([], "ntfy"),
                                      False)]})
    path = c._fetch_snapshot_sync(quiet=True,
                                  url=base + "page.html")
    check("unreadable camera: no picture, and why",
          path == "" and "<html>404" in getattr(path, "why", ""),
          (path, getattr(path, "why", None)))
    path = c._fetch_snapshot_sync(quiet=True,
                                  url=base + "snap.jpg")
    check("readable camera: its own picture",
          path and open(path, "rb").read() == jpeg)
    if path:
        shutil.rmtree(os.path.dirname(path), ignore_errors=True)
    data, why = pn.PushNotifications._read_picture("file://" + files["snap.jpg"])
    check("a file:// address isn't read", data is None and "http" in why, why)
    got = [pn.PushNotifications._read_picture(u)[1] for u in (
        "rtsp://cam/live", "rtsps://cam/live", "http://cam/live.m3u8",
        "webrtc://cam/live")]
    check("RTSP without the FFmpeg plugin: names the plugin; HLS and "
          "WebRTC: unsupported", got == [
              pn.i18n.t(pn.NO_FFMPEG), pn.i18n.t(pn.NO_FFMPEG),
              "Error: HLS stream snapshots unsupported.",
              "Error: WebRTC stream snapshots unsupported."], got)
    check("a camera's address in the log: no password, no token",
          pn.cam_shown("rtsps://bblp:1234@10.0.0.5:322/streaming/live/1")
          == "rtsps://10.0.0.5:322/…"
          and pn.cam_shown("http://cam/snap?token=x") == "http://cam/snap?…"
          and pn.cam_shown("rtsp://a:P@ss@10.0.0.5/live")
          == "rtsp://10.0.0.5/…"
          and pn.cam_shown("rtsp://a:pa/s#s@host/live") == "the camera"
          and pn.cam_shown("rtsp://10.0.0.5:554/user=admin&password=S3CRET"
                           "&channel=1") == "rtsp://10.0.0.5:554/…")
    got, why = pn.PushNotifications._read_picture(
        "http://admin:s3cretPW@127.0.0.1:1/snap.jpg")
    check("an http camera with a login in its address: asked with it (not "
          "read as a port), the password never in what went wrong",
          got is None and "s3cretPW" not in why and "port" not in why, why)
    # On a printer short of memory, FFmpeg isn't started
    real_free, real_on = pn.bootguard.free_mb, c._on_printer
    pn.bootguard.free_mb = lambda: pn.bootguard.MIN_FREE_MB + 10
    c._on_printer = True
    try:
        data, why = c._picture("rtsp://cam/live")
    finally:
        pn.bootguard.free_mb, c._on_printer = real_free, real_on
    check("RTSP on a printer short of memory: not taken, and why",
          data is None and "MB of memory free" in why, why)
    mod = sys.modules[pn.PushNotifications.__module__]
    real, mod.SNAPSHOT_TOTAL = mod.SNAPSHOT_TOTAL, 0.5
    t0 = time.monotonic()
    data, why = await asyncio.get_running_loop().run_in_executor(
        None, pn.PushNotifications._read_picture, base + "slow")
    mod.SNAPSHOT_TOTAL = real
    check("a camera that trickles: given up after the total time",
          data is None and "longer than" in why
          and time.monotonic() - t0 < 2., (why, time.monotonic() - t0))
    httpd.shutdown()

async def test_data():
    """Notification data: {object.field|fmt} tokens from Klipper, job.*
    from pushraker, per-filament slicer settings, n/a for what's missing,
    the preview's sample job, the service's length limit."""
    print("Notification data (templating)")
    reset_world()
    log = []
    ntfy, pover = FakeService(log, "ntfy"), FakeService(log, "pushover")
    STATE["heater_bed"] = {"temperature": 59.6, "target": 60.0, "power": 0.3}
    for n in ("extruder", "extruder1", "extruder2", "extruder3"):
        STATE[n] = {"temperature": 219.8, "target": 220.0, "power": 0.31,
                    "nozzle_diameter": 0.4}
    STATE["fan"] = {"speed": 0.55, "rpm": None}
    STATE["purifier"] = {"exhaust_fan": {"speed": 0.4}, "inner_fan":
                         {"speed": 1.0}, "inner_fan_rpm": 3200}
    STATE["some_addon"] = {"state": "idle", "count": 3, "nested": {"x": 1.5},
                           "unknown": None}
    STATE["tmc2209 stepper_z"] = {"temperature": None, "run_current": 0.8}
    STATE["temperature_sensor cavity"] = {"temperature": 31.0}
    STATE["print_task_config"] = {"extruder_map_table": [2, 0, 1, 3],
                                  "filament_type": ["PETG", "PLA", "PLA", "NONE"],
                                  "filament_vendor": ["Elegoo", "Bambu", "Bambu", ""],
                                  "filament_exist": [True, True, True, False],
                                  "filament_color_rgba": ["FF0000FF", "FFFFFFFF",
                                                          "000000FF", ""]}
    META["filament_weight"] = [14.3, 0, 3.2]
    with open(os.path.join(GCODES, "Benchy.gcode"), "wb") as f:
        f.write(b"G28\n" * 50 + b"; CONFIG_BLOCK_START\n"
                b"; filament_type = PLA;PETG;PLA\n"
                b"; filament_settings_id = \"PLA Basic @U1\";\"PETG HF\";\"PLA Matte\"\n"
                b"; filament_colour = #FFFFFF;#00FF00;#000000\n"
                b"; nozzle_temperature = 220,250,215\n"
                b"; curr_bed_type = High Temp Plate\n"
                b"; hot_plate_temp = 60,80,55\n"
                b"; cool_plate_temp = 35,35,35\n"
                b"; nozzle_diameter = 0.4\n"
                b"; CONFIG_BLOCK_END\n")
    text = ("Bed {{ printer.heater_bed.temperature|round|int }}/"
            "{{ printer.heater_bed.target|round|int }}°C · "
            "Cavity {{ printer['temperature_sensor cavity'].temperature"
            "|round|int }}°C\n"
            "Filaments: {{ job.filaments }} · {{ job.filaments.materials }} · "
            "{{ job.filaments.count }} · {{ job.extruders }} · "
            "{{ job.filaments.total_grams|round|int }} g\n"
            "F1: {{ job.filament1.name }}, "
            "{{ job.filament1.nozzle_temperature|round|int }}°C, "
            "bed {{ job.filament1.bed_temperature|round|int }}°C, "
            "Ø{{ job.filament1.nozzle_diameter }}, "
            "{{ job.filament1.extruder }}\n"
            "F3 bed: {{ job.filament3.bed_temperature|round|int }} · "
            "F2 colour: {{ job.filament2.color }}\n"
            "T2 loaded: {{ extruders.extruder2.filament.material }}, "
            "{{ extruders.extruder2.filament.name }}\n"
            "Missing: {{ printer.nope.x }} {{ printer.heater_bed.nope }} "
            "{{ job.filament7.name }} · "
            "Power {{ printer.heater_bed.power|pct }}")
    server, c = make({}, {"started": [("ntfy", ntfy, False)],
                          "paused": [("pushover", pover, False)],
                          "progress_50": [("ntfy", ntfy, False)]})
    # Edited templates (contents replace the whole text)
    progress = pn.dflt.default("progress")[1] + (
        "\nProgress {{ job.progress|round|int }}% · "
        "{{ job.time.remaining.default|duration('H:MM') }} · "
        "{{ job.time.remaining.file|duration('M') }} · "
        "{{ job.time.elapsed|duration('HH:MM') }}")
    c.settings = dict(c.settings, templates={
        "started": {"contents": text}, "progress": {"contents": progress}})
    await start_job(server)
    await parts.pause(0.5)
    body = log[0]["body"] if log else ""
    check("Klipper values, formatted",
          "Bed 60/60°C · Cavity 31°C" in body, body)
    check("job.filaments: the filaments the job uses, slicer order, names "
          "from the slicer",
          "Filaments: PLA Basic @U1, PLA Matte · PLA, PLA · 2 · "
          "extruder1, extruder2 · 18 g" in body, body)
    check("per-filament slicer settings (slicer numbering, plate-type bed), "
          "the extruder from the toolhead map",
          "F1: PLA Basic @U1, 220°C, bed 60°C, Ø0.4, extruder2" in body, body)
    check("the filament loaded in an extruder (print_task_config)",
          "T2 loaded: PLA, Bambu PLA" in body, body)
    check("a filament the job doesn't use still has its slicer values",
          "F3 bed: 55 · F2 colour: #00FF00" in body, body)
    check("unavailable values read n/a",
          "Missing: n/a n/a n/a · Power 30%" in body, body)
    # Used: the slicer's per-filament usage, not every project filament
    # or every toolhead the printer mapped
    st = pn.tp.slicer_settings(b"; filament used [mm] = 4796.1, 0.00, 1073.2"
                               b"\n; filament used [g] = 14.30, 0.00, 3.20\n"
                               b"; filament_type = PLA;PETG;PLA\n")
    saved = (c._job_slicer, c._job_tools, c._job_weights)
    c._job_slicer, c._job_tools, c._job_weights = st, {0, 1, 2, 3}, {}
    fl = c._filaments()
    check("filaments in the project but not printed aren't used (slicer's "
          "filament used [g])",
          [f["index"] for f in fl if f["used"]] == [0, 2]
          and [f["grams"] for f in fl] == [14.3, None, 3.2],
          [(f["index"], f["used"], f["grams"]) for f in fl])
    c._job_slicer, c._job_tools, c._job_weights = saved
    out = await c._render_template(
        "{{ extruders.names }} | {{ extruders.names|toolhead('T#') }} | "
        "{{ extruders.count }} | {{ extruders.materials }} | "
        "{{ extruders.temperatures|map('round')|map('int')|join(', ') }} | "
        "{{ job.extruders.names|toolhead('Toolhead #') }} | "
        "{{ job.extruders.count }} | "
        "{{ job.filament1.extruder|toolhead('Tool #') }}")
    check("extruders.*: every toolhead (an empty one has no material); "
          "job.extruders: the ones the print job uses; toolhead name formats",
          out == "extruder, extruder1, extruder2, extruder3 | T1, T2, T3, T4 "
          "| 4 | PETG, PLA, PLA | 220, 220, 220, 220 | Toolhead 2, Toolhead 3 "
          "| 2 | Tool 3", out)
    # Jinja templates: printer.* (Klipper), job, extruders, machine
    tpl = ("{{ machine.name }} {{ machine.model }}\n"
           "{{ printer.extruder1.temperature|round(0) }} "
           "{{ printer.heater_bed.target }}\n"
           "{% if job.filaments.count > 1 %}{{ job.filaments.count }} "
           "filaments: {{ job.filaments.names }}{% endif %}\n"
           "{% for f in job.filaments %}{{ f.extruder|toolhead('T#') }} "
           "{{ f.material }}{% if not loop.last %}, {% endif %}{% endfor %}\n"
           "{{ extruders.names|toolhead('T#') }} | {{ extruders.count }} | "
           "{{ extruders.extruder1.filament.material }}\n"
           "{% for e in extruders %}{{ e.name }}={{ e.temperature|round(0) }}"
           " {% endfor %}\n"
           "{{ job.nothing }} {{ printer.nothing.x }}{# a comment #}")
    out = await c._render_template(tpl)
    check("Jinja: printer.* from Klipper, job, extruders, machine; loops, "
          "ifs, filters; a missing value reads n/a; comments print nothing",
          out == "U1 Snapmaker U1\n220 60\n2 filaments: PLA Basic @U1, PLA "
          "Matte\nT3 PLA, T2 PLA\nT1, T2, T3, T4 | 4 | PLA\nextruder=220 "
          "extruder1=220 extruder2=220 extruder3=220 \nn/a n/a", out)
    bad = None
    try:
        await c._render_template("{% if job.file %}\n{{ job.file + }}")
    except pn.jj.TemplateError as e:
        bad = str(e)
    check("a mistake says which line", bad is not None
          and bad.startswith("line 2:"), bad)
    check("a # in the format isn't a placeholder; one in the name is",
          pn.tp.placeholders("{job.extruders.names|Toolhead #}") == []
          and pn.tp.placeholders("{job.filament#.extruder|T#}")
          == ["{job.filament#.extruder|T#}"])
    # Progress rows share the Progress row's data
    log.clear()
    META["gcode_start_byte"], META["gcode_end_byte"] = 0, 10000
    c._gcode_bytes = (0, 10000)
    await c._on_status_update({"print_stats": {"print_duration": 1800},
                               "virtual_sdcard": {"file_position": 5200,
                                                  "progress": .52}}, 0)
    await parts.pause(0.4)
    body = log[0]["body"] if log else ""
    check("progress_50 uses the Progress template, with job.progress and "
          "job.time patterns",
          body.startswith("Benchy\n~") and "\nProgress 52% · " in body
          and re.search(r"Progress 52% · \d+:\d\d · \d+ · 00:30$", body), body)
    # The preview: the sample job when none is running, live values
    log.clear()
    await server.handlers["job_state:state_changed"](
        JobEvent.COMPLETE, {}, ps("complete"))
    c._job_active = False
    c._status["print_stats"]["state"] = "complete"
    out = await c._ep_preview(WebRequest("POST", {
        "key": "started", "title": "{{ machine.name }} started",
        "contents":
        "{{ job.file }} {{ job.filaments }} {{ job.filament1.material }} "
        "{{ printer.heater_bed.temperature|round|int }} {{ job.extruders }} "
        "{{ job.filament29.name }} {{ job.filament29.extruder }} "
        "{{ job.time.remaining|duration('H:MM') }}"
        " | {{ job.filaments.materials }} | "
        "{{ job.time.remaining|duration('D days H hours M minutes') }}"
        " | {{ job.queue.remaining }} {{ job.queue.next }} "
        "{{ job.queue.job2.time|duration('H:MM') }}"
        " {{ job.queue.meters }} {{ job.queue.next.meters }}"
        " {{ job.queue.list|lines }}"}))
    check("preview: the sample Benchy for job values, any filament number, "
          "the printer's live values for Klipper objects",
          out["title"] == "U1 started" and
          out["text"] == "3DBenchy_x40_4colour PLA Basic White, PETG HF Black, "
          "TPU 95A Orange, PLA Matte Grey PLA 60 extruder, extruder1, "
          "extruder2, extruder3 PLA Basic White extruder 27:12"
          " | PLA, PETG, TPU, PLA | 1 days 3 hours 12 minutes"
          " | 3 Cable_clips_x12_PETG 2:12 53.4 7.32 Cable_clips_x12_PETG\n"
          "Spool_holder_PLA\nPhone_stand_PLA_TPU"
          and not out["live_job"] and not out["error"], out)
    out = await c._ep_preview(WebRequest("POST", {
        "key": "started", "title": "x",
        "contents": "{{ job.filament#.name }}\n{% if x %}"}))
    check("preview: a # left in a value is pointed out; a mistake says where",
          out["placeholders"] == ["job.filament#.name"] and out["error"]
          and out["error"]["field"] == "contents", out)
    cat = await c._ep_objects(WebRequest("GET"))
    cats = {x["id"]: x for x in cat["categories"]}

    def names(nodes):
        return [n["name"] for n in nodes]
    check("tree: Klipper's own names, the extruders under Toolheads",
          "heater_bed" in names(cats["thermals"]["children"])
          and "temperature_sensor cavity" in names(cats["thermals"]["children"])
          and "extruder" not in names(cats["thermals"]["children"])
          and names(cats["toolheads"]["children"])[:4] == [
              "extruders", "current", "extruder", "extruder1"]
          and "print_task_config" not in str(cat), cats.keys())
    every = cats["toolheads"]["children"][0]
    check("extruders (every toolhead) first under Toolheads: names, count, "
          "Klipper's fields and the filament loaded, as lists",
          names(every["children"])[:2] == ["names", "count"]
          and {"temperatures", "targets", "powers", "nozzle_diameters",
               "filaments", "materials", "vendors", "colors"}
          <= set(names(every["children"]))
          and [f["fmt"] for f in every["children"][0]["formats"]]
          == ["", "Toolhead #", "Tool #", "T#", "line"]
          and every["children"][0]["formats"][1]["label"].startswith(
              "Toolhead 1, Toolhead 2"),
          every)
    cur = cats["toolheads"]["children"][1]
    exprs = []

    def walk(n):
        if n.get("expr"):
            exprs.append(n["expr"])
        for k in n.get("children") or []:
            walk(k)
    walk(cur)
    check("current: the toolhead in use, every value through "
          "extruders.current",
          exprs and all(e.startswith("extruders.current.") for e in exprs)
          and "extruders.current.temperature" in exprs
          and "extruders.current.filament.material" in exprs, exprs)
    ext1 = cats["toolheads"]["children"][3]
    check("an extruder: Klipper's fields, then the filament loaded",
          names(ext1["children"])[-2:] == ["filament", "label"]
          and {"temperature", "target", "power"} <= set(names(ext1["children"]))
          and ext1["children"][0]["token"] == "extruder1.temperature", ext1)
    job = {n["name"]: n for n in cats["job"]["children"]}
    rem = {n["name"]: n for n in job["time"]["children"]}["remaining"]
    check("time: remaining (default first, then alphabetical), elapsed, "
          "estimated, eta, started, sliced",
          names(job["time"]["children"]) == ["remaining", "elapsed",
                                             "estimated", "eta",
                                             "prep", "first_layer",
                                             "prep_took", "prep_usual",
                                             "started", "sliced"]
          and names(rem["children"])[0] == "default"
          and names(rem["children"])[1:] == sorted(names(rem["children"])[1:])
          and [f["label"] for f in rem["children"][0]["formats"]]
          == ["27h 12m", "1 3:12", "27:12", "27:12", "1632", "1d 3h 12m"],
          [f["label"] for f in rem["children"][0]["formats"]])
    check("queue: remaining, list, next, by position, time, eta, grams",
          names(job["queue"]["children"]) == ["remaining", "list", "next",
                                               "#", "time", "eta",
                                               "materials", "grams",
                                               "meters"],
          names(job["queue"]["children"]))
    check("a driver without a temperature isn't offered; nor a value "
          "that isn't there",
          "stepper_z" not in str(cat) and "some_addon.unknown" not in str(cat),
          [c["id"] for c in cat["categories"]])
    check("°C offered after the decimals of temperatures",
          ext1["children"][0].get("degree")
          and not [k for k in ext1["children"] if k["name"] == "power"][0]
          .get("degree"), ext1["children"][0])
    check("filament#: the placeholder, every value as the slicer gives it",
          job["filament#"]["children"][0]["token"] == "job.filament#.name"
          and job["filament#"]["children"][0].get("placeholder"), job["filament#"])

    # Click every value: each token (and each format) the tree offers
    # previews to a value with the sample print job, never n/a
    def leaves(nodes):
        for n in nodes:
            if n.get("token"):
                yield n
            yield from leaves(n.get("children") or [])
    bad = []
    for catg in cat["categories"]:
        for n in leaves(catg["children"]):
            fmts = [f["fmt"] for f in n.get("formats") or []] or [""]
            for fmt in fmts:
                filt = {f["fmt"]: f["filter"] for f in
                        n.get("formats") or []}.get(fmt, "")
                for num in ("1", "29"):
                    tok = "{{ " + n["expr"].replace("#", num) + filt + " }}"
                    got = (await c._ep_preview(WebRequest(
                        "POST", {"key": "started", "title": "",
                                 "contents": tok})))["text"]
                    if got in ("", "n/a") or "n/a" in got:
                        bad.append((tok, got))
    check("every value in the tree previews to a real value", not bad, bad)
    # Every notification's default template previews (its sample event),
    # without a mistake or a missing value; its images
    bad, imgs = [], []
    for key in pn.cfgmod.TEMPLATE_KEYS:
        title, contents = pn.dflt.default(key)
        out = await c._ep_preview(WebRequest("POST", {
            "key": key, "title": title, "contents": contents}))
        if out["error"] or not out["title"] or "n/a" in out["title"] + \
                out["text"]:
            bad.append((key, out))
        for kind in pn.cfgmod.TEMPLATE[key][4]:
            if kind in ("render", "graphic"):
                im = await c._ep_preview_image(WebRequest("POST", {
                    "key": key, "image": kind}))
                if not (im["image"] or "").startswith("data:image/jpeg"):
                    imgs.append((key, kind))
    check("every default template previews, with its sample, no n/a",
          not bad, bad)
    check("...and its render and spool picture", not imgs, imgs)
    # Pushover's 1024-character limit: the body is cut, the data last
    c.settings = dict(c.settings, templates={"paused": {
        "contents": "{{ job.file }}\n" + "x" * 2000}})
    # (a print of its own: a pause after the end of one isn't told)
    await start_job(server)
    await parts.pause(0.2)
    log.clear()
    STATE["print_stats"] = ps("paused")
    await server.handlers["job_state:state_changed"](
        JobEvent.PAUSED, {}, STATE["print_stats"])
    await parts.pause(0.5)
    body = log[-1]["body"] if log else ""
    check("a body over the service's limit is cut (pushover 1024)",
          log and log[-1]["channel"] == "pushover" and len(body) <= 1024
          and body.endswith("…"), len(body))
    # Rendering never blocks a notification: a query that fails
    log.clear()
    c.settings = dict(c.settings, templates={"paused": {
        "contents": "{{ job.file }}\n{{ printer.heater_bed.temperature }}"}})

    async def boom(*_a, **_k):
        raise RuntimeError("klippy gone")
    c._query = boom
    await server.handlers["job_state:state_changed"](
        JobEvent.PAUSED, {}, STATE["print_stats"])
    await parts.pause(0.5)
    check("a failed query: n/a, the notification still goes",
          log and log[-1]["body"].endswith("\nn/a"), log and log[-1]["body"])


class FakeUpdater:
    """A Moonraker update manager entry: its status, and refresh()."""

    def __init__(self, status):
        self.status, self.refreshed = status, 0

    async def refresh(self):
        self.refreshed += 1

    def get_update_status(self):
        return copy.deepcopy(self.status)


class FakeUpdateManager:
    """The Moonraker connector's update_manager (machine.update.refresh
    then machine.update.status over the API); Moonraker refuses the
    refresh while it's updating."""

    def __init__(self, updaters, busy=False):
        self.updaters, self.busy, self.present = updaters, busy, True

    async def status(self, refresh):
        if refresh and not self.busy:
            for u in self.updaters.values():
                await u.refresh()
        return {n: u.get_update_status() for n, u in self.updaters.items()}


async def test_software_updates():
    print("Software updates: Moonraker's update manager, on a schedule")
    import datetime as dt
    from pushraker import updates as upd
    from pushraker import settings as cs
    vinfo = {
        "system": {"configured_type": "system", "package_count": 3},
        "moonraker": {"configured_type": "git_repo", "version": "v0.9.3-40",
                      "remote_version": "v0.9.3-44",
                      "commits_behind_count": 4, "is_valid": True},
        "klipper": {"configured_type": "git_repo", "version": "v0.13.0-1",
                    "remote_version": "v0.13.0-1", "commits_behind": [{}],
                    "is_valid": True},
        "fluidd": {"configured_type": "web", "version": "v1.30.0",
                   "remote_version": "v1.30.0"},
        "mainsail": {"configured_type": "web", "version": "v2.14.0",
                     "remote_version": "v2.15.0", "is_dirty": True},
        "my_plugin": {"configured_type": "git_repo", "version": "v1.0.0",
                      "remote_version": "v1.1.0", "is_valid": False},
    }
    ups, problems = upd.pending(vinfo)
    check("updates: newer versions, commits behind, system packages; in "
          "the order they'd be run (Moonraker after Klipper, system last "
          "but one)", [u["name"] for u in ups] == ["klipper", "system",
                                                   "moonraker"]
          and ups[0]["text"] == "v0.13.0-1 (+1 commit)"
          and ups[1]["text"] == "3 packages"
          and ups[2]["text"] == "v0.9.3-40 → v0.9.3-44 (+4 commits)",
          ups)
    check("...an update Moonraker would refuse is a problem, with why",
          [(p["name"], p["why"]) for p in problems] == [
              ("mainsail", "has local changes"),
              ("my_plugin", "not a valid install")], problems)
    ups2, problems2 = upd.pending(vinfo, ["System", "mainsail"])
    check("...entries left out (any case)",
          [u["name"] for u in ups2] == ["klipper", "moonraker"]
          and [p["name"] for p in problems2] == ["my_plugin"], ups2)
    check("...nothing for an empty or odd answer",
          upd.pending({}) == ([], []) and upd.pending(
              {"x": "?", "y": {"version": "?"}}) == ([], []))
    a, b = "63d6f0145ba851269b9c49386fb27ede3385ee48", "9cc65d93b685"
    git = {"configured_type": "git_repo", "current_hash": a,
           "remote_hash": b}
    check("changes: a git repo on GitHub links the commits between the "
          "installed and the new version (https, ssh, .git or not)",
          upd.changes_url(dict(git, remote_url="https://github.com/"
                               "Klipper3d/klipper.git")) ==
          f"https://github.com/Klipper3d/klipper/compare/{a}...{b}"
          and upd.changes_url(dict(git, remote_url="git@github.com:"
                                   "o/r-1.x")) ==
          f"https://github.com/o/r-1.x/compare/{a}...{b}")
    check("...a web client links its new release",
          upd.changes_url({"configured_type": "web", "owner": "mainsail-crew",
                           "repo_name": "mainsail",
                           "remote_version": "v2.15.0"}) ==
          "https://github.com/mainsail-crew/mainsail/releases/tag/v2.15.0")
    check("...none off GitHub, without both hashes, or the same hash",
          upd.changes_url(dict(git, remote_url="https://gitlab.com/o/r"))
          == "" and upd.changes_url({"configured_type": "git_repo",
                                     "remote_url": "https://github.com/o/r",
                                     "current_hash": a}) == ""
          and upd.changes_url(dict(git, remote_hash=a, remote_url=
                                   "https://github.com/o/r")) == ""
          and upd.changes_url({"configured_type": "web", "owner": "?",
                               "repo_name": "x", "remote_version": "v1"})
          == "")
    ups3, _ = upd.pending({"klipper": dict(
        git, version="v1", remote_version="v2",
        remote_url="https://github.com/Klipper3d/klipper")})
    check("...an update carries its url",
          ups3[0].get("url", "").endswith(f"/compare/{a}...{b}"), ups3)
    check("times and days: read and written one way",
          upd.times_text(upd.parse_times("21:00,9:05  09:05")) ==
          "09:05, 21:00" and upd.parse_days("weekdays") == [0, 1, 2, 3, 4]
          and upd.days_text(upd.parse_days("Monday, fri")) == "mon, fri"
          and upd.days_text(upd.parse_days("sat sun")) == "weekends")
    bad = []
    for fn, arg in ((upd.parse_times, "25:00"), (upd.parse_times, ""),
                    (upd.parse_times, "9"), (upd.parse_days, "someday"),
                    (upd.parse_days, ",")):
        try:
            fn(arg)
            bad.append(arg)
        except ValueError:
            pass
    check("...what isn't a time or a day is refused", not bad, bad)
    tz = dt.timezone(dt.timedelta(hours=-7))
    fri = dt.datetime(2026, 12, 4, 10, 0, tzinfo=tz)    # a Friday
    check("next check: later today, else the next day on the list",
          upd.next_run(fri, [(9, 0), (21, 0)], list(range(7))) ==
          fri.replace(hour=21)
          and upd.next_run(fri, [(9, 0)], [0, 1, 2, 3, 4]) ==
          dt.datetime(2026, 12, 7, 9, 0, tzinfo=tz))

    # Settings: defaults, checked, written; the component's options
    s = cs.defaults("U1")
    check("settings: off by default, 09:00 daily, on changes",
          not s["rows"]["updates"]["enabled"]
          and not s["rows"]["updates"]["email"]
          and (s["update_times"], s["update_days"], s["update_notify"],
               s["update_ignore"]) == ("09:00", "daily", "changes", ""))
    v = cs.validate({"update_times": "21:00, 9:00", "update_days": "Mon, "
                     "Wednesday", "update_notify": "ALWAYS",
                     "update_ignore": "system,  mainsail,system"}, s)
    check("...checked and written one way",
          (v["update_times"], v["update_days"], v["update_notify"],
           v["update_ignore"]) == ("09:00, 21:00", "mon, wed", "always",
                                   "mainsail, system"), v["update_days"])
    fields = []
    for data in ({"update_times": "9 am"}, {"update_days": "never"},
                 {"update_notify": "sometimes"},
                 {"update_ignore": "a b"}):
        try:
            cs.validate(data, s)
        except cs.ConfigError as e:
            fields.append(e.field)
    check("...a wrong one is refused, naming the setting", fields == [
        "update_times", "update_days", "update_notify", "update_ignore"],
          fields)
    path = os.path.join(WORK, "upd.conf")
    with open(path, "w") as f:
        f.writelines(cs.section_lines(v))
    back = cs.parse_section(cs.read_ini(path)["pushraker"],
                            cs.defaults("U1"))
    check("...kept in pushraker.conf", all(
        back[k] == v[k] for k in ("update_times", "update_days",
                                  "update_notify", "update_ignore")))
    # A setting typed with a space before it read as more of the value
    # above: both went to their defaults, and the next save wrote those
    folded = cs._parse_ini("[pushraker]\nformat: 3\nbed_cool_temp: 45\n"
                           "  countdown: 9\nname: a\n  not a setting\n")[0]
    back = cs.parse_section(folded["pushraker"], cs.defaults("U1"))
    check("a setting with a space before it is read, and the one above it",
          (back["countdown"], back["bed_cool_temp"]) == (9, 45),
          (back["countdown"], back["bed_cool_temp"]))
    check("...a value over several lines stays as it is",
          folded["pushraker"]["name"] == "a\nnot a setting")
    check("...a secrets file is read as before", cs._parse_secrets(
        "[pushraker]\nd1.secret: tk\n  topic: x\n", "pushraker")
        == ({"d1.secret": "tk"}, False))
    env = cs.Env()
    hooked = cs.validate({"enabled": True, "push_enabled": False,
                          "webhook_enabled": True,
                          "webhook_url": "https://example.com/hook"}, s)
    check("...the webhook gets it, as every notification (decided 26 Dec)",
          "updates" in cs.webhook_rows(hooked, env)
          and "updates" in cs.webhook_rows(cs.validate(
              {"rows": {"updates": {"email": True}}}, hooked), env)
          and "driver_hot" in cs.webhook_rows(hooked, env))
    on = cs.validate({"enabled": True, "server": "https://ntfy.example.com",
                      "topic": "u1", "rows": {"updates": {"enabled": True}},
                      "update_times": "07:30"}, s)
    opts = cs.render_options(on, env)
    check("...the component gets the schedule when the row is on",
          opts.get("update_times") == "07:30" and "updates" in opts
          and opts.get("update_notify") == "changes"
          and "update_times" not in cs.render_options(cs.validate(
              {"rows": {"updates": {"enabled": False}}}, on), env))

    # The component: one check
    reset_world()
    log = []
    ntfy = FakeService(log, "ntfy")
    server, c = make({}, {"updates": [("ntfy", ntfy, False)]})
    c.rows["updates"] = ("none", c.rows["updates"][1])
    if os.path.exists(c._updates_path):
        os.remove(c._updates_path)
    check("no [update_manager]: nothing to check, the row left off the page",
          await c._check_updates() is False and not log
          and "updates" in c._missing_services())
    entries = {n: FakeUpdater(i) for n, i in vinfo.items()}
    server.extra_components = {"update_manager": FakeUpdateManager(entries)}
    check("...with it, the row shows", "updates" not in c._missing_services())
    sent = await c._check_updates()
    check("a check refreshes each entry first, then sends what it found",
          sent and all(e.refreshed == 1 for e in entries.values())
          and len(log) == 1
          and log[0]["title"] == "⬆️ U1 software updates"
          and log[0]["body"] == (
              "klipper: v0.13.0-1 (+1 commit)\nsystem: 3 packages\n"
              "moonraker: v0.9.3-40 → v0.9.3-44 (+4 commits)\n"
              "mainsail: v2.14.0 → v2.15.0, can't update: has local "
              "changes\nmy_plugin: v1.0.0 → v1.1.0, can't update: not a "
              "valid install"), log and log[0]["body"])
    c.web_ui_url = ""
    c.camera_url = ""
    c._update_links = [{"name": "klipper", "url": "https://x/compare/a...b"},
                       {"name": "system"}]
    check("...links (email, Telegram, Discord, Gotify): what each update "
          "changes", c._links("updates") ==
          [("klipper changes", "https://x/compare/a...b")]
          and c._links("complete") == [])
    from types import SimpleNamespace as NS
    c._update_links = [
        {"name": "klipper", "text": "v1 → v2 (+3 commits)",
         "url": "https://x/compare/a...b"},
        {"name": "mainsail", "text": "v2.14.0 → v2.15.0",
         "url": "https://x/releases/tag/v2.15.0"},
        {"name": "my_plugin", "text": "v1 (+1 commit)", "url": "https://y"},
        {"name": "system", "text": "3 packages"}]
    text = ("klipper: v1 → v2 (+3 commits)\nsystem: 3 packages\n"
            "mainsail: v2.14.0 → v2.15.0")
    _, dbody, _ = c._prepare("updates", NS(channel="discord", email=False),
                             "t", text, None)
    check("...Discord: each line's \"(+3 commits)\" (or its version, with "
          "no commit count) links what it changes; an entry not in the "
          "text gets a link at the end",
          dbody == "klipper: v1 → v2 [(+3 commits)](https://x/compare/a...b)"
          "\nsystem: 3 packages\nmainsail: [v2.14.0 → v2.15.0]"
          "(https://x/releases/tag/v2.15.0)\n\n[my\\_plugin changes]"
          "(https://y)", dbody)
    _, tbody, _ = c._prepare("updates", NS(channel="telegram", email=False),
                             "t", text, None)
    check("...Telegram: the same as HTML links",
          'v1 → v2 <a href="https://x/compare/a...b">(+3 commits)</a>' in tbody
          and "changes</a>" in tbody and tbody.count("<a ") == 3, tbody)
    _, gbody, _ = c._prepare("updates", NS(channel="gotify", email=False),
                             "t", text, None)
    check("...Gotify: Markdown links, line breaks kept",
          "klipper: v1 → v2 [(+3 commits)](https://x/compare/a...b)  \n"
          in gbody, gbody)
    c._update_links = []
    check("...only while the notification is sent", not c._links("updates"))
    check("...notify on changes: the same list again isn't sent",
          await c._check_updates() is False and len(log) == 1)
    entries["fluidd"].status["remote_version"] = "v1.31.0"
    check("...something new is", await c._check_updates() and len(log) == 2
          and "fluidd: v1.30.0 → v1.31.0" in log[1]["body"])
    c.update_notify = "always"
    check("...notify always: every check that finds updates",
          await c._check_updates() and len(log) == 3)
    c.update_notify = "changes"
    for e in entries.values():
        e.status = {"configured_type": "git_repo", "version": "v1",
                    "remote_version": "v1"}
    check("...all up to date: nothing sent, and the memory cleared",
          await c._check_updates() is False and len(log) == 3
          and c._updates_load() == [])
    entries["klipper"].status["remote_version"] = "v2"
    check("...so the next update is new again",
          await c._check_updates() and len(log) == 4)
    c.update_ignore = ["klipper"]
    entries["klipper"].status["remote_version"] = "v3"
    check("...entries left out aren't looked at",
          await c._check_updates() is False and len(log) == 4)
    c.update_ignore = []
    busy = FakeUpdateManager(entries, busy=True)
    server.extra_components = {"update_manager": busy}
    before = entries["klipper"].refreshed
    await c._check_updates()
    check("...no refresh while Moonraker is updating (the last status is "
          "used)", entries["klipper"].refreshed == before
          and "klipper: v1 → v3" in log[-1]["body"])

    # The schedule: due now, sent; while printing, it waits
    server.extra_components = {"update_manager": FakeUpdateManager(entries)}
    entries["klipper"].status["remote_version"] = "v4"
    real_next, real_wake, real_retry = upd.next_run, pn.UPDATE_WAKE, \
        pn.UPDATE_BUSY_RETRY
    pn.UPDATE_WAKE, pn.UPDATE_BUSY_RETRY = 0.1, 0.3
    fire_at = dt.datetime.now().astimezone() + dt.timedelta(seconds=0.1)
    upd.next_run = lambda now, *_a: fire_at if now < fire_at \
        else now + dt.timedelta(days=1)
    c._status["print_stats"] = ps("printing")
    n = len(log)
    task = asyncio.ensure_future(c._update_watch())
    try:
        await parts.pause(0.25)
        check("the schedule: due while printing, it waits", len(log) == n)
        c._status["print_stats"] = ps("complete")
        await parts.pause(0.6)
        check("...and checks once the print job is over",
              len(log) == n + 1 and "klipper: v1 → v4" in log[-1]["body"],
              len(log) - n)
    finally:
        task.cancel()
        upd.next_run = real_next
        pn.UPDATE_WAKE, pn.UPDATE_BUSY_RETRY = real_wake, real_retry

    # Check now (the page's button): at once, sent even when nothing changed
    check_now = c._ep_updates_check
    n = len(log)
    r = await check_now(WebRequest("POST"))
    check("Check now: sends the same list again (a test always brings one)",
          r["sent"] and len(log) == n + 1
          and [u["text"] for u in r["updates"]] == ["v1 → v4"], r)
    c._status["print_stats"] = ps("printing")
    try:
        await check_now(WebRequest("POST"))
        msg = ""
    except Server.error as e:
        msg = str(e)
    c._status["print_stats"] = ps("complete")
    check("...refused while printing", "Not while printing" in msg
          and len(log) == n + 1, msg)
    for e in entries.values():
        e.status = {"configured_type": "git_repo", "version": "v1",
                    "remote_version": "v1"}
    r = await check_now(WebRequest("POST"))
    check("...up to date: nothing sent, and says so",
          not r["sent"] and not r["updates"] and not r["problems"]
          and r["reason"] == "everything is up to date"
          and len(log) == n + 1, r)
    saved_row = c.rows.pop("updates")
    try:
        await check_now(WebRequest("POST"))
        msg = ""
    except Server.error as e:
        msg = str(e)
    c.rows["updates"] = saved_row
    check("...refused with the row off", "turn it on" in msg, msg)


async def run_component_tests():
    for t in (test_order_and_priority, test_failing_destination_holds_nothing,
              test_expiry_and_independence,
              test_rate_limit, test_screen_follow, test_toolhead_labels, test_reconnected,
              test_pushraker_update,
              test_hardware_found,
              test_history,
              test_send_errors,
              test_hh_changes,
              test_fault_dedup, test_fault_once_and_power_loss, test_mmu_errors_out_of_print,
              test_same_preparation_everywhere,
              test_discord_status_card, test_email_card,
              test_email_threads, test_filament_measured, test_filament_alerts,
              test_faults_over_a_job, test_spool_switch, test_ace, test_bmcu_errors, test_file_pauses, test_hook_mid_print, test_pause_reason, test_upcoming_pause, test_prep_time, test_error_index_default, test_mainsail_link, test_file_mode, test_generic_printer, test_status_report, test_time_left, test_calibration, test_gotify, test_image_names, test_fault_emoji, test_fault_texts_per_printer, test_send_gap, test_macro_notify, test_render_thread, test_job_moments, test_current_extruder, test_two_destinations, test_send_reasons_apart, test_macro_topic, test_template_limits, test_now_values, test_queue_line, test_chamber, test_filament_change, test_low_at_job_start, test_backup_order, test_console, test_afc,
              test_driver_hot, test_dryer, test_printer_on, test_bed_cooled, test_history_table, test_pushraker_values, test_incoming_webhooks,
              test_print_by_object,
              test_no_secrets_in_logs, test_config_lines, test_old_names, test_preprint, test_preprint_generic, test_preprint_ahead,
              test_two_fixes, test_more_notifications, test_template_variants, test_templates_sending, test_custom_notifications, test_custom_events, test_camera_pictures,
              test_data, test_old_moonraker, test_page_current_moonraker,
              test_layers_turned_on_late, test_missing_hardware_rows,
              test_creality_layers,
              test_backup_from, test_restore_enables, test_lookup_keeps_saves,
                 test_diagnostics_ready, test_mmus, test_discovered_cameras, test_web_pages, test_unusable_webcams, test_notification_files, test_review_fixes, test_live_api_key,
              test_header_thumbnail, test_file_metadata,
              test_printer_camera_route, test_camera_error_line,
              test_print_recovery, test_dave_printers,
              test_harness_download,
              test_repick_waits,
              test_software_updates):
        if not parts.wanted(t.__name__):
            continue
        try:
            await t()
        except Exception as e:  # report and carry on
            import traceback
            traceback.print_exc()
            check(t.__name__, False, repr(e))
        # let the component's background tasks finish
        await parts.pause(0.2)
    if parts.wanted("test_compat_without_moonraker"):
        test_compat_without_moonraker()
    # (of what these parts sent: one that sends nothing has nothing to say)
    if pn.PARITY_LOG or not parts.some():
        parity_report()


def parity_report():
    """Each notification's default template against what it sent, over
    every send in the tests."""
    log = pn.PARITY_LOG
    keys = sorted({k for k, *_ in log})
    first_bad = {}
    for k, how, want, got in log:
        if how != "ok" and k not in first_bad:
            first_bad[k] = (how, want, got)
    done = [k for k in keys if k not in first_bad]
    print(f"\n  templates: {len(done)} of {len(keys)} notifications match"
          f" ({', '.join(done) or 'none'})")
    check("every notification the tests send: its default template "
          "gives exactly the same title and text", not first_bad and keys,
          sorted(first_bad))
    for k, (how, want, got) in sorted(first_bad.items()):
        if how == "missing":
            print(f"    {k}: no template yet")
        else:
            print(f"    {k}: {how}\n      sent:     {want!r}\n"
                  f"      template: {got!r}")


def run_pick_tests():
    """{% set destinations = [...] %} / {% set skip = [...] %}: by name."""
    print("templates pick destinations")
    D = pn.Destination
    ds = [D("ntfy", None, False, "ntfy"), D("ntfy", None, False, "ntfy 2"),
          D("email", None, True, "Email")]
    pick = pn.PushNotifications._picked
    names = lambda got: [d.name for d in got]  # noqa: E731
    check("neither set: all of them", pick(ds, {}) is None)
    check("destinations: only those, any case",
          names(pick(ds, {"destinations": "NTFY 2\nemail"}))
          == ["ntfy 2", "Email"])
    check("skip: all but those", names(pick(ds, {"skip": "ntfy 2"}))
          == ["ntfy", "Email"])
    check("an empty list: none", pick(ds, {"destinations": ""}) == [])
    check("send = false: none", pick(ds, {"send": "false"}) == [])


def main():
    print("Testing pushraker.component")
    if parts.wanted("run_pick_tests"):
        run_pick_tests()
    asyncio.run(run_component_tests())
    shutil.rmtree(WORK, ignore_errors=True)
    print(f"\n{_passes} passed, {_failures} failed")
    return 1 if _failures else 0


if __name__ == "__main__":
    sys.exit(main())
