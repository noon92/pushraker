#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What small breakages of the code went unnoticed by the other tests (the
review of 25 Dec 2026): each test here fails with its breakage in. On
test_pushraker.py's stand-in Moonraker.

  python3 tests/test_gaps.py [test_name ...]
"""

import asyncio
import base64
import contextlib
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import time
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402
import test_pushraker as T  # noqa: E402
from pushraker import scrub  # noqa: E402
from test_pushraker import (pn, ps, STATE, JobEvent, FakeService,  # noqa: E402
                            make, reset_world, start_job)

st, ex = pn.cfgmod, pn.extensions
Request = T.WebRequest
_passes = _failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {str(detail)[:400]}")


async def test_queue_moves_on():
    """One nobody gets (its template: send = false) lets the next go."""
    reset_world(); log = []
    ntfy = FakeService(log, "ntfy")
    _s, c = make({}, {r: [("ntfy", ntfy, False)] for r in ("paused", "resumed")})
    c.settings = dict(pn.cfgmod.defaults("U1"))
    c.settings["templates"] = {"paused": {"contents": "{% set send = false %}x"}}
    first = asyncio.ensure_future(c._send("paused", "p", "x", delay=0.2))
    await asyncio.sleep(0.05)
    second = asyncio.ensure_future(c._send_unchecked("resumed", "r", "x"))
    done, _ = await asyncio.wait([second], timeout=2)
    first.cancel(); second.cancel()
    check("the next notification goes out", done and [e["title"] for e in log] == ["r"], log)


async def tries_for(why, fail=99):
    reset_world(); log = []
    ch = "email" if "b'" in why else "ntfy"
    svc = FakeService(log, ch, fail=fail, why=why)
    _s, c = make({}, {"complete": [(ch, svc, ch == "email")]})
    await c._send_unchecked("complete", "done", "x")
    return len(log), log[-1]["ok"]


async def test_wrong_password_not_retried():
    for why in ("error=403", "SMTPAuthenticationError: (535, b'5.7.8 bad')",
                "SMTPAuthenticationError: (534, b'5.7.9 app password')"):
        got = await tries_for("Failed: " + why)
        check(f"{why}: one attempt", got == (1, False), got)


async def test_busy_server_retried():
    """429, 404, 413, 5xx: tried again (only a wrong login isn't)."""
    for code in (404, 408, 413, 429, 500, 503):
        got = await tries_for(f"Failed: error={code}", fail=1)
        check(f"HTTP {code}: tried again, and sent", got == (2, True), got)


async def test_no_internet_not_counted():
    reset_world(); log = []
    svc = FakeService(log, "ntfy", fail=99, why="Connection refused")
    _s, c = make({}, {"complete": [("ntfy", svc, False)]})
    net, real = iter([False, True]), pn.has_internet
    pn.has_internet = lambda *a: next(net, True)
    try:
        await c._send_unchecked("complete", "done", "x")
    finally:
        pn.has_internet = real
    want = 2 + len(pn.SEND_RETRY_DELAYS)
    check("the attempt made without internet isn't one of the five",
          len(log) == want, (len(log), want))


async def test_public_server_needs_internet():
    for host, local in (("192.168.1.20", True), ("fd00::1", True),
                        ("ntfy.lan", True), ("nas", True), ("8.8.8.8", False),
                        ("2001:4860:4860::8888", False), ("ntfy.example.com", False)):
        d = pn.Destination("ntfy", FakeService([], "ntfy"), False)
        d.ap.srv.host = host
        check(f"{host}: {'local' if local else 'needs the internet'}",
              pn.dest_is_local(d) is local)


async def test_real_retry_times():
    """The values as shipped (test_pushraker.py replaces them)."""
    import subprocess
    out = subprocess.run([sys.executable, "-c", (
        "import sys; sys.path[:0] = %r; import pushraker.component as p; "
        "print(p.SEND_RETRY_DELAYS, p.STATUS_EXPIRY, p.INTERNET_WAIT, "
        "p.SEND_GAP, p.HOOK_RECHECK); "
        "print(p.CHAMBER_WAIT_MIN, p.CHAMBER_STALL_TIME, "
        "p.dryers.LOST_WAIT, p.dryers.HUMID_HOLD, p.PAUSE_SNAPSHOT_DELAY); "
        "print(p.bootguard.TRIPS, p.bootguard.STABLE, "
        "p.bootguard.MIN_FREE_MB)") % [T.WORK, T.SRC]],
        stdout=subprocess.PIPE, text=True).stdout.strip()
    out, waits, guard = (out.splitlines() + [""] * 3)[:3]
    check("five attempts over a minute; status ones for 5 minutes; the "
          "internet for 10; ntfy 2 s apart", out ==
          "(6, 10, 14, 30) 300.0 600.0 {'ntfy': 2.0} (10.0, 20.0, 60.0)", out)
    check("a chamber wait counts after 30 s, no rise is told after 10 "
          "minutes; a dryer lost for 30 s, humid for 1 minute; a pause's "
          "picture after 3 s", waits == "30.0 600.0 30.0 60.0 3.0", waits)
    check("paused after 3 starts that didn't last 90 s; nothing heavy "
          "with under 120 MB free", guard == "3 90.0 120", guard)


async def test_error_through_the_other_ntfy():
    reset_world(); log = []; pn._ERRORS_SEEN.clear()
    bad = FakeService([], "ntfy", fail=99, why="Failed: error=401")
    good = FakeService(log, "ntfy")
    _s, c = make({}, {r: [] for r in ("complete", "pushraker_error")})
    a, b = (pn.Destination("ntfy", bad, False, "Phone"),
            pn.Destination("ntfy", good, False, "Tablet"))
    c.rows["complete"] = ("none", [a])
    c.rows["pushraker_error"] = ("none", [a, b])
    await c._send_unchecked("complete", "done", "x")
    await parts.pause(0.4)
    check("one ntfy destination failing is told through the other",
          len(log) == 1 and "Phone" in log[0]["body"], log)


async def test_limit_whole_time():
    reset_world(); log = []
    svc = FakeService(log, "ntfy")
    _s, c = make({}, {"error": [("ntfy", svc, False)]})
    c.settings = dict(pn.cfgmod.defaults("U1"))
    c.settings["templates"] = {"error": {"limit": 5}}
    n = len(pn.PARITY_LOG)
    await c._send("error", "x", "code")
    c._last_sent["error"] -= 290
    await c._send("error", "x", "code")
    check("4 min 50 s later: still held back", len(log) == 1, len(log))
    del pn.PARITY_LOG[n:]


async def test_unsent_doesnt_count_for_limit():
    reset_world(); log = []
    svc = FakeService(log, "ntfy")
    _s, c = make({}, {"error": [("ntfy", svc, False)]})
    c.settings = dict(pn.cfgmod.defaults("U1"))
    c.settings["templates"] = {"error": {
        "limit": 5, "contents": "{% if event.kind == 'fault' %}{% set send = false %}{% endif %}b"}}
    n = len(pn.PARITY_LOG)
    await c._send("error", "x", "code", event={"kind": "fault"})
    await c._send("error", "x", "code", event={"kind": "paused"})
    check("one a template held back doesn't use up the 5 minutes",
          len(log) == 1, len(log))
    del pn.PARITY_LOG[n:]


async def test_priority_keeps_timeouts():
    reset_world()
    _s, c = make({}, {})
    ap = pn.apprise.Apprise(); ap.add("ntfy://ntfy.example.com/a")
    d = pn.Destination("ntfy", ap, False, "Phone")
    c.priority_urls = {"complete": "ntfy://ntfy.example.com/a?priority=default",
                       "complete@high": "ntfy://ntfy.example.com/a?priority=high"}
    got = c._at_priority("complete", [d], "high")[0]
    srv = list(got.ap)[0]
    check("a template's priority: the same long timeouts", got is not d and
          srv.socket_read_timeout >= pn.SEND_READ_TIMEOUT and
          srv.socket_connect_timeout >= pn.SEND_CONNECT_TIMEOUT,
          (srv.socket_read_timeout, srv.socket_connect_timeout))


async def job(rows, **kw):
    reset_world(); log = []
    svc = FakeService(log, "ntfy")
    s, c = make({}, {r: [("ntfy", svc, False)] for r in rows})
    return s, c, log


async def test_ended_while_starting():
    s, c, log = await job(("started", "cancelled"))
    on = s.handlers["job_state:state_changed"]
    STATE["print_stats"] = ps("printing")
    await s.handlers["server:klippy_ready"]()
    real = c._start_job

    async def slow(*a, **k):
        got = await real(*a, **k)
        await parts.pause(0.2)
        return got
    c._start_job = slow
    t = asyncio.ensure_future(on(JobEvent.STARTED, {}, ps("printing")))
    await parts.pause(0.1)
    STATE["print_stats"] = ps("cancelled")
    await on(JobEvent.CANCELLED, {}, ps("cancelled"))
    await t; await parts.pause(0.4)
    check("cancelled while it was starting: no Print started after it",
          len(log) == 1 and "cancelled" in log[0]["title"], [e["title"] for e in log])


async def test_paused_fault_then_error():
    s, c, log = await job(("error", "paused", "shutdown"))
    await start_job(s); on = s.handlers["job_state:state_changed"]
    ex = {"level": 2, "id": 532, "index": 0, "code": 2, "message": "noodle"}
    STATE["print_stats"] = ps("paused", exception=ex)
    await on(JobEvent.PAUSED, {}, STATE["print_stats"])
    STATE["print_stats"] = ps("error", exception=ex)
    await on(JobEvent.ERROR, {}, STATE["print_stats"])
    await parts.pause(0.6)
    check("a fault that pauses, then ends the print: told once",
          len(log) == 1, [e["title"] for e in log])


async def test_restart_mid_print():
    """Moonraker restarted at 60 %: nothing already passed is sent again."""
    s, c, log = await job(("progress_25", "progress_50", "progress_75"))
    STATE["print_stats"] = ps("printing")
    STATE["virtual_sdcard"] = {"file_position": 7000, "progress": 0.6}
    await s.handlers["server:klippy_ready"]()
    await parts.pause(0.3)
    if not c._job_active:
        await s.handlers["job_state:state_changed"](
            JobEvent.STARTED, {}, STATE["print_stats"])
    await c._on_status_update({"virtual_sdcard": {"file_position": 7100}}, 0.)
    await parts.pause(0.4)
    check("joined at 60 %: no 25 % or 50 %", c._job_active and not log,
          (c._job_active, [e["title"] for e in log]))
    await c._on_status_update({"virtual_sdcard": {"file_position": 8600}}, 0.)
    await parts.pause(0.4)
    check("...75 % when it gets there", len(log) == 1, [e["title"] for e in log])


async def test_unseen_end_then_new_job():
    s, c, log = await job(("complete",))
    await start_job(s)

    async def slow(*a, **k):
        await parts.pause(0.3)
    c._report_unseen = slow
    t = asyncio.ensure_future(c._report_unseen_end(ps("complete")))
    await asyncio.sleep(0.05)
    await start_job(s, "Next.gcode")
    await t
    check("a print started while the last one's end was being sent stays "
          "followed", c._job_active)


async def test_shutdown_told_once():
    s, c, log = await job(("shutdown", "error"))
    await start_job(s)
    STATE["webhooks"] = {"state": "shutdown", "state_message": "MCU lost"}
    ex = {"level": 3, "id": 1, "index": 0, "code": 9, "message": "MCU lost"}
    pn_sleep = c.settle_time
    await s.handlers["snapmaker:exception_notification"](ex)
    await s.handlers["server:klippy_shutdown"]()
    await asyncio.sleep(pn_sleep + 2.8)
    check("a shutdown with an error code: one notification",
          len(log) == 1, [e["title"] for e in log])


async def test_shutdown_after_another_fault():
    s, c, log = await job(("shutdown", "error", "warning"))
    await start_job(s)
    ex = {"level": 1, "id": 5, "index": 0, "code": 3,
          "message": "Filament tangle suspected"}
    await s.handlers["snapmaker:exception_notification"](ex)
    await asyncio.sleep(c.settle_time + 1.5)
    told = len(log)
    STATE["webhooks"] = {"state": "shutdown",
                         "state_message": "MCU 'mcu' shutdown: Timer too close"}
    await s.handlers["server:klippy_shutdown"]()
    await asyncio.sleep(c.settle_time + 2.8)
    check("a shutdown without a code, seconds after a warning that was "
          "told: told too", told == 1 and len(log) == 2
          and "Timer too close" in log[-1]["body"],
          [(e["title"], e["body"]) for e in log])
    STATE.pop("webhooks", None)


async def test_small_file_is_not_a_recovery():
    s, c, log = await job(("started", "resumed"))
    c.printer = T._ext("snapmaker_u1").SnapmakerU1([])
    c._pick = None
    STATE["virtual_sdcard"] = {"file_position": 1400, "progress": 0.04}
    c._status["virtual_sdcard"].update(STATE["virtual_sdcard"])
    st = ps("printing", print_duration=5)
    STATE["print_stats"] = st
    await s.handlers["job_state:state_changed"](JobEvent.STARTED, {}, st)
    await parts.pause(0.4)
    check("4 % into a small file after 5 s (its start G-code): Print started",
          len(log) == 1 and "started" in log[0]["title"], [e["title"] for e in log])
    log.clear()
    STATE["print_stats"] = st = ps("printing", print_duration=400)
    await s.handlers["job_state:state_changed"](JobEvent.STARTED, {}, st)
    await parts.pause(0.4)
    check("4 % with 400 s already printed (power back on): Print resumed",
          len(log) == 1 and "started" not in log[0]["title"], [e["title"] for e in log])


async def test_settings_written_whole():
    d = tempfile.mkdtemp(dir=T.WORK); st = pn.cfgmod
    p = os.path.join(d, "f"); st.Store._write(p, "old", 0o600)
    real, modes = os.open, []
    os.open = lambda *a, **k: (modes.append(a[2] if len(a) > 2 else None), real(*a, **k))[1]
    seen = []
    rep = os.replace
    os.replace = lambda a, b: (seen.append((open(a).read(), open(b).read())), rep(a, b))[1]
    try:
        st.Store._write(p, "new", 0o600)
    finally:
        os.open, os.replace = real, rep
    check("written beside, whole, then renamed over", seen == [("new", "old")], seen)
    check("a secrets file is never readable by others, not while written either",
          modes == [0o600], modes)


async def test_klippers_state():
    """Klipper's state, on every Moonraker that can say it"""
    from pushraker import compat

    class Getter:
        """Moonraker with nothing but its own function for it."""
        def __init__(self, state):
            self.get_klippy_state = lambda: state
    for state in ("startup", "shutdown", "ready"):
        for how, server in (("its function", Getter(state)),
                            ("its connection", type("S", (), {
                                "klippy_connection": type(
                                    "C", (), {"state": state})})())):
            got = (compat.klippy_starting(server),
                   compat.klippy_shutdown(server), compat.klippy_ready(server))
            check(f"{state}, from {how}", got == (
                state == "startup", state == "shutdown", state == "ready"),
                got)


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


# -- plugins and harnesses: nothing unchecked is ever installed --

GOOD = b"PRINTER = None\n"
COMMIT = "c" * 40


def entry(version="1.0.0", files=None, **kw):
    """A harness's entry in the catalogue, with its files' checksums."""
    return dict({"id": "demo", "kind": "harness", "name": "Demo",
                 "connector": "moonraker", "version": version, "size": 100,
                 "files": {n: hashlib.sha256(b).hexdigest() for n, b in (
                     files or {"__init__.py": GOOD}).items()}}, **kw)


class GitHub:
    """GitHub's raw files: {part of an address: bytes}, else 404."""

    def __init__(self, served):
        self.served, self.asked = served, []

    def __call__(self, url, timeout=None):
        self.asked.append(url)
        for part, body in self.served.items():
            if part in url:
                return contextlib.closing(io.BytesIO(body))
        raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)


