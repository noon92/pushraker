# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""One picture from a Kobra's camera. It sends H.264 video in FLV over
plain HTTP on port 18088 (local, link, control). The FFmpeg plugin reads
RTSP only, so the first moments of the video are handed to it as an RTSP
camera on this computer, open to nobody else and for one picture.

A Kobra 4 and a Kobra X send it to whoever asks (link, control). A Kobra
3 and S1 only while something has started their camera (local), which
Pushraker doesn't do: with nothing running, the picture is left out and
why is said."""

from __future__ import annotations

import base64
import http.client
import re
import secrets
import socket
import struct
import threading
import urllib.parse
from typing import Any, Iterator, List, Optional, Tuple

from .protocol import CAMERA_PORT
from .words import T, words

# For the whole of each step, whatever the other side sends meanwhile
TIMEOUT = 15.
HEAD_MAX = 64               # an FLV file's first bytes: 9
TAG_MAX = 4 * 1024 * 1024
RTP = 1200                  # the most video in one packet


class CameraOff(RuntimeError):
    """No picture, and nothing is wrong with the camera."""


def off() -> str:
    return T("anycubic.camera.off", "the camera is off: it runs while "
             "Anycubic's slicer shows it")


def taken() -> str:
    return T("anycubic.camera.taken", "no picture from the camera: another "
             "program, such as Anycubic's slicer, may be showing it")


def no_ffmpeg() -> str:
    return T("anycubic.camera.no_ffmpeg", "pictures from this camera need "
             "the FFmpeg plugin (Pushraker › Plugins and harnesses)")


def _exactly(r: Any, n: int) -> bytes:
    out = b""
    while len(out) < n:
        more = r.read(n - len(out))
        if not more:
            raise EOFError
        out += more
    return out


def _tags(r: Any) -> Iterator[Tuple[int, bytes]]:
    """An FLV file's video tags: (milliseconds, what's in it)."""
    head = _exactly(r, 9)
    if head[:3] != b"FLV":
        raise ValueError("not FLV")
    size = int.from_bytes(head[5:9], "big")
    if size > HEAD_MAX:
        raise ValueError("not FLV")
    _exactly(r, max(0, size - 9) + 4)
    while True:
        t = _exactly(r, 11)
        size = int.from_bytes(t[1:4], "big")
        if size > TAG_MAX:
            raise ValueError("not FLV")
        body = _exactly(r, size + 4)[:size]
        if t[0] & 0x1F == 9 and size > 5:
            yield int.from_bytes(t[7:8] + t[4:7], "big"), body


def _config(c: bytes) -> Tuple[int, List[bytes]]:
    """H.264's settings in FLV: (bytes in a length, [SPS..., PPS...])."""
    sets, at = [], 5
    for mask in (0x1F, 0xFF):
        count, at = c[at] & mask, at + 1
        for _ in range(count):
            n = int.from_bytes(c[at:at + 2], "big")
            sets.append(c[at + 2:at + 2 + n])
            at += 2 + n
    if len(sets) < 2 or not all(sets):
        raise ValueError("no H.264 settings")
    return (c[4] & 3) + 1, sets


def _units(data: bytes, size: int) -> Iterator[bytes]:
    at = 0
    while at + size <= len(data):
        n = int.from_bytes(data[at:at + size], "big")
        at += size
        if not 0 < n <= len(data) - at:
            return
        yield data[at:at + n]
        at += n


