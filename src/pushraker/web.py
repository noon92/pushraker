# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""One web request to a destination, from a sending thread (webclient.py is
for the event loop, and for printers).

On Python's own http.client: the requests library, with what it brings along,
took 4 to 5 MB of a printer's memory. What the senders use of it is here,
under the names it has there. Each request has a connection of its own: one
that is used again can have been closed by the server meanwhile, and then
nobody knows whether the message arrived.

- A certificate is checked by certifi's list of who may sign one, and where
  that one doesn't know who did, by this computer's; or only by the one that
  REQUESTS_CA_BUNDLE or CURL_CA_BUNDLE names.
- A proxy is taken from the environment (http_proxy, https_proxy, all_proxy,
  no_proxy).
- A picture is read from its file as it is sent, never whole in memory.
- An answer is never whole in memory either, and has a time limit:
  answers.py says which.
- No exception's text has an address in it: a token can be in one."""

from __future__ import annotations

import base64
import http.client
import importlib.util
import io
import ipaddress
import json as jsonmod
import logging
import os
import re
import socket
import ssl
import threading
import time
import urllib.request
from typing import (Any, Callable, Dict, Iterator, List, NamedTuple, Optional,
                    Tuple)
from urllib.parse import quote, unquote, urlencode, urljoin, urlsplit

from . import addresses, answers, arrived, within

log = logging.getLogger("pushraker.send")   # (sending.LOG)

PIECE = 16384
# How often, .05 s apart, _unread looks for the reset
LOOKS = 10
REDIRECTS = 30
AGAIN = (301, 302, 303, 307, 308)
# A server that has seen enough (too large a picture, no such address) answers
# and hangs up while the rest is still being sent: its answer counts
HUNG_UP = (BrokenPipeError, ConnectionResetError, ssl.SSLError)
# How long a list of certificates is kept after a send: reading it is most of
# what a send costs the processor, and keeping it costs memory
KEEP = 60.
# Certificates refused for what no other list changes: not valid yet (a clock
# that is wrong), or another server's
OWN_FAULT = (9, 62, 63, 64)
# Where a computer has its own list, when its Python looks elsewhere
LISTS = ("/etc/ssl/certs/ca-certificates.crt", "/etc/ssl/cert.pem",
         "/etc/pki/tls/certs/ca-bundle.crt", "/etc/ssl/ca-bundle.pem")
# What another server that a redirect leads to may know (a header of the
# user's own can be a key)
HARMLESS = ("user-agent", "accept", "accept-encoding", "connection",
            "content-type")


class RequestException(OSError):
    """No answer. What it says is ours: never the address."""


class ConnectionError(RequestException):    # (as requests has it)
    pass


class SSLError(ConnectionError):
    verify_code = 0         # why its certificate was refused (OpenSSL's)


class Timeout(ConnectionError):
    pass


class InvalidURL(RequestException, ValueError):
    pass


class InvalidHeader(RequestException, ValueError):
    pass


class Response:
    def __init__(self, status: int = 0, headers: Any = None,
                 content: bytes = b"", url: str = "") -> None:
        self.status_code, self.content, self.url = status, content, url
        self.headers: Any = {} if headers is None else headers
        self.sent_on = False            # (from another address)
        self.pushraker_part = False     # (it stopped partway)

    @property
    def text(self) -> str:
        m = re.search(r"charset=[\"']?([\w-]+)", str(
            self.headers.get("Content-Type") or ""), re.I)
        try:
            return self.content.decode(m.group(1) if m else "utf-8", "replace")
        except (LookupError, UnicodeError):     # (one is "undefined")
            return self.content.decode("utf-8", "replace")

    def json(self) -> Any:
        try:
            return jsonmod.loads(self.content)
        except UnicodeDecodeError:
            pass
        except RecursionError:
            raise ValueError("too deep") from None
        try:
            return jsonmod.loads(self.text)
        except RecursionError:
            raise ValueError("too deep") from None


# ---- what is sent ----------------------------------------------------------

class Base64(NamedTuple):
    """In a JSON body, for a text: this open file's, encoded as it is sent. In
    memory a picture would be there three times."""
    file: Any


# How much of a file is encoded at a time: 3 bytes are 4 characters
THREES = PIECE // 4 * 3


class _Part(NamedTuple):
    file: Any
    at: int                 # from here
    left: int               # so much of it
    encoded: bool = False

    @property
    def size(self) -> int:
        return (self.left + 2) // 3 * 4 if self.encoded else self.left


