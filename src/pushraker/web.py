# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""One web request to a destination, from a sending thread (webclient.py is
for the event loop, and for printers).

On Python's own http.client: the requests library, with what it brings along,
took 5 to 6 MB of a printer's memory. What the senders use of it is here,
under the names it has there. Each request has a connection of its own.

- A certificate is checked by certifi's list, or by the one that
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
import os
import re
import socket
import ssl
import threading
import urllib.request
import weakref
from typing import (Any, Callable, Dict, Iterator, List, NamedTuple, Optional,
                    Tuple)
from urllib.parse import quote, unquote, urlencode, urljoin, urlsplit

from . import addresses, answers, within

PIECE = 16384
REDIRECTS = 30
AGAIN = (301, 302, 303, 307, 308)
# A server that has seen enough (too large a picture, no such address) answers
# and hangs up while the rest is still being sent: its answer counts
HUNG_UP = (BrokenPipeError, ConnectionResetError)


class RequestException(OSError):
    """No answer. What it says is ours: never the address."""


class ConnectionError(RequestException):    # (as requests has it)
    pass


class SSLError(ConnectionError):
    pass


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
        self.pushraker_part = False     # (it stopped partway: answers.what)

    @property
    def text(self) -> str:
        m = re.search(r"charset=[\"']?([\w-]+)", str(
            self.headers.get("Content-Type") or ""), re.I)
        try:
            return self.content.decode(m.group(1) if m else "utf-8", "replace")
        except LookupError:
            return self.content.decode("utf-8", "replace")

    def json(self) -> Any:
        try:
            return jsonmod.loads(self.content)
        except UnicodeDecodeError:
            return jsonmod.loads(self.text)


# ---- what is sent ----------------------------------------------------------

class _Body(NamedTuple):
    parts: List[Any]        # bytes, and (open file, from, how much)
    size: int
    kind: str               # its Content-Type

    def pieces(self) -> Iterator[bytes]:
        for part in self.parts:
            if isinstance(part, bytes):
                yield part
                continue
            f, at, left = part
            f.seek(at)
            while left:
                piece = f.read(min(PIECE, left))
                if not piece:
                    raise OSError("the file became shorter")
                left -= len(piece)
                yield piece


def _file(f: Any) -> Tuple[Any, int, int]:
    at = f.tell()
    return f, at, f.seek(0, io.SEEK_END) - at


def _quoted(name: Any) -> str:
    """As browsers write a name in a form."""
    return str(name).replace('"', "%22").replace("\r", "%0D").replace(
        "\n", "%0A")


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
                part(k, str(v).encode())
        for k, (name, f, *kind) in files.items():
            part(k, _file(f), f'; filename="{_quoted(name)}"' + "".join(
                f"\r\nContent-Type: {x}" for x in kind))
        parts.append(f"--{edge}--\r\n".encode())
        kind_ = f"multipart/form-data; boundary={edge}"
    elif data is None and json is not None:
        try:
            parts = [jsonmod.dumps(json, allow_nan=False).encode()]
        except ValueError:
            raise RequestException("a number JSON has no word for") from None
        kind_ = "application/json"
    elif data and isinstance(data, dict):
        parts = [urlencode({k: v for k, v in data.items()
                            if v is not None}).encode()]
        kind_ = "application/x-www-form-urlencoded"
    elif hasattr(data, "read"):
        parts, kind_ = [_file(data)], ""
    elif data:
        parts = [data.encode() if isinstance(data, str) else data]
        kind_ = ""
    else:
        return None
    return _Body(parts, sum(x[2] if isinstance(x, tuple) else len(x)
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
                                 urlencode(params or {})) if x)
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

_contexts: "weakref.WeakValueDictionary[Any, ssl.SSLContext]" = \
    weakref.WeakValueDictionary()
_lock = threading.Lock()


def chosen() -> Optional[str]:
    """The list of certificates somebody set for this computer."""
    return os.environ.get("REQUESTS_CA_BUNDLE") or os.environ.get(
        "CURL_CA_BUNDLE") or None


def certificates() -> Optional[str]:
    """Certifi's list of who may sign a server's certificate: a printer's
    own is often old, or not there. None: there is only this computer's."""
    try:
        # (without loading it, and all of importlib.resources with it: some
        # 300 kB for the name of a file)
        spec = importlib.util.find_spec("certifi")
        path = os.path.join(os.path.dirname(
            spec.origin or "") if spec else "", "cacert.pem")
        if os.path.isabs(path) and os.path.isfile(path):
            return path
        import certifi
        return certifi.where()
    except (ImportError, OSError, ValueError):
        return None


