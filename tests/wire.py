# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What goes out over the network for each kind of destination, whole and
exact: stand-ins on this computer in the place of every web and mail
server, whatever its address is. Used by test_wire.py.

  with wire.Net() as net:
      net.answer = lambda request: (200, {"ok": True})
      ... anything that sends with requests or smtplib ...
      net.out             # every request and email, as plain data

A request keeps its real address (its Host header); only the connection
goes elsewhere, without TLS. An email's connection says whether it would
have been encrypted, and whether the server's certificate would have been
checked."""

import base64
import contextlib
import email
import email.policy
import hashlib
import json
import re
import smtplib
import socket
import threading
from email.header import decode_header, make_header
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock
from urllib.parse import parse_qsl, urlsplit

import urllib3.connection
import urllib3.connectionpool

# Not the sender's choice, or different each time
PLAIN_HEADERS = {"host", "content-length", "accept", "accept-encoding",
                 "connection"}
WHEN = re.compile(r"\w{3} \d\d \w{3} \d{4} · \d\d:\d\d"
                  r"|\d{4}-\d\d-\d\d \d\d:\d\d:\d\d")
# (a long text of one line again and again)
AGAIN = re.compile(r"(?s)((?:[^\r\n]{20,99}?(?:\r?\n|<br>|\\n))|&(?:amp;)?)"
                   r"\1{3,}")
STAMP = re.compile(r'\d{4}-\d\d-\d\dT[\d:]{8}\.000Z')


def brief(data):
    """Bytes that aren't text: what they are, not all of them."""
    return f"<{len(data)} bytes, {hashlib.sha256(data).hexdigest()[:12]}>"


