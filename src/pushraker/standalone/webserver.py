# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Standalone's web server, on Tornado's HTTP server: routes, middlewares,
requests, answers, start and stop. (On a printer Moonraker is the web
server.)

    app = Application(middlewares=[...])
    app.router.add_get("/p/{pid}/", handler)    # async: a Request in,
    runner = AppRunner(app)                     # a Response out (or raised)
    await runner.setup()
    await TCPSite(runner, "0.0.0.0", 4665).start()

Tornado's own request handlers aren't used: they read a body of up to 100 MB
into memory before anything can look at the request. Here a handler starts
as soon as the headers are in, so that who sends it is checked first, and
the body is read when it asks for it, a piece at a time: the sender waits
meanwhile. The limits:

  connections                  connections_max(); then the one that has been
                               without a request longest goes
  the headers of a request     HEADERS_MAX, within IDLE seconds
  a connection without one     closed after IDLE seconds
  a body                       Application's client_max_size, or less for one
                               request (Request.limit), as it is unpacked;
                               nothing more of it for BODY_QUIET seconds:
                               closed
  arguments, a form's fields   FIELDS_MAX

A request whose size isn't clear (two sizes, two kinds), or that names no
host or two, is refused before a handler sees it. A body that is cut off, too
large or too slow ends its handler (BodyRefused), whatever the handler
catches: it never acts on half a request.
"""

from __future__ import annotations

import asyncio
import codecs
import collections
import collections.abc
import email.utils
import errno
import http
import http.cookies
import inspect
import ipaddress
import json
import logging
import os
import re
import socket
import time
import urllib.parse
import zlib
from typing import (Any, AsyncIterator, Callable, Deque, Dict, Iterator, List,
                    Mapping, Optional, Set, Tuple)

from tornado import httpserver, httputil, iostream, netutil
from tornado.ioloop import IOLoop

from .. import lowprio

log = logging.getLogger(__name__)
# One line for each request (hostlog takes the keys out of it)
access = logging.getLogger("pushraker.access")

HEADERS_MAX = 64 * 1024
IDLE = 75.
BODY_QUIET = 60.
# A body nobody asked for (refused, too large): so long it is still taken and
# thrown away once the answer is out. Closed at once, the sender would see a
# broken connection in place of the answer
LINGER = 10.
# Stopping: how long the requests under way may take to end (Docker kills
# Pushraker after 10 seconds, and the printers are let go after this)
STOPPING = 7.
FIELDS_MAX = 1000
# No descriptor left for another connection: so long none is taken, and how
# often that is said
NO_ROOM_WAIT = 1.
NO_ROOM_SAID = 60.
PIECE = 64 * 1024
FILE_PIECE = 256 * 1024
_NONE = (204, 304)          # (answers that never have a body)


# ---- requests -------------------------------------------------------------

class _NoValues(logging.Filter):
    """What Tornado says of a malformed request, without the header or line
    it is about: that can be a session's cookie or a key."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple) and any(
                isinstance(a, httputil.HTTPInputError) for a in record.args):
            record.args = tuple(
                re.split(r"[:'\"]", str(a))[0].strip() if isinstance(
                    a, httputil.HTTPInputError) else a for a in record.args)
        e = record.exc_info[1] if isinstance(record.exc_info, tuple) else None
        while e is not None:
            if isinstance(e, (httputil.HTTPInputError, zlib.error)) or \
                    isinstance(e, ValueError) and re.search(
                        "header|decompress", str(e)):
                record.msg, record.args = "Malformed HTTP message (%s)", (
                    type(e).__name__,)
                record.exc_info = record.exc_text = None
                break
            e = e.__cause__ or e.__context__
        return True


for _name in ("tornado.general", "tornado.application"):
    logging.getLogger(_name).addFilter(_NoValues())


def _text(raw: str) -> str:
    """A header or an address as UTF-8 (Tornado reads both as Latin-1). What
    isn't UTF-8 either becomes \ufffd: it can be shown and logged."""
    return raw if raw.isascii() else \
        raw.encode("latin-1", "replace").decode("utf-8", "replace")


class RequestHeaders(collections.abc.Mapping):
    """A request's headers, by name in any case, as UTF-8. Kept as Tornado
    has them: it takes no letter beyond Latin-1 in its own."""

    def __init__(self, raw: httputil.HTTPHeaders) -> None:
        self._raw = raw

    def __getitem__(self, name: str) -> str:
        return _text(self._raw[name])

    def __iter__(self) -> Iterator[str]:
        return iter(self._raw)

    def __len__(self) -> int:
        return len(self._raw)

    def getall(self, name: str, default: Any = ()) -> List[str]:
        return [_text(v) for v in self._raw.get_list(name)] or list(default)


