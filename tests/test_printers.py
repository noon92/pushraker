#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Standalone's printers: what they're called, adding them, their address,
and that nothing done while one is switched off loses its settings. On
test_standalone.py's stand-in Moonraker.

  python3 tests/test_printers.py      (needs tornado)
"""

import argparse
import asyncio
import base64
import contextlib
import email
import email.header
import io
import importlib
import json
import os
import re
import sys
import tempfile
import traceback
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402
import test_standalone as T  # noqa: E402

try:
    from fakeweb import TestClient, TestServer
    from pushraker.standalone import host as hostmod, scan
    from pushraker import __main__ as cli, discover, extensions as ex, \
        settings as st
except ImportError:
    TestClient = None

_passes = _failures = 0

# What people call a printer, and what each place a name goes to might trip on
NAMES = ["Dave's U1", "Voron #2", "Voron # 2", "# 1", "a ;b", "AC/DC", "R&D",
         "Flashforge AD5X / Creator 5", "Ma\"rt\"ha", '"Quoted"', "<b>x</b>",
         "50% [off]", "{name} {{ 1 }}", "{% if %}", "a: b = c", "\\n *x* _y_",
         "дача", "Принтер №2", "打印机", "🖨️ Bob", "C++ @home, 2", "Clyde",
         "192.168.1.50:7125", "x" * 60]


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {str(detail)[:900]}")


class World:
    """Standalone with stand-in printers, in a data folder of its own."""

    def __init__(self, n=1):
        self.fakes = [T.FakeMoonraker() for _ in range(n)]

    async def __aenter__(self):
        self.servers = [TestServer(f.app()) for f in self.fakes]
        for s in self.servers:
            await s.start_server()
        self.data = tempfile.TemporaryDirectory()
        ex.REGISTRY.install_dir = None
        await self.start()
        return self

    async def start(self):
        self.host = hostmod.Host(self.data.name)
        self.client = TestClient(TestServer(self.host.app()))
        await self.client.start_server()

    async def restart(self):
        await self.client.close()
        await self.start()

    async def off(self, n=0):
        """Printer n switched off, and Pushraker started again since."""
        await self.client.close()
        await self.servers[n].close()
        await self.start()

    async def __aexit__(self, *_a):
        await self.client.close()
        for s in self.servers:
            await s.close()
        self.data.cleanup()

    def address(self, n=0):
        return f"127.0.0.1:{self.servers[n].port}"

    async def add(self, name, n=0, ready=True, **kw):
        status, j = await T.add_printer(self.client, address=self.address(n),
                                        name=name, **kw)
        if status != 200 or j.get("error"):
            return None, j.get("error")
        pid = j["result"]["id"]
        if ready:
            await T.wait_for(lambda: self.comp(pid)._ready_once
                             and getattr(self.comp(pid), "_cams_checked", 0))
        return pid, ""

    def comp(self, pid):
        return self.host.printers[pid].component

    async def post(self, pid, body, name="config"):
        r = await self.client.post(f"/p/{pid}/server/pushraker/{name}",
                                   json=body)
        d = await r.json()
        return r.status, d.get("result") if r.status == 200 \
            else d["error"]["message"]

    async def plugins(self, **body):
        r = await self.client.post("/api/plugins", json=body)
        return await r.json()

    def stored(self, pid):
        return self.comp(pid).store.load()


async def test_moonraker_login():
    print("A Moonraker user's login (the real one says 400 to a wrong one)")
    from pushraker import i18n
    wrong = i18n.t("srv.host.add.login.wrong")
    async with World(2) as w:
        for trusts in (True, False):
            w.fakes[0].login = not trusts
            body = dict(address=w.address(), name="U1", username="steve",
                        password="no")
            d = await (await w.client.post("/api/probe", json=body)).json()
            check(f"Test{' (it trusts this network)' if trusts else ''}: "
                  "says that it is wrong", d.get("error") == wrong, d)
            pid, err = await w.add("U1", username="steve", password="no")
            check("...and it isn't added", pid is None and wrong in str(err)
                  and not w.host.printers, err)
        w.fakes[0].login = True
        # One that can't be added doesn't keep the others from it
        status, job = await T.apply_printers(w.client, [
            dict(address=w.address(1), name="Bad", kind="marlin",
                 api_key="short"),
            dict(address=w.address(), name="U1", username="steve",
                 password="pw", macros=False)])
        got = [(x["name"], x["ok"], bool(x["error"])) for x in job["result"]]
        check("two at once, one with a key that can't be: the other is "
              "added, and the report says it of the one", status == 200
              and got == [("Bad", False, True), ("U1", True, False)], got)
        pid = next(iter(w.host.printers))

        async def login(**body):
            r = await w.client.post(f"/api/printers/{pid}/login", json=body)
            d = await r.json()
            return r.status, (d.get("error") or {}).get("message") \
                or d.get("line")
        conf = lambda: {k: w.host.printers[pid].conf.get(k)  # noqa: E731
                        for k in ("username", "password")}
        right = {"username": "steve", "password": "pw"}
        for body in ({"login": "no"}, {"login": "no", "user": "steve"},
                     {"login": "", "user": "marian"}):
            status, said = await login(**body)
            check(f"General, {body}: refused, the working one stays",
                  status == 400 and conf() == right
                  and w.host.printers[pid].client.connected.is_set(),
                  (status, said, conf()))
        status, said = await login(user="", login="")
        check("no login any more, on a printer that needs one: refused",
              status == 400 and conf() == right, (status, said))
        port = w.servers[0].port
        await w.servers[0].close()
        status, said = await login(user="", login="")
        check("...while it is off: kept, as it can't say", status == 400
              and conf() == right, (status, said))
        w.servers[0] = TestServer(w.fakes[0].app(), port=port)
        await w.servers[0].start_server()
        w.fakes[0].login = False
        status, said = await login(user="", login="")
        check("...on one that doesn't: taken off, and connected",
              status == 200 and not any(conf().values())
              and w.host.printers[pid].client.connected.is_set(),
              (status, said, conf()))
        w.fakes[0].login, w.fakes[0].logins = True, []
        body = dict(address=w.address(), username="steve", password="no")
        await w.client.post("/api/probe", json=body)
        check("a wrong password is tried once (Moonraker counts them)",
              w.fakes[0].logins == ["moonraker"], w.fakes[0].logins)
        w.fakes[0].ldap = True
        d = await (await w.client.post("/api/probe", json=dict(
            body, password="pw"))).json()
        check("a user of LDAP's, where that is Moonraker's own default: in",
              d.get("found") and not d.get("login") and not d.get("error"), d)
        d = await (await w.client.post("/api/probe", json=dict(
            address=w.address(), api_key="cl\u00e9"))).json()
        check("an API key with letters no key has: said",
              d.get("error") == i18n.t("srv.host.add.key.wrong"), d)


def hook(**kw):
    return dict({"id": "d1", "type": "webhook", "name": "Hook",
                 "enabled": True, "webhook_url": "http://127.0.0.1:9/x"}, **kw)


# ---- names --------------------------------------------------------------

def moonraker_reads(text):
    """An option as Moonraker's confighelper reads it (its _parse_file)."""
    for line in text.splitlines():
        if not line.strip() or line.lstrip()[0] in "#;":
            continue
        m = re.search(r" +[#;]", line)
        line = re.sub(r" \\(#|;)", r" \1", line[:m.start()] if m else line)
        if line.startswith("name:"):
            return line[5:].strip()
    return None


