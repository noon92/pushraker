#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""web.py and answers.py: what a user relies on and no other test asks for
(each was found by breaking it on purpose).

  python3 tests/test_unnoticed_web.py"""

import base64
import contextlib
import os
import re
import socket
import ssl
import sys
import tempfile
import threading
import time
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
for k in list(os.environ):
    if k.lower().endswith("_proxy") or k.endswith("_CA_BUNDLE"):
        del os.environ[k]
from pushraker import answers, arrived, sending, web, within  # noqa: E402

OK = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok"
passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    passed, failed = passed + bool(ok), failed + (not ok)
    print(("  ok    " if ok else "  FAIL  ") + name
          + ("" if ok else f": {detail!r}"))


def whole(f):
    head = b""
    while not head.endswith(b"\r\n\r\n"):
        line = f.readline()
        if not line:
            raise OSError
        head += line
    m = re.search(rb"(?i)content-length: (\d+)", head)
    return head, f.read(int(m.group(1))) if m else b""


@contextlib.contextmanager
def server(serve):
    """serve(connection, its file, what came so far) for each; its address,
    and what came."""
    s = socket.create_server(("127.0.0.1", 0), backlog=20)
    seen = []

    def one(c):
        with contextlib.suppress(OSError), c:
            serve(c, c.makefile("rb"), seen)

    def run():
        with contextlib.suppress(OSError):
            while True:
                threading.Thread(target=one, args=(s.accept()[0],),
                                 daemon=True).start()
    threading.Thread(target=run, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{s.getsockname()[1]}", seen
    finally:
        s.close()


def says(*replies):
    """The answers in turn; the last one for all that come after."""
    left = list(replies)

    def serve(c, f, seen):
        seen.append(whole(f))
        c.sendall(left.pop(0) if len(left) > 1 else left[0])
    return serve


def moved(code, to):
    return (f"HTTP/1.1 {code} x\r\nLocation: {to}\r\nContent-Length: 0"
            "\r\n\r\n").encode()


def test_redirects():
    print("Sent on")
    with server(says(moved(308, "/hook/"), OK)) as (at, seen):
        try:
            text = web.post(at + "/hook", data=b"message").text
        except web.RequestException as e:
            text = repr(e)
        check("to an address without a server in it (Flask's /hook/): there",
              text == "ok" and seen[-1][0].startswith(b"POST /hook/ ")
              and seen[-1][1] == b"message", (text, seen))
    with server(says(moved(303, "/thanks"), OK)) as (at, seen):
        web.post(at + "/form", json={"a": 1})
        head, body = seen[-1]
        check("303: read with a GET, which carries nothing",
              head.startswith(b"GET /thanks ") and not body
              and b"ontent-" not in head, seen[-1])
    for a, b, stays in (("http://a:8080/x", "https://a/x", False),
                        ("http://a/x", "https://a/x", True)):
        asked = []

        def once(method, at, said, *_a):
            asked.append(dict(said))
            return web.Response(307 if len(asked) == 1 else 200, {
                "Location": b} if len(asked) == 1 else {}, b"")
        with mock.patch.object(web, "_once", once):
            web.post(a, data=b"x", auth=("u", "p"))
        check(f"{a} to {b}: the login {'stays' if stays else 'goes'}",
              ("Authorization" in asked[1]) is stays, asked)


def test_headers():
    print("Headers")
    with server(says(OK)) as (at, seen):
        web.post(at, json={"a": 1}, headers={
            "user-agent": "mine", "content-type": "application/vnd.x+json"})
        head = seen[-1][0].lower()
        check("one of the user's own takes the place of ours, in any letters",
              head.count(b"user-agent:") == head.count(b"content-type:") == 1
              and b"user-agent: mine\r\n" in head
              and b"content-type: application/vnd.x+json\r\n" in head, head)
        web.post(at.replace("//", "//us%C3%A9r:p%40ss@"))
        got = re.search(rb"Authorization: Basic (\S+)", seen[-1][0])
        check("a login in an address: unquoted, as UTF-8", got and
              base64.b64decode(got[1]).decode() == "us\u00e9r:p@ss", seen[-1])


def test_early():
    print("A server that answers while it is still being sent to")
    size = 3 << 20

    def at_once(c, f, seen):
        n = int(re.search(rb"(?i)content-length: (\d+)", b"".join(
            iter(f.readline, b"\r\n")))[1])
        c.sendall(OK)
        time.sleep(.2)
        seen.append(len(f.read(n)))
    with tempfile.TemporaryFile() as pic, server(at_once) as (at, seen):
        pic.write(bytes(size))
        pic.seek(0)
        r = web.post(at, data=pic, timeout=(5, 5))
        for _ in range(100):
            if seen:
                break
            time.sleep(.05)
        check("with 200: the picture is sent to its end all the same",
              r.text == "ok" and seen == [size], seen)

    def stops(c, f, seen):
        # (no, and nothing more is read; the connection stays open)
        f.readline()
        c.sendall(b"HTTP/1.1 413 Large\r\nContent-Length: 2\r\n\r\nno")
        time.sleep(4)
    # What is said while the last piece is stuck: looked at once more
    looks = []
    real = web._Line.refused

    def only_when_stuck(line):
        looks.append(1)
        return False if stuck[0] is False else real(line)
    stuck = [False]
    sendall = socket.socket.sendall

    class Slow(socket.socket):
        def sendall(self, data, *a):
            try:
                return sendall(self, data, *a)
            except (socket.timeout, TimeoutError):
                stuck[0] = True
                raise
    with tempfile.TemporaryFile() as pic, server(stops) as (at, seen), \
            mock.patch.object(web._Line, "refused", only_when_stuck), \
            mock.patch.object(within.socket, "socket", Slow):
        pic.write(bytes(30 << 20))
        pic.seek(0)
        try:
            said = web.post(at, data=pic, timeout=(.5, 2)).status_code
        except web.RequestException as e:
            said = repr(e)
        check("with 413, and takes no more: 413 is what is said",
              said == 413, said)


def test_certain():
    print("Whether it may be there")

    def shut(c, f, seen):
        seen.append(whole(f))
    told = []
    with server(shut) as (at, _), mock.patch.object(
            arrived, "no_answer", lambda: told.append(1)):
        for harmless in (True, False):
            with contextlib.suppress(web.RequestException):
                web.request("POST", at, data=b"x", harmless=harmless)
            check("no answer to what " + (
                "does no harm twice: not counted" if harmless else
                "can be there twice: counted"), told == [1] * (not harmless),
                told)


def test_lists():
    print("Who may sign a certificate")
    made = web._made(True, "")
    check("no TLS older than 1.2",
          made.minimum_version >= ssl.TLSVersion.TLSv1_2)
    empty = mock.MagicMock()
    empty.cert_store_stats.return_value = {"x509": 0}
    with tempfile.NamedTemporaryFile() as pem, mock.patch.object(
            web, "LISTS", ("/nowhere", pem.name, __file__)), \
            mock.patch.object(web.ssl, "SSLContext", return_value=empty):
        web._made(True, "")
        loaded = [c[0][0] for c in empty.load_verify_locations.call_args_list]
        check("this Python looks elsewhere for this computer's list: the "
              "first there is", loaded == [pem.name], loaded)
    for six, family in ((True, socket.AF_UNSPEC), (False, socket.AF_INET)):
        with mock.patch.object(web, "_ipv6", lambda six=six: six), \
                mock.patch.object(within, "connection") as dial:
            web._dial("a", 1, 1.)
        check(f"IPv6 here: {six}: names are looked up so",
              dial.call_args[0][-1] == family, dial.call_args)


def test_answers():
    print("Answers")
    with server(says(
            b"HTTP/1.1 400 No\r\nContent-Type: application/json; "
            b"charset=iso-8859-1\r\n\r\n{\"description\": \"caf\xe9\"}"
            )) as (at, _):
        r = web.post(at)
        try:
            said = r.json()
        except ValueError as e:
            said = repr(e)
        check("JSON in another alphabet's bytes is read",
              said == {"description": "caf\u00e9"}, said)
    page = web.Response(204, {"Content-Type": "text/html"}, b"<html></html>")
    check("204 is a good answer, whatever is with it",
          answers.refused(page, lambda x: True) == "")
    for code in (429, 500, 502, 503, 504):
        with mock.patch.object(answers.log, "debug") as said:
            answers.say_wait(code, "7")
        check(f"{code}: its Retry-After counts", answers.wait_of(
            [c[0][0] % c[0][1:] for c in said.call_args_list]) == 7.)
    check("an answer's text never holds a sending thread for minutes",
          answers.WITHIN <= 60)


def test_cut_off():
    print("Cut off by its time")
    with within.whole(30.):
        web_limit = within._here.limit
        web_limit.late = True
        got = web._named(ConnectionResetError())
    check("whatever it looks like, it timed out", isinstance(
        got, web.Timeout) and sending.why(got) == "timed out", got)


if __name__ == "__main__":
    for t in (test_redirects, test_headers, test_early, test_certain,
              test_lists, test_answers, test_cut_off):
        t()
    print(f"{passed} passed, {failed} failed")
    sys.exit(1 if failed else 0)