class _Rtsp:
    """The camera's video as an RTSP camera, for one visitor. The video is
    read by `tags` once the visitor asks for it."""

    def __init__(self, tags: Iterator[Tuple[int, bytes]],
                 size: int, sets: List[bytes], none: str) -> None:
        self.tags, self.size, self.sets = tags, size, sets
        self.none = none        # (why there is no picture)
        self.failed: Optional[Exception] = None
        self.path = "/" + secrets.token_hex(12)
        self.door = socket.create_server(("127.0.0.1", 0), backlog=1)
        self.door.settimeout(TIMEOUT)
        self.url = "rtsp://127.0.0.1:%d%s" % (
            self.door.getsockname()[1], self.path)
        self.seq = secrets.randbelow(1000)
        threading.Thread(target=self._serve, daemon=True,
                         name="pushraker-anycubic-camera").start()

    def close(self) -> None:
        self.door.close()

    def _serve(self) -> None:
        try:
            while True:
                s, _ = self.door.accept()
                with s:
                    s.settimeout(TIMEOUT)
                    if self._visit(s):
                        return
        except EOFError:
            self.failed = CameraOff(self.none)
        except (OSError, ValueError, IndexError, struct.error,
                http.client.HTTPException) as e:
            self.failed = self.failed or e

    def _visit(self, s: socket.socket) -> bool:
        """False: not whom it's for (another program on this computer)."""
        f = s.makefile("rb")
        while True:
            first = f.readline(2000).decode("latin-1").split()
            if len(first) < 2 or self.path not in first[1]:
                return False
            head = {}
            while True:
                line = f.readline(2000).decode("latin-1").strip()
                if not line:
                    break
                k, _, v = line.partition(":")
                head[k.lower()] = v.strip()
            more, body = "", ""
            if first[0] == "OPTIONS":
                more = "Public: OPTIONS, DESCRIBE, SETUP, PLAY\r\n"
            elif first[0] == "DESCRIBE":
                more = "Content-Type: application/sdp\r\n"
                sps, pps = self.sets[0], self.sets[-1]
                body = ("v=0\r\no=- 0 0 IN IP4 127.0.0.1\r\ns=-\r\n"
                        "c=IN IP4 127.0.0.1\r\nt=0 0\r\n"
                        "m=video 0 RTP/AVP 96\r\n"
                        "a=rtpmap:96 H264/90000\r\n"
                        "a=fmtp:96 packetization-mode=1;"
                        "sprop-parameter-sets=%s,%s\r\n"
                        "a=control:video\r\n" % (
                            base64.b64encode(sps).decode(),
                            base64.b64encode(pps).decode()))
            elif first[0] == "SETUP":
                more = ("Transport: RTP/AVP/TCP;unicast;interleaved=0-1\r\n"
                        "Session: 1\r\n")
            elif first[0] == "PLAY":
                more = "Session: 1\r\n"
            s.sendall(("RTSP/1.0 200 OK\r\nCSeq: %d\r\n%s"
                       "Content-Length: %d\r\n\r\n%s" % (
                           int(re.sub(r"\D", "", head.get("cseq", ""))
                               or 0), more, len(body), body)).encode())
            if first[0] == "PLAY":
                self._play(s)
                return True

    def _play(self, s: socket.socket) -> None:
        began = False
        for ms, body in self.tags:
            if body[0] & 0xF != 7 or body[1] != 1:
                continue
            whole = body[0] >> 4 == 1
            if not began and not whole:
                continue        # (from a whole picture on)
            began = True
            units = (self.sets if whole else []) + list(
                _units(body[5:], self.size))
            try:
                for i, u in enumerate(units):
                    self._send(s, u, ms * 90, i == len(units) - 1)
            except OSError:
                return          # (it has its picture)

    def _send(self, s: socket.socket, u: bytes, at: int, last: bool) -> None:
        if len(u) <= RTP:
            parts = [u]
        else:
            # In pieces, each naming what it is of (RFC 6184, FU-A)
            kind, rest = u[0], u[1:]
            cut = [rest[i:i + RTP] for i in range(0, len(rest), RTP)]
            parts = [bytes([kind & 0xE0 | 28,
                            kind & 0x1F | (0x80 if i == 0 else 0)
                            | (0x40 if i == len(cut) - 1 else 0)]) + c
                     for i, c in enumerate(cut)]
        out = b""
        for i, p in enumerate(parts):
            self.seq = self.seq + 1 & 0xFFFF
            packet = struct.pack(
                ">BBHII", 0x80, 96 | (0x80 if last and i == len(parts) - 1
                                      else 0),
                self.seq, at & 0xFFFFFFFF, 0x50524B52) + p
            out += struct.pack(">cBH", b"$", 0, len(packet)) + packet
        s.sendall(out)


def _hang_up(line: socket.socket) -> None:
    """Ends a connection that another thread may be reading from."""
    try:
        line.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


def snapshot(host: str, reported: str) -> bytes:
    """A JPEG (blocking). `reported`: the stream's address as the printer
    gives it; only its port and path are used, at the printer's own
    address. Raises with the reason."""
    from pushraker import extensions
    reg = extensions.REGISTRY
    ff = reg.module("ffmpeg") if reg.installed("ffmpeg") else None
    if ff is None or not ff.program():
        raise CameraOff(no_ffmpeg())
    try:
        at = urllib.parse.urlsplit(reported)
        port, path = at.port or CAMERA_PORT, at.path or "/flv"
    except ValueError:
        port, path = CAMERA_PORT, "/flv"
    # (one that sends to whoever asks: to one at a time, link)
    none = taken() if "/live/" in path else off()
    c = http.client.HTTPConnection(host, port, timeout=TIMEOUT)
    door: Optional[_Rtsp] = None
    line: Optional[socket.socket] = None
    late: Optional[threading.Timer] = None
    try:
        try:
            c.connect()
            line = c.sock       # (http.client lets go of it on its own)
            late = threading.Timer(TIMEOUT, _hang_up, (line,))
            late.daemon = True
            late.start()
            c.request("GET", urllib.parse.quote(path))
            r = c.getresponse()
            if r.status != 200:
                raise CameraOff(none)
            tags = _tags(r)
            for _ms, body in tags:
                if body[0] & 0xF != 7:
                    raise RuntimeError(T(
                        "anycubic.camera.codec",
                        "the camera's video is of an unknown kind"))
                if body[1] == 0:
                    size, sets = _config(body[5:])
                    break
            else:
                raise CameraOff(none)
        except (EOFError, OSError, http.client.IncompleteRead,
                http.client.RemoteDisconnected):
            raise CameraOff(none) from None
        except (ValueError, IndexError, http.client.HTTPException):
            raise RuntimeError(T("anycubic.camera.strange",
                                 "the camera's answer couldn't be read")
                               ) from None
        finally:
            if late is not None:
                late.cancel()
        door = _Rtsp(tags, size, sets, none)
        try:
            return ff.snapshot(door.url, TIMEOUT)
        except Exception as e:
            if isinstance(door.failed, CameraOff):
                raise door.failed from None
            raise RuntimeError(words(e)) from None
    finally:
        if door is not None:
            door.close()
        if line is not None:
            _hang_up(line)      # (what still reads from it ends)
        c.close()