def test_name_kept():
    print("A printer's name, written and read again")
    bad = []
    with tempfile.TemporaryDirectory() as d:
        for name in NAMES:
            store = st.Store(d, d, name="Other")
            s = st.validate({"name": name}, st.defaults("Other"))
            store.save(s)
            got = st.Store(d, d, name="Other").load()["name"]
            if got != name:
                bad.append((name, got))
        check("every name comes back from the settings file as it was typed",
              not bad, bad)
        path = os.path.join(d, st.CONF_NAME)
        for line, want in (("Martha   # the big one", "Martha"),
                           ("Voron #2", "Voron #2"),
                           ('"Bob" # his', '"Bob"')):
            with open(path, "w", encoding="utf-8") as f:
                f.write(f"[pushraker]\nname: {line}\n")
            got = st.Store(d, d).load()["name"]
            check(f"typed by hand: {line}", got == want, got)
    for name, kept in (("a\x85b", "a b"), ("a\u202eb", "ab"),
                       ("a\tb ", "a b")):
        got = st.validate({"name": name}, st.defaults("U1"))["name"]
        check(f"what can't be seen goes: {name!r}", got == kept, got)
    for name in ("", " ", "\u200b", "x" * 61):
        try:
            st.validate({"name": name}, st.defaults("U1"))
            check(f"refused: {name[:8]!r}", False)
        except st.ConfigError as e:
            check(f"refused, naming the field: {name[:8]!r}",
                  e.field == "name", e.field)
    bad = [(n, got) for n in NAMES for got in [moonraker_reads(
        cli.section_text(argparse.Namespace(
            name=n, error_index_url="", harness="")))] if got != n]
    check("install --name: Moonraker reads it as it was typed", not bad, bad)


@contextlib.contextmanager
def outbox(sent):
    """What Pushraker sends to each service, kept instead of sent."""
    from pushraker import web
    import smtplib

    class Answer:
        status_code, headers, reason = 200, {}, "OK"
        text = '{"ok": true, "status": 1}'
        content = text.encode()

        def json(self):
            return {"ok": True, "status": 1, "id": "1",
                    "result": {"message_id": 1}}

    def post(url, data=None, **kw):
        sent.append((url, data if data is not None else kw.get("json"), kw))
        return Answer()

    class SMTP:
        sock = None

        def __init__(self, *_a, **_k):
            pass

        def sendmail(self, *a, **_k):
            sent.append(("mail", a[2], {}))
            return {}

        def __getattr__(self, what):
            return lambda *_a, **_k: (250, b"ok")
    old = (web.post, web.request, smtplib.SMTP, smtplib.SMTP_SSL)
    web.post = post
    web.request = lambda _m, url, **kw: post(url, **kw)
    smtplib.SMTP = smtplib.SMTP_SSL = SMTP
    try:
        yield
    finally:
        (web.post, web.request, smtplib.SMTP,
         smtplib.SMTP_SSL) = old


def in_mail(raw):
    m = email.message_from_string(raw)
    subject = str(email.header.make_header(
        email.header.decode_header(m["Subject"])))
    return re.sub(r"\r?\n[ \t]", " ", subject)


async def test_name_sent():
    print("A printer's name in what each service is sent")
    dests = [
        dict(st.new_destination("ntfy", "n"), enabled=True,
             server="https://ntfy.example.com"),
        dict(st.new_destination("gotify", "g"), enabled=True,
             gotify_server="https://gotify.example.com", secret="Axxxxxxxxxxxxxx"),
        dict(st.new_destination("pushover", "p"), enabled=True,
             pushover_user="u" * 30, secret="a" * 30),
        dict(st.new_destination("telegram", "t"), enabled=True,
             telegram_chat="123456", secret="123456:" + "a" * 35),
        dict(st.new_destination("discord", "d"), enabled=True,
             secret="https://discord.com/api/webhooks/123456789012345678/"
             + "t" * 68),
        dict(st.new_destination("email", "e"), enabled=True,
             email_host="smtp.example.com", email_from="a@example.com",
             email_username="a@example.com", email_password="x"),
        hook(id="w")]
    async with World() as w:
        pid, _e = await w.add("Plain")
        c = w.comp(pid)
        with hostmod_patched():
            status, r = await w.post(pid, {
                "enabled": True, "destinations": dests, "dest_channels": {
                    "n": "a_topic", "e": "b@example.com", "t": "123456"},
                "rows": {"complete": {"to": [d["id"] for d in dests]}}})
        check("seven destinations saved", status == 200, r)
        for name in NAMES:
            status, r = await w.post(pid, {"name": name})
            if status != 200:
                check(f"{name}: saved", False, r)
                continue
            sent = []
            with outbox(sent):
                await c._send("complete", f"✅ {name} complete",
                                        "Benchy")
                for _ in range(40):
                    if len(sent) >= 7:
                        break
                    await asyncio.sleep(0.05)
            title, bad = f"✅ {name} print complete", []
            kinds = set()
            for url, data, _kw in sent:
                if "ntfy" in url:
                    data = {"title": _kw["params"]["title"]}
                elif isinstance(data, (str, bytes)) and url != "mail":
                    data = json.loads(data)
                if url == "mail":
                    kinds.add("email")
                    if name not in in_mail(data):
                        bad.append(("email", in_mail(data)))
                    continue
                kind = next((k for k in ("ntfy", "gotify", "pushover",
                                         "telegram", "discord")
                             if k in url), "webhook")
                kinds.add(kind)
                if kind == "webhook":
                    ok = data["printer"] == name and data["title"] == title
                elif kind == "telegram":
                    from html import escape
                    ok = escape(title, quote=False) in data["text"]
                elif kind == "discord":
                    e = data["embeds"][0]
                    ok = title in e["title"] and data.get(
                        "username", name) == name
                    if "clyde" in name.lower():
                        ok = ok and "username" not in data
                else:
                    ok = data["title"] == title
                if not ok:
                    bad.append((kind, data))
            check(f"{name}: on all seven, as it is", not bad
                  and len(kinds) == 7, (sorted(kinds), bad))


