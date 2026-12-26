#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What of a notification has arrived is never sent again, and what failed
is tried again or said (arrived.py): an email to several people, a Signal
message to several people, a long text in pieces, Telegram's text and
picture. Apprise's own senders and Pushraker's against stand-in servers on
this computer. The minutes of the retries run in fractions of a second.

  python3 tests/test_arrived.py [test_name ...]

It runs with an older Apprise too (1.2.0, the Creality Hi's): its folder in
PYTHONPATH.
"""

import asyncio
import concurrent.futures
import contextlib
import json
import logging
import os
import shutil
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402
import test_send_path as sp  # noqa: E402

pn, st, tp = sp.pn, sp.st, sp.tp
check, scaled, Svc, mk, entry_of = \
    sp.check, sp.scaled, sp.Svc, sp.mk, sp.entry_of
import apprise  # noqa: E402

K = 200.
POOL = concurrent.futures.ThreadPoolExecutor(8)


def real(c, name, channel, url):
    """The destination `name` sends by a real Apprise service."""
    ap = apprise.Apprise()
    assert ap.add(url), url
    pn.answers.limit(ap)
    for srv in ap:
        try:
            srv.request_rate_per_sec = 0
        except AttributeError:
            pass                    # (it works its own out)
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
    t0 = time.monotonic()
    a = asyncio.ensure_future(c._send("complete", "U1 complete", "x",
                                      plain=True))
    await asyncio.sleep(.02)
    b = asyncio.ensure_future(c._send("progress_50", "U1 50%", "x",
                                      plain=True))
    sent = await a, await b
    took = (time.monotonic() - t0) * K
    check("the other gets each notification once", len(m.to(GOOD)) == 2,
          len(m.to(GOOD)))
    check("...and at once, what follows too", sent == (True, True)
          and took < 6 * K, (sent, took))
    e = entry_of(c, "U1 complete")["sends"][0]
    check("History: sent, and who doesn't have it and why", e["ok"]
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
    sent = await c._send("complete", "U1 complete", "x", plain=True)
    check("not sent, after one attempt", sent is False
          and m.asked == [GONE], (sent, m.asked))
    check("...said as that", c.errors and "Couldn't send" in c.errors[0][0],
          c.errors)
    m = Mail(lambda a: "550 4.2.0 Try again later" if len(m.asked) < 3
             else None)
    c = mail(["complete"], m, GOOD)
    sent = await c._send("complete", "U1 complete", "x", plain=True)
    check("a 5xx that says 4.x.x (later) is tried again", sent is True
          and len(m.asked) == 3, (sent, m.asked))


async def test_mail_one_later():
    print("Email to two people, the server wants one of them later")
    scaled(K)
    t0 = time.monotonic()
    m = Mail(lambda a: "450 4.2.0 Greylisted" if a == GONE and
             (time.monotonic() - t0) * K < 200 else None)
    c = mail(["complete", "progress_50"], m, f"{GONE}, {GOOD}")
    a = asyncio.ensure_future(c._send("complete", "U1 complete", "x",
                                      plain=True))
    await asyncio.sleep(.05)
    b = asyncio.ensure_future(c._send("progress_50", "U1 50%", "x",
                                      plain=True))
    sent = await a, await b
    at = [round((t - t0) * K) for w, t, _ in m.got if w == GOOD]
    check("the other has both at once, once each", sent == (True, True)
          and len(at) == 2 and max(at) < 60, (sent, at))
    await asyncio.sleep(400 / K)
    check("...and the one gets it when the server takes it, once",
          len(m.to(GONE)) == 1, len(m.to(GONE)))
    check("...nothing said about it, since all have it",
          not [e for e in c.errors if "complete" in e[0]], c.errors)
    check("the line is empty afterwards", not
          [g for g in c._gates.values() if g.waiting], c._gates)


async def test_mail_picture_refused():
    print("Email whose picture the server refuses")
    scaled(K)
    m = Mail(data=lambda a, t: "552 5.3.4 Message too big"
             if b"image/jpeg" in t else None)
    c = mail(["complete"], m, f"{GOOD}, {GONE}", image="snapshot")
    snap = tp.snapshot_file()
    sent = await c._send("complete", "U1 complete", "x", plain=True,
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
    sent = await c._send("complete", "U1 complete", "x", plain=True,
                         snapshot=tp.snapshot_file(), snapshot_ready=True)
    await parts.pause(.3)
    got = m.to(GOOD)
    check("one email, with its picture", sent is True and len(got) == 1
          and b"image/jpeg" in got[0], (sent, len(got), n))


async def test_mail_slow_server():
    print("A mail server that confirms late")
    scaled(K)
    was = pn.arrivedmod.MAIL_TIMEOUT
    m = Mail(slow=1.)
    c = mail(["complete"], m, GOOD)
    for srv in c.rows["complete"][1][0].ap:
        srv.socket_connect_timeout = .5
    try:
        sent = await c._send("complete", "U1 complete", "x", plain=True)
    finally:
        pn.arrivedmod.MAIL_TIMEOUT = was
    await parts.pause(.2)
    check("one email, not one more for each attempt", sent is True
          and len(m.got) == 1 and was >= 60, (sent, len(m.got)))


async def test_mail_send_test():
    print("Send Test to two people, the server refuses one")
    scaled(K)
    m = Mail(lambda a: "550 5.1.1 No such user" if a == GONE else None)
    c = mail(["complete"], m, f"{GONE}, {GOOD}")
    d = c.rows["complete"][1][0]
    mine = pn.AppriseLog.tag(d.ap)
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
    sent = await c._send("complete", "U1 complete", "x", plain=True)
    await asyncio.sleep(60 / K)
    check("one failed for a while: each has it once", sent is True and [
        len(took(got, x)) for x in ("+15550000002", "+15550000003",
                                    "+15550000004")] == [1, 1, 1],
          (sent, [(x[1], x[2][-60:]) for x in got]))

    c, got = await signal(lambda p, b: (400, {
        "error": "Unregistered user \"+15550000003\""})
        if b"0003" in b else (201, {"timestamp": "1"}))
    sent = await c._send("complete", "U1 complete", "x", plain=True)
    check("one isn't on Signal: the others have it once, and it is said",
          sent is True and len(got) == 3 and len(took(got)) == 2
          and "didn't reach everyone" in "".join(c.errors),
          (len(got), c.errors))


class Untracked:
    """As with an Apprise that keeps no list of who has it (1.2.0)."""

    def __enter__(self):
        self.was = pn.arrivedmod._tracker
        pn.arrivedmod._tracker = lambda: None

    def __exit__(self, *a):
        pn.arrivedmod._tracker = self.was


async def telegram(answer, body, image=True):
    scaled(K)
    base, got = web(answer)
    _, c = mk(["complete"], {"T": Svc([], "telegram")}, image="snapshot")
    ap = real(c, "T", "telegram", "tgram://123456789:abcdefghijklmnopqrstuvwx"
              "yz_ABCDEFG/42?format=html&image=no&content=after")
    for srv in ap:
        srv.notify_url = base + "/bot"
    snap = tp.snapshot_file() if image else None
    sent = await c._send("complete", "U1 complete", body, plain=True,
                         snapshot=snap, snapshot_ready=bool(snap))
    return c, got, sent


async def test_telegram_two_messages():
    print("Telegram: the text and the picture as two messages")
    long = "word " * 400            # (longer than a picture's caption)
    for old in (False, True):
        name = "an Apprise without a list" if old else "this Apprise"
        for bad in ("sendmessage", "sendphoto"):
            n = [0]

            def answer(path, body):
                if path.lower().endswith(bad):
                    n[0] += 1
                    if n[0] < 3:
                        return 502, {"ok": False}
                return 200, {"ok": True, "result": {}}
            with Untracked() if old else contextlib.nullcontext():
                c, got, sent = await telegram(answer, long)
            each = [len([1 for p in took(got) if p.lower().endswith(x)])
                    for x in ("sendmessage", "sendphoto")]
            e = entry_of(c, "U1 complete")["sends"][0]
            check(f"{name}, {bad} failed twice: each arrives once",
                  sent is True and each == [1, 1] and e["ok"]
                  and e["picture"], (sent, each, e["log"]))
        # A picture that is refused for good
        def refuse(path, body):
            return (413, {"ok": False}) if path.lower().endswith(
                "sendphoto") else (200, {"ok": True, "result": {}})
        with Untracked() if old else contextlib.nullcontext():
            c, got, sent = await telegram(refuse, long)
        check(f"{name}, the picture refused: the text once, at once",
              sent is True and len(took(got)) == 1 and len(got) <= 3,
              (sent, [(x[0][-12:], x[1]) for x in got]))


async def test_pieces():
    print("An \"Other\" destination's long text, in pieces")
    scaled(K)
    n = [0]

    def answer(path, body):
        n[0] += 1
        return (503, {}) if n[0] == 2 else (200, {})
    base, got = web(answer)
    _, c = mk(["complete"], {"O": Svc([], "apprise")})
    real(c, "O", "apprise", base.replace("http:", "json:")
         + "/x?overflow=split&prkr=other")
    for d in c.rows["complete"][1]:
        for srv in d.ap:
            srv.body_maxlen = 300
    text = " ".join(f"w{i:03}" for i in range(150))
    sent = await c._send("complete", "U1 complete", text, plain=True)
    said = "".join(json.loads(b)["message"] for _p, code, b in got
                   if code < 300)
    check("the piece that failed is sent again, the others aren't",
          sent is True and n[0] > 2 and [said.count(f"w{i:03}") for i in
                                         range(150)] == [1] * 150,
          (sent, n[0], [said.count(f"w{i:03}") for i in range(150)]))


async def test_other_recipients():
    print("An \"Other\" destination with two recipients, one fails")
    for old in (False, True):
        if not old and pn.arrivedmod._tracker() is None:
            continue
        scaled(K)
        n = [0]

        def answer(path, body):
            if b"two" not in body and "two" not in path:
                return 200, {}
            n[0] += 1
            return (503, {}) if n[0] < 3 else (200, {})
        base, got = web(answer)
        _, c = mk(["complete"], {"O": Svc([], "apprise")})
        real(c, "O", "apprise", base.replace("http:", "ntfy:")
             + "/one/two?prkr=other")
        c.errors = []
        c._pushraker_error = lambda what, *a, **k: c.errors.append(what)
        with Untracked() if old else contextlib.nullcontext():
            sent = await c._send("complete", "U1 complete", "x", plain=True)
        one = len(took(got)) - (n[0] == 3)
        if old:
            check("an Apprise without a list: the one that has it gets it "
                  "once, and it is said that the other doesn't", sent is True
                  and one == 1 and n[0] == 1 and "didn't reach everyone"
                  in "".join(c.errors), (sent, one, n, c.errors))
        else:
            check("this Apprise: each has it once", sent is True and one == 1
                  and n[0] == 3 and not c.errors, (sent, one, n, c.errors))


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
    sent = await c._send("complete", "U1 complete", "x", plain=True)
    ids = {p.rsplit("/", 1)[-1] for p, _c, _b in got if "/send/" in p}
    check("each attempt has the same ID, so the room shows it once",
          sent is True and n[0] == 3 and len(ids) == 1, (sent, n, ids))


async def main():
    only = sys.argv[1:]
    for t in [v for name, v in globals().items() if name.startswith("test_")
              and callable(v) and (not only or name in only)]:
        try:
            await asyncio.wait_for(t(), 60)
        except BaseException as e:
            if os.environ.get("TRACE"):
                import traceback
                traceback.print_exc()
            check(t.__name__, False, repr(e))
    shutil.rmtree(tp.WORK, ignore_errors=True)


if __name__ == "__main__":
    # (not logging.disable: why a send failed is read from Apprise's log)
    logging.getLogger().addHandler(logging.NullHandler())
    logging.getLogger().setLevel(100)
    asyncio.run(main())
    print(f"\n{sp._passes} passed, {sp._failures} failed")
    sys.stdout.flush()
    os._exit(1 if sp._failures else 0)