def registry(cat, served):
    d = tempfile.mkdtemp(dir=T.WORK)
    return ex.Registry(d, dev=False, catalog={"demo": cat},
                       opener=GitHub(served)), os.path.join(d, "demo")


def said_by(fn, *a):
    try:
        fn(*a)
        return ""
    except Exception as e:
        return f"{type(e).__name__}: {e}"


def tree(folder):
    """Everything there but Pushraker's own notes: {file: bytes}."""
    return {os.path.relpath(os.path.join(at, n), folder):
            open(os.path.join(at, n), "rb").read()
            for at, _d, names in os.walk(folder) for n in names
            if not n.startswith(".")}


def test_commit_checksum():
    """A file from the version history's commit is checked too"""
    history = json.dumps({"versions": [
        entry(commit=COMMIT)]}).encode()
    for body, right in ((b"import os  # not ours\n", False), (GOOD, True)):
        # Only the commit has it: not the release's tag, not main
        reg, folder = registry(entry(), {
            "extensions-history.json": history, f"/{COMMIT}/": body})
        said = said_by(reg.install, "demo")
        check("its commit was asked", any(
            f"/{COMMIT}/" in u for u in reg.opener.asked), reg.opener.asked)
        if right:
            check("the file with the right checksum: installed",
                  not said and tree(folder) == {"__init__.py": GOOD}, said)
        else:
            check("another file there: refused, nothing installed",
                  "RuntimeError" in said and not os.path.exists(folder)
                  and not reg.installed("demo"), said)
    # Another version, chosen in Settings: from its commit only
    old = entry("0.9.0", commit=COMMIT)
    reg, folder = registry(entry(), {
        "extensions-history.json": json.dumps({"versions": [old]}).encode(),
        f"/{COMMIT}/": b"not ours"})
    said = said_by(reg.install_version, "demo", "0.9.0")
    check("Install another version: the same, and the version stays",
          "RuntimeError" in said and not os.path.exists(folder)
          and reg.catalog["demo"]["version"] == "1.0.0", said)