@contextlib.contextmanager
def hostmod_patched():
    """No lookups on the network at a save."""
    old = st.dest_lookups
    st.dest_lookups = lambda s: []
    try:
        yield
    finally:
        st.dest_lookups = old


async def test_name_added():
    print("A printer added under any name can be set up")
    async with World() as w:
        for name in NAMES + ["y" * 80, " two\nlines "]:
            pid, err = await w.add(name, ready=False)
            want = st.clean_name(name)
            if pid is None:
                check(f"{name[:30]!r}: added", False, err)
                continue
            got = [await w.post(pid, {"camera": "case"}),
                   await w.post(pid, {"destinations": [hook()],
                                      "enabled": True})]
            check(f"{name[:30]!r}: its settings are saved, its notifications "
                  "made ready", [x[0] for x in got] == [200, 200]
                  and w.comp(pid).rows and w.stored(pid)["name"] == want,
                  got if got[1][0] != 200 else w.stored(pid)["name"])
            r = await w.client.get(f"/p/{pid}/")
            page = await r.text()
            boot = re.search(r"PUSHRAKER_PRINTERS=(\[.*?\]);window", page)
            check("...its page opens, its name in it", r.status == 200
                  and boot and json.loads(boot.group(1))[0]["name"] == want,
                  boot and boot.group(1))
            await w.client.delete(f"/api/printers/{pid}")
        # Added by an earlier version, under what it took
        await w.client.close()
        path = os.path.join(w.data.name, "standalone.json")
        with open(path, encoding="utf-8") as f:
            conf = json.load(f)
        long = "Dave's \t" + "long " * 11
        conf["printers"] = [dict(id="old", name=long, url="http://"
                                 + w.address())]
        with open(path, "w", encoding="utf-8") as f:
            json.dump(conf, f)
        await w.start()
        got = await w.post("old", {"driver_temp": 77})
        check("one an earlier version added: its settings can be saved, "
              "nothing to do first", got[0] == 200
              and w.stored("old")["driver_temp"] == 77, got)


# ---- a printer that's switched off --------------------------------------

def u1(fake):
    fake.objects = fake.objects + ["print_task_config",
                                   "machine_state_manager",
                                   "filament_feed left", "mmu",
                                   "mmu_machine"]


def conf_lines(w, pid):
    """What the printer's settings file holds, one line for each setting."""
    with open(w.comp(pid).store.settings_path, encoding="utf-8") as f:
        return f.read().splitlines()


async def test_time_left():
    print("Time left's method, saved while the printer is off")
    async with World() as w:
        u1(w.fakes[0])
        pid, _e = await w.add("Martha")
        c = w.comp(pid)
        check("a U1: its own method is the default",
              c.printer.time_default == "snapmaker", c.printer.time_default)
        v = (await (await w.client.get(
            f"/p/{pid}/server/pushraker/config")).json())["result"]
        check("...and the page is told which was the most accurate",
              "M73" in v["meta"]["time_note"], v["meta"]["time_note"])
        await w.post(pid, {"time_left": "snapmaker"})
        check("...chosen, it is the default's", w.stored(pid)["time_left"]
              == "")
        await w.off()
        # (what the page sends: the method shown, whatever it is)
        v = (await (await w.client.get(
            f"/p/{pid}/server/pushraker/config")).json())["result"]
        shown = v["time_left"] or v["meta"]["time_default"]
        await w.post(pid, {"name": "One", "time_left": shown})
        check("off, never chosen: a save chooses nothing",
              w.stored(pid)["time_left"] == "", w.stored(pid)["time_left"])
    async with World() as w:
        u1(w.fakes[0])
        pid, _e = await w.add("Martha")
        await w.post(pid, {"time_left": "blend"})
        _st, b = await w.post(pid, {"how": "export", "parts": [
            "general", "stock"]}, "backup")
        await w.off()
        await w.post(pid, {"name": "Two", "time_left": "blend"})
        check("off, blend chosen before: still chosen after a save",
              w.stored(pid)["time_left"] == "blend", conf_lines(w, pid))
        await w.post(pid, {"how": "reset_now", "sections": ["general"]},
                     "backup")
        check("...a reset takes it back to the default",
              w.stored(pid)["time_left"] == "", w.stored(pid)["time_left"])
        await w.post(pid, {"how": "apply", "printer": b["printer"],
                           "parts": ["general"]}, "backup")
        check("...and a restore brings it back",
              w.stored(pid)["time_left"] == "blend",
              w.stored(pid)["time_left"])


