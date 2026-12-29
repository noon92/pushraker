#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""web.py, over real connections on this computer: certificates, proxies,
servers that hang up early, packed and endless answers, stopping.

  python3 tests/test_web.py"""

import gzip
import os
import re
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "src"))
for k in list(os.environ):
    if k.lower().endswith("_proxy") or k.endswith("_CA_BUNDLE"):
        del os.environ[k]
from pushraker import answers, web, within  # noqa: E402

TMP = tempfile.mkdtemp(prefix="web_")
OK = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok"
passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    passed, failed = passed + bool(ok), failed + (not ok)
    print(("  ok    " if ok else "  FAIL  ") + name
          + ("" if ok else f": {detail!r}"))


def fails(kind, **kw):
    """What a request ends in, and how long that took."""
    t = time.monotonic()
    try:
        r = web.request("POST", **kw)
    except web.RequestException as e:
        return type(e) is kind, repr(e), time.monotonic() - t
    return False, r.status_code, time.monotonic() - t


def whole(f):
    head = b""
    while not head.endswith(b"\r\n\r\n"):
        line = f.readline()
        if not line:
            return head, b""
        head += line
    m = re.search(rb"(?i)content-length: (\d+)", head)
    return head, f.read(int(m.group(1))) if m else b""


def server(serve, family=socket.AF_INET, tls=None):
    """serve(connection, its file) for each one; its port, what came."""
    s = socket.socket(family)
    s.bind(("::1" if family == socket.AF_INET6 else "127.0.0.1", 0))
    s.listen(20)
    seen = []

    def one(c):
        try:
            if tls:
                c = tls.wrap_socket(c, server_side=True)
            serve(c, c.makefile("rb"), seen)
        except OSError:
            pass
        c.close()

    def run():
        while True:
            c, _ = s.accept()
            threading.Thread(target=one, args=(c,), daemon=True).start()
    threading.Thread(target=run, daemon=True).start()
    return s.getsockname()[1], seen


def plain(answer):
    def serve(c, f, seen):
        seen.append(whole(f))
        c.sendall(answer)
    return serve


def certificate(name, alt):
    key, cert = (os.path.join(TMP, name + x) for x in (".key", ".pem"))
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                    "-days", "2", "-subj", "/CN=" + name, "-addext",
                    "subjectAltName=" + alt, "-keyout", key, "-out", cert],
                   check=True, stderr=subprocess.DEVNULL)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert, key)
    return cert, ctx


def test_certificates():
    print("Certificates")
    cert, ctx = certificate("own", "DNS:localhost,IP:127.0.0.1")
    port, _ = server(plain(OK), tls=ctx)
    at = f"https://localhost:{port}/"
    ok, said, _ = fails(web.SSLError, url=at)
    check("one that nobody signed is refused", ok and "CERT" in said, said)
    check("...not looked at with verify=False",
          web.post(at, verify=False).text == "ok")
    with mock.patch.dict(os.environ, REQUESTS_CA_BUNDLE=cert):
        check("...right with a list of one's own", web.post(at).text == "ok")
        check("...by its IP address too",
              web.post(f"https://127.0.0.1:{port}/").text == "ok")
        _, other = certificate("other", "DNS:elsewhere.example")
    with mock.patch.dict(os.environ, REQUESTS_CA_BUNDLE=os.path.join(
            TMP, "other.pem")):
        port, _ = server(plain(OK), tls=other)
        ok, said, _ = fails(web.SSLError, url=f"https://localhost:{port}/")
        check("another server's certificate is refused", ok, said)
    old = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    old.load_cert_chain(cert, cert[:-4] + ".key")
    old.minimum_version = ssl.TLSVersion.TLSv1
    old.maximum_version = ssl.TLSVersion.TLSv1_1
    port, _ = server(plain(OK), tls=old)
    ok, said, _ = fails(web.SSLError, url=f"https://localhost:{port}/",
                        verify=False)
    check("TLS 1.1 is refused", ok, said)
    where = web.certificates()
    check("certifi's list is found without loading certifi",
          where and os.path.isfile(where) and "certifi" not in sys.modules,
          where)
    with mock.patch.object(web.importlib.util, "find_spec", lambda _n: None), \
            mock.patch.dict(sys.modules, certifi=None):
        check("without certifi: this computer's own list",
              web.certificates() is None and web._context(True).verify_mode
              == ssl.CERT_REQUIRED)


def test_proxies():
    print("A proxy from the environment")
    cert, ctx = certificate("far", "DNS:far.example")
    end, ended = server(plain(OK), tls=ctx)

    def proxy(c, f, seen):
        head, body = whole(f)
        seen.append((head, body))
        if not head.startswith(b"CONNECT"):
            c.sendall(OK)
            return
        if b"Proxy-Authorization: Basic bWU6cCB3" not in head:
            c.sendall(b"HTTP/1.1 407 No\r\nContent-Length: 0\r\n\r\n")
            return
        c.sendall(b"HTTP/1.1 200 Go\r\nX: y\r\n\r\n")
        up = socket.create_connection(("127.0.0.1", end))

        def pump(a, b):
            try:
                while True:
                    data = a.recv(65536)
                    if not data:
                        break
                    b.sendall(data)
                b.shutdown(socket.SHUT_WR)
            except OSError:
                pass
        t = threading.Thread(target=pump, args=(up, c), daemon=True)
        t.start()
        pump(c, up)
        t.join(5)
    port, seen = server(proxy)
    good = f"http://me:p%20w@127.0.0.1:{port}"
    with mock.patch.dict(os.environ, http_proxy=good, https_proxy=good,
                         no_proxy="near.example,127.0.0.0/8",
                         REQUESTS_CA_BUNDLE=cert):
        r = web.post("http://far.example:81/x?a=1", data=b"abc")
        head, body = seen[-1]
        check("http: the proxy is asked for the whole address",
              r.text == "ok" and body == b"abc" and head.startswith(
                  b"POST http://far.example:81/x?a=1 HTTP/1.1\r\n")
              and b"Host: far.example:81\r\n" in head
              and b"Proxy-Authorization: Basic bWU6cCB3" in head, head)
        r = web.post("https://far.example/y", data=b"abc",
                     headers={"Authorization": "Bearer t"})
        check("https: a tunnel, and the certificate is the server's",
              r.text == "ok" and seen[-1][0].startswith(
                  b"CONNECT far.example:443 HTTP/1.1\r\n")
              and ended[-1][0].startswith(b"POST /y HTTP/1.1\r\n"), seen[-1])
        check("...the login for the server isn't told to the proxy, nor the "
              "proxy's to the server", b"Bearer" not in seen[-1][0]
              and b"Proxy-" not in ended[-1][0], (seen[-1], ended[-1]))
        n = len(seen)
        direct, _ = server(plain(OK))
        web.post(f"http://127.0.0.1:{direct}/")
        check("no_proxy: a range of addresses goes direct", len(seen) == n)
        check("...and a name", web._proxy(web._at("http://a.near.example/"))
              is None)
    with mock.patch.dict(os.environ, all_proxy=f"127.0.0.1:{port}"):
        ok, said, _ = fails(web.ConnectionError, url="https://far.example/")
        check("one that wants a login: not sent", ok, said)
    with mock.patch.dict(os.environ, all_proxy="socks5://127.0.0.1:1"):
        ok, said, _ = fails(web.InvalidURL, url="http://far.example/")
        check("SOCKS isn't one it can use (as before)", ok, said)


def test_hung_up():
    print("A server that answers before it has everything")

    def serve(c, f, seen):
        f.readline()
        c.sendall(b"HTTP/1.1 413 Large\r\nContent-Length: 2\r\n\r\nno")
        c.shutdown(socket.SHUT_WR)
        time.sleep(.3)
    path = os.path.join(TMP, "big")
    with open(path, "wb") as f:
        f.truncate(30 << 20)
    port, _ = server(serve)
    got = []
    for _ in range(5):
        with open(path, "rb") as f:
            try:
                got.append(web.post(f"http://127.0.0.1:{port}/",
                                    data=f).status_code)
            except web.RequestException as e:
                got.append(repr(e))
    check("413 is what is said", 413 in got and set(got) <= {
        413, "ConnectionError('could not connect: ConnectionResetError')"},
          got)


def test_answers():
    print("Answers")
    bomb = gzip.compress(bytes(200 << 20))
    port, _ = server(plain(
        b"HTTP/1.1 200 OK\r\nContent-Encoding: gzip\r\n\r\n" + bomb))
    with answers.limited():
        r = web.post(f"http://127.0.0.1:{port}/")
    check("200 MB in 200 kB: 64 kB of it", len(r.content) == answers.LIMIT,
          len(r.content))
    port, _ = server(plain(OK[:-1]))
    r = web.post(f"http://127.0.0.1:{port}/")
    check("one that stops partway is known to", r.pushraker_part)

    def drip(c, f, seen):
        whole(f)
        c.sendall(b"HTTP/1.1 500 No\r\n")
        while True:
            c.sendall(b"X: y\r\n")
            time.sleep(.05)
    port, _ = server(drip)
    with mock.patch.object(answers, "WITHIN", .5):
        ok, said, t = fails(web.Timeout, url=f"http://127.0.0.1:{port}/")
    check("headers without an end: over in time", ok and t < 2, (said, t))

    def silent(c, f, seen):
        time.sleep(9)
    port, _ = server(silent)
    ok, said, t = fails(web.Timeout, url=f"http://127.0.0.1:{port}/",
                        timeout=(5, .4))
    check("one that says nothing", ok and t < 2, (said, t))
    try:
        for what, scheme in (("an answer", "http"), ("TLS", "https")):
            within.on_again()
            threading.Timer(.3, within.soon, (.2,)).start()
            ok, said, t = fails(web.Timeout, timeout=(8, 8),
                                url=f"{scheme}://127.0.0.1:{port}/")
            check(f"stopping while {what} is waited for: over at once",
                  t < 2 and not isinstance(said, int), (said, t))
    finally:
        within.on_again()


def test_addresses():
    print("Names with several addresses, and exceptions")
    port, seen = server(plain(OK))
    names = [(socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("::1", port, 0, 0)),
             (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]
    with mock.patch.object(within.socket, "getaddrinfo",
                           lambda *_a: names):
        check("IPv6 doesn't answer: the other one is tried", web.post(
            f"http://both.example:{port}/").text == "ok")
    if web._ipv6():
        six, seen = server(plain(OK), socket.AF_INET6)
        check("an IPv6 address", web.post(f"http://[::1]:{six}/").text == "ok"
              and f"Host: [::1]:{six}\r\n".encode() in seen[-1][0], seen)
    for url in ("http://nosuch.invalid/SECRET", "http://127.0.0.1:1/SECRET",
                "http://a:SECRET/", "https://127.0.0.1:%d/SECRET" % port):
        _, said, _ = fails(web.ConnectionError, url=url)
        check(f"no address in {said}", "SECRET" not in str(said), said)


if __name__ == "__main__":
    for t in (test_certificates, test_proxies, test_hung_up, test_answers,
              test_addresses):
        t()
    print(f"{passed} passed, {failed} failed")
    sys.exit(1 if failed else 0)