class BodyRefused(BaseException):
    """A request's body can't be had: cut off, malformed (answer None:
    nobody is there to answer), too large or too slow. Not an Exception: a
    handler that goes on without a body it can't read ("except Exception")
    doesn't go on without half of one."""

    def __init__(self, answer: Any = None) -> None:
        super().__init__()
        self.answer = answer


class Body:
    """What a request sends after its headers, while it comes."""

    def __init__(self) -> None:
        self._pieces: Deque[bytes] = collections.deque()
        self._came = asyncio.Event()
        self._room: Optional[asyncio.Future] = None
        self.ended = asyncio.Event()    # (all of it, or the connection)
        self.whole = False
        self._dropped = False
        self.limit: Optional[int] = None    # (Request.limit)
        self._size = 0

    def feed(self, piece: bytes) -> Optional[asyncio.Future]:
        """A piece came. What this returns, Tornado waits for before it
        reads on."""
        if self._dropped:
            return None
        self._pieces.append(piece)
        self._came.set()
        self._room = asyncio.get_running_loop().create_future()
        return self._room

    def end(self, whole: bool) -> None:
        if self.ended.is_set():
            return
        self.whole = whole
        self.ended.set()
        self._came.set()

    def _more(self) -> None:
        if self._room is not None and not self._room.done():
            self._room.set_result(None)

    def drop(self) -> None:
        """Nobody reads it any more: the rest is thrown away."""
        self._dropped = True
        self._pieces.clear()
        self._more()

    async def iter_chunked(self, n: int) -> AsyncIterator[bytes]:
        while True:
            while self._pieces:
                piece = self._pieces.popleft()
                self._size += len(piece)
                if self.limit is not None and self._size > self.limit:
                    raise BodyRefused(HTTPRequestEntityTooLarge(self.limit))
                self._more()
                for i in range(0, len(piece), n):
                    yield piece[i:i + n]
            if self.ended.is_set():
                if not self.whole:
                    raise BodyRefused()
                return
            self._came.clear()
            try:
                await asyncio.wait_for(self._came.wait(), BODY_QUIET)
            except asyncio.TimeoutError:
                raise BodyRefused(HTTPRequestTimeout()) from None