class _Body(NamedTuple):
    parts: List[Any]        # bytes, and _Part
    size: int
    kind: str               # its Content-Type

    def pieces(self, line: "_Line") -> Iterator[bytes]:
        """...until it is all sent, or the server has refused it."""
        for part in self.parts:
            if isinstance(part, bytes):
                yield part
                continue
            left = part.left
            part.file.seek(part.at)
            while left:
                # (a buffered file gives all that is asked for, or it ends)
                piece = part.file.read(min(
                    THREES if part.encoded else PIECE, left))
                left -= len(piece)
                if not piece or left and part.encoded and len(piece) % 3:
                    raise OSError("the file became shorter")
                yield base64.b64encode(piece) if part.encoded else piece
                if line.refused():
                    return


def _file(f: Any, encoded: bool = False) -> _Part:
    at = f.tell()
    return _Part(f, at, f.seek(0, io.SEEK_END) - at, encoded)


def _json(what: Any) -> List[Any]:
    """Its text, and the files in it."""
    files: List[Any] = []
    mark = os.urandom(12).hex()

    def file(x: Any) -> str:
        files.append(x)
        return mark
    try:
        text = jsonmod.dumps(_marked(what, file), allow_nan=False).encode()
    except ValueError:
        raise RequestException("a number JSON has no word for") from None
    parts: List[Any] = [text]
    for f in files:
        before, _, after = parts.pop().partition(mark.encode())
        parts += [before, _file(f, True), after]
    return parts


def _marked(x: Any, file: Callable[[Any], str]) -> Any:
    # (a Base64 is a tuple, which json would write as a list)
    if isinstance(x, Base64):
        return file(x.file)
    if isinstance(x, dict):
        return {k: _marked(v, file) for k, v in x.items()}
    return [_marked(v, file) for v in x] if isinstance(x, (list, tuple)) \
        else x


def _quoted(name: Any) -> str:
    """As browsers write a name in a form."""
    return str(name).encode("utf-8", "replace").decode("utf-8").replace(
        '"', "%22").replace("\r", "%0D").replace("\n", "%0A")


def _body(data: Any, json: Any, files: Any) -> Optional[_Body]:
    if files:
        edge = os.urandom(16).hex()
        parts: List[Any] = []

        def part(name: str, value: Any, more: str = "") -> None:
            parts.append((f'--{edge}\r\nContent-Disposition: form-data; '
                          f'name="{_quoted(name)}"{more}\r\n\r\n').encode())
            parts.extend((value, b"\r\n"))
        for k, v in (data or {}).items():
            if v is not None:
                part(k, str(v).encode("utf-8", "replace"))
        for k, (name, f, *kind) in files.items():
            part(k, _file(f), f'; filename="{_quoted(name)}"' + "".join(
                f"\r\nContent-Type: {x}" for x in kind))
        parts.append(f"--{edge}--\r\n".encode())
        kind_ = f"multipart/form-data; boundary={edge}"
    elif data is None and json is not None:
        parts = _json(json)
        kind_ = "application/json"
    elif data and isinstance(data, dict):
        parts = [urlencode({k: v for k, v in data.items()
                            if v is not None},
                           errors="replace").encode()]
        kind_ = "application/x-www-form-urlencoded"
    elif hasattr(data, "read"):
        parts, kind_ = [_file(data)], ""
    elif data:
        parts = [data.encode("utf-8", "replace")
                 if isinstance(data, str) else data]
        kind_ = ""
    else:
        return None
    return _Body(parts, sum(x.size if isinstance(x, _Part) else len(x)
                            for x in parts), kind_)


def _basic(user: Any, word: Any) -> str:
    login = b":".join(x if isinstance(x, bytes) else x.encode()
                      for x in (user, word))
    return "Basic " + base64.b64encode(login).decode("ascii")


# ---- where to --------------------------------------------------------------

class _At(NamedTuple):
    scheme: str
    host: str               # without the brackets of an IPv6 address
    port: int
    netloc: str             # as the Host header has it
    path: str               # with its query
    login: str

    @property
    def url(self) -> str:
        return f"{self.scheme}://{self.netloc}{self.path}"