async def test_camera_restored():
    print("Restore onto a printer that's off: its cameras")
    async with World() as w:
        pid, _e = await w.add("Martha")
        c = w.comp(pid)
        env = c._env

        async def cams():
            e = await env()
            e.cameras = {"case": {"snapshot": "http://127.0.0.1:9/a",
                                  "stream": ""},
                         "nozzle": {"snapshot": "http://127.0.0.1:9/b",
                                    "stream": ""}}
            return e
        c._env = cams
        await w.post(pid, {"camera": "case", "templates": {
            "complete": {"camera": "nozzle"}}})
        _st, b = await w.post(pid, {"how": "export", "parts": [
            "general", "stock"]}, "backup")
        restore = {"how": "apply", "printer": b["printer"],
                   "parts": ["general", "stock"]}

        def now():
            s = w.stored(pid)
            return s["camera"], (s["templates"].get("complete")
                                 or {}).get("camera")
        check("two cameras chosen", now() == ("case", "nozzle"), now())
        # On, and without them: another printer's backup
        c._env = env
        await w.post(pid, {"camera": "", "camera_none": False, "templates": {
            "complete": {"camera": ""}}})
        status, r = await w.post(pid, restore, "backup")
        check("a printer that doesn't have them: the ones here stay, and "
              "the console names what wasn't restored", status == 200
              and not any(now()) and any("case, nozzle" in n
                                         for n in r["notes"]), (now(), r))
        status, r = await w.post(pid, dict(restore, parts=["general"]),
                                 "backup")
        check("...only the parts restored are said", not any(
            "nozzle" in n for n in r["notes"]) and any(
                "case" in n for n in r["notes"]), r)
        await w.off()
        status, r = await w.post(pid, restore, "backup")
        check("off: both are restored", now() == ("case", "nozzle")
              and not r["notes"], (now(), r))


# ---- adding, addresses, names, plugins, destinations ---------------------

async def test_added_once():
    print("One printer, once; one name, once")
    async with World(3) as w:
        got = await asyncio.gather(w.add("Alpha", ready=False),
                                   w.add("Beta", ready=False))
        check("added in two tabs at once: one printer, the other refused",
              len(w.host.conf["printers"]) == 1
              and sorted(bool(e) for _p, e in got) == [False, True], got)
        pid = next(p for p, _e in got if p)
        name = w.host.printers[pid].display_name()
        pid2, err = await w.add(name.upper(), 1, ready=False)
        check("a name that's taken: refused, naming it",
              pid2 is None and name.upper() in str(err), err)
        pid2, err = await w.add("Gamma", 1, ready=False)
        await w.post(pid, {"name": "Kitchen"})
        status, r = await w.post(pid2, {"name": "kitchen"})
        check("renamed to another's name: refused, the field named",
              status == 400 and "kitchen" in r and (await (
                  await w.client.get(f"/p/{pid2}/server/pushraker/config"
                                     "?problem=1")).json())["result"][
                      "problem"]["field"] == "name", r)
        _p, err = await w.add("Delta", 0, ready=False)
        check("added again: said under the name it has now",
              "Kitchen" in str(err), err)
        status, _r = await w.post(pid, {"name": "KITCHEN"})
        check("its own name written another way: saved", status == 200, _r)
        _s, b = await w.post(pid, {"how": "export", "parts": ["general"]},
                             "backup")
        b["printer"]["settings"]["countdown"] = 7
        status, r = await w.post(pid2, {"how": "apply", "parts": ["general"],
                                        "printer": b["printer"]}, "backup")
        check("its backup restored onto another printer: that one keeps its "
              "name", status == 200 and w.stored(pid2)["name"] == "Gamma"
              and w.stored(pid2)["countdown"] == 7, r)
        # Two of one name from before
        path = w.comp(pid2).store.settings_path
        with open(path, encoding="utf-8") as f:
            text = f.read().replace("name: Gamma", "name: KITCHEN")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        await w.client.get(f"/p/{pid2}/server/pushraker/config")
        status, r = await w.post(pid2, {"name": "KITCHEN", "driver_temp": 90})
        check("two that share a name already: saved as they are",
              status == 200 and w.stored(pid2)["driver_temp"] == 90, r)
        status, r = await w.post(pid2, {"name": "Gamma"})
        check("...and can be renamed", status == 200, r)
        page = {"was": {"name": "Gamma"}, "loaded": {"name": "Gamma"}}
        await w.post(pid2, {"name": "Shed"})
        await w.post(pid, {"name": "Gamma"})
        status, r = await w.post(pid2, {"name": "Gamma", "driver_temp": 91,
                                        "page": page})
        check("a page opened before both were renamed: its save isn't "
              "refused for a name it didn't change", status == 200
              and w.stored(pid2)["name"] == "Shed", r)
        await w.off(1)
        names = {p["id"]: p["name"] for p in (await (await w.client.get(
            "/api/printers")).json())["printers"]}
        check("renamed, then off when Pushraker starts: listed under its "
              "new name", names.get(pid2) == "Shed", names)


async def test_address_kind():
    print("A printer's new address: another kind of printer there")
    async with World() as w:
        pid, _e = await w.add("Alpha", ready=False)
        bambu = {"found": True, "protocol": "bambu", "kind": "bambu",
                 "serial": "01P00A000000001", "url": "bambu://127.0.0.9"}

        async def probe(session, address, headers=None, timeout=0):
            return dict(bambu)
        was = w.host.conf["printers"][0]["url"]

        async def move(address="127.0.0.9"):
            r = await w.client.post(f"/api/printers/{pid}/address",
                                    json={"address": address})
            return r.status, await r.json()
        old, scan.PROBERS = scan.PROBERS, [("bambu", probe)]
        try:
            got = await move()
            check("a Bambu Lab printer's, for a Klipper printer: refused, "
                  "nothing changed", got[0] == 400 and "127.0.0.9" in
                  got[1]["error"]["message"]
                  and w.host.conf["printers"][0]["url"] == was, got)
            conf = w.host.printers[pid].conf
            conf.update(connector="bambu", username="01P00A000000002")
            got = await move()
            check("another Bambu Lab printer's (its serial number): refused",
                  got[0] == 400, got)
            real, w.host._add = w.host._add, lambda c: None
            conf["username"] = "01p00a000000001"
            got = await move()
            check("its own: taken", got[0] == 200
                  and conf["url"] == "bambu://127.0.0.9", got)
            w.host._add = real
        finally:
            scan.PROBERS = old
    async with World() as w:
        pid, _e = await w.add("Alpha", ready=False)
        conf = w.host.printers[pid].conf
        conf.update(connector="bambu", username="01P00A000000002")
        r = await w.client.post(f"/api/printers/{pid}/address",
                                json={"address": w.address()})
        check("a Klipper printer's, for a Bambu Lab printer: refused",
              r.status == 400, r.status)