class Request:
    """One request. path: as it is meant (%20 is a space); raw_path: as it
    was sent, with its query."""

    def __init__(self, app: "Application", conn: Any, method: str,
                 target: str, version: str, headers: Any) -> None:
        self.app = app
        self.conn = conn
        self.method = method
        self.version = version
        self.raw_path = _text(target)
        self.headers = RequestHeaders(headers)
        at = self.raw_path
        if not at.startswith("/"):
            # (as a proxy is asked: http://name/path)
            at = re.sub(r"^[A-Za-z][A-Za-z0-9+.-]*://[^/?#]*", "", at)
            at = at if at.startswith("/") else "/" + at
        raw, _, self.query_string = at.partition("#")[0].partition("?")
        self.parts = [urllib.parse.unquote(x) for x in raw.split("/")[1:]]
        self.path = "/" + "/".join(self.parts)
        # (of an argument given twice, the first)
        self.query: Dict[str, str] = {}
        self.odd = self._odd()
        if not self.odd:
            for k, v in _fields(self.query_string):
                self.query.setdefault(k, v)
        self.match_info: Dict[str, str] = {}
        self.content = Body()
        self._read: Optional[bytes] = None
        # The answer whose headers are out
        self.answered: Optional[StreamResponse] = None
        address = getattr(conn.context, "address", None)
        self.remote: Optional[str] = str(address[0]) if isinstance(
            address, tuple) and address else None

    def _odd(self) -> str:
        """Why it is refused without looking further ("" when it isn't)."""
        hosts = self.headers.getall("Host")
        if len(hosts) > 1 or not hosts and self.version == "HTTP/1.1":
            # (what the page was opened by has to be known: door.py)
            return "Missing 'Host' header in request." if not hosts else \
                "Duplicate 'Host' header in request."
        sizes = self.headers.getall("Content-Length")
        kinds = self.headers.getall("Transfer-Encoding")
        if len(sizes) > 1 or len(kinds) > 1 or sizes and kinds or \
                sizes and not re.fullmatch("[0-9]+", sizes[0]) or \
                kinds and kinds[0].strip().lower() != "chunked":
            return "The request's size isn't clear."
        if self.query_string.count("&") >= FIELDS_MAX:
            return "Too many arguments."
        return ""

    def limit(self, most: int) -> None:
        """No more than this of its body, unpacked: 413 while it is read."""
        self.content.limit = most

    @property
    def host(self) -> str:
        """The address it was sent to; without a Host header (HTTP/1.0),
        this computer's own that it came in by. "": not known."""
        said = self.headers.get("Host")
        if said:
            return said
        try:
            at = str(self.conn.stream.socket.getsockname()[0])
            ip = ipaddress.ip_address(at)
        except (AttributeError, OSError, ValueError, IndexError, TypeError):
            return ""       # (gone already, or not by the network)
        ip = getattr(ip, "ipv4_mapped", None) or ip
        return "" if ip.is_link_local and ip.version == 6 else \
            f"[{ip}]" if ip.version == 6 else str(ip)

    @property
    def cookies(self) -> Dict[str, str]:
        return httputil.parse_cookie("; ".join(self.headers.getall("Cookie")))

    @property
    def content_length(self) -> Optional[int]:
        """As the request says; None: it doesn't, or not in a way that is
        clear."""
        said = self.headers.getall("Content-Length")
        return int(said[0]) if len(said) == 1 and re.fullmatch(
            "[0-9]+", said[0]) else None

    @property
    def can_read_body(self) -> bool:
        """Whether a body can come."""
        return "Transfer-Encoding" in self.headers or \
            "Content-Length" in self.headers and self.content_length != 0

    @property
    def content_type(self) -> str:
        return self.headers.get("Content-Type", "").split(";")[0] \
            .strip().lower()

    @property
    def charset(self) -> str:
        m = re.search(r";\s*charset=\"?([^\s\";]+)", self.headers.get(
            "Content-Type", ""), re.I)
        try:
            name = codecs.lookup(m.group(1)).name if m else "utf-8"
        except (LookupError, ValueError):
            return "utf-8"
        # (Python's own notations, some of them slow to read; no sender's)
        return "utf-8" if name in ("idna", "punycode", "utf-7",
                                   "unicode-escape", "unicode_escape",
                                   "raw-unicode-escape",
                                   "raw_unicode_escape") else name

    async def read(self) -> bytes:
        """The whole body; BodyRefused (413) over the limit."""
        if self._read is None:
            most = self.app.client_max_size
            if self.content.limit is None or self.content.limit > most:
                self.limit(most)
            if (self.content_length or 0) > (self.content.limit or 0):
                raise BodyRefused(HTTPRequestEntityTooLarge(
                    self.content.limit or 0))
            got = bytearray()
            async for piece in self.content.iter_chunked(PIECE):
                got += piece
            self._read = bytes(got)
        return self._read

    async def text(self) -> str:
        body = await self.read()
        try:
            return body.decode(self.charset)
        except LookupError:
            return body.decode("utf-8")

    async def json(self) -> Any:
        """NotJSON (a ValueError; 400 where nobody catches it)."""
        try:
            return json.loads(await self.text())
        except (ValueError, RecursionError):
            raise NotJSON() from None

    async def post(self) -> Dict[str, Any]:
        """A form's fields (of one given twice, the first); a file has its
        .filename and .body."""
        out: Dict[str, Any] = {}
        if self.content_type in ("", "application/x-www-form-urlencoded"):
            try:
                text = (await self.text()).rstrip()
            except ValueError:
                raise HTTPBadRequest() from None
            if text.count("&") >= FIELDS_MAX:
                raise HTTPRequestEntityTooLarge(
                    text="Too many fields in the form")
            for k, v in _fields(text):
                out.setdefault(k, v)
        elif self.content_type == "multipart/form-data":
            fields: Dict[str, List[bytes]] = {}
            files: Dict[str, List[Any]] = {}
            try:
                httputil.parse_body_arguments(
                    self.headers["Content-Type"], await self.read(), fields,
                    files)
            except httputil.HTTPInputError:
                raise HTTPBadRequest() from None
            out.update({k: v[0].decode("utf-8", "replace")
                        for k, v in fields.items()})
            out.update({k: v[0] for k, v in files.items()})
        return out


def _fields(text: str) -> List[Tuple[str, str]]:
    return urllib.parse.parse_qsl(text, keep_blank_values=True)


# ---- answers --------------------------------------------------------------