def _safe(text: str) -> str:
    """Of an address: what can't be in one as it is, written as %.., and
    what needn't be, as it is."""
    def one(m: Any) -> str:
        if not m.group(1):
            return "%25"
        c = chr(int(m.group(1), 16))
        return c if re.fullmatch(r"[A-Za-z0-9._~-]", c) else \
            m.group(0).upper()
    return quote(re.sub("%([0-9A-Fa-f]{2})?", one, text),
                 safe="!$%&'()*+,;=:@/")


def _undotted(path: str) -> str:
    """/a/./b/../c is /a/c."""
    out: List[str] = []
    parts = path.split("/")
    for x in parts[1:]:
        if x == "..":
            del out[-1:]
        elif x != ".":
            out.append(x)
    if parts[-1] in (".", ".."):
        out.append("")
    return "/" + "/".join(out)


def _at(url: str, params: Any = None) -> _At:
    try:
        at = urlsplit(url.lstrip())
        port = at.port
    except ValueError:
        raise InvalidURL("not an address") from None
    login, _, place = at.netloc.rpartition("@")
    host = at.hostname or ""
    if at.scheme not in ("http", "https") or not host or host[0] in "*.":
        raise InvalidURL("not an address")
    if not host.isascii():
        host = addresses.host(host)
        if not host:
            raise InvalidURL("not an address")
    query = "&".join(x for x in (_safe(at.query).replace("%3F", "?"),
                                 urlencode(params or {}, errors="replace")
                                 ) if x)
    usual = {"http": 80, "https": 443}[at.scheme]
    netloc = (f"[{host}]" if ":" in host else host) + (
        f":{port}" if port not in (None, usual) else "")
    return _At(at.scheme, host, port or usual, netloc, _undotted(
        _safe(at.path) or "/") + (f"?{query}" if query else ""), login)


def _proxy(at: _At) -> Optional[_At]:
    """The environment's for this address."""
    every = urllib.request.getproxies()
    proxy = every.get(at.scheme) or every.get("all")
    if not proxy or _direct(at, every.get("no") or ""):
        return None
    return _at(proxy if "://" in proxy else "http://" + proxy)


def _direct(at: _At, no: str) -> bool:
    try:
        ip = ipaddress.ip_address(at.host)
    except ValueError:
        if any(at.host.endswith(x) or f"{at.host}:{at.port}".endswith(x)
               for x in no.lower().replace(" ", "").split(",") if x):
            return True
    else:
        # (a range of them too: 192.0.2.0/16)
        for x in no.replace(" ", "").split(","):
            try:
                if ip in ipaddress.ip_network(x, strict=False):
                    return True
            except ValueError:
                pass
    return bool(urllib.request.proxy_bypass(at.host))


# ---- connecting ------------------------------------------------------------

# {(checked, its list): what is made of it}, let go once nothing was sent for
# KEEP
_kept: Dict[Tuple[bool, str], ssl.SSLContext] = {}
_until = 0.
_timer: Optional[threading.Timer] = None
_lock = threading.Lock()
# {server: the list that knew who signed its certificate}, not the first one
_knew: Dict[str, str] = {}


def chosen() -> Optional[str]:
    """The list of certificates somebody set for this computer."""
    return os.environ.get("REQUESTS_CA_BUNDLE") or os.environ.get(
        "CURL_CA_BUNDLE") or None


def certificates() -> Optional[str]:
    """Certifi's list, where there is one: a printer's own is often old, or
    not there."""
    try:
        # (without loading it, and all of importlib.resources with it: some
        # 300 kB for the name of a file)
        spec = importlib.util.find_spec("certifi")
        path = os.path.join(os.path.dirname(
            spec.origin or "") if spec else "", "cacert.pem")
        if os.path.isabs(path) and os.path.isfile(path):
            return path
        import certifi
        return str(certifi.where())
    except Exception:           # (whatever is wrong with it)
        return None


def _lists(host: str) -> List[str]:
    """The lists to check a server's certificate by, one after the other;
    "" is this computer's."""
    mine = chosen()
    if mine:
        return [mine]
    first = certificates()
    both = [first, ""] if first else [""]
    return both[::-1] if _knew.get(host) == "" else both


def _context(verify: bool, path: str = "") -> ssl.SSLContext:
    """What TLS goes by, made in the thread that sends."""
    key = (verify, path if verify else "")
    with _lock:
        made = _kept.get(key)
        if made is None:
            made = _made(*key)
        if _keep():
            _kept[key] = made
        return made