def words(data):
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return brief(data)
    if "\0" in text:
        return brief(data)
    text = STAMP.sub("<time>", WHEN.sub("<when>", text))
    return AGAIN.sub(lambda m: "%s<and %d times more>" % (
        m.group(1), len(m.group(0)) // len(m.group(1)) - 1), text)


def short_base64(x):
    """A picture inside JSON, as brief() has it."""
    if isinstance(x, dict):
        return {k: brief(base64.b64decode(v)) if k == "base64"
                else short_base64(v) for k, v in x.items()}
    return [short_base64(v) for v in x] if isinstance(x, list) else x


def body_of(kind, raw):
    if not raw:
        return None
    if kind.startswith("multipart/"):
        m = email.message_from_bytes(
            b"Content-Type: " + kind.encode() + b"\r\n\r\n" + raw)
        out = []
        for p in m.get_payload():
            data = p.get_payload(decode=True)
            name = p.get_param("name", header="content-disposition")
            said = words(data)
            if name == "payload_json":
                said = json.loads(said)
            out.append([name, p.get_filename(),
                        p.get("Content-Type"), said])
        return {"parts": out}
    said = words(raw)
    if "json" in kind or said[:1] == "{":
        with contextlib.suppress(ValueError):
            return {"json": short_base64(json.loads(said))}
    if kind.startswith("application/x-www-form-urlencoded"):
        return {"form": sorted(parse_qsl(said, keep_blank_values=True))}
    return {"text": said}


def header(value):
    return " ".join(str(make_header(decode_header(value))).split())


def email_of(raw):
    """A message: its headers and its parts, as a mail program reads them."""
    m = email.message_from_bytes(raw)
    heads = {}
    for k, v in m.items():
        if k in ("Date", "Message-ID"):
            v = "<there>"
        elif k == "Content-Type":
            v = v.partition(";")[0]
        heads[k] = header(v)

    def part(p):
        if p.is_multipart():
            return [p.get_content_type(), [part(x) for x in p.get_payload()]]
        said = words(p.get_payload(decode=True)).replace("\r\n", "\n")
        about = {"type": p.get_content_type(),
                 "charset": p.get_content_charset(),
                 "disposition": p.get_content_disposition(),
                 "name": p.get_filename(), "id": p.get("Content-ID")}
        return [{k: v for k, v in about.items() if v}, said]
    return {"headers": heads, "body": part(m)}


class Net:
    """with Net() as net. net.answer(request) -> (status, JSON or bytes[,
    headers]); net.mail(kind, value) -> a mail server's refusal, or None."""

    def __init__(self):
        self.out = []
        self.answer = lambda request: (200, {})
        self.mail = lambda kind, value: None
        self.down = False
        self._stack = contextlib.ExitStack()

    def __enter__(self):
        from pushraker import mailsend
        ports = {s: self._web(s) for s in ("http", "https")}
        post = self._post()
        net = self

        def dial(port, timeout):
            if net.down:
                raise ConnectionRefusedError(111, "Connection refused")
            return socket.create_connection(("127.0.0.1", port), timeout)

        class Http(urllib3.connection.HTTPConnection):
            def _new_conn(self):
                try:
                    return dial(ports["http"], 10)
                except OSError as e:
                    raise urllib3.exceptions.NewConnectionError(
                        self, f"Failed to establish a new connection: {e}")

        class Https(urllib3.connection.HTTPSConnection):
            is_verified = True

            def connect(self):
                net.verify = self.cert_reqs
                try:
                    self.sock = dial(ports["https"], 10)
                except OSError as e:
                    raise urllib3.exceptions.NewConnectionError(
                        self, f"Failed to establish a new connection: {e}")

        def mail_socket(smtp, host, port, timeout):
            context = getattr(smtp, "context", None) \
                if isinstance(smtp, smtplib.SMTP_SSL) else None
            net.now = {"server": f"{host}:{port}", "security": "none"}
            if context is not None:
                net.now["security"] = "ssl" + net._checked(context)
            return dial(post, timeout)

        def starttls(smtp, *_a, context=None, **_k):
            smtp.ehlo_or_helo_if_needed()
            net.now["security"] = "starttls" + (
                net._checked(context) if context else ", unchecked")
            smtp.ehlo_resp = smtp.helo_resp = None
            smtp.esmtp_features = {}
            return 220, b"ready"
        pools = urllib3.connectionpool
        for what, name, new in (
                (pools.HTTPConnectionPool, "ConnectionCls", Http),
                (pools.HTTPSConnectionPool, "ConnectionCls", Https),
                (mailsend, "_dial", mail_socket),
                (smtplib.SMTP_SSL, "_get_socket", mail_socket),
                (smtplib.SMTP, "starttls", starttls)):
            self._stack.enter_context(mock.patch.object(what, name, new))
        return self

    def __exit__(self, *a):
        return self._stack.__exit__(*a)

    @staticmethod
    def _checked(context):
        return "" if context.check_hostname and context.verify_mode \
            else ", unchecked"

    def _web(self, scheme):
        net = self

        class H(BaseHTTPRequestHandler):
            def _any(self):
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(n) if n else b""
                u = urlsplit(self.path)
                heads = {k.lower(): v for k, v in self.headers.items()}
                kind = heads.get("content-type") or ""
                if kind.startswith("multipart/"):
                    heads["content-type"] = "multipart/form-data"
                asked = {
                    "method": self.command,
                    "to": f"{scheme}://{heads['host']}{u.path}",
                    "query": parse_qsl(u.query, keep_blank_values=True),
                    "headers": {k: v for k, v in sorted(heads.items())
                                if k not in PLAIN_HEADERS},
                    "body": body_of(kind, raw)}
                net.out.append(asked)
                code, said, *more = net.answer(asked)
                said = said if isinstance(said, bytes) else \
                    json.dumps(said).encode()
                self.send_response(code)
                for k, v in (more[0] if more else {}).items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(said)))
                self.end_headers()
                self.wfile.write(said)
            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _any

            def log_message(self, *a):
                pass
        srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self._stack.callback(srv.server_close)
        self._stack.callback(srv.shutdown)
        return srv.server_address[1]

    def _post(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        s.listen(20)
        self._stack.callback(s.close)

        def run():
            while True:
                try:
                    k, _ = s.accept()
                except OSError:
                    return
                threading.Thread(target=self._letter, args=(k,),
                                 daemon=True).start()
        threading.Thread(target=run, daemon=True).start()
        return s.getsockname()[1]

    def _letter(self, k):
        f = k.makefile("rb")
        login, sender, to = None, "", []

        def say(text):
            k.sendall(text.encode() + b"\r\n")
        with contextlib.suppress(OSError):
            say("220 mail")
            while True:
                line = f.readline().decode("utf-8", "replace").rstrip()
                word = line[:4].upper()
                if not line:
                    return
                if word == "EHLO":
                    say("250-mail\r\n250-8BITMIME\r\n250 AUTH PLAIN")
                elif word == "AUTH":
                    login = base64.b64decode(line.split()[2]).decode(
                        "utf-8").split("\0")[1:]
                    say(self.mail("login", login) or "235 ok")
                elif word == "MAIL":
                    sender, to = line[line.index("<") + 1:line.index(">")], []
                    say(self.mail("from", sender) or "250 ok")
                elif word == "RCPT":
                    who = line[line.index("<") + 1:line.index(">")]
                    no = self.mail("to", who)
                    to += [] if no else [who]
                    say(no or "250 ok")
                elif word == "DATA":
                    say("354 go")
                    text = b""
                    while not text.endswith(b"\r\n.\r\n"):
                        text += f.readline()
                    text = re.sub(rb"(?m)^\.\.", b".", text[:-5])
                    self.out.append(dict(
                        self.now, login=login, **{"from": sender}, to=to,
                        email=email_of(text)))
                    say(self.mail("data", text) or "250 ok")
                elif word == "QUIT":
                    say("221 bye")
                    return
                else:
                    say("250 ok")
