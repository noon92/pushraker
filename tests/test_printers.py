#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Standalone's printers: what they're called, adding them, their address,
and that nothing done while one is switched off loses its settings. On
test_standalone.py's stand-in Moonraker.

  python3 tests/test_printers.py      (needs aiohttp)
"""

import argparse
import asyncio
import base64
import contextlib
import email
import email.header
import io
import json
import os
import re
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_standalone as T  # noqa: E402

try:
    from aiohttp.test_utils import TestClient, TestServer
    from pushraker.standalone import host as hostmod, scan
    from pushraker import __main__ as cli, extensions as ex, settings as st
except ImportError:
    TestClient = None

_passes = _failures = 0

# What people call a printer, and what each place a name goes to might trip on
NAMES = ["Dave's U1", "Voron #2", "Voron # 2", "# 1", "a ;b", "AC/DC", "R&D",
         "Flashforge AD5X / Creator 5", "Ma\"rt\"ha", '"Quoted"', "<b>x</b>",
         "50% [off]", "{name} {{ 1 }}", "{% if %}", "a: b = c", "\\n *x* _y_",
         "מרתה", "Принтер №2", "打印机", "🖨️ Bob", "C++ @home, 2", "Clyde",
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
    for name in ("", " ", "a\nb", "a\u202eb", "x" * 61):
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
    import requests
    import smtplib

    class Answer:
        status_code, headers, reason = 200, {}, "OK"
        text, content = '{"ok": true, "status": 1}', b'{"ok": true}'

        def json(self):
            return {"ok": True, "status": 1, "result": {"message_id": 1}}

    def post(url, data=None, **kw):
        sent.append((url, data if data is not None else kw.get("json"), kw))
        return Answer()

    class SMTP:
        def __init__(self, *_a, **_k):
            pass

        def __getattr__(self, what):
            def fn(*a, **_k):
                if what == "sendmail":
                    sent.append(("mail", a[2], {}))
                    return {}
                return 250, b"ok"
            return fn
    old = (requests.post, requests.request, smtplib.SMTP, smtplib.SMTP_SSL)
    requests.post = post
    requests.request = lambda _m, url, **kw: post(url, **kw)
    smtplib.SMTP = smtplib.SMTP_SSL = SMTP
    try:
        yield
    finally:
        (requests.post, requests.request, smtplib.SMTP,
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
                    "n": "a_topic", "e": "b@example.com", "t": "123456"}})
        check("seven destinations saved", status == 200, r)
        for name in NAMES:
            status, r = await w.post(pid, {"name": name})
            if status != 200:
                check(f"{name}: saved", False, r)
                continue
            sent = []
            with outbox(sent):
                await c._send_unchecked("complete", f"✅ {name} complete",
                                        "Benchy")
                for _ in range(40):
                    if len(sent) >= 7:
                        break
                    await asyncio.sleep(0.05)
            title, bad = f"✅ {name} complete", []
            kinds = set()
            for url, data, _kw in sent:
                if isinstance(data, (str, bytes)) and url != "mail":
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


TESTS = [test_name_kept, test_name_sent, test_name_added]

if __name__ == "__main__":
    if TestClient is None:
        print("aiohttp isn't installed: skipped")
        sys.exit(0)
    only = sys.argv[1:]
    for t in TESTS:
        if only and not any(x in t.__name__ for x in only):
            continue
        r = t()
        if asyncio.iscoroutine(r):
            asyncio.run(r)
    print(f"{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