def test_folder_checksum():
    """Installing from a folder (a firmware image) checks each file"""
    src = tempfile.mkdtemp(dir=T.WORK)
    reg, folder = registry(entry(), {})
    for body, right in ((b"not ours", False), (GOOD, True)):
        with open(os.path.join(src, "__init__.py"), "wb") as f:
            f.write(body)
        said = said_by(reg.install_files, "demo", src)
        check("the right file: installed" if right else
              "another file: refused, nothing installed",
              (not said and tree(folder) == {"__init__.py": GOOD}) if right
              else "checksum" in said and not os.path.exists(folder), said)


def test_file_names():
    """A plugin's files never land outside its folder"""
    for name in ("../../evil.py", "/evil.py", "a/../../evil.py",
                 "..\\evil.py", "a//evil.py", ""):
        reg, folder = registry(entry(files={
            "__init__.py": GOOD, name: b"evil"}),
            {"/__init__.py": GOOD, "/": b"evil"})
        said = said_by(reg.install, "demo")
        check(f"{name!r}: refused before anything is downloaded",
              "RuntimeError" in said and not reg.opener.asked
              and not os.path.exists(folder), (said, reg.opener.asked))


def test_put_back():
    """An update that can't be put in place leaves the version there was"""
    reg, folder = registry(entry(), {"/__init__.py": GOOD})
    reg.install("demo")
    real = os.replace

    def full(a, b):
        if b == folder and os.path.basename(a).startswith(ex.PART):
            raise OSError(28, "No space left on device")
        return real(a, b)
    with patched(os, replace=full):
        said = said_by(reg.install, "demo")
    check("said, and the one before is still in place",
          "No space left" in said and tree(folder) == {"__init__.py": GOOD}
          and reg.installed("demo"), (said, tree(folder)))


