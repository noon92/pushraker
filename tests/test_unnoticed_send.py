#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The senders and their limits: what a user relies on and no other test asks
for (each was found by breaking it on purpose).

  python3 tests/test_unnoticed_send.py"""

import asyncio
import contextlib
import json
import logging
import os
import socket
import sys
import tempfile
import threading
import time
import zlib
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
sys.path.insert(0, HERE)
for k in list(os.environ):
    if k.lower().endswith("_proxy") or k.endswith("_CA_BUNDLE"):
        del os.environ[k]
from pushraker import (answers, arrived, lowprio, pushsend,  # noqa: E402
                       sending, servicesend, web, webhooksend, within)

assert webhooksend.SCHEMA in sending.SENDERS     # (it registers itself)
passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    passed, failed = passed + bool(ok), failed + (not ok)
    print(("  ok    " if ok else "  FAIL  ") + name
          + ("" if ok else f": {detail!r}"))


class Asked:
    """with Asked(answer) as asked: what web.request was asked, none of it
    sent. answer(nth, url) -> (status, JSON[, headers])."""

    def __init__(self, answer=lambda n, url: (200, {"ok": True})):
        self.answer, self.out = answer, []

    def __enter__(self):
        def request(method, url, **kw):
            files = {k: v[0] for k, v in (kw.get("files") or {}).items()}
            self.out.append(dict(kw, method=method, url=url, files=files))
            code, said, *heads = self.answer(len(self.out), url)
            return web.Response(code, heads[0] if heads else {},
                                json.dumps(said).encode(), url)
        self.patch = mock.patch.object(web, "request", request)
        self.patch.start()
        return self

    def __exit__(self, *_a):
        self.patch.stop()


def send(url, title="T", body="b", picture=None, record=None):
    ap = sending.Services()
    assert ap.add(url), url
    if record is not None:
        record.attempt(ap, bool(picture))
        return arrived.sending(ap[0], ap[0].send, (), dict(
            body=body, title=title, attach=[picture] if picture else None))
    return ap.notify(title=title, body=body, attach=picture)


@contextlib.contextmanager
def picture(size=1000, ext=".jpg"):
    with tempfile.NamedTemporaryFile(suffix=ext) as f:
        f.truncate(size)
        yield f.name


@contextlib.contextmanager
def heard():
    """What the senders log meanwhile."""
    out = []

    class Hear(logging.Handler):
        def emit(self, record):
            out.append(record.getMessage())
    h, log = Hear(), logging.getLogger(sending.LOG)
    was = log.level, log.propagate
    log.addHandler(h)
    log.setLevel(logging.DEBUG)
    log.propagate = False
    try:
        yield out
    finally:
        log.removeHandler(h)
        log.setLevel(was[0])
        log.propagate = was[1]


def test_telegram():
    print("Telegram")
    at = "tgram://1:T/5?silent=yes&content=before"
    with picture() as pic, Asked() as asked:
        send(at, picture=pic, body="x" * 100)
        data = asked.out[0]["data"]
        check("the text over the picture, as it is set",
              data["show_caption_above_media"] is True, data)
        check("never sent on to another address (its token is in it)",
              asked.out[0]["allow_redirects"] is False, asked.out)
        del asked.out[:]
        send("tgram://1:T/5?content=after", picture=pic)
        check("...or under it", asked.out[0]["data"][
            "show_caption_above_media"] is False, asked.out)
    for size, what in ((pushsend.PHOTO_MAX, "sendPhoto"),
                       (pushsend.PHOTO_MAX + 1, "sendDocument")):
        with picture(size) as pic, Asked() as asked:
            send(at, picture=pic)
            check(f"a picture of {size} bytes: {what}",
                  asked.out[0]["url"].endswith("/" + what), asked.out)
    for n, calls in ((1023, 1), (1024, 2)):
        with picture() as pic, Asked() as asked:
            send(at, title="", body="x" * n, picture=pic)
            check(f"{n} characters: {calls} message{'s' * (calls > 1)}",
                  len(asked.out) == calls, [x["url"] for x in asked.out])
    with heard() as said, Asked(lambda n, u: (429, {
            "ok": False, "parameters": {"retry_after": 17}})):
        send(at)
    check("too many: its own wait is kept", answers.wait_of(said) == 17., said)
    pushsend._owners.clear()
    with Asked(lambda n, u: (200, {"ok": True, "result": [
            {"message": {"from": {"id": 11}}},
            {"message": {"from": {"id": 22}}}]})) as asked:
        send("tgram://1:T")
        check("no chat: who wrote to the bot first gets it",
              asked.out[-1]["json"]["chat_id"] == 11, asked.out)
    pushsend._owners.clear()
    ap = sending.Services()
    ap.add("tgram://1:T/5/6/7")
    check("three chats have three times one's time", ap[0].people == 3)


def test_pushover():
    print("Pushover")
    for level, more in (("2", True), ("emergency", True), ("1", False)):
        with Asked(lambda n, u: (200, {"status": 1})) as asked:
            send(f"pover://u@a?priority={level}")
        data = asked.out[0]["data"]
        check(f"priority {level}: {'with' if more else 'no'} retry and "
              "expire (Pushover refuses 2 without)",
              ("retry" in data and "expire" in data) is more, data)


def test_gotify():
    print("Gotify")
    for q, level in (("priority=8", 8), ("priority=9", 8), ("priority=3", 3),
                     ("priority=10", 10), ("priority=high", 8), ("", 5)):
        with Asked() as asked:
            send(f"gotify://h/token?{q}")
        check(f"{q or 'none'}: {level}",
              asked.out[0]["json"]["priority"] == level, asked.out)
    for kind, url in (("gotify", "gotifys://h/token"),
                      ("webhook", "jsons://h/x"),
                      ("matrix", "psvc://h/matrix?at=https://h&key=k&to=!r:h")
                      ):
        for word, sure in (("", True), ("no", False), ("False", False)):
            with Asked(lambda n, u: (200, {"room_id": "!r:h",
                                           "event_id": "$1"})) as asked:
                send(url + ("&" if "?" in url else "?") + "verify=" + word)
            check(f"{kind}, verify={word or 'nothing'}: its certificate is "
                  f"{'' if sure else 'not '}checked", {
                      x.get("verify", True) for x in asked.out} == {sure},
                  asked.out)
        servicesend._rooms.clear()
    with answers.limited(True):
        for to, stays in (("https://h/message", False),
                          ("https://other/message", True),
                          ("http://h:81/message", True)):
            check(f"its token on to {to}: {'no' if stays else 'yes'}",
                  answers.stays(308, "http://h/message", to,
                                {"X-Gotify-Key": "SECRET"}) is stays)


def test_services():
    print("Slack, and why one failed")
    slack = "psvc:///slack?at=https://slack.com&key=xoxb&prio=default&to="

    def slot(n, url):
        return 200, {"ok": True, "upload_url": "https://files/x",
                     "file_id": "F1"}
    with picture() as pic:
        for to, field, value in (
                ("C12345678", "channel_id", "C12345678"),
                ("U12345678", "channels", "U12345678")):
            with Asked(slot) as asked:
                ok = send(slack + to, picture=pic)
            last = asked.out[-1]["json"]
            check(f"a picture to {to}: {field}", ok and
                  last.get(field) == value and ("channel_id" in last)
                  is (field == "channel_id"), last)
        check("the upload can be made twice: it never counts as a copy", [
            bool(x.get("harmless")) for x in asked.out] == [
                True, True, False], asked.out)
        with Asked(slot) as asked, mock.patch.object(
                servicesend, "slack_channel", lambda to: (to, "17.5")):
            send(slack + "C12345678", picture=pic)
        check("a picture in a thread is in the thread",
              asked.out[-1]["json"].get("thread_ts") == "17.5", asked.out)
    for code, again in ((500, True), (502, True), (400, False), (404, False),
                        (408, True)):
        check(f"error {code}: {'tried again' if again else 'final'}",
              servicesend.Fail(code=code).again is again)
    check("a phone number stays out of the log", "4915" not in
          servicesend._tidy("Unregistered user +4915112345678"))


def test_addresses():
    print("Addresses")
    two = "ntfy://a/t/https://b/SECRET"
    check("two addresses in one: nothing is sent to the first",
          sending.read(two) is None, sending.read(two))
    for port, good in ((0, False), (1, True), (65535, True), (65536, False)):
        check(f"port {port}: {'one' if good else 'none'}",
              (sending.read(f"json://h:{port}/x") is not None) is good)
    note = sending._note(title="a\ud800", body="b\udcff\n", attach=None)
    try:
        json.dumps(note, ensure_ascii=False).encode()
        fine = True
    except UnicodeEncodeError:
        fine = False
    check("half a character of a file's name can't stop a message", fine, note)


async def test_threads():
    print("Threads")
    nice = await asyncio.get_running_loop().run_in_executor(
        sending._pool, lambda: os.getpriority(
            os.PRIO_PROCESS, threading.get_native_id()))
    me = os.getpriority(os.PRIO_PROCESS, 0)
    can = []

    def lower():
        lowprio.lower_this_thread()
        can.append(os.getpriority(os.PRIO_PROCESS, threading.get_native_id()))
    t = threading.Thread(target=lower)
    t.start()
    t.join()
    check("a sending thread gives way to Klipper", nice == can[0]
          and (nice > me or me == 19), (nice, me, can))
    was = sending._pool
    try:
        sending.threads(40)
        go = threading.Event()
        loop = asyncio.get_running_loop()
        jobs = [loop.run_in_executor(None, go.wait, 5) for _ in range(39)]
        try:
            got = await asyncio.wait_for(loop.run_in_executor(
                None, lambda: True), 3)
        except asyncio.TimeoutError:
            got = "no thread left"
        go.set()
        await asyncio.gather(*jobs)
        check("standalone: 39 that wait don't hold up the next", got is True,
              got)
    finally:
        sending._pool.shutdown(wait=False)
        sending._pool = was


def test_limits():
    print("Limits")
    with within.whole(30.):
        outer = within._here.limit
        with within.whole(1000.):
            check("a part has no more than what is left of the whole",
                  within._here.limit.left <= 30., within._here.limit.left)
        check("after a part the whole's own limit goes on",
              within._here.limit is outer)
        with within.whole(.05):
            time.sleep(.1)
            check("a part's time is over", within.late())
        check("...the whole's isn't", not within.late())
    # A name whose second address answers late: not sent then
    a, b = socket.socketpair()
    with contextlib.closing(a), contextlib.closing(b), \
            within.Limit(None) as limit:
        limit.late = True
        limit.on(a)
        a.settimeout(2)
        try:
            over = a.recv(1) == b""
        except socket.timeout:
            over = False
        except OSError:
            over = True
        check("over before there is a connection: shut as soon as there is",
              over)

    class Late(socket.socket):
        def connect(self, at):
            super().connect(at)
            within._here.limit.late = True
    with socket.create_server(("127.0.0.1", 0)) as s, within.whole(30.), \
            mock.patch.object(within.socket, "socket", Late):
        try:
            within.connection(s.getsockname(), 2.).close()
            got = "connected"
        except socket.timeout:
            got = "timed out"
    check("its time is over just as it connects: nothing is sent",
          got == "timed out", got)


def test_nothing_left():
    print("Nothing is left behind")
    if not os.path.isdir("/proc/self/fd"):
        return

    def count():
        return len(os.listdir("/proc/self/fd")), threading.active_count()
    before = count()
    keep = []
    for _ in range(30):
        a, b = socket.socketpair()
        limit = within.Limit(300.)
        with limit:
            limit.on(a)
            limit.on(b)         # (a redirect's)
        a.close()
        b.close()
        keep.append(limit)
    time.sleep(.3)
    after = count()
    check("30 sends: no connection and no timer more than before",
          after[0] <= before[0] and after[1] <= before[1], (before, after))


def test_unpacked():
    print("Packed and slow answers")
    text = json.dumps({"x": "y" * 30000}).encode()

    class Raw:
        def __init__(self, kind, data):
            self.headers, self.data = {"Content-Encoding": kind}, data

        def read1(self, n):
            piece, self.data = self.data[:n], self.data[n:]
            return piece
    gz = zlib.compressobj(9, zlib.DEFLATED, 31)
    for kind, data in (("x-gzip", gz.compress(text) + gz.flush()),
                       ("deflate", zlib.compress(text, 9))):
        got = b"".join(answers._unpacked(Raw(kind, data)))
        check(f"{kind}: all of it, unpacked", got == text, len(got))

    class Slow:
        headers = {}

        def read1(self, n):
            time.sleep(.02)
            return b"x"

    class Never:                # (no thread for a timer)
        late = False

        def __init__(self, *_a):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            pass

        def on(self, _sock):
            pass
    ended = []

    def read():
        with mock.patch.object(answers, "WITHIN", .3), \
                mock.patch.object(within, "Limit", Never):
            ended.append(answers._start(None, Slow(), 200, True))
    t = time.monotonic()
    read()
    check("out of threads for a timer: a slow answer ends all the same",
          time.monotonic() - t < 2 and ended and ended[0][1],
          (time.monotonic() - t, ended))

    class Broken(Slow):
        def read1(self, n):
            raise ConnectionResetError()
    try:
        got = answers._start(None, Broken(), 200, False)
    except OSError as e:
        got = repr(e)
    check("413 and hung up: its number counts", got == (b"", True), got)
    before = getattr(answers._here, "on", False)
    with answers.limited(True):
        pass
    check("the next request of this thread has its own limit again",
          getattr(answers._here, "on", False) is before
          and not answers.stays(302, "http://a/", "http://b/", {}))
    check("a time that is over is no wait below 0", waits(
        "Wed, 21 Oct 2015 07:28:00 GMT") == ["Retry-After: 0"],
        waits("Wed, 21 Oct 2015 07:28:00 GMT"))


def waits(said):
    with heard() as out:
        answers.say_wait(503, said)
    return out


def test_part():
    print("Half a picture")

    class Resp:
        def read(self, n):
            return b"half"
        read1 = read
    limit = within.Limit(None)
    limit.late = True
    for way in ("read", "read1"):
        try:
            got = getattr(within._Answer(Resp(), limit), way)(10)
        except within.TooLong:
            got = "too long"
        check(f"{way}: cut off by its time, never taken for the whole",
              got == "too long", got)


def test_matrix():
    print("Matrix")
    at = "psvc://h/matrix?at=https://h&key=k&to=!r:h&prio=default"
    servicesend._rooms.clear()

    def no_picture(n, url):
        if "/join/" in url:
            return 200, {"room_id": "!r:h"}
        if "/upload" in url:
            return 200, {"content_uri": "mxc://h/1"}
        return (200, {"event_id": "$1"}) if n == 3 else (
            500, {"errcode": "M_UNKNOWN"})
    with picture() as pic, Asked(no_picture) as asked:
        ok = send(at, picture=pic)
    check("the text is there and its picture fails: sent, not all of it "
          "again", ok and len(asked.out) == 4, (ok, asked.out))
    with Asked(lambda n, u: (200, {"room_id": "!r:h", "event_id": "$1"})):
        send(at)
    with Asked(lambda n, u: (403, {"errcode": "M_FORBIDDEN"})) as asked:
        send(at)
        send(at)
    check("taken out of the room: the next attempt joins it again",
          ["/join/" in x["url"] for x in asked.out] == [False, True],
          [x["url"] for x in asked.out])


def test_camera_login():
    print("A key for one server isn't given to another")
    import urllib.request
    req = urllib.request.Request("http://a/x", headers={
        "Authorization": "SECRET", "Cookie": "SECRET", "X-Api-Key": "SECRET"})
    for to, goes in (("http://b/y", False), ("http://a/y", True)):
        new = within._Careful().redirect_request(req, None, 302, "", {}, to)
        check(f"to {to}: {'yes' if goes else 'no'}",
              str(new.headers).count("SECRET") == (3 if goes else 0),
              new.headers)


if __name__ == "__main__":
    logging.getLogger().addHandler(logging.NullHandler())
    for t in (test_telegram, test_pushover, test_gotify, test_services,
              test_addresses, test_threads, test_limits, test_nothing_left,
              test_unpacked, test_part, test_matrix, test_camera_login):
        r = t()
        if asyncio.iscoroutine(r):
            asyncio.run(r)
    print(f"{passed} passed, {failed} failed")
    sys.stdout.flush()
    os._exit(1 if failed else 0)
