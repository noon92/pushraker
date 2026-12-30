#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""web.py, over real connections on this computer: certificates, proxies,
servers that hang up early, packed and endless answers, stopping.

  python3 tests/test_web.py"""

import contextlib
import gzip
import logging
import os
import random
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
    if where or web.importlib.util.find_spec("certifi"):
        check("certifi's list is found without loading certifi",
              where and os.path.isfile(where)
              and "certifi" not in sys.modules, where)
    with no_certifi(), own_list(cert):
        port, _ = server(plain(OK), tls=ctx)
        check("without certifi: this computer's own list",
              web.certificates() is None and web.post(
                  f"https://localhost:{port}/").text == "ok")


@contextlib.contextmanager
def no_certifi():
    with mock.patch.object(web.importlib.util, "find_spec",
                           lambda _n: None), \
            mock.patch.dict(sys.modules, certifi=None):
        yield


@contextlib.contextmanager
def own_list(cert):
    """This computer's list of certificates is this one."""
    web._kept.clear()
    with mock.patch.dict(os.environ, SSL_CERT_FILE=cert,
                         SSL_CERT_DIR=os.path.join(TMP, "none")):
        yield
    web._kept.clear()
    web._knew.clear()


def test_two_lists():
    print("Certifi's list is old, or this computer's is")
    cert, ctx = certificate("new", "DNS:localhost")
    other, far = certificate("second", "DNS:elsewhere.example")
    port, seen = server(plain(OK), tls=ctx)
    at = f"https://localhost:{port}/"
    damaged = os.path.join(TMP, "damaged.pem")
    with open(damaged, "wb") as f:
        f.write(bytes(4096))
    dials = []

    def dial(*a, real=web._dial):
        dials.append(a[0])
        return real(*a)
    with mock.patch.object(web, "_dial", dial):
        with own_list(cert), mock.patch.object(web, "certificates",
                                               lambda: other):
            check("certifi doesn't know it, this computer does: sent",
                  web.post(at, data=b"x").text == "ok" and len(dials) == 2,
                  dials)
            check("...once", [x[1] for x in seen] == [b"x"], seen)
            dials.clear()
            check("...the next time at once", web.post(at).text == "ok"
                  and len(dials) == 1, dials)
        with own_list(other), mock.patch.object(web, "certificates",
                                                lambda: cert):
            dials.clear()
            check("this computer doesn't, certifi does", web.post(
                at).text == "ok" and len(dials) == 1, dials)
        with own_list(cert), mock.patch.object(web, "certificates",
                                               lambda: damaged):
            check("certifi's file is damaged: this computer's",
                  web.post(at).text == "ok")
        with own_list(other), mock.patch.object(web, "certificates",
                                                lambda: other):
            ok, said, _ = fails(web.SSLError, url=at)
            check("neither: refused", ok, said)
            port, _ = server(plain(OK), tls=far)
            dials.clear()
            ok, said, _ = fails(web.SSLError, url=f"https://localhost:{port}/")
            check("another server's certificate: refused at once", ok
                  and len(dials) == 1, (said, dials))
        with own_list(cert), mock.patch.dict(os.environ,
                                             REQUESTS_CA_BUNDLE=other):
            ok, said, _ = fails(web.SSLError, url=at)
            check("the list somebody chose is the only one", ok, said)
        with own_list(cert), mock.patch.dict(os.environ,
                                             REQUESTS_CA_BUNDLE=damaged):
            ok, said, _ = fails(web.SSLError, url=at)
            check("...also when it can't be read", ok, said)