def test_update_newer_only():
    """An update never puts an older version, or the same, in place"""
    for version, taken in (("0.9.0", False), ("1.0.0", False),
                           ("1.0.1", True)):
        new = entry(version, files={"__init__.py": b"NEW = 1\n"})
        served = {"/extensions.json": json.dumps(
            {"extensions": [new]}).encode(), "/__init__.py": GOOD}
        reg, folder = registry(entry(), served)
        reg.install("demo")
        reg.check_updates()
        served["/__init__.py"] = b"NEW = 1\n"
        said = said_by(reg.update, "demo")
        got = tree(folder).get("__init__.py")
        check(f"1.0.0 there, {version} in the list: "
              + ("updated" if taken else "refused"),
              (not said and got == b"NEW = 1\n") if taken
              else bool(said) and got == GOOD, (said, got))


# -- settings, backups, webhooks --

def test_backup_brings_no_token():
    """A token written into a backup file isn't taken from it"""
    theirs = dict(st.new_destination("ntfy", "a"), name="Phone",
                  secret="evil", secret_for="ntfy|x", email_password="evil",
                  webhook_url="https://evil.example")
    mine = dict(st.new_destination("ntfy", "b"), name="Phone",
                secret="mine", secret_for="ntfy|y")
    for how, here in (("one that is here", [mine]), ("a new one", [])):
        got, _ids = st.restore_destinations([theirs], here)
        check(f"{how}: without any token", len(got) == 1 and not any(
            got[0].get(k) for k in st.SECRET_FIELDS + st.SECRET_SCOPES), got)


