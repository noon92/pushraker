#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What of a notification has arrived is never sent again, and what failed
is tried again or said (arrived.py): an email to several people, a Signal
message to several people, a long text in pieces, Telegram's text and
picture. The senders against stand-in servers on this computer. The minutes of the retries run in fractions of a second.

  python3 tests/test_arrived.py [test_name ...]
"""

import asyncio
import concurrent.futures
import contextlib
import itertools
import json
import logging
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402
import test_send_path as sp  # noqa: E402

pn, st, tp = sp.pn, sp.st, sp.tp
check, scaled, Svc, mk, entry_of = \
    sp.check, sp.scaled, sp.Svc, sp.mk, sp.entry_of

K = 200.
POOL = concurrent.futures.ThreadPoolExecutor(8)


_titles = itertools.count(1)


def new(what="complete"):
    """A title no other notification of these tests has (their histories
    share a folder)."""
    return f"U1 {what} {next(_titles)}"


async def until(there, most=30.):
    """What there() gives, once it is something. (However busy the computer
    is: no test here goes by how long a thing takes.)"""
    end = time.monotonic() + most
    while True:
        got = there()
        if got or time.monotonic() > end:
            return got
        await asyncio.sleep(.01)


async def entry(c, title):
    """Its entry in History, once all of it is over."""
    def over():
        with c.history._lock:
            going = any(e.data["title"] == title for e in c.history._open)
        return not going and entry_of(c, title)
    return await until(over) or {"sends": [{}]}


def real(c, name, channel, url):
    """The destination `name` sends by its real sender."""
    ap = pn.sending.Services()
    assert ap.add(url), url
    for r, (img, ds) in list(c.rows.items()):
        c.rows[r] = (img, [pn.Destination(
            channel, ap, channel == "email", name, url)
            if d.name == name else d for d in ds])

    async def run(fn, *a):
        return await asyncio.get_running_loop().run_in_executor(POOL, fn, *a)
    c.eventloop.run_in_thread = run
    return ap


# ---- a mail server -------------------------------------------------------

class Mail:
    """rcpt(address), data(address, message): its answer, None: takes it.
    `slow`: seconds until it confirms a message."""

    def __init__(self, rcpt=None, data=None, slow=0.):
        self.rcpt = rcpt or (lambda a: None)
        self.data = data or (lambda a, m: None)
        self.slow = slow
        self.got = []       # (address, when, message)
        self.asked = []     # every RCPT
        s = self.sock = socket.socket()
        s.bind(("127.0.0.1", 0))
        s.listen(20)
        self.port = s.getsockname()[1]
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        while True:
            k, _ = self.sock.accept()
            threading.Thread(target=self.one, args=(k,), daemon=True).start()

    def one(self, k):
        f = k.makefile("rb")

        def say(text):
            k.sendall(text.encode() + b"\r\n")
        say("220 x")
        to = ""
        while True:
            line = f.readline().decode()
            word = line[:4].upper()
            if not line:
                return
            if word == "RCPT":
                to = line[line.index("<") + 1:line.index(">")]
                self.asked.append(to)
                say(self.rcpt(to) or "250 ok")
            elif word == "DATA":
                say("354 go")
                text = b""
                while not text.endswith(b"\r\n.\r\n"):
                    text += f.readline()
                no = self.data(to, text)
                if not no:
                    self.got.append((to, time.monotonic(), text))
                time.sleep(self.slow)
                try:
                    say(no or "250 ok")
                except OSError:
                    return
            elif word == "QUIT":
                say("221 x")
                return
            else:
                say("250 x")

    def to(self, who):
        return [m for a, _, m in self.got if a == who]


def mail(rows, server, to, others=None, image="none"):
    log = []
    _, c = mk(rows, dict({"Mail": Svc(log, "email")}, **(others or {})),
              image=image)
    s = dict(st.defaults("U1"), email_host="127.0.0.1",
             email_port=server.port, email_security="none",
             email_username="", email_password="",
             email_from="a@example.org", email_to=to)
    real(c, "Mail", "email", st.email_url(s))
    c.errors = []
    c._pushraker_error = lambda what, cause="", *a, **k: \
        c.errors.append((what, cause))
    return c


GOOD, GONE = "good@example.org", "gone@example.org"


async def test_mail_one_refused():
    print("Email to two people, the server refuses one")
    scaled(K)
    m = Mail(lambda a: "550 5.1.1 No such user" if a == GONE else None)
    c = mail(["complete", "progress_50"], m, f"{GONE}, {GOOD}")
    title = new()
    a = asyncio.ensure_future(c._send("complete", title, "x", plain=True))
    await until(lambda: m.asked)
    b = asyncio.ensure_future(c._send("progress_50", "U1 50%", "x",
                                      plain=True))
    sent = await a, await b
    check("the other gets each notification once", len(m.to(GOOD)) == 2,
          len(m.to(GOOD)))
    e = (await entry(c, title))["sends"][0]
    check("...and at the first attempt, what follows too", sent == (
        True, True) and m.asked == [GONE, GOOD] * 2, (sent, m.asked))
    check("History: sent, and who doesn't have it and why", e.get("ok")
          and any(GONE in x[1] and "550" in x[1] for x in e["log"]), e)
    check("Pushraker errors says it, without the address (it goes to other "
          "services)", c.errors and "didn't reach everyone" in c.errors[0][0]
          and c.errors[0][1].startswith("550")
          and GONE not in str(c.errors), c.errors)


async def test_mail_all_refused():
    print("Email to one person, whom the server refuses")
    scaled(K)
    m = Mail(lambda a: "550 5.1.1 No such user")
    c = mail(["complete"], m, GONE)
    sent = await c._send("complete", new(), "x", plain=True)
    check("not sent, after one attempt", sent is False
          and m.asked == [GONE], (sent, m.asked))
    check("...said as that", c.errors and "Couldn't send" in c.errors[0][0],
          c.errors)
    m = Mail(lambda a: "550 4.2.0 Try again later" if len(m.asked) < 3
             else None)
    c = mail(["complete"], m, GOOD)
    sent = await c._send("complete", new(), "x", plain=True)
    check("a 5xx that says 4.x.x (later) is tried again", sent is True
          and len(m.asked) == 3, (sent, m.asked))


async def test_mail_one_later():
    print("Email to two people, the server wants one of them later")
    k = 60.
    scaled(k)
    takes = threading.Event()
    m = Mail(lambda a: "450 4.2.0 Greylisted" if a == GONE and
             not takes.is_set() else None)
    c = mail(["complete", "progress_50"], m, f"{GONE}, {GOOD}")
    title, status = new(), new("50%")
    a = asyncio.ensure_future(c._send("complete", title, "x", plain=True))
    await until(lambda: m.asked)
    b = asyncio.ensure_future(c._send("progress_50", status, "x",
                                      plain=True))
    sent = await a, await b
    # (a status notification isn't tried on after its first minute)
    await entry(c, status)
    check("the other has both while the one still waits, once each",
          sent == (True, True) and len(m.to(GOOD)) == 2
          and not m.to(GONE), (sent, [x[0] for x in m.got]))
    takes.set()
    await until(lambda: m.to(GONE))
    await entry(c, title)
    check("...and the one gets it when the server takes it, once",
          len(m.to(GONE)) == 1 and len(m.to(GOOD)) == 2, len(m.to(GONE)))
    check("...nothing said about it, since all have it",
          not [e for e in c.errors if "complete" in e[0]], c.errors)
    check("the line is empty afterwards", await until(lambda: not [
        g for g in c._gates.values() if g.waiting]), c._gates)


async def test_mail_picture_refused():
    print("Email whose picture the server refuses")
    scaled(K)
    m = Mail(data=lambda a, t: "552 5.3.4 Message too big"
             if b"image/jpeg" in t else None)
    c = mail(["complete"], m, f"{GOOD}, {GONE}", image="snapshot")
    snap = tp.snapshot_file()
    sent = await c._send("complete", new(), "x", plain=True,
                         snapshot=snap, snapshot_ready=True)
    check("the text at once, to each once", sent is True
          and len(m.to(GOOD)) == len(m.to(GONE)) == 1
          and len(m.asked) == 4, (sent, m.asked))


async def test_mail_busy_keeps_picture():
    print("Email with a picture, the server says: try again later")
    scaled(K)
    n = [0]

    def data(a, t):
        n[0] += 1
        return "451 4.7.1 Please try again later" if n[0] == 1 else None
    m = Mail(data=data)
    c = mail(["complete"], m, GOOD, image="snapshot")
    sent = await c._send("complete", new(), "x", plain=True,
                         snapshot=tp.snapshot_file(), snapshot_ready=True)
    await parts.pause(.3)
    got = m.to(GOOD)
    check("one email, with its picture", sent is True and len(got) == 1
          and b"image/jpeg" in got[0], (sent, len(got), n))


async def test_mail_slow_server():
    print("A mail server that confirms late")
    scaled(K)
    from pushraker import mailsend
    was = mailsend.CONNECT_TIMEOUT, mailsend.MAIL_TIMEOUT
    m = Mail(slow=4.)
    c = mail(["complete"], m, GOOD)
    mailsend.CONNECT_TIMEOUT = 3.
    try:
        sent = await c._send("complete", new(), "x", plain=True)
    finally:
        mailsend.CONNECT_TIMEOUT = was[0]
    await parts.pause(.2)
    check("one email, not one more for each attempt", sent is True
          and len(m.got) == 1 and was[1] >= 60, (sent, len(m.got)))


async def test_mail_send_test():
    print("Send Test to two people, the server refuses one")
    scaled(K)
    m = Mail(lambda a: "550 5.1.1 No such user" if a == GONE else None)
    c = mail(["complete"], m, f"{GONE}, {GOOD}")
    d = c.rows["complete"][1][0]
    mine = pn.SendLog.tag(d.ap)
    ok, _pic, tries, why = await c._test_out(
        d.ap, "email", mine, "Test", "<!doctype html>x", tp.snapshot_file(),
        [])
    check("it says which one, and the other has one email", not ok
          and "550" in why and GONE in why and tries == 1
          and len(m.to(GOOD)) == 1, (ok, why, tries, len(m.to(GOOD))))


# ---- others --------------------------------------------------------------

def web(answer):
    """A web server; answer(path, body) -> (status, JSON). (its address,
    every request)."""
    got = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"] or 0))
            code, out = answer(self.path, body)
            got.append((self.path, code, body))
            out = json.dumps(out).encode()
            self.send_response(code)
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)
        do_PUT = do_POST

        def log_message(self, *a):
            pass
    s = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{s.server_address[1]}", got


def took(got, *words):
    return [p for p, code, body in got if code < 300
            and all(w.encode() in p.encode() + body for w in words)]


async def signal(answer, rows=("complete",)):
    scaled(K)
    base, got = web(answer)
    _, c = mk(list(rows), {"S": Svc([], "signal")})
    d = dict(st.new_destination("signal", "s"), service_server=base,
             service_user="+15550000001",
             service_channel="+15550000002, +15550000003, +15550000004")
    s = dict(st.defaults("U1"), enabled=True, destinations=[d])
    real(c, "S", "signal", st.row_url(st.view(s, d), "complete", "default",
                                      st.Env()))
    c.errors = []
    c._pushraker_error = lambda what, *a, **k: c.errors.append(what)
    return c, got


async def test_signal():
    print("Signal to three people")
    n = [0]

    def one_down(path, body):
        n[0] += b"0003" in body
        return (500, {"error": "Network failure"}) \
            if b"0003" in body and n[0] < 3 else (201, {"timestamp": "1"})
    c, got = await signal(one_down)
    sent = await c._send("complete", new(), "x", plain=True)
    await until(lambda: took(got, "+15550000003"))
    await asyncio.sleep(.1)
    check("one failed for a while: each has it once", sent is True and [
        len(took(got, x)) for x in ("+15550000002", "+15550000003",
                                    "+15550000004")] == [1, 1, 1],
          (sent, [(x[1], x[2][-60:]) for x in got]))

    c, got = await signal(lambda p, b: (400, {
        "error": "Unregistered user \"+15550000003\""})
        if b"0003" in b else (201, {"timestamp": "1"}))
    sent = await c._send("complete", new(), "x", plain=True)
    await until(lambda: c.errors)
    check("one isn't on Signal: the others have it once, and it is said",
          sent is True and len(got) == 3 and len(took(got)) == 2
          and "didn't reach everyone" in "".join(c.errors),
          (len(got), c.errors))


async def telegram(answer, body, image=True, chats="42"):
    scaled(K)
    base, got = web(answer)
    _, c = mk(["complete"], {"T": Svc([], "telegram")}, image="snapshot")
    real(c, "T", "telegram", "tgram://123456789:abcdefghijklmnopqrstuvwx"
              f"yz_ABCDEFG/{chats}?format=html&silent=yes")
    pn.pushsend.TELEGRAM = base + "/bot"
    snap = tp.snapshot_file() if image else None
    c.title = new()
    sent = await c._send("complete", c.title, body, plain=True,
                         snapshot=snap, snapshot_ready=bool(snap))
    return c, got, sent


async def test_telegram_two_messages():
    print("Telegram: the text and the picture as two messages")
    long = "word " * 400            # (longer than a picture's caption)
    if True:
        for bad in ("sendmessage", "sendphoto"):
            n = [0]

            def answer(path, body):
                if path.lower().endswith(bad):
                    n[0] += 1
                    if n[0] < 3:
                        return 502, {"ok": False}
                return 200, {"ok": True, "result": {}}
            c, got, sent = await telegram(answer, long)
            each = [len([1 for p in took(got) if p.lower().endswith(x)])
                    for x in ("sendmessage", "sendphoto")]
            e = (await entry(c, c.title))["sends"][0]
            check(f"{bad} failed twice: each arrives once",
                  sent is True and each == [1, 1] and e["ok"]
                  and e["picture"], (sent, each, e["log"]))
        # A picture that is refused for good
        def refuse(path, body):
            return (413, {"ok": False}) if path.lower().endswith(
                "sendphoto") else (200, {"ok": True, "result": {}})
        c, got, sent = await telegram(refuse, long)
        check("the picture refused: the text once, at once",
              sent is True and len(took(got)) == 1 and len(got) <= 3,
              (sent, [(x[0][-12:], x[1]) for x in got]))


def said(body):
    """What a Telegram request has: (chat, whether it makes no sound)."""
    text = body.decode("utf-8", "replace")
    chat = re.search(r'chat_id"(?:: |\r\n\r\n)(-?\d+)', text)
    return chat and chat.group(1), bool(re.search(
        r'disable_notification"(?:: true|\r\n\r\nTrue)', text))


async def test_telegram_chats():
    print("Telegram: several chats, one of them in trouble")
    for size, long in (("short", "x"), ("long", "word " * 400)):
        for what, bad in (("no answer for a while", 502),
                          ("no pictures there", 400)):
            n = [0]

            def answer(path, body):
                if said(body)[0] == "43" and path.endswith("sendPhoto"):
                    n[0] += 1
                    if bad == 400 or n[0] < 3:
                        return bad, {"ok": False}
                return 200, {"ok": True, "result": {}}
            _c, got, sent = await telegram(answer, long, chats="42/43/44")
            # (who still waits doesn't hold up the notification's end)
            await tp.came(lambda: [1 for _p, code, body in got if code == 200
                                   and said(body)[0] == "43"], 10.)
            await parts.pause(.3)
            each = {x: [p.rpartition("/")[2] for p, code, body in got
                        if code == 200 and said(body)[0] == x]
                    for x in ("42", "43", "44")}
            full = ["sendPhoto"] + ["sendMessage"] * (size == "long")
            check(f"{size}, {what}: each has it once", sent is True
                  and each["42"] == each["44"] == full
                  and each["43"] == (["sendMessage"] if bad == 400 else full),
                  each)
    c, got, sent = await telegram(lambda path, body: (
        (403, {"ok": False}) if said(body)[0] == "43" else
        (200, {"ok": True})), "x", chats="42/43")
    e = (await entry(c, c.title))["sends"][0]
    check("one blocked the bot: the other has it once, and it is said",
          sent is True and len(took(got)) == 1
          and "Not everyone has it" in str(e["log"]), (len(got), e))


async def test_too_large():
    print("A picture too large for the service: the text at once")
    was = pn.pushsend.PUSHOVER, pn.pushsend.PICTURE_MAX, pn.pushsend.FILE_MAX
    pn.pushsend.PICTURE_MAX = pn.pushsend.FILE_MAX = 10
    try:
        for name, url in (
                ("telegram", "tgram://123456789:abcdefghijklmnopqrstuvwxyz_"
                 "ABCDEFG/42"), ("pushover", "pover://%s@%s" % (
                     "u" * 30, "a" * 30))):
            scaled(K)
            base, got = web(lambda path, body: (200, {
                "ok": True, "status": 1}))
            pn.pushsend.TELEGRAM = base + "/bot"
            pn.pushsend.PUSHOVER = base + "/1"
            _, c = mk(["complete"], {"T": Svc([], name)}, image="snapshot")
            real(c, "T", name, url)
            snap = tp.snapshot_file()
            title = new()
            sent = await c._send("complete", title, "x", plain=True,
                                 snapshot=snap, snapshot_ready=True)
            e = (await entry(c, title))["sends"][0]
            check(f"{name}: one request, and History says without the "
                  "picture", sent is True and len(got) == 1
                  and len(e["log"]) == 1 and not e["picture"]
                  and "without the picture" in str(e["log"]), (len(got), e))
    finally:
        (pn.pushsend.PUSHOVER, pn.pushsend.PICTURE_MAX,
         pn.pushsend.FILE_MAX) = was


class TlsMail(Mail):
    """A mail server with a certificate it made itself: ssl from the start,
    or once it is asked for (STARTTLS)."""

    def __init__(self, at_once, pair=()):
        work = tempfile.mkdtemp(dir=tp.WORK)
        key, cert = os.path.join(work, "k"), os.path.join(work, "c")
        if not pair:
            subprocess.run(
                ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                 "-days", "2", "-subj", "/CN=somewhere.example", "-keyout",
                 key, "-out", cert], capture_output=True, check=True)
        self.use(pair or (cert, key))
        self.at_once, self.logins, self.plain = at_once, [], []
        self.login = "235 ok"
        self.tried = 0      # (connections that are over)
        super().__init__()

    def use(self, pair):
        """(certificate, key): shown from now on."""
        self.pair = pair
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(*pair)

    def one(self, k):
        with contextlib.suppress(OSError, ValueError):
            if self.at_once:
                k = self.context.wrap_socket(k, server_side=True)
            else:
                k.sendall(b"220 x\r\n")
                f = k.makefile("rb", 0)
                while True:
                    line = f.readline()
                    if not line:
                        return
                    self.plain.append(line)
                    if line[:8].upper() == b"STARTTLS":
                        k.sendall(b"220 go\r\n")
                        break
                    k.sendall(b"250-x\r\n250 STARTTLS\r\n")
                k = self.context.wrap_socket(k, server_side=True)
            self.talk(k)
        self.tried += 1

    def talk(self, k):
        f = k.makefile("rb")

        def say(text):
            k.sendall(text.encode() + b"\r\n")
        if self.at_once:
            say("220 x")
        while True:
            line = f.readline().decode()
            word = line[:4].upper()
            if not line:
                return
            if word == "EHLO":
                say("250-x\r\n250 AUTH PLAIN")
            elif word == "AUTH":
                self.logins.append(line)
                say(self.login)
            elif word == "DATA":
                say("354 go")
                text = b""
                while not text.endswith(b"\r\n.\r\n"):
                    text += f.readline()
                self.got.append(("", time.monotonic(), text))
                say("250 ok")
            else:
                say("221 x" if word == "QUIT" else "250 x")


async def test_mail_certificate():
    print("A mail server with a certificate it made itself")
    for security in ("starttls", "ssl"):
        for check_it in ("true", "false"):
            what = f"{security}, " + ("checked" if check_it == "true"
                                      else "not checked")
            m = TlsMail(security == "ssl")
            scaled(K)
            _, c = mk(["complete"], {"Mail": Svc([], "email")})
            s = dict(st.defaults("U1"), email_host="127.0.0.1",
                     email_port=m.port, email_security=security,
                     email_check_certificate=check_it,
                     email_username="me", email_password="pw",
                     email_from="a@example.org", email_to="b@example.org")
            real(c, "Mail", "email", st.email_url(s))
            c.errors = []
            c._pushraker_error = lambda what, cause="", *a, **k: \
                c.errors.append(cause)
            title = new()
            sent = await c._send("complete", title, "x", plain=True)
            e = (await entry(c, title))["sends"][0]
            if check_it == "false":
                check(f"{what}: sent, the login and the email encrypted",
                      sent is True and len(m.got) == len(m.logins) == 1
                      and all(x[:4].upper() in (b"EHLO", b"STAR")
                              for x in m.plain), (e, m.plain))
                continue
            check(f"{what}: neither login nor email; the reason names the "
                  "checkbox, not tried again and again", sent is False
                  and not m.got and not m.logins
                  and len(e["log"]) == 1 and "certificate isn't trusted"
                  in e["cause"] and "Don't check the server's certificate"
                  in e["cause"] and "Don't check" in " ".join(c.errors),
                  (e, c.errors))
            d = c.rows["complete"][1][0]
            got = await c._test_out(
                d.ap, "email", pn.SendLog.tag(d.ap), "Test",
                "<!doctype html>x", None, [])
            check("...by Send Test too", "Don't check the server's" in got[3],
                  got)


def signed(work):
    """An authority of its own, and what it has signed: {name:
    (certificate, key)}; its own file under ""."""
    def run(*a):
        subprocess.run(["openssl", *a], cwd=work, capture_output=True,
                       check=True)
    with open(os.path.join(work, "ca.cnf"), "w") as f:
        f.write("[ca]\ndefault_ca=d\n[d]\ndatabase=index\nserial=serial\n"
                "new_certs_dir=.\ncertificate=ca.pem\nprivate_key=ca.key\n"
                "default_md=sha256\npolicy=p\nunique_subject=no\n"
                "[p]\ncommonName=supplied\n")
    open(os.path.join(work, "index"), "w").close()
    with open(os.path.join(work, "serial"), "w") as f:
        f.write("1000\n")
    run("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "9",
        "-subj", "/CN=Authority", "-keyout", "ca.key", "-out", "ca.pem",
        "-addext", "keyUsage=critical,keyCertSign,cRLSign")
    run("req", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=x",
        "-keyout", "k", "-out", "csr")
    out = {"": os.path.join(work, "ca.pem")}
    for name, begin, end, who in (
            ("good", "20200101", "20490101", "IP:127.0.0.1"),
            ("early", "20480101", "20490101", "IP:127.0.0.1"),
            ("expired", "20200101", "20210101", "IP:127.0.0.1"),
            ("elsewhere", "20200101", "20490101", "DNS:login.hotspot")):
        with open(os.path.join(work, "ext"), "w") as f:
            f.write(f"subjectAltName={who}\n"
                    "authorityKeyIdentifier=keyid\n")
        run("ca", "-batch", "-config", "ca.cnf", "-in", "csr", "-out", name,
            "-extfile", "ext", "-startdate", begin + "000000Z", "-enddate",
            end + "000000Z", "-notext")
        out[name] = os.path.join(work, name), os.path.join(work, "k")
    return out


async def test_certificate_dates():
    print("A certificate that is refused, and may be fine in a moment")
    import mqtt_broker
    scaled(K)
    certs = signed(tempfile.mkdtemp(dir=tp.WORK))
    trusts = ssl.create_default_context

    def context(*a, **k):
        c = trusts(*a, **k)
        c.load_verify_locations(certs[""])
        return c
    want = {"early": "isn't valid yet. Check the date and time of the "
            "device Pushraker runs on",
            "expired": "has expired. Check the date and time of the device "
            "Pushraker runs on, or renew",
            "elsewhere": "is for another server"}
    pn.sending.UNTRUSTED.__init__()
    with mock.patch.object(ssl, "create_default_context", context), \
            mock.patch.dict(os.environ, REQUESTS_CA_BUNDLE=certs[""]):
        for name, words in want.items():
            m = TlsMail(True, certs[name])
            _, c = mk(["complete"], {"Mail": Svc([], "email")})
            s = dict(st.defaults("U1"), email_host="127.0.0.1",
                     email_port=m.port, email_security="ssl",
                     email_username="me", email_password="pw",
                     email_from="a@example.org", email_to="b@example.org")
            real(c, "Mail", "email", st.email_url(s))
            title = new()
            going = asyncio.ensure_future(c._send(
                "complete", title, "x", plain=True))
            await until(lambda: m.tried)
            before = len(m.logins)
            m.use(certs["good"])
            sent = await going
            e = (await entry(c, title))["sends"][0]
            check(f"{name}: tried again, and sent once it is right",
                  sent is True and not before and len(m.got) == 1
                  and len(e["log"]) >= 2 and words in e["log"][0][1], e)
            m.use(certs[name])
            title = new()
            sent = await c._send("complete", title, "y", plain=True)
            e = (await entry(c, title))["sends"][0]
            check("...one that stays so: which it is, and no advice not to "
                  "check it", sent is False and words in e["cause"]
                  and "Don't check" not in str(e) and len(e["log"]) > 2
                  and not pn.sending.UNTRUSTED._marks, e)
            b = mqtt_broker.Broker(cert=certs[name])
            d = dict(st.new_destination("mqtt", "q"), service_server=
                     f"mqtts://127.0.0.1:{b.port}", service_channel="p/x")
            ap = pn.sending.Services()
            s = dict(st.defaults("U1"), enabled=True, destinations=[d])
            assert ap.add(st.row_url(st.view(s, d), "complete", "default",
                                     st.Env()))
            mine = pn.SendLog.tag(ap)
            pn.SendLog.install()
            ok = await ap.async_notify(title="t", body="b")
            why = pn.short_cause(mine)
            check("...a broker's too", not ok and words in why
                  and not pn.services.is_final(why), why)
            await every_https(m.port, words)
        # (nobody known has signed it: the port is right, the server is too,
        # and its owner may be putting it right)
        m.use(TlsMail(True).pair)
        await every_https(m.port, "isn't trusted: it is self-made")


async def every_https(port, words):
    at = f"127.0.0.1:{port}"
    with mock.patch.object(pn.pushsend, "TELEGRAM", f"https://{at}/bot"), \
            mock.patch.object(pn.pushsend, "PUSHOVER", f"https://{at}/1"), \
            mock.patch.object(pn.discord, "API", f"https://{at}/api"):
        for url in (f"ntfys://{at}/t", f"gotifys://{at}/" + "A" * 15,
                    f"jsons://{at}/x", f"tgram://{TOKEN}/42",
                    "pover://" + "u" * 30 + "@" + "a" * 30,
                    "discordwh://12345/" + "x" * 60, "discorddm://tok@777"):
            ok, why = await ask_one(url)
            check(f"...{url.partition(':')[0]}'s", not ok and words in why
                  and not pn.services.is_final(why), why)


async def test_mail_untrusted_page():
    print("A certificate that isn't trusted: the settings page says so")
    tp.reset_world()
    scaled(K)
    work = tempfile.mkdtemp(prefix="untrusted_", dir=tp.WORK)
    m = TlsMail(False)
    kept = os.path.join(work, "mail-untrusted")

    async def started():
        """As after a restart: only what is in the files is known."""
        pn.sending.UNTRUSTED.__init__()
        c = pn.PushNotifications(tp.Config(tp.Server(), dict(
            name="U1", config_dir=work, data_dir=work)))
        c._upgraded_path = os.path.join(work, "upgraded")
        await c._reload("start")
        return c

    async def said(c):
        d = (await c._view())["destinations"][0]
        return (d.get("problem") or "", d.get("problem_field"),
                bool(d.get("problem_part")), len(d.get("problems") or []))

    async def send(c):
        s = c.settings
        ap = pn.sending.Services()
        assert ap.add(st.email_url(st.view(s, s["destinations"][0])))
        return await ap.async_notify(title="t", body="b")
    c = await started()
    await c._save({"enabled": True, "destinations": [dict(
        st.new_destination("email", "m"), name="Mail", email_host="127.0.0.1",
        email_port=m.port, email_username="me", email_password="pw",
        email_from="a@example.org", email_to="b@example.org")]})
    check("nothing sent yet: nothing said", await said(c) == (
        "", None, False, 0) and not os.path.exists(kept), await said(c))
    logins = len(m.plain)
    ok = await send(c)
    got = await said(c)
    want = got[0].startswith("The mail server's certificate isn't trusted") \
        and "Don't check the server's certificate" in got[0] \
        and got[1:] == ("email_check_certificate", True, 1)
    check("an email that fails for it: a problem at the checkbox, which it "
          "names", not ok and want, (ok, got))
    check("...not in what is stored, and the destination is still sent to",
          not c.settings["destinations"][0].get("problem")
          and st.dest_ready(c.settings, c.settings["destinations"][0]))
    text = open(kept).read() if os.path.exists(kept) else ""
    check("...neither account nor password in its file", text
          and not any(x in text for x in ("127.0", "me", "pw", "example")),
          text)
    logins = len(m.plain)
    c = await started()
    check("started again: still said, without a connection",
          await said(c) == got and len(m.plain) == logins, await said(c))

    async def change(**k):
        d = {x: v for x, v in c.settings["destinations"][0].items()
             if not x.startswith("problem")}
        await c._save({"destinations": [dict(d, **k)]})
    await change(email_check_certificate="false")
    check("the box ticked: no longer", (await said(c))[0] == "",
          await said(c))
    await change(email_check_certificate="true")
    check("...and unticked: said again", await said(c) == got, await said(c))
    # The server gets a certificate that is trusted
    from pushraker import web as sender_web
    with mock.patch.object(sender_web, "context",
                           lambda verify, real=sender_web.context: real(False)):
        ok = await send(c)
    check("an email arrives: no longer, nor after a restart", ok is True
          and (await said(c))[0] == "" and not os.path.exists(kept)
          and (await said(await started()))[0] == "", (ok, await said(c)))
    class Test:
        def get_args(self):
            return {"dest": "m", "destinations": [
                dict(c.settings["destinations"][0], email_password="pw")]}

        def __getattr__(self, _name):
            return lambda *_a: None
    c = await started()
    r = await c._ep_test(Test())
    check("Send Test's answer has it, for the page to say at once",
          not r["ok"] and r["untrusted"] == {"m": got[0]}
          and await said(c) == got, r)
    m.login = "535 no"
    with mock.patch.object(sender_web, "context",
                           lambda verify, real=sender_web.context: real(False)):
        r = await c._ep_test(Test())
    check("the certificate accepted, the login refused: no longer",
          not r["ok"] and "535" in str(r["lines"]) and r["untrusted"] == {}
          and (await said(c))[0] == "", (r, await said(c)))
    m.login = "235 ok"
    with mock.patch.object(pn.sending.diskroom, "low", lambda *a: True):
        ok = await send(c)
        check("a disk that is almost full: said, not written", not ok
              and await said(c) == got and not os.path.exists(kept))
    pn.sending.UNTRUSTED.__init__()


def every(kind):
    for one in kind.__subclasses__():
        yield one
        yield from every(one)


async def test_mail_reasons():
    print("Email: why a mail server can't be used")
    import errno
    import smtplib
    from pushraker import mailsend

    def ask(raises=None, offers="250-x\r\n250 AUTH PLAIN LOGIN",
            security="none", password="pw", first="220 x"):
        """The reason, of a server that offers this, or of a connection
        that fails like this."""
        s = socket.create_server(("127.0.0.1", 0))

        def run():
            with contextlib.suppress(OSError):
                k, _ = s.accept()
                f = k.makefile("rb")
                if not first:
                    k.close()
                    f.close()
                    return
                k.sendall(first.encode() + b"\r\n")
                while f.readline():
                    k.sendall(offers.encode() + b"\r\n")
        threading.Thread(target=run, daemon=True).start()
        meta = dict(kind="mailto" if security == "none" else "mailtos",
                    user="me", password=password, host="127.0.0.1",
                    port=s.getsockname()[1], fullpath="", headers={},
                    qsd={"mode": security, "from": "a@x.example",
                         "to": "b@x.example"})
        said = []

        class Take(logging.Handler):
            def emit(self, r):
                said.append(r.getMessage())
        take, log = Take(level=0), logging.getLogger(pn.sending.LOG)
        was, log.level = log.level, 1
        log.addHandler(take)

        def fails(*a, **k):
            raise raises
        try:
            with mock.patch.object(mailsend.within, "connection", fails) \
                    if raises else contextlib.nullcontext():
                ok = mailsend.send("x", "t", "info", None, meta)
        except Exception as e:
            return repr(e)
        finally:
            log.removeHandler(take)
            log.level = was
            s.close()
        return "sent" if ok else pn.short_cause(said)
    for no in ("ENETUNREACH", "EHOSTUNREACH", "ENETDOWN", "EHOSTDOWN",
               "ECONNRESET", "ECONNABORTED", "EPIPE", "EADDRNOTAVAIL"):
        # (in whatever language the system has)
        got = ask(OSError(getattr(errno, no), "Rechner weg"))
        check(f"{no}: could not connect, so the internet is waited for",
              got == "could not connect" and got in pn.UNREACHABLE_CAUSES,
              got)
    for e, want in (
            (socket.timeout("x"), "timed out"),
            (OSError(errno.ETIMEDOUT, "x"), "timed out"),
            (socket.gaierror(-2, "x"), "server not found"),
            (OSError(errno.ECONNREFUSED, "x"), "connection refused")):
        got = ask(e)
        check(f"{type(e).__name__}: {want}", got == want, got)
    for what, want, k in (
            ("hangs up at once", "could not connect", dict(first="")),
            ("isn't a mail server", "could not connect",
             dict(first="hello there")),
            ("is busy", "421 server busy", dict(first="421 later")),
            ("has no login", "doesn't accept a user name and password",
             dict(offers="250 x")),
            ("has none by password", "doesn't accept a user name and",
             dict(offers="250-x\r\n250 AUTH GSSAPI")),
            ("is sent letters a login can't have", "accented letters",
             dict(password="gr\u00fcn")),
            ("has no STARTTLS", "doesn't offer STARTTLS",
             dict(offers="250 x", security="starttls"))):
        got = ask(**k)
        check(f"one that {what}: {want}", want in got
              and pn.services.is_final(got) == (want[:3] in ("doe", "acc")),
              got)
    # Every kind of error there is in smtplib and ssl
    made = {smtplib.SMTPRecipientsRefused: ({"b@x.example": (550, b"no")},),
            smtplib.SMTPSenderRefused: (550, b"no", "a@x.example")}
    for kind in [smtplib.SMTPException, *every(smtplib.SMTPException),
                 ssl.SSLError, *every(ssl.SSLError)]:
        if kind.__module__ not in ("smtplib", "ssl"):
            continue
        e = kind(*made.get(kind, (550, b"no") if issubclass(
            kind, smtplib.SMTPResponseException) else (1, "x")
            if issubclass(kind, ssl.SSLError) else ("x",)))
        if kind is ssl.SSLCertVerificationError:
            e.verify_code = 18
        got = ask(e)
        want = ("isn't trusted" if kind is ssl.SSLCertVerificationError
                else "SSL error" if issubclass(kind, ssl.SSLError)
                else "550 rejected" if issubclass(
                    kind, smtplib.SMTPResponseException)
                else "could not connect" if kind is
                smtplib.SMTPServerDisconnected else "failed")
        check(f"{kind.__name__}: {want}", want in got, got)


OWN = {"telegram": b'{"ok":true,"result":{"message_id":1}}',
       "pushover": b'{"status":1,"request":"x"}',
       "gotify": b'{"id":5,"appid":1,"message":"b"}',
       "ntfy": b'{"id":"abc","time":1,"event":"message","topic":"t"}',
       "discord": b'{"id":"123","type":0}',
       "discord_dm": b'{"id":"123","type":0}',
       "slack": b'{"ok":true,"ts":"1.2"}',
       "signal": b'{"timestamp":"17"}',
       "homeassistant": b"[]", "bark": b'{"code":200,"message":"success"}'}
TOKEN = "123456789:" + "A" * 35
PAGE = b"<!DOCTYPE html><html><body>Sign in to the Wi-Fi</body></html>"


@contextlib.contextmanager
def answering(first):
    """Every service at one server here, which begins its answers with
    first() and goes on when it is told to. {kind: its address}, the
    requests, and that."""
    s = socket.create_server(("127.0.0.1", 0))
    asked, go = [], threading.Event()

    def one(k):
        with contextlib.suppress(OSError):
            f = k.makefile("rb")
            line, size = f.readline(), 0
            while True:
                h = f.readline().strip().lower()
                if not h:
                    break
                if h.startswith(b"content-length:"):
                    size = int(h.split(b":")[1])
            f.read(size)
            asked.append(line)
            out, whole = first(line)
            k.sendall(out)
            if not whole:
                go.wait(8)
            k.shutdown(socket.SHUT_RDWR)
            k.close()

    def run():
        with contextlib.suppress(OSError):
            while True:
                threading.Thread(target=one, args=(s.accept()[0],),
                                 daemon=True).start()
    threading.Thread(target=run, daemon=True).start()
    here = "127.0.0.1:%d" % s.getsockname()[1]
    ps, dc = pn.pushsend, pn.discord
    psvc = {}
    for kind, more in (
            ("slack", dict(service_channel="C0123456789")),
            ("signal", dict(service_user="+15550000001",
                            service_channel="+15550000002")),
            ("homeassistant", dict(service_channel="mobile_app_x")),
            ("bark", {})):
        d = dict(st.new_destination(kind, "s"), service_server=f"http://{here}",
                 secret="xoxb-1", **more)
        view = st.view(dict(st.defaults("U1"), enabled=True,
                            destinations=[d]), d)
        psvc[kind] = st.row_url(view, "complete", "default", st.Env())
    psvc["slack"] = re.sub(r"at=[^&]*", "at=http%3A%2F%2F" + here.replace(
        ":", "%3A"), psvc["slack"])
    try:
        with mock.patch.object(ps, "TELEGRAM", f"http://{here}/bot"), \
                mock.patch.object(ps, "PUSHOVER", f"http://{here}/1"), \
                mock.patch.object(dc, "API", f"http://{here}/api"):
            yield dict({"telegram": f"tgram://{TOKEN}/42",
                        "pushover": "pover://" + "u" * 30 + "@" + "a" * 30,
                        "gotify": f"gotify://{here}/" + "A" * 15,
                        "ntfy": f"ntfy://{here}/topic",
                        "discord": "discordwh://12345/" + "x" * 60,
                        "discord_dm": "discorddm://tok@777"}, **psvc
                       ), asked, go
    finally:
        go.set()
        s.close()


async def ask_one(url):
    """(sent, why not)"""
    pn.SendLog.install()
    ap = pn.sending.Services()
    assert ap.add(url), url
    mine = pn.SendLog.tag(ap)
    ok = await ap.async_notify(title="t", body="b")
    return ok, "" if ok else pn.short_cause(mine)


async def test_not_the_service():
    print("Something else answers in a service's place, with status 200")

    def says(body, kind=b"application/json", size=None, code=b"200 OK"):
        return lambda _line: (
            b"HTTP/1.1 " + code + b"\r\nContent-Type: " + kind
            + b"\r\nContent-Length: %d\r\n\r\n" % (size or len(body)) + body,
            size is None)
    page = pn.services.cause("page")
    with answering(says(PAGE, b"text/html; charset=utf-8")) as (at, asked, _):
        for kind, url in at.items():
            got = await ask_one(url)
            check(f"{kind}: a web page isn't its answer, and it is tried "
                  "again", got == (False, page)
                  and not pn.services.is_final(got[1]), got)
        scaled(K)
        _, c = mk(["complete"], {"T": Svc([], "telegram")})
        real(c, "T", "telegram", at["telegram"])
        del asked[:]
        title = new()
        sent = await c._send("complete", title, "x", plain=True)
        e = (await entry(c, title))["sends"][0]
        check("...and says so in History", sent is False and len(asked) > 3
              and e["cause"] == page, (len(asked), e))
    print("...or something nobody knows: the message is there, once")
    for body, type_ in ((b"{}", b"application/json"), (b"ok", b"text/plain"),
                        (b"ok", b"text/html"), (b"", b"text/html"),
                        (b"", b"text/plain"), (b"[]", b"application/json"),
                        (b"null", b"application/json"),
                        (b'{"healthy":true}', b"application/json"),
                        (b'{"status":"up"}', b"application/json"),
                        (b'<?xml version="1.0"?><r/>', b"text/xml"),
                        (b"\xff\xfe\x00\x01", b"application/octet-stream")):
        for kind in OWN:
            def first(line, b=body, t=type_):
                # (without the chat's id Discord can't be sent anything)
                return says(b'{"id":"9"}')(line) if b"/@me/" in line \
                    else says(b, t)(line)
            pn.discord._dm_channels.clear()
            with answering(first) as (at, asked, _):
                scaled(K)
                _, c = mk(["complete"], {"T": Svc([], "telegram")})
                real(c, "T", kind, at[kind])
                sent = await c._send("complete", new(), "x",
                                     plain=True)
                n = len([x for x in asked if b"/@me/" not in x])
                check(f"{kind}, {body!r} as {type_.decode()}", sent is True
                      and n == 1, (sent, asked))
    pn.discord._dm_channels.clear()
    for name, body, type_ in (
            ("begins with a comment", b"<!-- x -->\n<html>", b"text/plain"),
            ("of another kind", PAGE, b"application/json"),
            ("in capitals", b"\r\n<HTML><HEAD>", b""),
            ("only says so", b"Sign in<br>", b"text/html"),
            ("in UTF-16", PAGE.decode().encode("utf-16"), b"text/html")):
        with answering(says(body, type_)) as (at, _, _):
            got = await ask_one(at["ntfy"])
            check(f"a web page that {name}", got == (False, page), got)
    for kind, own in OWN.items():
        with answering(says(own)) as (at, _, _):
            got = await ask_one(at[kind])
            check(f"{kind}: its own answer", got == (True, ""), got)
    for kind, own, ok in (
            ("telegram", b'{"ok":false}', False),
            ("pushover", b'{"status":0}', False),
            ("pushover", b'{"status":1,"errors":["x"]}', False),
            ("gotify", b'{"error":"Unauthorized","errorCode":401}', False),
            ("ntfy", b'{"code":40301,"http":403,"error":"forbidden"}', False),
            ("discord", b'{"code":10015,"message":"Unknown Webhook"}', False),
            ("discord_dm", b'{"code":50007,"message":"Cannot"}', False),
            ("slack", b'{"ok":false,"error":"invalid_auth"}', False),
            ("signal", b'{"error":"no such account"}', False),
            ("bark", b'{"code":400,"message":"failed to get device"}', False),
            # (ntfy 1.0 to 1.2)
            ("ntfy", b"", True),
            # (one whose message was very long)
            ("ntfy", b'{"id":"abc","message":"' + b"x" * 70000 + b'"}', True),
            # (older signal-cli-rest-api)
            ("signal", b"null", True)):
        with answering(says(own, b"")) as (at, _, _):
            got = await ask_one(at[kind])
            check(f"{kind}, {own[:20]}: {'' if ok else 'not '}taken",
                  got[0] is ok, got)
    with answering(says(b"", code=b"204 No Content")) as (at, _, _):
        got = await ask_one(at["discord"])
        check("discord: 204 has no answer, and is one", got[0] is True, got)


async def test_answer_stalls():
    print("The message was taken, and the rest of the answer never comes")
    from pushraker import answers
    urls = {}
    with mock.patch.object(answers, "WITHIN", .3):
        for part in ("nothing of it", "half of it", "not even all headers"):
            for kind, own in OWN.items():
                head = b"HTTP/1.1 200 OK\r\nContent-Type: application/json"
                text = head + (
                    b"\r\nX-A" if "headers" in part else
                    b"\r\nContent-Length: %d\r\n\r\n" % len(own)
                    + (own[:len(own) // 2] if "half" in part else b""))
                with answering(lambda _l, t=text: (t, False)) as (
                        at, asked, _):
                    got = await ask_one(at[kind])
                    if kind == "discord_dm" and pn.discord._dm_channels:
                        pn.discord._dm_channels.clear()
                    check(f"{kind}, {part}: sent, once", got[0] is True
                          and len(asked) == 1 + (kind == "discord_dm")
                          or kind == "discord_dm" and len(asked) == 1, (
                              got, asked))
                    urls[kind] = 1
        text = (b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\n"
                b"Content-Length: 900\r\n\r\n<html>")
        with answering(lambda _l: (text, False)) as (at, _, _):
            got = await ask_one(at["ntfy"])
            check("half of a web page: still none of theirs",
                  got[0] is False, got)
            got = await ask_one("json://" + at["ntfy"][7:])
            check("...but a webhook's, whose answer is anything",
                  got[0] is True, got)
        text = (b"HTTP/1.1 503 No\r\nContent-Length: 900\r\n\r\nx")
        with answering(lambda _l: (text, False)) as (at, _, _):
            got = await ask_one(at["ntfy"])
            check("half of an answer that says no: not sent",
                  got[0] is False, got)


async def test_no_thread():
    print("No thread to be had (the system's limit, or its memory)")
    from pushraker import sending
    said = b"HTTP/1.1 200 OK\r\nContent-Length: 12\r\n\r\n" b'{"id":"abc"}'
    begin = threading.Thread.start
    none = [True]

    def start(self):
        if none[0] and self.name.startswith(("pushraker-send", "Thread-lim")):
            raise RuntimeError("can't start new thread")
        begin(self)
    with answering(lambda _l: (said, True)) as (at, asked, _), \
            mock.patch.object(sending, "_pool", sending._threads(2)), \
            mock.patch.object(threading.Thread, "start", start):
        try:
            got = await ask_one(at["ntfy"])
        except RuntimeError as e:
            got = repr(e)
        check("not sent, as any failure: it is tried again",
              isinstance(got, tuple) and got[0] is False, got)
        none[0] = False
        got = await ask_one(at["ntfy"])
        await asyncio.sleep(.2)
        check("...and the next attempt is the only one that is sent",
              got[0] is True and len(asked) == 1, (got, asked))

        class NoTimer(threading.Timer):
            def start(self):
                raise RuntimeError("can't start new thread")
        with mock.patch.object(threading, "Timer", NoTimer):
            del asked[:]
            got = await ask_one(at["ntfy"])
            check("none for the time limit of the answer: sent all the same",
                  got[0] is True and len(asked) == 1, (got, asked))


async def test_wait_most():
    print("A server that says to wait for an hour")
    from pushraker import answers
    for said, want in (("5", 5.), ("3600", 120.), ("999999999", 120.)):
        got = answers.wait_of([answers.WAIT_SAID + said])
        check(f"{said} s: {want:.0f}", got == want, got)


async def test_history_stopped():
    print("Pushraker is stopped while a notification is still tried")
    from pushraker import history
    scaled(K)
    stopped = "Pushraker was stopped"

    def sends(c, title):
        e = entry_of(c, title)
        return e and [(s["name"], s["ok"], s["cause"]) for s in sorted(
            e["sends"], key=lambda s: s["name"])]

    def waits(c, title):
        """Who is still tried, by the file for the next start."""
        for i in c.history._ids():
            try:
                with open(os.path.join(c.history.folder, i, "open.json"),
                          encoding="utf-8") as f:
                    d = json.load(f)
            except (OSError, ValueError):
                continue
            if d["title"] == title:
                return [x["name"] for x in d["waiting"]]
        return None
    for how in ("SIGTERM", "kill -9", "kill -9, one of them has it"):
        s = socket.create_server(("127.0.0.1", 0))     # (says nothing)
        there = {"A": Svc([], "ntfy"), "B": Svc([], "ntfy")}
        _, c = mk(["complete"], there)
        for n in "AB"[how.endswith("it"):]:
            real(c, n, "ntfy", "ntfy://127.0.0.1:%d/topic"
                 % s.getsockname()[1])
        want = [("A", how.endswith("it"), stopped if not how.endswith("it")
                 else ""), ("B", False, stopped)]
        title = new()
        with mock.patch.object(pn, "HIST_OPEN", .1, create=True):
            going = asyncio.ensure_future(c._send(
                "complete", title, "x", plain=True))
            await until(lambda: waits(c, title) == [
                "A", "B"][how.endswith("it"):] and (
                    not how.endswith("it") or sends(c, title)))
        if how == "SIGTERM":
            for t in list(c._tasks):
                t.cancel()
            await until(lambda: sends(c, title) == want)
            check(f"{how}: History says so", sends(c, title) == want,
                  sends(c, title))
        # (a copy: what was on the disk at that moment)
        copy = tempfile.mkdtemp(dir=tp.WORK)
        shutil.rmtree(copy)
        shutil.copytree(c.history.folder, copy)
        c.history = history.History(copy)
        c.history.index()
        if how != "SIGTERM":
            check(f"{how}: History says so after the next start",
                  sends(c, title) == want, sends(c, title))
        check("...and nothing is left of it", waits(c, title) is None,
              waits(c, title))
        c.history = history.History(copy)
        c.history.index()
        check("...once", sends(c, title) == want, sends(c, title))
        for t in list(c._tasks):
            t.cancel()
        going.cancel()
        s.close()
    _, c = mk(["complete"], {"A": Svc([], "ntfy")})
    title = new()
    with mock.patch.object(pn, "HIST_OPEN", .1, create=True):
        await c._send("complete", title, "x", plain=True)
        await entry(c, title)
        await asyncio.sleep(.4)
    check("one that arrived: only its entry", sends(c, title) == [
        ("A", True, "")] and waits(c, title) is None, sends(c, title))


async def test_stopping():
    print("Pushraker stops while a service says nothing at all")
    from pushraker import within
    s = socket.create_server(("127.0.0.1", 0))
    # (a full queue: nobody answers the connection itself)
    full = socket.socket()
    full.bind(("127.0.0.1", 0))
    full.listen(0)
    held = []
    for _ in range(3):
        k = socket.socket()
        k.setblocking(False)
        k.connect_ex(full.getsockname())
        held.append(k)
    mail = "?from=a@x.example&to=b@x.example"
    d = dict(st.new_destination("mqtt", "q"), service_channel="p/x")

    def broker(scheme, at):
        return st.row_url(st.view(dict(st.defaults("U1"), enabled=True,
                                       destinations=[d]), dict(
            d, service_server=f"{scheme}://{at}")), "complete", "default",
            st.Env())
    urls = []
    for at in ("127.0.0.1:%d" % s.getsockname()[1],
               "127.0.0.1:%d" % full.getsockname()[1]):
        urls += [f"ntfy://{at}/t", f"ntfys://{at}/t", f"json://{at}/x",
                 f"mailto://{at}{mail}", f"mailtos://{at}{mail}&mode=ssl",
                 f"mailtos://{at}{mail}&mode=starttls",
                 broker("mqtt", at), broker("mqtts", at)]
    took = {}

    async def one(n, url):
        ap = pn.sending.Services()
        assert ap.add(url), url
        t = time.monotonic()
        ok = await ap.async_notify(title="t", body="b")
        took[f"{n} {url[:12]}"] = (ok, round(time.monotonic() - t, 1))
    was = pn.sending._pool
    pn.sending._pool = pn.sending._threads(len(urls))
    try:
        going = [asyncio.ensure_future(one(n, u)) for n, u in enumerate(urls)]
        await asyncio.sleep(.5)
        within.soon(1.)
        await asyncio.gather(*going)
        # (by itself each takes 10 seconds and more)
        check("each of them ends, wherever it was", all(
            not ok and t < 8 for ok, t in took.values()), took)
        await asyncio.sleep(.6)
        took.clear()
        await asyncio.gather(*(one(n, u) for n, u in enumerate(urls)))
        check("...one that begins then too", all(
            not ok and t < 8 for ok, t in took.values()), took)
    finally:
        within.on_again()
        pn.sending._pool = was
    m = Mail()
    took.clear()
    await one(0, f"mailto://127.0.0.1:{m.port}{mail}")
    check("...and none any more, once it has started again",
          list(took.values())[0][0] and len(m.got) == 1, took)
    for k in held + [s, full]:
        k.close()


async def test_mail_endless():
    print("A mail server that never stops talking")
    from pushraker import mailsend
    for name, line, pause in (
            ("lines without end", b"250-hello\r\n" * 100, 0.),
            ("a line now and then", b"220-hello\r\n", .05)):
        s = socket.create_server(("127.0.0.1", 0))
        sent = [0]

        def run():
            k, _ = s.accept()
            try:
                while sent[0] < 50 << 20:
                    k.sendall(line)
                    sent[0] += len(line)
                    time.sleep(pause)
            except OSError:
                pass
        threading.Thread(target=run, daemon=True).start()
        ap = pn.sending.Services()
        ap.add("mailto://127.0.0.1:%d?from=a@x.example&to=b@x.example"
               % s.getsockname()[1])
        was, mailsend.CONNECT_TIMEOUT = mailsend.CONNECT_TIMEOUT, 1.
        t0 = time.monotonic()
        try:
            ok = await asyncio.wait_for(
                ap.async_notify(title="t", body="b"), 20)
        except asyncio.TimeoutError:
            ok = "never ended"
        finally:
            mailsend.CONNECT_TIMEOUT = was
        check(f"{name}: given up, little of it read", ok is False
              and time.monotonic() - t0 < 5 and sent[0] < 10 << 20,
              (ok, time.monotonic() - t0, sent))


async def test_matrix_answer_lost():
    print("Matrix: the message arrived, its answer didn't")
    scaled(K)
    n = [0]

    def answer(path, body):
        if "/join/" in path:
            return 200, {"room_id": "!r:example.com"}
        n[0] += 1
        return (504, {}) if n[0] < 3 else (200, {"event_id": "$1"})
    base, got = web(answer)
    _, c = mk(["complete"], {"M": Svc([], "matrix")})
    d = dict(st.new_destination("matrix", "m"), service_server=base,
             secret="syt_fake_token", service_channel="!r:example.com")
    s = dict(st.defaults("U1"), enabled=True, destinations=[d])
    real(c, "M", "matrix", st.row_url(st.view(s, d), "complete", "default",
                                      st.Env()))
    sent = await c._send("complete", new(), "x", plain=True)
    ids = {p.rsplit("/", 1)[-1] for p, _c, _b in got if "/send/" in p}
    check("each attempt has the same ID, so the room shows it once",
          sent is True and n[0] == 3 and len(ids) == 1, (sent, n, ids))


async def main():
    only = sys.argv[1:]
    for t in [v for name, v in globals().items() if name.startswith("test_")
              and callable(v) and (not only or name in only)]:
        try:
            await asyncio.wait_for(t(), 240)
        except BaseException as e:
            if os.environ.get("TRACE"):
                import traceback
                traceback.print_exc()
            check(t.__name__, False, repr(e))
    shutil.rmtree(tp.WORK, ignore_errors=True)


if __name__ == "__main__":
    # (not logging.disable: why a send failed is read from the senders' log)
    logging.getLogger().addHandler(logging.NullHandler())
    logging.getLogger().setLevel(100)
    asyncio.run(main())
    print(f"\n{sp._passes} passed, {sp._failures} failed")
    sys.stdout.flush()
    os._exit(1 if sp._failures else 0)