class StreamResponse:
    """An answer sent as it is made: prepare(request), then write()."""

    status = 200

    def __init__(self, status: int = 200,
                 headers: Optional[Mapping[str, str]] = None) -> None:
        self.status = status
        self.headers = httputil.HTTPHeaders()
        for k, v in (headers or {}).items():
            self.headers[k] = str(v)
        self.prepared = False
        self.sent = 0
        self._conn: Any = None
        self._bodiless = False

    @property
    def content_length(self) -> Optional[int]:
        n = self.headers.get("Content-Length")
        return int(n) if n is not None else None

    @content_length.setter
    def content_length(self, n: int) -> None:
        self.headers["Content-Length"] = str(n)

    def set_cookie(self, name: str, value: str, max_age: Optional[int] = None,
                   path: str = "/", httponly: bool = False,
                   samesite: str = "", expires: str = "") -> None:
        jar: Any = http.cookies.SimpleCookie()
        jar[name] = value
        for key, what in (("path", path), ("max-age", max_age),
                          ("httponly", httponly), ("samesite", samesite),
                          ("expires", expires)):
            if what or what == 0 and key == "max-age":
                jar[name][key] = what
        self.headers.add("Set-Cookie", jar[name].OutputString())

    def del_cookie(self, name: str) -> None:
        self.set_cookie(name, "", max_age=0,
                        expires="Thu, 01 Jan 1970 00:00:00 GMT")

    async def prepare(self, request: Request, body: bytes = b"") -> None:
        """The headers (and what of the body is there already) go out."""
        if self.prepared:
            return
        self.prepared = True
        request.answered = self
        self._conn = conn = request.conn
        self._bodiless = request.method == "HEAD" or self.status in _NONE
        if self.status in _NONE:
            for k in ("Content-Length", "Content-Type"):
                if k in self.headers:
                    del self.headers[k]
        elif "Content-Type" not in self.headers:
            self.headers["Content-Type"] = "application/octet-stream"
        self.headers.setdefault("Date", httputil.format_timestamp(
            time.time()))
        out = httputil.HTTPHeaders()
        for k, v in self.headers.get_all():
            out.add(k, v.encode("utf-8", "replace").decode("latin-1"))
        try:
            reason = http.HTTPStatus(self.status).phrase
        except ValueError:
            reason = "Unknown"
        if self._bodiless:
            body = b""
        self.sent += len(body)
        self._gone()
        await conn.write_headers(httputil.ResponseStartLine(
            "HTTP/1.1", self.status, reason), out, body or None)
        self._gone()

    def _gone(self) -> None:
        if self._conn.stream is None or self._conn.stream.closed():
            raise ConnectionResetError("the reader is gone")

    async def write(self, data: bytes) -> None:
        """More of the body. Returns once it is on its way: a slow reader
        holds the sender up. ConnectionResetError: nobody reads any more, or
        only the headers were asked for (HEAD)."""
        if self._bodiless:
            raise _OnlyHeaders("only the headers were asked for")
        self._gone()
        self.sent += len(data)
        await self._conn.write(bytes(data))
        self._gone()

    async def send(self, request: Request) -> None:
        """What is left to be sent of it, by the server."""
        await self.prepare(request)


class _OnlyHeaders(ConnectionResetError):
    pass


class Response(StreamResponse):
    def __init__(self, *, text: Optional[str] = None,
                 body: Optional[bytes] = None, status: int = 200,
                 content_type: str = "", charset: str = "",
                 headers: Optional[Mapping[str, str]] = None) -> None:
        super().__init__(status, headers)
        self.text = text
        self.body = body or b""
        if text is not None:
            charset = charset or "utf-8"
            content_type = content_type or "text/plain"
            self.body = text.encode(charset, "replace")
        if content_type:
            self.headers.setdefault("Content-Type", content_type + (
                f"; charset={charset}" if charset else ""))

    async def send(self, request: Request) -> None:
        if not self.prepared:
            self.content_length = len(self.body)
        await self.prepare(request, self.body)


def json_response(data: Any, *, status: int = 200,
                  headers: Optional[Mapping[str, str]] = None,
                  dumps: Callable[[Any], str] = json.dumps) -> Response:
    return Response(text=dumps(data), status=status, headers=headers,
                    content_type="application/json")