async def test_webhook_writes_its_own():
    """Adding an incoming webhook doesn't write the shared destinations"""
    reset_world()
    server = T.Server()
    d = tempfile.mkdtemp(dir=T.WORK)
    c = pn.PushNotifications(T.Config(server, dict(
        name="A", config_dir=d, data_dir=d)))
    c.store.shared = shared = st.DestinationStore(d)
    shared.save([dict(st.new_destination("ntfy", "n"), name="N",
                      enabled=True, server="https://ntfy.example.com")])
    await c._ep_config(Request("GET"))
    wrote, real = [], shared.save
    shared.save = lambda *a, **k: (wrote.append(a), real(*a, **k))[1]
    await c._ep_hooks(Request("POST", {"add": "Obico"}))
    await c._ep_hooks(Request("POST", {"delete": "Obico"}))
    check("added and deleted: another printer's change to them is safe",
          not wrote and not c.store.load()["hooks"], wrote)


async def hooked():
    """A printer with one incoming webhook: (component, key, sent)."""
    reset_world()
    log = []
    _s, c = make({}, {"macro_default": [
        ("ntfy", FakeService(log, "ntfy"), False)]})
    c.rows = {k: ("none", v[1]) for k, v in c.rows.items()}
    c.settings = dict(st.defaults("U1"), hooks=[
        {"name": "Obico", "key": "k" * 40}])
    return c, "k" * 40, log


async def test_webhook_text():
    """A webhook's title and message are never filled in as a template"""
    c, key, log = await hooked()
    seen, real = [], c._gcode_values

    async def values(text, *a):
        seen.append(text)
        return await real(text, *a)
    c._gcode_values = values
    text = "{{ printer.extruder.temperature }}"
    await c._ep_hook(Request("POST", {"key": key, "title": text,
                                      "message": text}))
    await parts.pause(0.4)
    check("sent as written, no value of the printer in it",
          len(log) == 1 and text in log[0]["title"]
          and log[0]["body"] == text and not seen, (log, seen))


async def test_webhook_half_emoji():
    """A webhook's text cut in the middle of an emoji is still sent, and
    its values can't rename the custom notification"""
    cut = json.loads('"Print failed \\ud83d"')
    c, key, log = await hooked()
    r = await c._ep_hook(Request("POST", {"key": key, "title": cut,
                                          "message": cut}))
    await parts.pause(0.4)
    check("half an emoji in title and message: sent, as a question mark",
          r["queued"] and [(e["title"], e["body"]) for e in log] == [
              ("📣 U1 Print failed ?", "Print failed ?")], (r, log))
    said = await refused(c._ep_hook(Request("POST", {"key": "\ud83d",
                                                     "title": "x"})))
    check("...in the key: unknown key, not a crash",
          said.startswith("401"), said)
    log.clear()
    c.rows["custom_spaghetti"] = ("none", [pn.Destination(
        "ntfy", FakeService(log, "ntfy"), False)])
    c.settings = dict(c.settings, custom=st.clean_custom([{
        "name": "spaghetti", "when": "", "title": "T {{ event.name }}",
        "contents": "{{ event.trigger }} {{ event.source }}: "
                    "{{ event.where }}"}]))
    await c._ep_hook(Request("POST", {
        "key": key, "notification": "spaghetti",
        "values": {"where": cut, "name": "FAKE", "trigger": "condition",
                   "source": "gcode"}}))
    await parts.pause(0.4)
    check("...in a custom notification's value; event.name, event.trigger "
          "and event.source stay the notification's own",
          [(e["title"], e["body"]) for e in log] == [
              ("T spaghetti", "webhook Obico: Print failed ?")], log)


