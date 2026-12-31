#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""No message twice, and none taken for delivered that isn't: servers that
are slow, that say nothing after they have it, and that have another address.
The real senders and the real attempts, over real connections.

  python3 tests/test_copies.py"""

import asyncio
import contextlib
import logging
import os
import re
import socket
import sys
import tempfile
import threading
import time
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_arrived as ta  # noqa: E402
from pushraker import answers, arrived, mqtt, web, within  # noqa: E402

pn, st, check = ta.pn, ta.st, ta.check
OK = b"HTTP/1.1 200 OK\r\nContent-Length: 10\r\n\r\n{\"id\":\"1\"}"


@contextlib.contextmanager
def serving(serve):
    """serve(connection, its file, whole messages so far) for each one; its
    port, and those messages (first line, body)."""
    s = socket.create_server(("127.0.0.1", 0), backlog=50)
    got = []

    def one(k):
        with contextlib.suppress(OSError), k:
            serve(k, k.makefile("rb"), got)

    def run():
        with contextlib.suppress(OSError):
            while True:
                threading.Thread(target=one, args=(s.accept()[0],),
                                 daemon=True).start()
    threading.Thread(target=run, daemon=True).start()
    try:
        yield s.getsockname()[1], got
    finally:
        s.close()


def whole(f, slow=0.):
    head = b""
    while not head.endswith(b"\r\n\r\n"):
        line = f.readline()
        if not line:
            raise OSError
        head += line
    m = re.search(rb"(?i)content-length: (\d+)", head)
    left, body = int(m.group(1)) if m else 0, b""
    while left:
        piece = f.read1(min(left, 4096 if slow else 1 << 20))
        if not piece:
            raise OSError
        left, body = left - len(piece), body + piece
        time.sleep(slow)
    return head, body


_numbers = []


async def attempts(kind, url, shrink=60.):
    """A notification sent with all its attempts, time `shrink` times
    faster: (sent, its history)."""
    ta.scaled(shrink)
    _, c = ta.mk(["complete"], {"T": ta.Svc([], "webhook")})
    ta.real(c, "T", kind, url)
    _numbers.append(1)
    title = f"U1 complete {len(_numbers)}"
    ok = await c._send("complete", title, "x", plain=True)
    # (it is said to be sent once somebody has it: the others are tried on)
    for _ in range(100):
        e = ta.entry_of(c, title)
        if e and e["sends"] and "ok" in e["sends"][0]:
            break
        await asyncio.sleep(.05)
    return ok, e["sends"][0]


async def test_slow_answer():
    print("A server that thinks for longer than an answer may take")

    def slow(k, f, got):
        got.append(whole(f))
        time.sleep(1.)
        k.sendall(OK)
    with serving(slow) as (port, got), \
            mock.patch.object(answers, "WITHIN", .3):
        ok, _ = await attempts("webhook", f"json://127.0.0.1:{port}/x")
    check("it is waited for: sent, once", ok and len(got) == 1, (ok, len(got)))


async def test_no_answer():
    print("It has the message, and never says so")

    def shut(k, f, got):
        got.append(whole(f))

    def mute(k, f, got):
        got.append(whole(f))
        time.sleep(3)
    timeouts = [mock.patch.object(m, "TIMEOUT", (1., .3)) for m in (
        pn.webhooksend, pn.pushsend, pn.servicesend, pn.discord, pn.ntfy)]
    with contextlib.ExitStack() as all_:
        for t in timeouts:
            all_.enter_context(t)
        for name, serve in (("hangs up", shut), ("says nothing", mute)):
            for kind, url in (
                    ("webhook", "json://127.0.0.1:%d/x"),
                    ("ntfy", "ntfy://127.0.0.1:%d/t"),
                    ("gotify", "gotify://127.0.0.1:%d/tokentoken")):
                with serving(serve) as (port, got):
                    ok, e = await attempts(kind, url % port)
                check(f"{kind}, {name}: three times, not sixteen",
                      not ok and len(got) == 3
                      and "without a clear answer" in str(e["log"]), (len(got), e))

        def refuse(k, f, got):
            f.readline()
            got.append(1)
        with serving(refuse) as (port, got):
            # (a connection that breaks before all of it is there: as often
            # as any other failure. More than a socket holds)
            with tempfile.NamedTemporaryFile(suffix=".jpg") as pic:
                pic.write(bytes(8 << 20))
                pic.flush()
                record = arrived.Record()
                for _ in range(3):
                    ap = pn.sending.Services()
                    ap.add(f"ntfy://127.0.0.1:{port}/t")
                    pn.SendLog.tag(ap)
                    record.attempt(ap, True)
                    await ap.async_notify(title="t", body="b",
                                          attach=pic.name)
                    check("cut off halfway: that one can't be there",
                          not record.unsure)

        def busy(k, f, got):
            got.append(whole(f))
            k.sendall(b"HTTP/1.1 503 No\r\nContent-Length: 0\r\n\r\n")
        with serving(busy) as (port, got):
            ok, e = await attempts("webhook", f"json://127.0.0.1:{port}/x")
        check("one that says no each time is tried as often as ever",
              not ok and len(got) > 5, len(got))
        turn = []

        def second(k, f, got):
            got.append(whole(f))
            turn.append(1)
            if len(turn) == 3:
                k.sendall(OK)
        with serving(second) as (port, got):
            ok, _ = await attempts("webhook", f"json://127.0.0.1:{port}/x")
        check("the third is answered: sent", ok and len(got) == 3, len(got))


async def test_sms():
    print("An SMS is paid for each time")
    for what, head, body, most in (
            ("200, HTML that isn't a page", "200 OK", b"OK ID:12<br>", 1),
            ("200, XML called HTML", "200 OK", b"<?xml version='1.0'?><r>"
             b"<status>success</status></r>", 1),
            ("200, a login page", "200 OK",
             b"<!DOCTYPE html><html><body>Sign in</body></html>", 3),
            ("500", "500 No", b"x", 3), ("504", "504 No", b"x", 3),
            ("524", "524 No", b"x", 3)):
        def serve(k, f, got):
            got.append(whole(f))
            k.sendall(f"HTTP/1.1 {head}\r\nContent-Type: text/html\r\n"
                      f"Content-Length: {len(body)}\r\n\r\n".encode() + body)
        for to in ("+15550100001", "+15550100001, +15550100002"):
            d = dict(st.new_destination("sms", "s"), secret="key123456",
                     service_key_name="api_key", service_to_name="to",
                     service_text_name="message", service_channel=to)
            with serving(serve) as (port, got):
                d["service_server"] = f"http://127.0.0.1:{port}/send"
                url = st.row_url(st.view(dict(
                    st.defaults("U1"), enabled=True, destinations=[d]), d),
                    "complete", "default", st.Env())
                ok, e = await attempts("sms", url)
            each = [sum(n in b for _h, b in got)
                    for n in (b"0100001", b"0100002")]
            check(f"{what}, {to.count('+')} recipient(s): {most} at most",
                  ok is (most == 1) and max(each) == most, (ok, each, e))


def test_page_begins():
    begins = pn.servicesend._begins_as_page
    check("what begins as a page", begins(b"\xef\xbb\xbf <?xml version='1.0'?>"
          b"<!-- a --> <!-- b --><HTML>") and begins(b"<!doctype html>")
          and not begins(b"OK<br>") and not begins(b"") and not begins(
              b"<!-- a"))
    t0 = time.monotonic()
    begins(b"<!-- a -->" * 5000 + b"<div>")
    check("many comments take no time", time.monotonic() - t0 < .5)


async def test_several():
    print("...with several recipients, by the one who gives no answer")

    def one_mute(k, f, got):
        got.append(whole(f))
        if b"222" in got[-1][1]:
            return
        k.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 11\r\n\r\n"
                  b'{"ok":true}')
    with serving(one_mute) as (port, got), mock.patch.object(
            pn.pushsend, "TELEGRAM", f"http://127.0.0.1:{port}/bot"):
        ok, e = await attempts("telegram", f"tgram://{ta.TOKEN}/111/222/333")
    by = {n: sum(n.encode() in b for _h, b in got) for n in (
        "111", "222", "333")}
    check("Telegram: once each, and three times to that one",
          ok and by == {"111": 1, "222": 3, "333": 1}, (by, e))
    d = dict(st.new_destination("signal", "s"),
             service_server="http://127.0.0.1:1", service_user="+15550000001",
             service_channel="+15550000111, +15550000222, +15550000333")

    def signal(k, f, got):
        got.append(whole(f))
        if b"0000222" in got[-1][1]:
            return
        k.sendall(b"HTTP/1.1 201 OK\r\nContent-Length: 2\r\n\r\n{}")
    with serving(signal) as (port, got):
        d["service_server"] = f"http://127.0.0.1:{port}"
        url = st.row_url(st.view(dict(st.defaults("U1"), enabled=True,
                                      destinations=[d]), d),
                         "complete", "default", st.Env())
        ok, e = await attempts("signal", url)
    by = [sum(n in b for _h, b in got) for n in (
        b"0000111", b"0000222", b"0000333")]
    check("Signal: the same", ok and by == [1, 3, 1], (by, e))

    # A mail server that takes the email and hangs up
    letters = []

    def mail(k, f, _got):
        k.sendall(b"220 hi\r\n")
        while True:
            line = f.readline()
            if not line:
                return
            word = line[:4].upper()
            if word == b"DATA":
                k.sendall(b"354 go\r\n")
                while f.readline() not in (b".\r\n", b""):
                    pass
                letters.append(1)
                return
            k.sendall(b"250 ok\r\n")
    with serving(mail) as (port, _):
        ok, e = await attempts("email", f"mailto://127.0.0.1:{port}"
                               "?from=a@example.org&to=b@example.org")
    check("an email: three times", not ok and len(letters) == 3,
          (len(letters), e))
    sent = []

    def broker(k, f, _got):
        k.recv(999)
        k.sendall(b"\x20\x02\x00\x00")
        while True:
            if not k.recv(1 << 16):
                return
            sent.append(1)
            return
    record = arrived.Record()
    with serving(broker) as (port, _), mock.patch.object(
            arrived, "current", lambda: arrived.Service(record)):
        with contextlib.suppress(OSError, mqtt.Refused):
            mqtt.send(f"mqtt://127.0.0.1:{port}", "", "", [("t", b"x")])
    check("MQTT: known too", record.unsure and sent)


async def test_given_up():
    print("An attempt that is given up is over: a slow, steady line")

    def slow(k, f, got):
        k.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        got.append(whole(f, .02))
        k.sendall(OK)
    with tempfile.NamedTemporaryFile(suffix=".jpg") as pic, \
            serving(slow) as (port, got), \
            mock.patch.object(pn, "SEND_LIMIT", 1.):
        pic.write(os.urandom(6 << 20))
        pic.flush()
        for url in (f"ntfy://127.0.0.1:{port}/t", f"json://127.0.0.1:{port}/x",
                    f"discordwh://1/{'x' * 60}"):
            ap = pn.sending.Services()
            ap.add(url)
            with mock.patch.object(pn.discord, "API",
                                   f"http://127.0.0.1:{port}"):
                t = time.monotonic()
                told = await pn.PushNotifications._notify(
                    ap, body="b", title="t", attach=pic.name)
                t = time.monotonic() - t
            busy = [x for x in within._going]
            check(f"{url[:7]}: cut off before it is given up", told is False
                  and t < 1. and not busy, (told, t, busy))
        await asyncio.sleep(3)
        check("...and nothing arrives afterwards", not got, len(got))
    # Waiting for a thread for so long that nobody waits for it any more
    asked = []

    def count(k, f, got):
        asked.append(whole(f))
        k.sendall(OK)
    with serving(count) as (port, _):
        ap = pn.sending.Services()
        ap.add(f"json://127.0.0.1:{port}/x")
        token = pn.sending.UNTIL.set((time.monotonic() - 1, 1.))
        ok = await ap.async_notify(title="t", body="b")
        pn.sending.UNTIL.reset(token)
        check("begun too late: not at all", not ok and not asked)

    # One recipient's time isn't another's
    def one_slow(k, f, got):
        got.append(whole(f))
        if b"111" in got[-1][1]:
            time.sleep(3)
        k.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 11\r\n\r\n"
                  b'{"ok":true}')
    with serving(one_slow) as (port, got), mock.patch.object(
            pn.pushsend, "TELEGRAM", f"http://127.0.0.1:{port}/bot"), \
            mock.patch.object(pn, "SEND_LIMIT", .5):
        ap = pn.sending.Services()
        ap.add(f"tgram://{ta.TOKEN}/111/222")
        await pn.PushNotifications._notify(ap, people=2, body="b", title="t")
    check("a chat that takes too long leaves the next its time",
          any(b"222" in b for _h, b in got), got)


async def test_moved():
    print("A webhook that is sent on")

    def end(k, f, got):
        got.append(whole(f))
        page = b"<form><input name=p type='password'></form>" \
            if b"/login" in got[-1][0] else b"ok"
        k.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n"
                  % len(page) + page)
    moved = pn.services.cause("moved")
    with serving(end) as (there, final):
        for code, to, sent in (
                (301, "/hook", False), (302, "/hook", False),
                (303, "/hook/", False), (301, "/other", False),
                (307, "/hook", True), (308, "/hook", True),
                (302, "/thanks", True), (303, "/result?id=1", True),
                (302, "/login?next=x", False)):
            def first(k, f, got, code=code, to=to):
                got.append(whole(f))
                k.sendall(b"HTTP/1.1 %d x\r\nLocation: http://127.0.0.1:%d%s"
                          b"\r\nContent-Length: 0\r\n\r\n" % (
                              code, there, to.encode()))
            del final[:]
            with serving(first) as (port, got):
                ok, e = await attempts("webhook",
                                       f"json://127.0.0.1:{port}/hook")
            check(f"{code} to {to}: {'sent' if sent else 'not sent, once'}",
                  ok is sent and len(got) == 1 and (
                      sent or e["cause"] == moved)
                  and (code < 307 or final[0][1]), (ok, e, len(got)))
    m = pn.webhooksend._moved
    for old, new, code, want in (
            ("http://a.example/x", "https://a.example/x", 302, True),
            ("http://a.example/x", "https://a.example/", 302, True),
            ("https://a.example/x", "https://a.example/done", 302, False),
            ("https://a.example/x", "https://a.example/x?ok=1", 303, False),
            ("https://a.example/x", "https://a.example/x", 301, True),
            ("https://a.example/x", "https://www.a.example/x", 302, True),
            ("https://script.google.com/macros/s/A/exec",
             "https://script.googleusercontent.com/macros/echo?k=1", 302,
             False),
            ("https://script.google.com/macros/s/A/exec",
             "https://accounts.google.com/ServiceLogin", 302, True)):
        check(f"{old} to {new}: {'another address' if want else 'taken'}",
              m("POST", code, old, new) is want)
    check("a GET stays one", m("GET", 301, "http://a/x", "https://a/x")
          is False)
    for url in ("ntfy://127.0.0.1:%d/t", "gotify://127.0.0.1:%d/tokentoken",
                "discordwh://1/" + "x" * 60):
        def first(k, f, got):
            got.append(whole(f))
            k.sendall(b"HTTP/1.1 302 x\r\nLocation: /y\r\n"
                      b"Content-Length: 0\r\n\r\n"
                      if len(got) == 1 else OK)
        with serving(first) as (port, got), mock.patch.object(
                pn.discord, "API", f"http://127.0.0.1:{port}"):
            ok, why = await ta.ask_one(url % port if "%" in url else url)
            check(f"{url[:9]}: never as a GET", not ok and len(got) == 1,
                  (ok, why, len(got)))


def test_stopping():
    print("Stopping while sends begin and end")
    had, stop, wrong = sys.getswitchinterval(), [], []

    def sends():
        while not stop:
            try:
                with within.whole(20.), within.Limit(30.):
                    pass
            except Exception as e:
                wrong.append(repr(e))
    sys.setswitchinterval(1e-6)
    ts = [threading.Thread(target=sends, daemon=True) for _ in range(6)]
    try:
        for t in ts:
            t.start()
        for _ in range(1500):
            try:
                within.soon(5)
            except Exception as e:
                wrong.append(repr(e))
            within.on_again()
    finally:
        stop.append(1)
        sys.setswitchinterval(had)
        for t in ts:
            t.join(10)
    check("no error, at either end", not wrong, wrong[:3])
    with within.Limit(30.) as limit:
        ts = [threading.Thread(target=limit.sooner, args=(5. - n / 100,))
              for n in range(50)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        timers = [t for t in threading.enumerate()
                  if isinstance(t, threading.Timer)
                  and t.function == limit._cut and not t.finished.is_set()]
        check("told by several at once: one timer, the soonest",
              len(timers) == 1 and timers[0].interval < 4.6, timers)


def test_byte_by_byte():
    print("A proxy and a TLS greeting that come a byte at a time")

    def drip(k, f, got):
        k.recv(999)
        for _ in range(100):
            k.sendall(b"\x16" if got else b"H")
            time.sleep(.05)
    for name in ("proxy", "greeting"):
        with serving(drip) as (port, got), \
                mock.patch.object(answers, "WITHIN", .5):
            if name == "greeting":
                got.append(1)
            env = {"https_proxy": f"http://127.0.0.1:{port}"} \
                if name == "proxy" else {}
            t = time.monotonic()
            with mock.patch.dict(os.environ, env):
                try:
                    web.post(f"https://localhost:{port}/" if not env
                             else "https://far.example/", timeout=(3, 3))
                    said = None
                except web.RequestException as e:
                    said = e
            t = time.monotonic() - t
            check(f"{name}: over in its time", said is not None and t < 2,
                  (said, t))
    deep = web.Response(200, {}, b"[" * 60000)
    try:
        said = answers.refused(deep, lambda x: x.get("e"))
    except Exception as e:
        said = repr(e)
    check("brackets without an end are no error", said == "", said)
    odd = web.Response(200, {"Content-Type": "a; charset=undefined"}, b"ok")
    check("a charset called undefined neither", odd.text == "ok")


def main():
    for t in (test_slow_answer, test_no_answer, test_sms, test_several,
              test_given_up, test_moved):
        asyncio.run(t())
    test_stopping()
    test_byte_by_byte()
    test_page_begins()


if __name__ == "__main__":
    # (not logging.disable: why a send failed is read from the senders' log)
    logging.getLogger().addHandler(logging.NullHandler())
    logging.getLogger().setLevel(100)
    main()
    print(f"\n{ta.sp._passes} passed, {ta.sp._failures} failed")
    sys.stdout.flush()
    os._exit(1 if ta.sp._failures else 0)