def _made(verify: bool, path: str) -> ssl.SSLContext:
    made = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    made.minimum_version = ssl.TLSVersion.TLSv1_2
    made.options |= ssl.OP_NO_COMPRESSION | ssl.OP_NO_TICKET
    made.post_handshake_auth = True
    made.set_alpn_protocols(["http/1.1"])
    if not verify:
        made.check_hostname, made.verify_mode = False, ssl.CERT_NONE
    elif not path:
        made.load_default_certs()
        if not made.cert_store_stats()["x509"]:
            # (what is in a folder isn't counted: one list more does no harm)
            for x in LISTS:
                if os.path.isfile(x):
                    made.load_verify_locations(x)
                    break
    elif os.path.isdir(path):
        made.load_verify_locations(capath=path)
    else:
        made.load_verify_locations(path)
    return made


def _keep() -> bool:
    """Whether what is kept will be let go again: a computer can be out of
    threads."""
    global _until, _timer
    _until = time.monotonic() + KEEP
    if _timer is None:
        timer = threading.Timer(KEEP, _let_go)
        timer.daemon, timer.name = True, "pushraker-certificates"
        try:
            timer.start()
        except RuntimeError:
            return False
        _timer = timer
    return True


def _let_go() -> None:
    global _timer
    while True:
        with _lock:
            left = _until - time.monotonic()
            if left <= 0:
                _kept.clear()
                _timer = None
                return
        time.sleep(left)


def _ipv6() -> bool:
    """(Without it, a name's IPv6 address would only hide why its other one
    didn't answer)"""
    try:
        with socket.socket(socket.AF_INET6, socket.SOCK_STREAM) as s:
            s.bind(("::1", 0))
        return True
    except OSError:
        return False


def _dial(host: str, port: int, timeout: float) -> socket.socket:
    return within.connection(
        (host, port), timeout, None,
        [(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)],
        socket.AF_UNSPEC if _ipv6() else socket.AF_INET)


def _connect(at: _At, proxy: Optional[_At], timeout: float,
             verify: bool) -> socket.socket:
    """A connection to the server, or to the proxy that asks it."""
    first = proxy or at
    if first.scheme == "http" and at.scheme == "http":
        return _dial(first.host, first.port, timeout)
    if proxy and proxy.scheme == at.scheme:
        log.warning("The proxy in https_proxy has an address with https://, "
                    "which Pushraker can't use: one with http:// is needed")
        raise ConnectionError("could not connect: a proxy with https")
    lists = _lists(first.host if proxy and proxy.scheme == "https"
                   else at.host) if verify or at.scheme == "http" else [""]
    # (nothing was sent yet: another connection does no harm)
    for path in lists:
        last = path is lists[-1]
        try:
            context = _context(verify or at.scheme == "http", path)
        except (OSError, ValueError):
            if last:
                raise SSLError("SSL error: the list of certificates can't be "
                               "read") from None
            continue
        sock = _dial(first.host, first.port, timeout)
        try:
            # (the timeout is for each read: a proxy, or a greeting, that
            # comes a byte at a time)
            with within.Limit(answers.WITHIN) as limit:
                limit.on(sock)
                try:
                    if proxy and at.scheme == "https":
                        _through(sock, at, proxy)
                    name = (at if at.scheme == "https"
                            else first).host.rstrip(".")
                    done = context.wrap_socket(sock, server_hostname=name)
                except (OSError, http.client.HTTPException):
                    if limit.late:
                        raise socket.timeout("timed out") from None
                    raise
            if len(lists) > 1 and path is not lists[0]:
                if len(_knew) > 50:
                    _knew.clear()
                _knew[name] = path
            return done
        except ssl.SSLCertVerificationError as e:
            sock.close()
            if last or e.verify_code in OWN_FAULT:
                raise
        except BaseException:
            sock.close()
            raise
    raise SSLError("SSL error")


def _through(sock: Any, at: _At, proxy: _At) -> None:
    where = (f"[{at.host}]" if ":" in at.host else at.host) + f":{at.port}"
    sock.sendall("".join(f"{x}\r\n" for x in (
        f"CONNECT {where} HTTP/1.1", f"Host: {where}", *(
            f"{k}: {v}" for k, v in _proxy_login(proxy).items()),
        "")).encode("ascii"))
    answer = http.client.HTTPResponse(sock, method="CONNECT")
    try:
        answer.begin()
        if answer.status != 200:
            raise ConnectionError(f"the proxy answered {answer.status}")
    finally:
        answer.close()