async def test_address_links():
    print("A printer's new address: its links follow it")
    async with World() as w:
        pid, _e = await w.add("Alpha")
        status, r = await w.post(pid, {"remote_host": "127.0.0.1"})
        check("links on the printer's address: stored", status == 200
              and w.stored(pid).get("remote_host") == "127.0.0.1", r)
        # (the same printer, answering at another address)
        there = TestServer(w.fakes[0].app(), host="127.0.0.2")
        await there.start_server()
        try:
            r = await w.client.post(
                f"/api/printers/{pid}/address",
                json={"address": f"127.0.0.2:{there.port}"})
            got = w.stored(pid)
            check("the address changed: its links open the new one, not "
                  "the old", r.status == 200
                  and got.get("remote_host") == "127.0.0.2"
                  and "//127.0.0.2" in str(got.get("printer_url")),
                  (r.status, got.get("remote_host"), got.get("printer_url")))
            await w.post(pid, {"remote_host": "printer.example.com"})
            r = await w.client.post(f"/api/printers/{pid}/address",
                                    json={"address": w.address()})
            check("links on a name of the owner's: left as they are",
                  r.status == 200 and w.stored(pid).get("remote_host")
                  == "printer.example.com", (r.status, w.stored(pid).get(
                      "remote_host")))
        finally:
            await there.close()


async def test_links_a_phone_opens():
    print("An address nobody chose: only one a phone can open")
    async with World() as w:
        pid, _e = await w.add("Alpha")
        comp = w.comp(pid)

        def filled(host, **s):
            comp._host = host
            return comp._own_facts(dict({"name": "Alpha"}, **s)).get(
                "remote_host")
        was = comp._host
        try:
            got = {h: filled(h) for h in (
                "127.0.0.1", "localhost", "::1", "moonraker",
                "host.docker.internal", "192.168.1.50", "voron.local")}
            check("this computer's own address, or a Docker name: not "
                  "filled in (links that open nothing on a phone)",
                  [h for h, v in got.items() if v] == [
                      "192.168.1.50", "voron.local"], got)
            check("...nor from a link on such an address", not filled(
                "127.0.0.1", printer_url="http://localhost:7125/"),
                filled("127.0.0.1", printer_url="http://localhost:7125/"))
            check("one that was chosen: kept", filled(
                "192.168.1.50", remote_host="localhost") == "localhost")
        finally:
            comp._host = was


def zipped(version, ext_id="mine_t"):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr(f"{ext_id}/plugin.json", json.dumps({
            "id": ext_id, "kind": "plugin", "name": "Mine",
            "version": version, "match": {"objects_all": ["mything"]}}))
        z.writestr(f"{ext_id}/__init__.py", "OBJECT = 'mything'\n")
    return base64.b64encode(b.getvalue()).decode()


async def test_third_party_again():
    print("A third-party plugin's next version")
    async with World(2) as w:
        for f in w.fakes:
            f.objects = f.objects + ["mything"]
        a, _e = await w.add("Alpha", 0)
        b, _e = await w.add("Beta", 1)

        def on(d):
            x = next(x for x in d["plugins"] if x["id"] == "mine_t")
            return x["version"], {p["id"]: p["on"] for p in x["printers"]}
        d = await w.plugins(action="upload", name="m.zip", data=zipped("1.0"))
        check("new: on no printer yet", on(d) == (
            "1.0", {a: False, b: False}), (d["error"], on(d)))
        await w.plugins(action="printers", id="mine_t", install=[a])
        d = await w.plugins(action="upload", name="m.zip", data=zipped("1.1"))
        check("its next version: on the printers it was on, no other",
              on(d) == ("1.1", {a: True, b: False}), (d["error"], on(d)))
        reg = ex.REGISTRY
        real = reg.install_repo
        blob = base64.b64decode(zipped("1.2"))
        reg.install_repo = lambda url, *_a: reg.install_upload(
            blob, "m.zip", False)
        try:
            d = await w.plugins(action="repo", url="https://example.com/m")
        finally:
            del reg.install_repo
        assert real == reg.install_repo
        check("...from its address the same",
              on(d) == ("1.2", {a: True, b: False}), (d["error"], on(d)))
        await w.plugins(action="remove", id="mine_t")


async def test_last_destination():
    print("The last destination removed on one printer's page")
    async with World(3) as w:
        a, _e = await w.add("Alpha", 0)
        b, _e = await w.add("Beta", 1)
        c, _e = await w.add("Gamma", 2)
        two = [hook(), hook(id="d2", name="Two")]
        await w.post(a, {"destinations": two, "enabled": False})
        for p in (b, c):
            check("(on)", (await w.post(p, {"enabled": p == b}))[0] == 200)
        status, r = await w.post(a, {"destinations": two[:1]})
        check("one of two: the others' notifications stay on",
              w.stored(b)["enabled"] and not r["notes"], r["notes"])
        status, r = await w.post(a, {"destinations": []})
        check("the last: off where they were on, said in the console, by "
              "name", status == 200 and not w.stored(b)["enabled"]
              and [n for n in r["notes"] if "Beta" in n
                   and "Gamma" not in n], r["notes"])
        status, r = await w.post(b, {"driver_temp": 77})
        check("...and the other printer's settings can be saved",
              status == 200, r)


# ---- every action, with the printer off ----------------------------------