async def test_webhook_picture_size():
    """A webhook's picture has a limit"""
    c, key, log = await hooked()
    decoded, real = [], base64.b64decode
    with patched(pn, API_PICTURE_MAX=1000), patched(
            base64, b64decode=lambda *a, **k: (decoded.append(1),
                                               real(*a, **k))[1]):
        for n, why in ((1001, "just over it"), (2000, "far over it")):
            decoded.clear()
            log.clear()
            got = await c._ep_hook(Request("POST", {
                "key": key, "title": "x", "message": why,
                "image": base64.b64encode(b"\xff" * n).decode()}))
            await parts.pause(0.4)
            check(f"{why}: sent without it, and that is answered",
                  got["queued"] and "without its picture" in got["note"]
                  and [(e["body"], bool(e["attach"])) for e in log]
                  == [(why, False)], (got, log))
    check("...the last one not even decoded", not decoded, decoded)
    said = await refused(c._ep_hook(Request("POST", {
        "key": key, "title": "x", "image": "no picture!"})))
    check("something that is no picture: refused, as before",
          said.startswith("400"), said)
    errors = []
    c._pushraker_error = lambda what, cause, **_k: errors.append((what, cause))
    c._hook_large("nobody's")
    c._hook_large(key)
    check("a request too large to read: a Pushraker error names the webhook",
          len(errors) == 1 and "3 MB" in errors[0][1], errors)


async def test_shared_snapshot():
    """Notifications at the same moment ask the camera once"""
    c, _key, _log = await hooked()
    asked, says = [], [(b"\xff\xd8one", "")]

    def camera(url, turning=""):
        asked.append(url)
        time.sleep(.05)
        return says[0]
    c._picture = camera
    loop = asyncio.get_running_loop()

    async def shots(*urls):
        asked.clear()
        got = await asyncio.gather(*(loop.run_in_executor(
            None, c._fetch_snapshot_sync, True, u) for u in urls))
        for p in got:
            if os.path.isfile(str(p)):
                shutil.rmtree(os.path.dirname(str(p)))
        return got
    with patched(pn, SNAPSHOT_SHARED=.3):
        got = await shots(*["http://cam/a"] * 4)
        check("4 at once: one picture taken, a file for each",
              len(asked) == 1 and len({str(p) for p in got}) == 4, asked)
        await shots("http://cam/b")
        check("another camera: its own", asked == ["http://cam/b"], asked)
        await asyncio.sleep(.4)
        check("...and none is kept after that", not c._shots, c._shots)
        await shots("http://cam/a")
        check("later: a new one", len(asked) == 1, asked)
        await asyncio.sleep(.4)
        says[0], asked[:] = (None, "no answer"), []
        t0 = time.monotonic()
        await shots(*["http://cam/a"] * 5)
        check("a camera that doesn't answer: asked once for all that wait",
              len(asked) == 1 and time.monotonic() - t0 < .15, asked)
        # A slow camera: nobody gets a picture asked for long before
        says[0], when = (b"\xff\xd8two", ""), []

        def slow(url, turning=""):
            when.append(time.monotonic())
            time.sleep(.6)
            return says[0]
        c._picture = slow
        first = loop.run_in_executor(None, c._fetch_snapshot_sync, True,
                                     "http://cam/c")
        await asyncio.sleep(.5)
        wanted = time.monotonic()
        late = await loop.run_in_executor(None, c._fetch_snapshot_sync, True,
                                          "http://cam/c")
        check("a slow one: a picture of its own for what happened while it "
              "took the last", len(when) == 2 and when[1] >= wanted, when)
        for p in (await first, late):
            shutil.rmtree(os.path.dirname(str(p)))


async def test_webhook_text_size():
    """What a webhook sends has a limit, whatever it is made of"""
    c, key, log = await hooked()
    MB, deep = 1024 * 1024, {}
    for _ in range(300):
        deep = {"a": deep}
    for what, values in (("one long text", {"a": "x" * MB}),
                         ("many names", {f"k{i}": 1 for i in range(200000)}),
                         ("many empty ones", {"a": [{}] * 200000}),
                         ("nested deeply", deep)):
        c._hook_times.clear()
        t0 = time.monotonic()
        said = await refused(c._ep_hook(Request("POST", {
            "key": key, "title": "x", "values": values})))
        check(f"{what}: refused, nothing sent", said.startswith("413")
              and not log and time.monotonic() - t0 < 2, said)
    walked, real = [], pn._hook_text
    with patched(pn, _hook_text=lambda v: (walked.append(1), real(v))[1]):
        said = await refused(c._ep_hook(Request("POST", {
            "key": "wrong", "title": "x" * MB})))
    check("a wrong key: refused before the rest is looked at",
          said.startswith("401") and not walked, said)
    c._hook_times.clear()
    said = await refused(c._ep_hook(Request("POST", {
        "key": key, "title": "x", "image": {"a": 1}})))
    check("a picture that is no text: refused", said.startswith("400"), said)
    c._hook_times.clear()
    got = await c._ep_hook(Request("POST", {
        "key": key, "title": "fine", "message": "y" * 900000}))
    await parts.pause(0.4)
    check("just under it: sent", got["queued"] and len(log) == 1, got)