def test_kept():
    print("The list is kept for a while, and let go")
    cert, ctx = certificate("kept", "DNS:localhost")
    port, _ = server(plain(OK), tls=ctx)
    made, real = [], web._made

    def make(*a):
        made.append(a)
        return real(*a)
    with own_list(cert), no_certifi(), mock.patch.object(web, "_made", make), \
            mock.patch.object(web, "KEEP", .5):
        before = threading.enumerate()
        web._timer = None       # (the earlier tests')
        ts = [threading.Thread(target=web.post, args=(
            f"https://localhost:{port}/",)) for _ in range(8)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        check("eight at once: made once", len(made) == 1 and web._kept, made)
        time.sleep(1.2)
        check("...let go when nothing is sent, and no thread is left",
              not web._kept and web._timer is None and not [
                  t for t in threading.enumerate() if t not in before
                  and t.name == "pushraker-certificates"])
        with mock.patch.object(threading.Timer, "start", side_effect=[
                RuntimeError("can't start new thread")] * 9):
            check("out of threads: sent, nothing kept", web.post(
                f"https://localhost:{port}/").text == "ok" and not web._kept)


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


def test_https_proxy():
    said = []
    h = logging.Handler()
    h.emit = lambda r: said.append(r.getMessage())
    web.log.addHandler(h)
    with mock.patch.dict(os.environ,
                         https_proxy="https://me:SECRET@127.0.0.1:1"):
        ok, _, _ = fails(web.ConnectionError, url="https://far.example/")
    web.log.removeHandler(h)
    check("a proxy with https: why it isn't sent is said, without its login",
          ok and len(said) == 1 and "http:// is needed" in said[0]
          and "SECRET" not in said[0], said)


def test_redirects():
    print("Sent on to another address")
    end, seen = server(plain(OK))

    def to(where, code=307):
        port, _ = server(plain(f"HTTP/1.1 {code} x\r\nLocation: {where}\r\n"
                               "Content-Length: 0\r\n\r\n".encode()))
        return f"http://127.0.0.1:{port}/"
    keys = {"Authorization": "Bearer SECRET", "X-Api-Key": "SECRET",
            "Content-Type": "text/x"}
    r = web.post(to(f"http://localhost:{end}/x"), data=b"b", headers=keys)
    check("another server is told no login and no key", r.text == "ok"
          and b"SECRET" not in seen[-1][0] and seen[-1][1] == b"b"
          and b"Content-Type: text/x" in seen[-1][0], seen[-1])
    web.post(to(f"http://127.0.0.1:{end}/x"), data=b"b", headers=keys)
    check("the same name, another port: no login and no key",
          b"SECRET" not in seen[-1][0], seen[-1])
    at = web._at
    for a, b, stays in (
            ("http://a/x", "https://a/y", True),
            ("http://a:80/x", "https://a:443/y", True),
            ("http://a:8080/x", "https://a/y", False),
            ("http://a:8080/x", "https://a:8080/y", False),
            ("https://a/x", "http://a/y", False),
            ("https://a/x", "https://a/y", True),
            ("https://a/x", "https://b/y", False)):
        check(f"{a} to {b}: the login {'stays' if stays else 'goes'}",
              web._login_stays(at(a), at(b)) is stays)


def test_hung_up():
    print("A server that says no before it has everything, and hangs up")
    _, ctx = certificate("early", "DNS:localhost")

    def serve(c, f, seen):
        # (part of it is never read: hanging up is a reset then. Its answer has
        # to leave it first: held back for the greeting to be confirmed, it
        # is thrown away there, and no client ever gets it)
        c.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        f.readline()
        c.sendall(b"HTTP/1.1 413 Large\r\nContent-Length: 2\r\n\r\nno")
    path = os.path.join(TMP, "big")
    for tls in (None, ctx):
        port, _ = server(serve, tls=tls)
        got = {}
        for size in (100, 20000, 70000, 300000, 3 << 20, 30 << 20):
            with open(path, "wb") as f:
                f.truncate(size)
            for form in (False, True) * 6:
                with open(path, "rb") as f:
                    kw = dict(files={"p": ("a.jpg", f)}) if form \
                        else dict(data=f)
                    try:
                        r = web.post(f"http{'s' * bool(tls)}://localhost:"
                                     f"{port}/", verify=False, **kw)
                        r = r.status_code
                    except web.RequestException as e:
                        r = repr(e)
                got[size, r] = got.get((size, r), 0) + 1
        check(f"{'https' if tls else 'http'}: 413 is what is said, every time",
              {r for _, r in got} == {413}, got)


def test_hostile():
    print("Servers that break off, lie and never end")
    whole_ = b"HTTP/1.1 200 OK\r\nContent-Length: 8\r\n\r\n{\"id\":1}"
    no = whole_.replace(b"200 OK", b"500 No")
    for name, text, want in (("200", whole_, 200), ("500", no, 500)):
        head = text.index(b"\r\n\r\n") + 4
        bad = []
        for at in range(len(text) + 1):
            for reset in (False, True):
                def cut(c, f, seen, n=at, rst=reset):
                    whole(f)
                    c.sendall(text[:n])
                    if rst:
                        time.sleep(.01)
                        c.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER,
                                     b"\1\0\0\0\0\0\0\0")
                port, _ = server(cut)
                try:
                    r = web.post(f"http://127.0.0.1:{port}/", data=b"x",
                                 timeout=(3, 3))
                    got = r.status_code
                    part = r.pushraker_part
                except web.RequestException as e:
                    got, part = type(e).__name__, None
                if at >= head and (got != want or part is not (
                        at < len(text))) or at < 12 and got == want:
                    bad.append((at, reset, got, part))
        check(f"{name}, cut off or reset after each byte", not bad, bad)

    def forever(first, more, wait=0.):
        def serve(c, f, seen):
            whole(f)
            c.sendall(first)
            while True:
                c.sendall(more)
                time.sleep(wait)
        return serve
    ok = b"HTTP/1.1 200 OK\r\n"
    chunks = ok + b"Transfer-Encoding: chunked\r\n\r\n"
    for name, serve in (
            ("a million small headers", forever(ok, b"a: b\r\n" * 999)),
            ("one header without an end", forever(ok + b"a: ", b"x" * 9999)),
            ("a first line without an end", forever(b"HTTP/1.1 ", b"2" * 999)),
            ("100 Continue again and again", forever(
                b"", b"HTTP/1.1 100 Continue\r\n\r\n")),
            ("chunks of a byte", forever(chunks, b"1\r\nx\r\n" * 99)),
            ("a chunk's size without an end", forever(chunks, b"0" * 999)),
            ("a trailer without an end", forever(chunks + b"0\r\n",
                                                 b"a: b\r\n" * 99)),
            ("a body without an end", forever(ok + b"\r\n", bytes(9999))),
            ("slow bytes", forever(ok + b"\r\n", b"x", .05)),
            ("slow headers", forever(ok, b"a: b\r\n", .05))):
        port, _ = server(serve)
        t = time.monotonic()
        with mock.patch.object(answers, "WITHIN", 1.), answers.limited():
            try:
                r = web.post(f"http://127.0.0.1:{port}/", timeout=(3, 3))
                got = r.status_code, len(r.content)
                fine = got[0] == 200 and got[1] <= answers.LIMIT
            except web.RequestException as e:
                got, fine = repr(e), True
        t = time.monotonic() - t
        check(f"{name}: over soon", fine and t < 3.5, (got, t))
    rnd, odd = random.Random(5), []
    seeds = [whole_, no, chunks + b"8\r\n{\"id\":1}\r\n0\r\n\r\n",
             ok + b"Content-Encoding: gzip\r\n\r\n" + gzip.compress(b"{}")]
    text = [b""]

    def damaged(c, f, seen):
        whole(f)
        c.sendall(text[0])
    port, _ = server(damaged)
    looks, web.LOOKS = web.LOOKS, 0      # (else half a second each)
    for _ in range(1500):
        x = bytearray(rnd.choice(seeds))
        for _ in range(rnd.randint(1, 5)):
            i = rnd.randrange(len(x))
            x[i:i + rnd.randint(0, 2)] = rnd.choice(
                (b"", b"\r\n", b"\0", b"-1", b"\xff", b":", b"99999999999",
                 bytes([rnd.randrange(256)])))
        text[0] = bytes(x)
        try:
            r = web.post(f"http://127.0.0.1:{port}/", timeout=(2, 2))
            answers.refused(r, lambda x: x.get("ok")), r.text
        except web.RequestException:
            pass
        except Exception as e:
            odd.append((repr(e), text[0]))
    web.LOOKS = looks
    check("1500 damaged answers: nothing but RequestException", not odd,
          odd[:3])