def files(w):
    """Every settings file there is: {file: lines}, the secrets too."""
    out = {}
    for folder, _d, names in os.walk(w.data.name):
        for n in names:
            path = os.path.join(folder, n)
            rel = os.path.relpath(path, w.data.name)
            if n == "standalone.json":
                with open(path, encoding="utf-8") as f:
                    out[rel] = [f"{k}: {json.dumps(v, sort_keys=True)}"
                                for k, v in json.load(f).items()]
            elif n.endswith((".conf", ".secrets")):
                with open(path, encoding="utf-8") as f:
                    out[rel] = f.read().splitlines()
    return out


def changed(was, now):
    """The settings that differ, by name, those at their default ("# x:")
    as the ones written."""
    out = set()
    for rel in set(was) | set(now):
        a, b = was.get(rel, []), now.get(rel, [])
        for line in [x for x in a if x not in b] + [
                x for x in b if x not in a]:
            out.add(re.split(r"[:=]", line.lstrip("# "))[0].strip()
                    or "(blank)")
    return out


async def test_everything_while_off():
    """Every settings action there is run once with the printer off since
    Pushraker started: only what it is about may change in the files."""
    print("Every settings action, the printer off: nothing else changes")
    from test_settings import everything_set
    async with World() as w:
        u1(w.fakes[0])
        pid, _e = await w.add("Martha")
        w.host.conf["plugins_off"] = {}
        c = w.comp(pid)
        env = c._env

        async def cams():
            e = await env()
            e.cameras = {"case": {"snapshot": "http://127.0.0.1:9/a",
                                  "stream": ""}}
            return e
        c._env = cams
        want = everything_set()
        for k in ("hooks", "custom_kept", "system_channels"):
            want.pop(k)
        with hostmod_patched():
            status, r = await w.post(pid, dict(want, name="Martha",
                                               time_left="blend"))
        check("every setting set", status == 200, r)
        await w.post(pid, {"add": "Octo"}, "hooks")
        await w.client.get("/api/printers")
        await w.client.get(f"/p/{pid}/")
        parts = list(st.BACKUP_PARTS)
        _s, whole = await w.post(pid, {"how": "export", "parts": parts},
                                 "backup")
        _s, dests = await w.post(pid, {"how": "export",
                                       "destinations": True}, "backup")
        await w.off()
        await w.client.get("/api/printers")
        r = await w.client.get(f"/p/{pid}/server/pushraker/config")
        view = (await r.json())["result"]
        check("(off, and not known)", not w.comp(pid).env.known
              and w.comp(pid).printer.time_default == "blend")

        async def run(name, may, act, back=False):
            """act() changes no setting but `may`. back: and then all is as
            it was before the last reset."""
            was = files(w)
            got = await act()
            now = files(w)
            hit = changed(was, now)
            check(f"{name}: " + (", ".join(sorted(may)) or "nothing")
                  + " changed, no more", hit <= set(may)
                  and (not may or hit), (sorted(hit), got))
            return got

        def post(body, where="config"):
            return lambda: w.post(pid, body, where)

        def host(path, body, method="post"):
            async def go():
                r = await getattr(w.client, method)(path, json=body)
                return r.status, (await r.json()).get("error")
            return go
        # What a page sends when nothing on it was touched
        same = {k: v for k, v in view.items() if k != "meta"
                and not k.startswith(("has_", "_"))}
        same["destinations"] = [
            {k: v for k, v in d.items() if "problem" not in k
             and not k.startswith("has_")} for d in view["destinations"]]
        same["time_left"] = view["time_left"] or view["meta"]["time_default"]
        keep = dict(same)
        await run("Save with nothing changed", [], post(keep))
        await run("a rename", ["name", "printers"],
                  post(dict(keep, name="Martha 2")))
        await run("...and back", ["name", "printers"], post(keep))
        await run("a number", ["driver_temp"], post({"driver_temp": 71}))
        await run("...and back", ["driver_temp"],
                  post({"driver_temp": want["driver_temp"]}))
        await run("a topic", ["dest_channels", "topics", "topic"],
                  post({"dest_channels": dict(
                      view["dest_channels"], d1="other")}))
        await run("...and back", ["dest_channels", "topics", "topic"],
                  post({"dest_channels": view["dest_channels"]}))
        await run("notifications off", ["enabled"], post({"enabled": False}))
        await run("...and on", ["enabled"], post({"enabled": True}))
        await run("an incoming webhook added", ["incoming_webhooks"],
                  post({"add": "Two"}, "hooks"))
        await run("...and deleted", ["incoming_webhooks"],
                  post({"delete": "Two"}, "hooks"))
        await run("Send Test", [], post({}, "test"))
        await run("Export", [], post({"how": "export", "parts": parts},
                                     "backup"))
        await run("Restore of everything as it was", [], post(
            {"how": "apply", "printer": whole["printer"], "parts": parts,
             "known": dests["destinations"]}, "backup"))
        for part in parts:
            was = files(w)
            await w.post(pid, {"how": "reset_now", "sections": [part]},
                         "backup")
            cut = changed(was, files(w))
            # (all of it: a notification's buttons are named in another part)
            await w.post(pid, {"how": "apply", "printer": whole["printer"],
                               "parts": parts,
                               "known": dests["destinations"]}, "backup")
            # (an incoming webhook restored has a new key)
            left = changed(was, files(w)) - {"incoming_webhooks"}
            check(f"Reset, then Restore of {part}: back as it was",
                  cut and not left, (sorted(cut)[:9], sorted(left)))
        off = ["plugins_off", "plugin_links"]
        await run("a plugin taken off", off, host("/api/plugins", {
            "action": "printers", "id": "happy_hare", "uninstall": [pid]}))
        got = await run("...added again: refused, its hardware isn't seen",
                        [], host("/api/plugins", {
                            "action": "printers", "id": "happy_hare",
                            "install": [pid]}))
        check("...and said", "not detected" in str(got[1]), got)
        await run("a plugin's own setting", [], host("/api/plugins", {
            "action": "auto", "id": "happy_hare", "on": True}))
        await run("a new address where nothing answers", [], host(
            f"/api/printers/{pid}/address", {"address": "127.0.0.1:9"}))
        for how in ("add", "remove"):
            await run(f"macros: {how}", [], host(
                f"/api/printers/{pid}/macros", {}, "post"
                if how == "add" else "delete"))
            await run(f"HelixScreen: {how}", [],
                      post({"action": how}, "screen"))
        await run("the language", ["language"], host(
            "/api/language", {"language": "en"}))
        # (another harness reconnects it: the same settings, read again)
        await run("the harness chosen by hand", ["printers"], host(
            f"/api/printers/{pid}/harness", {"harness": "snapmaker_u1"}))
        await run("...Save with nothing changed", [], post(keep))
        await run("...detected again", ["printers"], host(
            f"/api/printers/{pid}/harness", {"harness": ""}))
        await run("...Save with nothing changed", [], post(keep))
        was = files(w)
        await w.post(pid, {"destinations": [
            d for d in same["destinations"] if d["id"] != "d2"]})
        gone = {x for f in files(w).values() for x in f}
        d1 = [x for f in was.values() for x in f if x.startswith("d1.")]
        now = w.stored(pid)
        check("a destination removed: the other one, its token and its "
              "topic stay", len(d1) and set(d1) <= gone and [
                  d["id"] for d in now["destinations"]] == ["d1"]
              and now["dest_channels"] == {"d1": "mine"}
              and now["time_left"] == "blend" and now["camera"] == "case",
              (d1, now["dest_channels"]))