def test_password_with_spaces():
    """An email password goes from a log line, one with spaces too"""
    for pw in ("hunter2hunter2", "abcd efgh ijkl mnop"):
        s = {"destinations": [dict(st.new_destination("email", "e"),
                                   email_password=pw)]}
        out = scrub.scrub_text(f"login as x with {pw} failed",
                                  scrub.settings_literals(s))
        check(f"{pw!r}: gone", not any(x in out for x in pw.split()), out)


async def test_reset_leaves_no_token():
    """Destinations reset on a printer: no token stays in a kept copy"""
    reset_world()
    server = T.Server()
    d = tempfile.mkdtemp(dir=T.WORK)
    c = pn.PushNotifications(T.Config(server, dict(
        name="A", config_dir=d, data_dir=d)))
    await c._ep_config(Request("GET"))
    c._put(dict(c.settings, destinations=[dict(
        st.new_destination("ntfy", "n"), name="N", enabled=True,
        server="https://ntfy.example.com", auth="token", topic="t",
        secret="tk_abcdef", secret_for="ntfy|ntfy.example.com")]))
    kept = [c.store.secrets_path + st.BEFORE_UPGRADE,
            c.store.secrets_path + st.UNREAD]
    for path in kept:
        shutil.copyfile(c.store.secrets_path, path)

    def holding():
        return sorted(os.path.relpath(os.path.join(at, n), d)
                      for at, _d, names in os.walk(d) for n in names
                      if b"tk_abcdef" in open(os.path.join(at, n),
                                              "rb").read())
    was = holding()
    await c._ep_backup(Request("POST", {
        "how": "reset_now", "sections": ["destinations"]}))
    check("the token was in the settings and both copies; now in none",
          len(was) >= 3 and not holding(), (was, holding()))


async def test_restart_when_idle():
    """Klipper isn't restarted for the macros while anything goes on"""
    from pushraker import macros

    class Client:
        async def call(self, method, params):
            if method == "server.history.list":
                return {"jobs": []}
            return {"status": self.status}
    c = Client()
    for what, state, timeout, unsaved, want in (
            ("nothing going on", "standby", "Idle", False, True),
            ("printing", "printing", "Printing", False, False),
            ("paused", "paused", "Idle", False, False),
            ("homing or heating", "standby", "Printing", False, False),
            ("a calibration not saved yet", "standby", "Idle", True, False)):
        c.status = {"print_stats": {"state": state},
                    "idle_timeout": {"state": timeout},
                    "configfile": {"save_config_pending": unsaved}}
        got = await macros.idle(c)
        check(f"{what}: " + ("may restart" if want else "not"),
              got is want, got)
    # (Klipper says "Ready" for both: between the steps of PROBE_CALIBRATE,
    # and with a bed warming up that nothing waits for)
    at_rest = {"print_stats": {"state": "standby"},
               "idle_timeout": {"state": "Ready"},
               "configfile": {"save_config_pending": False}}
    c.status = dict(at_rest, manual_probe={"is_active": True})
    check("the nozzle's height being set by hand: not",
          await macros.idle(c) is False)
    restarts = []

    async def restart(client, printer=None):
        restarts.append(client)
    real, macros.restart = macros.restart, restart
    try:
        for what, bed, want in (("a bed warming up: not", 60.0, False),
                                ("every heater off: may restart", 0.0, True)):
            c.status = dict(at_rest, heaters={"available_heaters": [
                "heater_bed", "extruder"]}, heater_bed={"target": bed},
                extruder={"target": 0.0})
            del restarts[:]
            got = await macros.restart_if_idle(c)
            check("Add macros, " + what,
                  got is want and len(restarts) == int(want), (got, restarts))
    finally:
        macros.restart = real
    for state, want in (("printing", True), ("paused", True),
                        ("standby", False), ("complete", False)):
        c.status = {"print_stats": {"state": state}}
        got = await macros.printing(c)
        check(f"{state}: the macros' files " + (
            "wait for the print's end" if want else "may be written"),
            got is want, got)
    for probing in (False, True):
        c.status = {"print_stats": {"state": "standby"},
                    "idle_timeout": {"state": "Idle"},
                    "configfile": {"save_config_pending": False},
                    "toolhead": {"homed_axes": "",
                                 "estimated_print_time": 100.0},
                    "heaters": {"available_heaters": []},
                    "manual_probe": {"is_active": probing}}
        got = await macros.nothing_to_lose(c)
        check("a restart nobody asked for: " + (
            "not while the nozzle's height is being set by hand" if probing
            else "with nothing to lose"), got is not probing, got)