def test_encoded():
    print("A picture inside JSON, encoded as it is sent")
    import base64
    import json
    port, seen = server(plain(OK))
    path = os.path.join(TMP, "enc")
    bad = []
    for size in (0, 1, 2, 3, 12287, 12288, 12289, 50001):
        data = os.urandom(size)
        with open(path, "wb") as f:
            f.write(data)
        with open(path, "rb") as f, open(path, "rb") as g:
            what = {"a": [{"x": web.Base64(f)}, web.Base64(g)], "b": "\u2713"}
            web.post(f"http://127.0.0.1:{port}/", json=what)
        text = base64.b64encode(data).decode()
        if seen[-1][1] != json.dumps({"a": [{"x": text}, text],
                                      "b": "\u2713"}).encode():
            bad.append(size)
    check("the same as if it had been in memory", not bad, bad)


def test_injection():
    print("Line ends in what is sent")
    from pushraker import ntfy, pushsend, sending, webhooksend  # noqa: F401
    port, seen = server(plain(b"HTTP/1.1 200 OK\r\nContent-Length: 10\r\n"
                              b"\r\n{\"id\":\"1\"}"))
    evil = "a\r\nX-Evil: 1\r\n\r\nGET /evil HTTP/1.1\r\n\ud800"
    pic = os.path.join(TMP, 'p"\r\nX-Evil: 1.jpg')
    with open(pic, "wb") as f:
        f.write(b"\xff\xd8\xff\xd9")
    ap = sending.Services()
    from urllib.parse import quote
    q = quote(evil.replace("\ud800", ""), safe="")
    for url in (f"pntfy://127.0.0.1:{port}/t{q}?secure=no&token=k",
                f"pntfy://127.0.0.1:{port}/t?secure=no&priority={q}",
                f"gotify://127.0.0.1:{port}/tokentoken",
                f"json://127.0.0.1:{port}/x{q}"):
        ap.add(url)
    ap.notify(title=evil, body=evil)
    ap.notify(title=evil, body=evil, attach=pic)
    check("a title, a text, a topic and a file's name add no header and no "
          "request", len(seen) == 8 and not [
              h for h, _ in seen if b"\nx-evil" in h.lower()
              or b"\nget /evil" in h.lower()], [h for h, _ in seen])
    with open(pic, "rb") as f:
        web.post(f"http://127.0.0.1:{port}/", data={evil: evil},
                 files={evil: (evil, f, "image/jpeg")})
    lines = seen[-1][1].split(b"\r\n")
    check("...nor a part's in a form", len([
        x for x in lines if x.startswith(b"Content-Disposition")]) == 2
        and not lines[2].startswith(b"X-Evil"), lines[:9])
    for name, value in (("X", "a\r\nb: c"), ("X\r\nY", "a"), ("X", "a\0"),
                        ("X", "\u2713"), ("", "a")):
        n = len(seen)
        ok, said, _ = fails(web.InvalidHeader, headers={name: value},
                            url=f"http://127.0.0.1:{port}/")
        check(f"a header {name!r}: {value!r} is refused, nothing sent",
              ok and len(seen) == n, said)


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
    path = os.path.join(TMP, "stuck")
    with open(path, "wb") as f:
        f.truncate(30 << 20)
    try:
        for tls in (None, certificate("stuck", "DNS:localhost")[1]):
            within.on_again()
            at, _ = server(silent, tls=tls)
            threading.Timer(.5, within.soon, (.2,)).start()
            with open(path, "rb") as f:
                _, said, t = fails(web.Timeout, data=f, timeout=(8, 8),
                                   verify=False, url=f"http{'s' * bool(tls)}"
                                   f"://localhost:{at}/")
            check("stopping while a picture is stuck halfway: over at once",
                  t < 2 and not isinstance(said, int), (said, t))
    finally:
        within.on_again()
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


