# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The camera bridge for a camera that only sends RTSP: the
camera's stream on a page of pushraker's own, since no browser opens
RTSP. Through the FFmpeg plugin: the camera's own video passed on as it
is (nothing decoded here, next to no processor time), or, for a browser
that can't play it, a picture about once a second. One FFmpeg for each
however many watch, running only while someone does, at the lowest CPU
priority (the plugin starts it so)."""

from __future__ import annotations

import asyncio
import concurrent.futures
import threading
import inspect
import logging
import re
import time
import urllib.parse
from typing import Any, Callable, List, Optional

from . import extensions, i18n, lowprio

# (texts by key: i18n.py)
NO_FFMPEG = "srv.live.ffmpeg"
OLD_FFMPEG = "srv.live.ffmpeg_old"
# The stretches of video kept for a viewer who's a moment behind
VIDEO_KEPT = 4


def plugin(needs: str) -> Any:
    """The FFmpeg plugin's module, when it's installed and has `needs`
    (frames, video). Raises with what to do when it isn't or hasn't."""
    reg = extensions.REGISTRY
    mod = reg.module("ffmpeg") if reg.installed("ffmpeg") else None
    if mod is None or not mod.program():
        raise RuntimeError(i18n.t(NO_FFMPEG))
    if not hasattr(mod, needs):
        raise RuntimeError(i18n.t(OLD_FFMPEG))
    return mod


# A camera's address differing from the one being read ends its bridge
# after this long (seconds): another camera chosen, or none listed at all
MOVED_AFTER, GONE_AFTER = 3, 60
# How often a running video looks at the memory left (seconds)
MEMORY_EVERY = 2.

# A host as it may be written: a name or an IP, a port of digits
RX_HOST = re.compile(r"(\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9._-]+)(:\d{1,5})?")


def shown(url: str) -> str:
    """A camera's address as it may be written or logged: where it is,
    nothing of its login, path or query (each can hold its password)."""
    m = re.match(r"([A-Za-z][A-Za-z0-9+.-]*://)(.*)", url, re.S)
    if not m:
        return "the camera"
    rest = m.group(2)
    head = re.match(r"[^/?#\s]*", rest).group(0)
    if "@" in rest[len(head):]:
        # An @ further on: a login whose password holds a /, or an @ in
        # the path or query (a password there). They can't be told
        # apart, and either way part of a password could be taken for
        # the host: nothing of it is written
        return "the camera"
    host = head.rsplit("@", 1)[-1]
    if not RX_HOST.fullmatch(host):
        return "the camera"
    return m.group(1) + host + "/…"


def scrub(text: Any, url: str = "") -> str:
    """text with the camera's address (url) written as shown() writes
    it, and any other camera address in it written only when it is
    plainly that same place: an older FFmpeg plugin hands lines on with
    the address cut short, its password dotted out, or part of a
    password where the host belongs, and none of that is passed on."""
    text = str(text)
    mine = shown(url) if url else ""
    if url:
        text = text.replace(url, mine)

    def one(m: Any) -> str:
        tok = m.group(0)
        # (what follows the address in the line: a colon, a bracket)
        if mine and mine != "the camera" and tok.startswith(mine):
            # Its own place, already written so: after it only what
            # closes it in the line (a colon, a bracket)
            # (two marks at most, one below: more could be the end of a
            # password)
            # (after its own place, the marks that close it: "):" )
            return mine + re.search(r"[:,;)\]\"']{0,2}$", tok).group(0)
        end = tok[-1] if tok[-1] in ":,;)]\"'" else ""
        body = tok[:-1] if end else tok
        if body.endswith("/…"):
            body = body[:-2]
        got = shown(body)
        # (with the camera's address known, only its own place stays)
        if got == mine or (not url and "@" not in body
                           and "…" not in body):
            return got + end
        return "the camera"
    return re.sub(r"rtsps?://\S+", one, text, flags=re.I)


class _Notes(list):
    """What FFmpeg said, kept without the camera's address (FFmpeg
    writes it whole; an older FFmpeg plugin hands it on as it is)."""

    def __init__(self, url: str = "") -> None:
        super().__init__()
        self.url = url

    def append(self, text: Any) -> None:
        super().append(scrub(text, self.url))


class RtspLive:
    """One RTSP camera's live view. address(): its rtsp:// or rtsps://
    address now ("" when the camera chosen isn't one any more).
    short(running): why there isn't the memory to start its video, or
    (running) to go on with it ("": there is); on a printer."""

    def __init__(self, address: Callable[[], str],
                 short: Callable[[bool], str] = lambda running: "") -> None:
        self.address = address
        self.short = short
        self._closing = False
        self._viewers = 0
        self._task: Optional[asyncio.Task] = None
        self._frame = b""
        self._frame_n = 0
        self._cond: Optional[asyncio.Condition] = None
        self._vviewers = 0
        # Each run (frames, video) once it's been told to stop
        self._stopping: dict = {}       # {what: [bool]}, per run
        self._run_url: dict = {}        # {what: the address it reads}
        self._vtask: Optional[asyncio.Task] = None
        self._vstart: Optional[tuple] = None
        self._vparts: List[tuple] = []
        self._vn = 0
        # Why each last stopped ("": it didn't, or was closed)
        self.live_error = ""
        self.video_error = ""
        # What FFmpeg warned of while passing the video on (its last
        # lines): for looking into a bad picture
        self.video_notes: List[str] = []

    def _c(self) -> asyncio.Condition:
        if self._cond is None:
            self._cond = asyncio.Condition()
        return self._cond

    @staticmethod
    def _secret(url: str) -> str:
        try:
            return urllib.parse.urlsplit(url).password or ""
        except ValueError:
            return ""

    def close(self) -> None:
        """The printer removed, or pushraker stopping: FFmpeg ends, and
        whoever watches is let go."""
        self._closing = True

    async def live(self) -> Any:
        """The camera's pictures, about one a second, each a JPEG."""
        self._viewers += 1
        try:
            await self._ended(self._task, "frames")
            if self._task is None or self._task.done():
                self._begin("frames")
                # (a new run: why the one before stopped isn't its reason)
                self.live_error = ""
                self._task = asyncio.ensure_future(self._run(
                    "frames", lambda: self._viewers <= 0))
            task = self._task
            seen = self._frame_n
            while not self._closing:
                async with self._c():
                    await self._c().wait_for(
                        lambda: self._frame_n != seen or task.done())
                if self._frame_n == seen:
                    break           # the camera stopped
                seen = self._frame_n
                yield self._frame
        finally:
            self._viewers -= 1

    async def live_video(self) -> Any:
        """The camera's own video: first (mime, header), then stretches
        of fragmented MP4, each starting with a whole picture. Ends at
        once, video_error saying why, when there's none."""
        self._vviewers += 1
        try:
            await self._ended(self._vtask, "video")
            if self._vtask is None or self._vtask.done():
                why = self.short(False)
                if why:
                    self.video_error = why
                    return
                self._vstart, self._vparts = None, []
                self._begin("video")
                # (a new run: why the one before stopped isn't its reason)
                self.video_error = ""
                self._vtask = asyncio.ensure_future(self._run(
                    "video", lambda: self._vviewers <= 0))
            task = self._vtask
            async with self._c():
                await self._c().wait_for(
                    lambda: self._vstart is not None or task.done())
            if self._vstart is None:
                return
            yield self._vstart
            seen = self._vparts[-1][0] - 1 if self._vparts else self._vn
            while not self._closing:
                async with self._c():
                    await self._c().wait_for(
                        lambda: self._vn > seen or task.done())
                new = [x for x in self._vparts if x[0] > seen]
                if not new:
                    break
                for n, part in new:
                    seen = n
                    yield part
        finally:
            self._vviewers -= 1

    def _begin(self, what: str) -> None:
        """A run about to start: the address it reads and its own stop
        flag, known at once (whoever comes before it has run a line
        must not take it for the run before)."""
        self._run_url[what] = self.address()
        self._stopping[what] = [False]

    async def _ended(self, task: Optional["asyncio.Task[None]"],
                     what: str) -> None:
        """A run that is already being stopped (its last viewer left, or
        the camera was changed) is waited out: whoever comes now gets a
        run of their own, not the end of that one."""
        if task is None or task.done():
            return
        flag = self._stopping.get(what) or [False]
        now = self.address()
        if now and now != self._run_url.get(what):
            # (another camera chosen: that run is the camera before's)
            flag[0] = True
        if flag[0]:
            try:
                await asyncio.wait_for(asyncio.shield(task), 10)
            except Exception:
                pass

    async def _run(self, what: str, idle: Callable[[], bool]) -> None:
        """One FFmpeg's output (what: frames or video) to everyone
        watching, until nobody is."""
        loop = asyncio.get_event_loop()
        # (a few items at most: the thread waits for them to be taken, so
        # a slow reader holds FFmpeg back, not memory)
        q: "asyncio.Queue[Any]" = asyncio.Queue(maxsize=4)
        # (this run's own, from _begin: a run before it, still ending in
        # its thread, never stops this one)
        url, stopping = self._run_url[what], self._stopping[what]
        gone = [False]          # this coroutine ended (cancelled too)
        other = [0.]            # since when the camera's address differs
        memory = [time.monotonic(), ""]     # last looked at, why it's short

        def moved() -> bool:
            # Another camera chosen: only once it has stayed so a few
            # seconds (the cameras are read again at every page load).
            # No camera at all is given a minute: a printer that doesn't
            # answer for a moment has none until the next page load
            now = self.address()
            if now == url:
                other[0] = 0.
                return False
            # (two threads ask: each goes by the time it read)
            since = other[0] or time.monotonic()
            other[0] = since
            return time.monotonic() - since > (MOVED_AFTER if now
                                               else GONE_AFTER)

        def low() -> bool:
            # The printer short of memory: looked at every 2 seconds
            if what == "video" and \
                    time.monotonic() - float(memory[0]) >= MEMORY_EVERY:
                memory[:] = [time.monotonic(), self.short(True)]
            return bool(memory[1])

        def stop() -> bool:
            # Once it's to stop it stays so (someone back a moment later
            # gets a new run; FFmpeg's end isn't taken for a failure)
            if not stopping[0] and (idle() or self._closing or gone[0]
                                    or moved() or low()):
                stopping[0] = True
            return stopping[0]

        def put(item: Any) -> None:
            fut = asyncio.run_coroutine_threadsafe(q.put(item), loop)
            while True:
                try:
                    fut.result(2)
                    return
                except concurrent.futures.TimeoutError:
                    if gone[0] or loop.is_closed() or not loop.is_running():
                        fut.cancel()
                        raise RuntimeError("stopped")

        def pump() -> None:
            why = ""
            try:
                if not url.lower().startswith(("rtsp://", "rtsps://")):
                    raise RuntimeError(i18n.t("srv.live.no_rtsp"))
                source = getattr(plugin(what), what)
                more = {}
                if what == "video" and "notes" in inspect.signature(
                        source).parameters:
                    self.video_notes = _Notes(url)
                    more["notes"] = self.video_notes
                for item in source(url, stop, secret=self._secret(url),
                                   **more):
                    put(item)
            except Exception as e:
                # (never the camera's address whole: its login, path or
                # query may hold its password)
                why = scrub(e, url)
                logging.info("[pushraker] camera bridge (%s): %s", what,
                             why)
            if what == "video":
                self.video_error = why = str(memory[1]) or why
                if self.video_notes:
                    logging.info("[pushraker] camera bridge: FFmpeg said: "
                                 "%s", " | ".join(self.video_notes[-8:]))
            else:
                self.live_error = why
            try:
                put(None)
            except Exception:
                pass
        # A thread of its own: a watched camera would hold one of the
        # event loop's few shared ones (its DNS lookups use them) for as
        # long as it's watched
        fut = loop.create_future()

        def runner() -> None:
            try:
                # (as every thread of pushraker's: never ahead of a print)
                lowprio.lower_this_thread()
                pump()
            finally:
                try:
                    loop.call_soon_threadsafe(
                        lambda: fut.done() or fut.set_result(None))
                except RuntimeError:
                    pass
        threading.Thread(target=runner, daemon=True,
                         name=f"pushraker-bridge-{what}").start()
        try:
            while True:
                item = await q.get()
                if item is None:
                    break
                async with self._c():
                    if what == "frames":
                        self._frame, self._frame_n = item, self._frame_n + 1
                    elif item[0] == "start":
                        self._vstart = (item[1], item[2])
                    else:
                        self._vn += 1
                        self._vparts.append((self._vn, item[1]))
                        del self._vparts[:-VIDEO_KEPT]
                    self._c().notify_all()
        finally:
            gone[0] = True
        await fut
        async with self._c():
            if what == "video":
                # (nothing of it kept once nobody watches)
                self._vstart, self._vparts = None, []
            self._c().notify_all()