class FileResponse(StreamResponse):
    """A file from disk, a piece at a time: all of it, or the part a
    download that was broken off asks for."""

    def __init__(self, path: str,
                 headers: Optional[Mapping[str, str]] = None) -> None:
        super().__init__(200, headers)
        self.file = path

    async def send(self, request: Request) -> None:
        try:
            f = await lowprio.run(open, self.file, "rb")
        except OSError:
            return await self._instead(HTTPNotFound(), request)
        try:
            st = os.fstat(f.fileno())
            size = st.st_size
            tag = f'"{st.st_mtime_ns:x}-{size:x}"'
            changed = httputil.format_timestamp(st.st_mtime)
            self.headers["Etag"] = tag
            self.headers["Last-Modified"] = changed
            self.headers["Accept-Ranges"] = "bytes"
            if self._known(request, tag, st.st_mtime):
                self.status = 304
                return await self.prepare(request)
            first, last = 0, size - 1
            wanted = request.headers.get("Range") if request.headers.get(
                "If-Range", tag) in (tag, changed) else None
            if wanted:
                part = self._part(wanted, size)
                if part is None:
                    no = HTTPException(416)
                    no.headers["Content-Range"] = f"bytes */{size}"
                    return await self._instead(no, request)
                first, last = part
                self.status = 206
                self.headers["Content-Range"] = f"bytes {first}-{last}/{size}"
            left = last - first + 1
            self.content_length = left
            await self.prepare(request)
            if request.method == "HEAD":
                return
            f.seek(first)
            while left > 0:
                piece = await lowprio.run(f.read, min(FILE_PIECE, left))
                if not piece:
                    raise ConnectionResetError("the file got shorter")
                left -= len(piece)
                await self.write(piece)
        finally:
            f.close()

    async def _instead(self, other: "Response", request: Request) -> None:
        """Another answer than the file. (What the middlewares put in this
        one's headers stays.)"""
        for k, v in self.headers.get_all():
            if k not in ("Content-Type", "Content-Disposition", "Etag",
                         "Last-Modified"):
                other.headers.setdefault(k, v)
        self.status = other.status
        self.prepared = True
        await other.send(request)
        self.sent, self._conn = other.sent, other._conn

    @staticmethod
    def _known(request: Request, tag: str, mtime: float) -> bool:
        tags = request.headers.get("If-None-Match")
        if tags is not None:
            return tags.strip() == "*" or tag in [
                x.strip()[2:] if x.strip().startswith("W/") else x.strip()
                for x in tags.split(",")]
        try:
            since = email.utils.parsedate_to_datetime(
                request.headers["If-Modified-Since"]).timestamp()
        except (KeyError, TypeError, ValueError):
            return False
        return int(mtime) <= since

    @staticmethod
    def _part(wanted: str, size: int) -> Optional[Tuple[int, int]]:
        """(first, last) of a Range header with one range; None: there is no
        such part."""
        m = re.fullmatch(r"bytes=(\d{0,18})-(\d{0,18})", wanted.strip())
        if not m or not (m.group(1) or m.group(2)):
            return None
        if not m.group(1):
            first, last = max(0, size - int(m.group(2))), size - 1
        else:
            first = int(m.group(1))
            last = min(int(m.group(2) or size), size - 1)
        return (first, last) if first <= last else None


class HTTPException(Response, Exception):
    """An answer to raise."""

    code = 500

    def __init__(self, status: int = 0, text: Optional[str] = None) -> None:
        status = status or self.code
        super().__init__(status=status, text=text if text is not None else
                         f"{status}: {http.HTTPStatus(status).phrase}")

    def __str__(self) -> str:
        return http.HTTPStatus(self.status).phrase


class HTTPBadRequest(HTTPException):
    code = 400

    def __init__(self, text: Optional[str] = None) -> None:
        super().__init__(text=text)


class NotJSON(HTTPBadRequest, ValueError):
    def __init__(self) -> None:
        super().__init__()
        self.body = b'{"error": {"message": "Invalid request"}}'
        self.headers["Content-Type"] = "application/json; charset=utf-8"


class HTTPForbidden(HTTPException):
    code = 403


class HTTPNotFound(HTTPException):
    code = 404

    def __init__(self, text: Optional[str] = None) -> None:
        super().__init__(text=text)


class HTTPMethodNotAllowed(HTTPException):
    code = 405

    def __init__(self, allowed: Set[str]) -> None:
        super().__init__()
        self.headers["Allow"] = ",".join(sorted(allowed))


class HTTPRequestTimeout(HTTPException):
    code = 408


class HTTPRequestEntityTooLarge(HTTPException):
    code = 413

    def __init__(self, most: int = 0, text: str = "") -> None:
        super().__init__(
            text=text or f"Maximum request body size {most} exceeded")


class HTTPServiceUnavailable(HTTPException):
    code = 503