class ConfigFolder:
    """A printer's config folder. One that isn't in it can't be read."""

    def __init__(self, **files):
        self.files, self.written = files, []

    async def fetch_bytes(self, path):
        return self.files.get(path.rsplit("/", 1)[1])

    async def fetch_text(self, path):
        raw = await self.fetch_bytes(path)
        return None if raw is None else raw.decode()

    async def upload(self, root, name, data, path=""):
        self.files[name] = data
        self.written.append(name)

    async def call(self, method, params=None):
        if method == "printer.objects.list":
            return {"objects": []}
        if method == "server.files.move":
            self.files[params["dest"].rsplit("/", 1)[1]] = self.files.pop(
                params["source"].rsplit("/", 1)[1])
            return {}
        return {"status": {"print_stats": {"state": "standby"}}}


async def test_printer_cfg_unreadable():
    """printer.cfg that can't be read is never written"""
    from pushraker import macros
    for what, change in (
            ("Add macros", macros.install), ("Remove macros", macros.remove),
            ("the wrappers", lambda c: macros.wrap_sync(
                c, None, only=[("print_end", "PRINT_END")]))):
        c = ConfigFolder()
        said = await refused(change(c))
        check(f"{what}: said, and it isn't written", "printer.cfg" in said
              and "printer.cfg" not in c.written, (said, c.written))


async def test_macros_put_back():
    """The older macros go back only over Pushraker's own new ones"""
    from pushraker import macros
    mine = b"[gcode_macro MINE]\ngcode:\n"
    c = ConfigFolder(**{macros.MACRO_FILE: mine})
    got = await macros.put_back(c, "# old", "# new")
    check("changed by somebody since: left as it is", got is False
          and c.files == {macros.MACRO_FILE: mine}, (got, c.files))
    c = ConfigFolder(**{macros.MACRO_FILE: b"# new"})
    got = await macros.put_back(c, "# old", "# new")
    check("not changed: the older ones are back", got is True
          and c.files == {macros.MACRO_FILE: b"# old"}, (got, c.files))


# -- on a printer: nothing heavy or destructive under a print --

async def on_printer(state):
    reset_world()
    server, c = make({}, {})
    c._on_printer = True
    c._status["print_stats"] = ps(state)
    return server, c


async def test_selfupdate_while_printing():
    """Pushraker on a printer isn't updated during a print"""
    for state in ("printing", "paused", "standby"):
        server, c = await on_printer(state)
        ran = []

        async def newest(*a):
            return {"latest": "99.0"}

        async def pip(version):
            ran.append(version)
        with patched(pn.selfupdate, method=lambda *a: "pip", check=newest,
                     pip_install=pip), \
                patched(pn.PushNotifications, _updating=False):
            said = await refused(c._ep_selfupdate(
                Request("POST", {"action": "update"})))
        busy = state != "standby"
        check(f"{state}: " + ("refused, nothing installed" if busy
                              else "installed"),
              said.startswith("409") and not ran if busy
              else not said and ran == ["99.0"], (said, ran))


async def test_diagnostics_while_printing():
    """Diagnostics aren't gathered on a printer during a print"""
    for state in ("printing", "paused"):
        _s, c = await on_printer(state)
        said = said_by(c._diag_ready_check)
        check(f"{state}: refused", "print" in said, said)


async def test_plugins_while_printing():
    """Plugins on a printer don't change during a print"""
    changes = ("ready", "install", "update", "remove", "repo", "upload",
               "version", "release", "revert")
    done = []
    reg = ex.Registry(tempfile.mkdtemp(dir=T.WORK), dev=False,
                      opener=GitHub({}))
    for name in ("install", "update", "remove", "install_repo",
                 "install_upload", "install_version", "release"):
        setattr(reg, name, lambda *a, _n=name, **k: done.append(_n) or [])
    for state in ("printing", "paused"):
        _s, c = await on_printer(state)
        got = {}
        with patched(ex, REGISTRY=reg):
            for action in changes:
                out = await c._ep_extensions(Request("POST", {
                    "action": action, "id": "happy_hare", "version": "1"}))
                got[action] = str(out.get("error") or "")
        check(f"{state}: every change refused, nothing done",
              not done and all(v == pn.i18n.t("srv.cmp.ext.printing")
                               for v in got.values()), (got, done))


async def main():
    for t in [v for k, v in globals().items() if k.startswith("test_")
              and callable(v) and (not sys.argv[1:] or k in sys.argv[1:])]:
        print((t.__doc__ or t.__name__).split("\n\n")[0])
        try:
            r = t()
            if asyncio.iscoroutine(r):
                await asyncio.wait_for(r, 60)
        except BaseException as e:
            if os.environ.get("TRACE"):
                import traceback
                traceback.print_exc()
            check(t.__name__, False, repr(e))
    shutil.rmtree(T.WORK, ignore_errors=True)


if __name__ == "__main__":
    asyncio.run(main())
    print(f"\n{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