# ---- on the pages, in a browser -------------------------------------------

@contextlib.asynccontextmanager
async def browser():
    import shutil
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        try:
            b = await p.chromium.launch(args=["--no-sandbox"])
        except Exception:
            path = next(filter(None, map(shutil.which, (
                "google-chrome", "chromium", "chromium-browser"))))
            b = await p.chromium.launch(executable_path=path,
                                        args=["--no-sandbox"])
        try:
            yield b
        finally:
            await b.close()


async def opened(b):
    """A new page; pg.seen: its script errors, and what it got no answer to."""
    pg = await b.new_page(viewport={"width": 1280, "height": 900})
    pg.seen = []
    pg.on("pageerror", lambda e: pg.seen.append(str(e)))
    pg.on("request", lambda r: pg.seen.append(r.url))
    pg.on("requestfinished", lambda r: pg.seen.remove(r.url)
          if r.url in pg.seen else None)
    return pg


async def settled(pg):
    """The page has its settings."""
    try:
        await pg.wait_for_function("(document.getElementById('nt-name') || "
                                   "{}).value", timeout=20000)
    except Exception:
        raise AssertionError((pg.url, pg.seen[-12:],
                              (await pg.inner_text("body"))[:300]))
    await pg.wait_for_timeout(1500)


async def restore_on_page(w, pg, bundle):
    """Restore… with this file, everything ticked; the console's text."""
    path = os.path.join(w.data.name, "backup.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(bundle, f)
    await pg.set_input_files("#bk-file, #hm-rs-file", path)
    await pg.wait_for_selector("#bk-modal.open", timeout=20000)
    await pg.wait_for_function(
        "!document.getElementById('bk-yes').disabled", timeout=10000)
    await pg.click("#bk-yes")


async def console(pg):
    await pg.wait_for_function(
        "(() => { const c = document.getElementById('pr-run-close');"
        " return c && document.getElementById('pr-run').classList"
        ".contains('open') && !c.disabled; })()", timeout=60000)
    return await pg.inner_text("#pr-console")


async def test_on_the_page():
    print("On the pages, in a browser")
    try:
        import playwright  # noqa: F401
    except ImportError:
        print("Playwright isn't installed: skipped")
        return
    async with browser() as b, World(2) as w:
        for f in w.fakes:
            u1(f)
        a, _e = await w.add("Martha #1", 0)
        z, _e = await w.add("R&D's <b>", 1)
        w.host.conf["plugins_off"] = {}
        w.host.conf["agreed"] = "2026-12-25 00:00:00"
        w.host.save()
        await w.post(a, {"time_left": "blend", "driver_temp": 77})
        await w.plugins(action="link", id="happy_hare", printer=a,
                        url="http://10.0.0.4/box")
        each = [(await w.post(p, {"how": "export", "parts": list(
            st.BACKUP_PARTS)}, "backup"))[1]["printer"] for p in (a, z)]
        _s, r = await w.post(a, {
            "how": "bundle", "printers": each, "destinations": [],
            "pushraker": {"plugins": {"harnesses": [], "plugins": [{
                "id": "happy_hare", "name": "Happy Hare", "kind": "plugin",
                "third_party": False, "uploaded": False, "held": False,
                "version": "", "source": "", "build": "", "auto": None,
                "options": {}, "on": ["Martha #1", "R&D's <b>"],
                "known": ["Martha #1", "R&D's <b>"]}]}}}, "backup")
        bundle = r["backup"]
        pg = await opened(b)

        def url(path):
            return str(w.client.make_url(path))

        async def rename(name):
            """Typed on the page, and Save & Apply; the console's text."""
            await pg.evaluate("""name => {
                const n = document.getElementById('nt-name');
                n.value = name;
                n.dispatchEvent(new Event('input', {bubbles: true})); }""",
                              name)
            bad = await pg.evaluate("document.getElementById('nt-name')"
                                    ".classList.contains('nt-live-bad')")
            await pg.evaluate("document.getElementById('pr-save').click()")
            return bad, await console(pg)
        # (once while it's on: a page's first save writes where each
        # notification goes, and this browser's address)
        await pg.goto(url(f"/p/{a}/"))
        await settled(pg)
        await rename("Martha 1")
        await w.off(0)
        await pg.goto(url(f"/p/{a}/"))
        await settled(pg)
        text = await pg.inner_text("body")
        check("names as they were typed, on the page", "Martha 1" in text
              and "R&D's <b>" in text, text[:300])
        # Save & Apply on the page of a printer that's off
        was = files(w)
        bad, said = await rename("Martha's / #1")
        hit = changed(was, files(w))
        check("off, renamed on its page: only its name changes in the files",
              not bad and w.stored(a)["name"] == "Martha's / #1"
              and hit <= {"name", "printers", "browser_timezone",
                          "public_port", "public_port_at", "address",
                          # (rows not shown for a U1, shown while it isn't
                          # known: written for the first time)
                          "dryer_done", "dryer_fault", "dryer_lost",
                          "dryer_humid", "mmu_humid", "slot_empty",
                          "driver_hot",
                          "chamber_fault", "chamber_reached",
                          "chamber_waiting"}, (sorted(hit), [
                              x for f, v in files(w).items() for x in v
                              if x not in was.get(f, [])][:12], said))
        await w.post(a, {"name": "Martha #1"})
        await pg.goto(url("/"))
        await pg.goto(url(f"/p/{a}/#backup"))
        await settled(pg)
        await restore_on_page(w, pg, bundle)
        said = await console(pg)
        check("Restore, one printer off: its plugin and the plugin's "
              "address stay", "happy_hare" not in (w.host.conf.get(
                  "plugins_off") or {}).get(a, []) and w.stored(a)[
                      "plugin_links"] == {"happy_hare": "http://10.0.0.4/box"},
              (w.host.conf.get("plugins_off"), said))
        # On neither here, both on in the backup
        w.host.conf["plugins_off"] = {a: ["happy_hare"], z: ["happy_hare"]}
        await pg.goto(url("/"))
        await pg.goto(url(f"/p/{a}/#backup"))
        await settled(pg)
        await restore_on_page(w, pg, bundle)
        said = await console(pg)
        check("...added to the one that's on; the console names the one it "
              "couldn't be added to", w.host.conf["plugins_off"]
              == {a: ["happy_hare"]} and "not added to Martha #1," in said,
              (w.host.conf["plugins_off"], said))
        errors = [x for x in pg.seen if not x.startswith("http")]
        check("no script error", not errors, errors)
        await pg.close()

    # Two of one name in the backup, restored before the first printer
    async with browser() as b, World(2) as w:
        a, _e = await w.add("Alpha", 0)
        z, _e = await w.add("Beta", 1)
        await w.post(a, {"driver_temp": 71})
        await w.post(z, {"driver_temp": 72})
        each = [(await w.post(p, {"how": "export", "parts": list(
            st.BACKUP_PARTS)}, "backup"))[1]["printer"] for p in (a, z)]
        for x, n in zip(each, (0, 1)):
            x["name"] = x["settings"]["name"] = "Twin"
            x["address"] = w.address(n)
        _s, r = await w.post(a, {"how": "bundle", "printers": each,
                                 "destinations": [], "pushraker": {}},
                             "backup")
        bundle = r["backup"]
        for p in (a, z):
            await w.client.delete(f"/api/printers/{p}")
        w.host.conf["agreed"] = "2026-12-25 00:00:00"
        pg = await opened(b)
        await pg.goto(str(w.client.make_url("/")))
        await pg.wait_for_timeout(1500)
        await restore_on_page(w, pg, bundle)
        for _ in range(60):
            # (onboarding's questions: No to each. The page goes from
            # Pushraker's own to a printer's meanwhile)
            await pg.wait_for_timeout(500)
            try:
                await pg.evaluate("""() => document.querySelectorAll(
                    '.pr-modal.open button, .hm-modal.open button').forEach(b => {
                    if (/skip/i.test(b.textContent) && !b.disabled) b.click(); })
                """)
                if "/p/" in pg.url and await pg.evaluate(
                        "(() => { const c = document.getElementById("
                        "'pr-run-close'); return !!c && !c.disabled &&"
                        " document.getElementById('pr-run').classList"
                        ".contains('open'); })()"):
                    break
            except Exception as e:
                if "context was destroyed" not in str(e):
                    raise
        got = {w.stored(p)["name"]: w.stored(p)["driver_temp"]
               for p in w.host.printers}
        check("two of one name in the backup: both added, each with its own "
              "settings", got == {"Twin": 71, "Twin 2": 72},
              (got, pg.url, await pg.inner_text("body")))
        await pg.close()


def test_rows_without_klipper():
    """What a printer without Klipper can never send isn't offered."""
    print("Rows of printers without Klipper")
    ex.REGISTRY.install_dir = None
    for i in ("anycubic", "bambu", "elegoo", "marlin", "prusa"):
        p = ex.REGISTRY.module(i)
        p = importlib.import_module(p.__name__ + ".printer").FALLBACK(
            ["extruder", "heater_bed", i])
        gone = set(p.rows_unavailable) | p.missing_rows()
        check(f"{i}: no Klipper shutdown", "shutdown" in gone
              and "error" not in gone, sorted(gone))
        if i != "marlin":       # (OctoPrint's computer can have others)
            asked = []
            discover.web_pages((), host="192.0.2.7", title=lambda port, host:
                               asked.append(port), **(
                {} if p.web_ports is None else {"ports": p.web_ports}))
            check(f"{i}: no web pages are looked for on it", asked == [],
                  asked)
        # (component._watch_known: without them nothing is compared)
        knows = getattr(p, "own_spools", None) is not None
        check(f"{i}: spool notifications only where it says what is left",
              ({"filament_short", "filament_low"} <= gone) != knows,
              sorted(gone))


TESTS = [test_rows_without_klipper, test_moonraker_login, test_name_kept, test_name_sent, test_name_added, test_time_left,
         test_camera_restored, test_added_once, test_address_kind,
         test_address_links, test_links_a_phone_opens,
         test_third_party_again, test_last_destination,
         test_everything_while_off, test_on_the_page]

if __name__ == "__main__":
    if TestClient is None:
        print("tornado isn't installed: skipped")
        sys.exit(0)
    for t in TESTS:
        if not parts.wanted(t.__name__):
            continue
        try:
            r = t()
            if asyncio.iscoroutine(r):
                asyncio.run(r)
        except Exception as e:
            traceback.print_exc()
            check(f"{t.__name__} runs to its end", False, repr(e))
    print(f"{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