class HTTPFound(HTTPException):
    code = 302

    def __init__(self, location: str) -> None:
        super().__init__()
        self.location = location
        # What came from an address (decoded: a line's end too) goes back
        # as one
        self.headers["Location"] = urllib.parse.quote(
            re.sub(r"%(?![0-9A-Fa-f]{2})", "%25", location),
            safe="/:?#[]@!$&'()*+,;=%~", errors="surrogateescape")


# ---- the application ------------------------------------------------------

class Router:
    """The routes, in the order they were added: "/p/{pid}/live", with
    {name:.+} for the rest of the address. A GET one answers HEAD too."""

    def __init__(self) -> None:
        self._routes: List[Tuple[str, List[str], Any]] = []

    def add_route(self, method: str, path: str, handler: Any) -> None:
        self._routes.append((method, path.split("/")[1:], handler))

    def add_get(self, path: str, handler: Any) -> None:
        self.add_route("GET", path, handler)

    def add_post(self, path: str, handler: Any) -> None:
        self.add_route("POST", path, handler)

    def add_patch(self, path: str, handler: Any) -> None:
        self.add_route("PATCH", path, handler)

    def add_delete(self, path: str, handler: Any) -> None:
        self.add_route("DELETE", path, handler)

    @staticmethod
    def _fits(route: List[str], parts: List[str]) -> Optional[Dict[str, str]]:
        found: Dict[str, str] = {}
        for i, want in enumerate(route):
            if want.startswith("{") and ":" in want:
                name, _, kind = want[1:-1].partition(":")
                rest = "/".join(parts[i:])
                if len(parts) < i or kind == ".+" and not rest:
                    return None
                found[name] = rest
                return found
            if i >= len(parts):
                return None
            if want.startswith("{"):
                if not parts[i]:
                    return None
                found[want[1:-1]] = parts[i]
            elif want != parts[i]:
                return None
        return found if len(route) == len(parts) else None

    def find(self, request: Request) -> Any:
        """The handler; one that answers 404 or 405 where there is none (a
        handler as any other: the middlewares see the request first)."""
        allowed: Set[str] = set()
        for method, route, handler in self._routes:
            found = self._fits(route, request.parts)
            if found is None:
                continue
            if method in ("*", request.method) or \
                    method == "GET" and request.method == "HEAD":
                request.match_info = found
                return handler
            allowed |= {method} | ({"HEAD"} if method == "GET" else set())
        no = HTTPMethodNotAllowed(allowed) if allowed else HTTPNotFound()

        async def none(_request: Request) -> Any:
            raise no
        return none


class Application:
    def __init__(self, middlewares: Any = (),
                 client_max_size: int = 1024 * 1024) -> None:
        self.middlewares = list(middlewares)
        self.client_max_size = client_max_size
        self.router = Router()
        # Each called with the application: before the first request; when
        # it stops, before the requests under way have ended; and after
        self.on_startup: List[Any] = []
        self.on_shutdown: List[Any] = []
        self.on_cleanup: List[Any] = []

    async def answer(self, request: Request) -> Any:
        """BodyRefused, HTTPException: another answer."""
        if request.odd:
            raise HTTPBadRequest(request.odd)
        handler = self.router.find(request)
        for m in reversed(self.middlewares):
            handler = _through(m, handler)
        res = handler(request)
        return await res if inspect.isawaitable(res) else res


def _through(middleware: Any, handler: Any) -> Any:
    async def run(request: Request) -> Any:
        async def then(r: Request) -> Any:
            res = handler(r)
            return await res if inspect.isawaitable(res) else res
        return await middleware(request, then)
    return run