def _context(verify: bool) -> ssl.SSLContext:
    """(Not kept: a list of certificates takes up to 1 MB. Those who send at
    the same moment share it)"""
    path = chosen() or certificates() if verify else None
    with _lock:
        made = _contexts.get((verify, path))
        if made is not None:
            return made
        made = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        made.minimum_version = ssl.TLSVersion.TLSv1_2
        made.options |= ssl.OP_NO_COMPRESSION | ssl.OP_NO_TICKET
        made.post_handshake_auth = True
        made.set_alpn_protocols(["http/1.1"])
        if not verify:
            made.check_hostname, made.verify_mode = False, ssl.CERT_NONE
        elif path is None:
            made.load_default_certs()
        elif os.path.isdir(path):
            made.load_verify_locations(capath=path)
        else:
            made.load_verify_locations(path)
        _contexts[(verify, path)] = made
        return made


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
    if proxy and proxy.scheme == at.scheme == "https":
        raise ConnectionError("a proxy that is itself reached by https")
    sock = _dial(first.host, first.port, timeout)
    try:
        if proxy and proxy.scheme == "https":
            sock = _context(True).wrap_socket(sock,
                                              server_hostname=proxy.host)
        if at.scheme == "http":
            return sock
        if proxy:
            _through(sock, at, proxy)
        return _context(verify).wrap_socket(
            sock, server_hostname=at.host.rstrip("."))
    except BaseException:
        sock.close()
        raise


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
            allow_redirects: bool = True, verify: bool = True) -> Response:
    """timeout: to connect (and for each piece sent), and for each read of
    the answer."""
    at = _at(url, params)
    if not isinstance(timeout, tuple):
        timeout = timeout, timeout
    said = {"User-Agent": "pushraker", "Accept-Encoding": "identity",
            "Accept": "*/*", "Connection": "keep-alive"}
    _drop(said, *(headers or {}))
    for k, v in (headers or {}).items():
        v = v.strip(" \t")
        if re.search(r"[\r\n\0]", v) or not re.fullmatch(r"[^:\s]+", k):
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
        for _ in range(REDIRECTS + 1):
            answer = _guarded(lambda: _once(
                method, at, said, body, timeout, verify))
            to = answer.headers.get("Location")
            if not allow_redirects or not to or \
                    answer.status_code not in AGAIN or \
                    answers.stays(answer.status_code, at.url, to, said):
                return answer
            new = _at(urljoin(at.url, to.encode("latin-1", "replace").decode(
                "utf-8", "replace")))
            if answer.status_code not in (307, 308):
                body = None
                _drop(said, "Content-Type", "Content-Length")
                if method != "HEAD" and answer.status_code != 301 or \
                        method == "POST":
                    method = "GET"
            if not within.same_server(at.url, new.url):
                _drop(said, "Authorization")
            at = new
    raise RequestException("sent on too many times")


def get(url: str, **kw: Any) -> Response:
    return request("GET", url, **kw)


def post(url: str, **kw: Any) -> Response:
    return request("POST", url, **kw)


def _drop(headers: Dict[str, str], *names: str) -> None:
    low = {x.lower() for x in names}
    for k in [k for k in headers if k.lower() in low]:
        del headers[k]


def _guarded(ask: Callable[[], Response]) -> Response:
    """What goes wrong, by its kind."""
    try:
        return ask()
    except RequestException:
        raise
    except (socket.timeout, TimeoutError):
        raise Timeout("timed out") from None
    except socket.gaierror:
        raise ConnectionError("failed to resolve the name") from None
    except ssl.SSLError as e:
        raise SSLError(f"SSL error: {e.reason or type(e).__name__}") from None
    except ConnectionRefusedError:
        raise ConnectionError("connection refused") from None
    except (OSError, http.client.HTTPException) as e:
        raise ConnectionError(f"could not connect: {type(e).__name__}"
                              ) from None


def _once(method: str, at: _At, headers: Dict[str, str],
          body: Optional[_Body], timeout: Tuple[float, float],
          verify: bool) -> Response:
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
    try:
        try:
            conn.request(method, where, body.pieces() if body else None,
                         headers)
        except HUNG_UP:
            pass
        sock.settimeout(timeout[1])
        return answers.read(sock, method, at.url)
    finally:
        conn.close()