def _proxy_login(proxy: _At) -> Dict[str, str]:
    return {"Proxy-Authorization": _login(proxy)} if proxy.login else {}


def _login(at: _At) -> str:
    user, _, word = at.login.partition(":")
    return _basic(unquote(user), unquote(word))


# ---- one request -----------------------------------------------------------

def request(method: str, url: str, params: Any = None, data: Any = None,
            headers: Optional[Dict[str, str]] = None, files: Any = None,
            json: Any = None, auth: Any = None,
            timeout: Any = (10., 60.),
            allow_redirects: bool = True, verify: bool = True,
            harmless: bool = False) -> Response:
    """timeout: to connect (and for each piece sent), and for each read of
    the answer. harmless: sent twice it does what it does once (else
    arrived.no_answer is told when it can't be known)."""
    at = _at(url, params)
    if not isinstance(timeout, tuple):
        timeout = timeout, timeout
    said = {"User-Agent": "pushraker", "Accept-Encoding": "identity",
            "Accept": "*/*", "Connection": "keep-alive"}
    _drop(said, *(headers or {}))
    for k, v in (headers or {}).items():
        v = v.strip(" \t")
        if re.search(r"[\r\n\0]", v) or not re.fullmatch(
                r"[!#$%&'*+.^_`|~0-9A-Za-z-]+", k) or \
                any(ord(c) > 255 for c in v):
            raise InvalidHeader("a header that can't be sent")
        said[k] = v
    body = _body(data, json, files)
    if body and body.kind and "content-type" not in {
            k.lower() for k in said}:
        said["Content-Type"] = body.kind
    if auth is not None or at.login:
        _drop(said, "Authorization")
        said["Authorization"] = _basic(*auth) if auth is not None \
            else _login(at)
    with within.whole():
        for n in range(REDIRECTS + 1):
            answer = _guarded(lambda: _once(
                method, at, said, body, timeout, verify, harmless))
            answer.sent_on = n > 0
            to = answer.headers.get("Location")
            if not allow_redirects or not to or \
                    answer.status_code not in AGAIN or \
                    answers.stays(answer.status_code, at.url, to, said,
                                  method):
                return answer
            new = _at(urljoin(at.url, to.encode("latin-1", "replace").decode(
                "utf-8", "replace")))
            if answer.status_code not in (307, 308):
                body = None
                _drop(said, "Content-Type", "Content-Length")
                if method != "HEAD" and answer.status_code != 301 or \
                        method == "POST":
                    method = "GET"
            if not _login_stays(at, new):
                _drop(said, "Authorization")
            if not within.same_server(at.url, new.url):
                _drop(said, *(k for k in said if k.lower() not in HARMLESS))
            at = new
    raise RequestException("sent on too many times")


def _login_stays(old: _At, new: _At) -> bool:
    """To the same server only, and from http to https on their usual ports."""
    return old.host == new.host and (
        (old.scheme, old.port) == (new.scheme, new.port)
        or (old.scheme, old.port, new.scheme, new.port)
        == ("http", 80, "https", 443))


def get(url: str, **kw: Any) -> Response:
    return request("GET", url, **dict(kw, harmless=True))


def post(url: str, **kw: Any) -> Response:
    return request("POST", url, **kw)


def _drop(headers: Dict[str, str], *names: str) -> None:
    low = {x.lower() for x in names}
    for k in [k for k in headers if k.lower() in low]:
        del headers[k]


def context(verify: bool = True) -> ssl.SSLContext:
    """What a mail server's or an MQTT broker's certificate is checked by:
    this computer's list of who may sign one, and certifi's (a printer often
    has none)."""
    made = ssl.create_default_context()
    if not verify:
        made.check_hostname, made.verify_mode = False, ssl.CERT_NONE
        return made
    # (from Python 3.13 on, an authority of one's own is refused for a
    # detail that OpenSSL's own tools leave out. _made asks for none of it)
    made.verify_flags &= ~ssl.VERIFY_X509_STRICT
    try:
        path = certificates()
        if path:
            made.load_verify_locations(path)
    except OSError:
        pass
    return made


def _guarded(ask: Callable[[], Response]) -> Response:
    """What goes wrong, by its kind."""
    try:
        return ask()
    except RequestException:
        raise
    except (OSError, http.client.HTTPException) as e:
        raise _named(e) from None