class _Exchange(httputil.HTTPMessageDelegate):
    """One request on a connection, and its answer."""

    def __init__(self, runner: "AppRunner", conn: Any) -> None:
        self.runner = runner
        self.conn = conn
        self.request: Optional[Request] = None
        self.since = time.monotonic()

    def headers_received(self, start_line: Any, headers: Any) -> None:
        self.request = Request(self.runner.app, self.conn, start_line.method,
                               start_line.path, start_line.version, headers)
        self.conn.stream.set_nodelay(True)
        task = asyncio.ensure_future(self._answer(self.request))
        self.runner.tasks.add(task)
        task.add_done_callback(self.runner.tasks.discard)

    def data_received(self, chunk: bytes) -> Any:
        return self.request.content.feed(chunk) if self.request else None

    def finish(self) -> None:
        if self.request:
            self.request.content.end(True)

    def on_connection_close(self) -> None:
        if self.request:
            self.request.content.end(False)

    async def _answer(self, request: Request) -> None:
        began = time.time()
        resp: Any = None
        try:
            try:
                resp = await self.runner.app.answer(request)
                if not isinstance(resp, StreamResponse):
                    raise TypeError(f"no answer to {request.path}: {resp!r}")
            except BodyRefused as e:
                resp = e.answer
                if resp is None:
                    self.conn.close()
            except HTTPException as e:
                resp = e
            except _OnlyHeaders:
                resp = request.answered
            except asyncio.TimeoutError:
                resp = HTTPException(504)
            except Exception as e:
                # (nobody there to answer: not an error of ours)
                if not (isinstance(e, ConnectionError) and self._closed()):
                    log.exception("Error handling request")
                    resp = HTTPException(500, "500 Internal Server Error\n\n"
                                         "Server got itself in trouble")
            out = request.answered
            if out is not None and resp is not out:
                # Another answer after this one's headers went out: it would
                # land inside the first. The reader sees it was cut off
                if not self._closed():
                    log.info("%s: the answer was broken off", request.path)
                resp = out
                self.conn.close()
            if resp is not None and not self._closed():
                try:
                    await resp.send(request)
                except ConnectionError as e:
                    if not isinstance(e, _OnlyHeaders) and \
                            not self._closed():
                        self.conn.close()
                except Exception:
                    log.exception("Error sending an answer")
                    self.conn.close()
            if getattr(resp, "status", 0) != HTTPRequestTimeout.code:
                await self._rest(request)
            if self.conn.stream is not None and not self._closed():
                self.conn.finish()
        except BaseException:
            self.conn.close()
            raise
        finally:
            request.content.drop()
            if access.isEnabledFor(logging.INFO):
                access.info(
                    '%s [%s] "%s %s %s" %s %s "%s" "%s"', request.remote
                    or "-", time.strftime("%d/%b/%Y:%H:%M:%S %z",
                                          time.localtime(began)),
                    request.method, request.raw_path, request.version,
                    getattr(resp, "status", "-"), getattr(resp, "sent", 0),
                    request.headers.get("Referer", "-"),
                    request.headers.get("User-Agent", "-"))

    def _closed(self) -> bool:
        return self.conn.stream is not None and self.conn.stream.closed()

    async def _rest(self, request: Request) -> None:
        """What is still coming of the request's body, thrown away."""
        body = request.content
        body.drop()
        if request.can_read_body and not body.ended.is_set() and \
                not self._closed():
            try:
                await asyncio.wait_for(body.ended.wait(), LINGER)
            except asyncio.TimeoutError:
                pass


class AppRunner(httputil.HTTPServerConnectionDelegate):
    """An application's start and stop, and the ports it is on (sites)."""

    def __init__(self, app: Application, stopping: float = STOPPING) -> None:
        self.app = app
        self.stopping = stopping
        self.sites: List[Any] = []
        self.tasks: Set[asyncio.Future] = set()
        # Each open connection, with the request it is at (or waits for)
        self._at: Dict[Any, _Exchange] = {}
        self._servers: List[httpserver.HTTPServer] = []
        self.most = connections_max()

    def start_request(self, server_conn: Any, request_conn: Any) -> Any:
        ex = self._at[server_conn] = _Exchange(self, request_conn)
        return ex

    def on_close(self, server_conn: Any) -> None:
        ex = self._at.pop(server_conn, None)
        if ex is not None:
            # (a body whose unpacking failed at its end: told nobody else)
            ex.on_connection_close()

    def room(self, more: int = 0) -> bool:
        """Whether one more connection can be taken (`more`: just taken, not
        counted yet): where there are as many
        as there may be, the one that has been without a request longest is
        closed for it."""
        if len(self._at) + more < self.most:
            return True
        idle = [(ex.since, i, conn) for i, (conn, ex) in enumerate(
            self._at.items()) if ex.request is None
            and not conn.stream.closed()]
        if not idle:
            return False
        min(idle)[2].stream.close()
        return True

    def server(self) -> httpserver.HTTPServer:
        s = _Server(self, decompress_request=True,
                    max_header_size=HEADERS_MAX,
                    idle_connection_timeout=IDLE,
                    # (Request.read has the limits)
                    max_body_size=1 << 40, max_buffer_size=1 << 20)
        self._servers.append(s)
        return s

    async def setup(self) -> None:
        for fn in self.app.on_startup:
            await fn(self.app)

    async def cleanup(self) -> None:
        for site in list(self.sites):
            await site.stop()
        for fn in self.app.on_shutdown:
            await fn(self.app)
        for conn, ex in list(self._at.items()):
            if ex.request is None:      # (between two requests)
                conn.stream.close()
        if self.tasks:
            await asyncio.wait(set(self.tasks), timeout=self.stopping)
        for task in list(self.tasks):
            task.cancel()
        if self.tasks:
            await asyncio.wait(set(self.tasks), timeout=1.)
        for s in self._servers:
            await s.close_all_connections()
        for fn in self.app.on_cleanup:
            await fn(self.app)