def test_own_authority():
    print("An authority of one's own, for a mail server or an MQTT broker")
    here = [os.path.join(TMP, "auth" + x) for x in
            (".key", ".pem", "srv.key", "srv.csr", "srv.pem", ".ext")]
    key, ca, skey, csr, cert, ext = here
    with open(ext, "w") as f:
        f.write("subjectAltName=DNS:localhost")
    # As most guides have it: nothing says what its key is for, which
    # Python 3.13's own check refuses
    for args in (("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-subj",
                  "/CN=Home", "-days", "9", "-keyout", key, "-out", ca),
                 ("req", "-newkey", "rsa:2048", "-nodes", "-subj",
                  "/CN=localhost", "-keyout", skey, "-out", csr),
                 ("x509", "-req", "-in", csr, "-CA", ca, "-CAkey", key,
                  "-CAcreateserial", "-days", "9", "-extfile", ext,
                  "-out", cert)):
        subprocess.run(["openssl", *args], check=True, capture_output=True)
    theirs = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    theirs.load_cert_chain(cert, skey)

    def shake(ours):
        a, b = socket.socketpair()
        t = threading.Thread(target=lambda: attempt(
            lambda: theirs.wrap_socket(b, server_side=True)))
        t.start()
        try:
            return attempt(lambda: ours.wrap_socket(
                a, server_hostname="localhost"))
        finally:
            a.close()
            t.join(5)
            b.close()

    def attempt(what):
        try:
            what().close()
            return "ok"
        except (OSError, ValueError) as e:
            return str(e)
    said = shake(web.context())
    check("not on this computer's list: refused", said != "ok", said)
    with own_list(ca):
        said = shake(web.context())
        check("on this computer's list: taken", said == "ok", said)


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
    for t in (test_certificates, test_two_lists, test_kept, test_proxies,
              test_https_proxy, test_redirects, test_hung_up, test_hostile,
              test_encoded, test_injection, test_answers, test_own_authority,
              test_addresses):
        t()
    print(f"{passed} passed, {failed} failed")
    sys.exit(1 if failed else 0)