def _named(e: Exception) -> RequestException:
    if within.late() or isinstance(e, (socket.timeout, TimeoutError)):
        # (cut off by us, it can look like anything)
        return Timeout("timed out")
    if isinstance(e, socket.gaierror):
        return ConnectionError("failed to resolve the name")
    if isinstance(e, ssl.SSLError):
        no = SSLError(f"SSL error: {e.reason or type(e).__name__}")
        no.verify_code = getattr(e, "verify_code", 0)
        return no
    if isinstance(e, ConnectionRefusedError):
        return ConnectionError("connection refused")
    return ConnectionError(f"could not connect: {type(e).__name__}")


def _once(method: str, at: _At, headers: Dict[str, str],
          body: Optional[_Body], timeout: Tuple[float, float],
          verify: bool, harmless: bool) -> Response:
    proxy = _proxy(at)
    sock = _connect(at, proxy, timeout[0], verify)
    conn = http.client.HTTPConnection(at.host, at.port)
    conn.sock = sock
    where = at.path
    if proxy and at.scheme == "http":
        where, headers = at.url, dict(headers, **_proxy_login(proxy))
    headers = {**({} if "host" in map(str.lower, headers)
                  else {"Host": at.netloc}), **headers}
    if body or method not in ("GET", "HEAD"):
        headers["Content-Length"] = str(body.size if body else 0)
    line = _Line(sock, timeout[0])
    there = False
    try:
        try:
            conn.request(method, where, body.pieces(line) if body else None,
                         headers)
            there = True
        except HUNG_UP:
            pass
        except (socket.timeout, TimeoutError):
            # (it takes no more: it may have said why)
            line.refused()
            if not line.early:
                raise
        sock.settimeout(timeout[1])
        return answers.read(line, method, at.url)
    except (OSError, http.client.HTTPException) as e:
        if there and not harmless and (within.late() or not _unread(
                sock, e, line.reset)):
            arrived.no_answer()
        raise
    finally:
        conn.close()


def _unread(sock: Any, e: Exception, reset: bool) -> bool:
    """Whether who hung up had not read the message: then the connection is
    reset, else it ends. (Docker takes connections for a server that is
    still starting, and drops each.) The reset can come after the end, by
    the time the message takes to get there."""
    if isinstance(e, (socket.timeout, TimeoutError)) or \
            isinstance(sock, ssl.SSLSocket):
        # (behind TLS somebody was there to talk to; and OpenSSL answers the
        # end of a connection, which then looks like a reset)
        return False
    if reset or isinstance(e, (BrokenPipeError, ConnectionResetError)) and \
            not isinstance(e, http.client.RemoteDisconnected):
        return True
    for _n in range(LOOKS):
        try:
            if sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR):
                return True
        except OSError:
            return False
        time.sleep(.05)
    return False


class _Line(io.RawIOBase):
    """What a server says, for HTTPResponse, with what it said while it was
    still being sent to: one that hangs up then (413, too large) can take its
    answer along if that is only read afterwards."""

    def __init__(self, sock: Any, timeout: float) -> None:
        self.sock, self._timeout = sock, timeout
        self.early = b""
        self._over = self.reset = False

    def refused(self) -> bool:
        """Whether it has said no already: the rest needn't be sent."""
        while not self._over and len(self.early) < PIECE:
            try:
                self.sock.settimeout(0)
                piece = self.sock.recv(PIECE)
            except OSError as e:
                # (nothing yet; or what sending will run into)
                self.reset = self.reset or isinstance(
                    e, ConnectionResetError)
                break
            finally:
                self.sock.settimeout(self._timeout)
            self.early += piece
            self._over = not piece
        return bool(re.match(rb"HTTP/1\.\d [45]\d\d", self.early))

    def begun(self) -> None:
        """Waits for its first byte."""
        if not self.early and not self._over:
            self.early = self.sock.recv(PIECE)
            self._over = not self.early

    def makefile(self, _mode: str) -> Any:
        return io.BufferedReader(self)

    def readable(self) -> bool:
        return True

    def readinto(self, into: Any) -> int:
        if self.early:
            n = min(len(into), len(self.early))
            into[:n], self.early = self.early[:n], self.early[n:]
            return n
        return 0 if self._over else self.sock.recv_into(into)