class _Server(httpserver.HTTPServer):
    def on_close(self, server_conn: Any) -> None:
        super().on_close(server_conn)
        self.request_callback.on_close(server_conn)     # type: ignore


def connections_max() -> int:
    """How many connections there may be: half the descriptors this process
    has at most, so that notifications, printers and files have theirs."""
    try:
        import resource
        have = resource.getrlimit(resource.RLIMIT_NOFILE)[0]
        if have == resource.RLIM_INFINITY:
            have = 1024
    except (ImportError, OSError, ValueError):      # (Windows)
        have = 512
    return max(16, min(512, have // 2))


class _Site:
    """A port. It takes its connections itself: Tornado's own way asks
    again at once when there is no descriptor for one, for ever."""

    _said = -NO_ROOM_SAID

    def __init__(self, runner: AppRunner) -> None:
        self.runner = runner
        self._server: Any = None
        self._listening: List[socket.socket] = []
        self._paused: Set[socket.socket] = set()
        self.port = 0

    def _sockets(self) -> List[socket.socket]:
        raise NotImplementedError

    async def start(self) -> None:
        """OSError: it can't be had."""
        self._listening = self._sockets()
        self._server = self.runner.server()
        for s in self._listening:
            IOLoop.current().add_handler(s, self._accept,
                                         IOLoop.READ)   # type: ignore
        self.runner.sites.append(self)

    def _accept(self, listening: Any, _events: int) -> None:
        for n in range(64):         # (then the others' turn)
            if listening not in self._listening:
                return
            if not self.runner.room(n):
                self._pause(listening, "too many connections")
                return
            try:
                conn, address = listening.accept()
            except (BlockingIOError, InterruptedError):
                return
            except ConnectionAbortedError:
                continue
            except OSError as e:
                self._pause(listening, e.strerror or str(e))
                return
            try:
                conn.setblocking(False)
                self._server.handle_stream(iostream.IOStream(
                    conn, max_buffer_size=1 << 20), address)
            except Exception:
                log.exception("A connection couldn't be taken")
                conn.close()

    def _pause(self, listening: socket.socket, why: str) -> None:
        now = time.monotonic()
        if now - self._said >= NO_ROOM_SAID:
            self._said = now
            log.warning("No new connections for a moment: %s", why)
        IOLoop.current().remove_handler(listening)
        self._paused.add(listening)
        asyncio.get_running_loop().call_later(NO_ROOM_WAIT, self._go_on,
                                              listening)

    def _go_on(self, listening: socket.socket) -> None:
        if listening in self._paused:
            self._paused.discard(listening)
            IOLoop.current().add_handler(listening, self._accept,
                                         IOLoop.READ)   # type: ignore

    async def stop(self) -> None:
        """Nobody new; who is connected stays."""
        listening, self._listening = self._listening, []
        for s in listening:
            if s not in self._paused:
                IOLoop.current().remove_handler(s)
            self._paused.discard(s)
            s.close()
        if self in self.runner.sites:
            self.runner.sites.remove(self)


class TCPSite(_Site):
    def __init__(self, runner: AppRunner, host: str, port: int) -> None:
        super().__init__(runner)
        self.host, self.port = host, port

    def _sockets(self) -> List[socket.socket]:
        out = netutil.bind_sockets(self.port, self.host)
        if not out:
            # (IPv6 asked for, on a computer without it)
            raise OSError(errno.EADDRNOTAVAIL, os.strerror(
                errno.EADDRNOTAVAIL))
        for s in out:
            # (its connections have it too: one whose other end was switched
            # off isn't kept for ever)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        self.port = out[0].getsockname()[1]
        return out


class UnixSite(_Site):
    def __init__(self, runner: AppRunner, path: str) -> None:
        super().__init__(runner)
        self.path = path

    def _sockets(self) -> List[socket.socket]:
        return [netutil.bind_unix_socket(self.path)]
